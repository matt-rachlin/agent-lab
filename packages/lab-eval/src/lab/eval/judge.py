"""LLM-as-judge — LiteLLM-backed, position-swap-mitigated, tolerant parsing.

Usage:

    from lab.eval.judge import make_judge

    judge = make_judge(model="gpt-oss-20b-cloud")
    score, reasoning = judge(prompt="Score the following 0-1: ...")
"""

from __future__ import annotations

import contextlib
import json
import re
from collections.abc import Callable
from dataclasses import dataclass
from typing import Literal

from lab.core.settings import get_settings
from lab.observability.tracing import current_span_attrs
from lab.platform.litellm_client import lab_chat_completion

#: Anthropic prompt-caching marker. Stamped on the static system block of every
#: judge call so the ensemble's repeated prefix is cached (5-min ephemeral
#: window). Non-Anthropic vendors ignore the field. See Phase 0 #3 of the
#: 2026-06-18 agent-build plan and the agent_runtime cache_control wiring.
_CACHE_CONTROL_EPHEMERAL: dict[str, str] = {"type": "ephemeral"}

JUDGE_SYSTEM_PROMPT = (
    "You are an impartial evaluator. You score outputs strictly per the rubric. "
    "Always respond with a single JSON object: "
    '{"score": <float 0.0-1.0>, "reasoning": "<one short sentence>"}. '
    "Never include any text outside the JSON."
)

_FENCE_RE = re.compile(r"```(?:json)?\s*(.*?)\s*```", re.DOTALL | re.IGNORECASE)

#: Declared numeric scale of a judge rubric. ``unit`` means the judge was asked
#: for a 0.0-1.0 float (the default :data:`JUDGE_SYSTEM_PROMPT` shape);
#: ``one_to_five`` means an integer 1-5 rubric (trajectory / faithfulness
#: scorers). The scale is *declared by the caller that owns the rubric* — the
#: parser never guesses it from the reply. This is the fix for the
#: 2026-07-10 review's CRITICAL judge bug, where a 1-5 reply was silently
#: clamped to 1.0 and every rubric-compliant trajectory scored a perfect 1.0.
JudgeScale = Literal["unit", "one_to_five"]


def _read_litellm_key() -> str:
    p = get_settings().services_root / "litellm-master-key"
    return p.read_text().strip() if p.exists() else ""


def parse_judge_score(text: str) -> tuple[float, str | None] | None:
    """Extract the raw numeric score + reasoning from a judge reply.

    Tolerant of shape: strict JSON ``{"score": N, "reasoning": ...}`` first,
    then ``score: N`` / ``score=N`` inline patterns, then a leading number.
    Handles ```json fenced blocks.

    Returns ``(raw_score, reasoning)`` where ``raw_score`` is the *un-rescaled,
    un-clamped* number the judge emitted (so a 1-5 rubric yields ``4.0``, a
    0-1 rubric yields ``0.8``) and ``reasoning`` is the declared reasoning
    string when the reply was structured JSON, else the surrounding text.

    Returns ``None`` when no numeric score can be recovered (empty or garbage
    reply) so callers can flag/skip rather than silently record a value. The
    caller applies the scale via :func:`rescale_to_unit` — the parser never
    clamps or guesses the scale, which is what the old ``parse_judge_response``
    got wrong (it clamped 1-5 replies to 1.0 before the scale was known).
    """
    if not text or not text.strip():
        return None
    cleaned = text.strip()
    fence = _FENCE_RE.search(cleaned)
    if fence:
        cleaned = fence.group(1).strip()

    # Try strict JSON
    try:
        obj = json.loads(cleaned)
        if isinstance(obj, dict) and "score" in obj:
            reasoning = obj.get("reasoning")
            return float(obj["score"]), reasoning if isinstance(reasoning, str) else None
    except (json.JSONDecodeError, TypeError, ValueError):
        pass

    # Try `score: N` patterns
    m = re.search(r"score['\"]?\s*[:=]\s*(-?[0-9]*\.?[0-9]+)", cleaned, re.IGNORECASE)
    if m:
        return float(m.group(1)), cleaned

    # Leading number
    m = re.match(r"\s*(-?[0-9]*\.?[0-9]+)", cleaned)
    if m:
        return float(m.group(1)), cleaned

    return None


def rescale_to_unit(raw: float, scale: JudgeScale = "unit") -> float:
    """Map a raw judge score onto the unit interval given its *declared* scale.

    - ``unit``: the judge answered on a 0.0-1.0 scale already — just clamp.
    - ``one_to_five``: an integer 1-5 rubric → ``raw / 5`` (so 1→0.2, 2→0.4,
      5→1.0), then clamp.

    Mapping choice (``score / 5`` rather than ``(score - 1) / 4``): it matches
    the review's stated expectation (``{"score": 2}`` → 0.4, ``{"score": 5}``
    → 1.0, ``{"score": 1}`` → 0.2) and the prior ``_normalise_1_to_5`` helper,
    and it respects the rubric floor — a "1" means "clearly wrong", not
    literally zero credit, so it maps to 0.2 rather than 0.0. ``(score-1)/4``
    would collapse a "1" to 0.0 and diverge from both the review and the old
    behaviour, so it is deliberately not used.
    """
    if raw != raw:  # NaN check
        return 0.0
    if scale == "one_to_five":
        return _clamp(raw / 5.0)
    return _clamp(raw)


def parse_judge_response(text: str) -> tuple[float, str | None]:
    """Backward-compatible unit-scale parse: clamped to [0,1], never ``None``.

    Kept for the many 0-1 judge callers that expect a plain ``(float, str)``
    tuple and treat the score as a number unconditionally. Built on
    :func:`parse_judge_score`; an empty/garbage reply yields ``0.0`` with a
    flagged reasoning string (never a spurious ``1.0``). Rubric-scaled callers
    (1-5) must use :func:`run_judge` / :func:`parse_judge_score` +
    :func:`rescale_to_unit` so the scale is applied correctly.
    """
    if not text or not text.strip():
        return 0.0, "empty judge response"
    parsed = parse_judge_score(text)
    if parsed is None:
        return 0.0, f"unparseable: {text.strip()[:120]!r}"
    raw, reasoning = parsed
    return rescale_to_unit(raw, "unit"), reasoning if reasoning is not None else text.strip()


def _clamp(x: float) -> float:
    if x != x:  # NaN check
        return 0.0
    return max(0.0, min(1.0, x))


@dataclass(frozen=True)
class JudgeOutcome:
    """Result of a scale-aware judge call.

    ``score`` is rescaled to [0,1] (or ``None`` when the reply was empty /
    unparseable — callers should treat that as "no score", e.g. inspect
    ``NOANSWER``, never a default value). ``raw_score`` is the pre-rescale
    number the judge emitted (for metadata / debugging); ``reasoning`` is the
    judge's explanation.
    """

    score: float | None
    reasoning: str | None
    raw_score: float | None


def run_judge(
    *,
    model: str,
    prompt: str,
    scale: JudgeScale = "unit",
    system_prompt: str = "",
    timeout: int = 120,
) -> JudgeOutcome:
    """Call the LiteLLM judge once and parse its reply on the declared scale.

    This is the scale-aware primitive the rubric scorers use: the caller
    declares whether the rubric is ``unit`` (0-1) or ``one_to_five`` (1-5) and
    the returned :class:`JudgeOutcome` carries the rescaled [0,1] ``score`` (or
    ``None`` for an unparseable reply). Transport failures propagate as
    exceptions for the caller to map (e.g. to ``NOANSWER``).
    """
    content, _ = _call_litellm(
        model=model,
        system=system_prompt or JUDGE_SYSTEM_PROMPT,
        user=prompt,
        timeout=timeout,
    )
    parsed = parse_judge_score(content)
    if parsed is None:
        snippet = content.strip()[:120]
        return JudgeOutcome(
            score=None,
            reasoning=f"unparseable judge reply: {snippet!r}",
            raw_score=None,
        )
    raw, reasoning = parsed
    return JudgeOutcome(score=rescale_to_unit(raw, scale), reasoning=reasoning, raw_score=raw)


# Default max_tokens for judge completions. Reasoning models (gpt-oss-*,
# o-series, etc.) spend most of their completion budget on
# ``reasoning_content`` that never reaches ``message.content``; a 256-token
# budget is consumed by the CoT and the visible JSON answer is empty, which
# the parser surfaces as ``(0.0, "empty judge response")``. See
# ``docs/postmortems/trajectory-judge-empty-response.md`` (Phase 17.6).
_DEFAULT_MAX_TOKENS = 1024


def _call_litellm(
    *,
    model: str,
    system: str,
    user: str,
    timeout: int = 120,
    max_tokens: int = _DEFAULT_MAX_TOKENS,
) -> tuple[str, dict[str, int]]:
    """Plain chat completion via the lab's LiteLLM proxy.

    Returns ``(content, usage)``. If the model returned an empty
    ``message.content`` but populated ``reasoning_content`` (the
    reasoning-model shape), the reasoning is returned as content so the
    tolerant parser can still recover a ``"score": …`` JSON object from
    it. This is the cheap fallback; the proper fix is the larger
    ``max_tokens`` default, but the fallback is what saves a call that
    would otherwise have wasted compute.
    """
    settings = get_settings()
    key = _read_litellm_key()
    # Phase 0 #3 (2026-06-18 agent-build plan): the judge system prompt is the
    # judge_ensemble's static prefix — same N-judge rubric, replayed per item.
    # Wrap it as a single content block with cache_control: ephemeral so
    # Anthropic models cache the prefix (silently ignored elsewhere).
    system_block = [
        {"type": "text", "text": system, "cache_control": dict(_CACHE_CONTROL_EPHEMERAL)}
    ]
    data, _latency_ms = lab_chat_completion(
        model=model,
        messages=[
            {"role": "system", "content": system_block},
            {"role": "user", "content": user},
        ],
        actor="judge",
        purpose="judge",
        temperature=0.0,
        max_tokens=max_tokens,
        timeout_sec=timeout,
        url=settings.litellm_url,
        api_key=key,
    )
    message = ((data.get("choices") or [{}])[0]).get("message", {}) or {}
    content = message.get("content") or ""
    if not content.strip():
        # Reasoning-model fallback: try ``reasoning_content``.
        reasoning = message.get("reasoning_content") or ""
        if reasoning.strip():
            content = reasoning
    usage = data.get("usage") or {}
    # Phase 0 #3: push Anthropic prompt-cache usage onto the active span
    # (dual-emits to MLflow). Missing fields default to 0 (non-Anthropic
    # responses), never error. Observability failure cannot break the call.
    with contextlib.suppress(Exception):
        current_span_attrs(
            **{
                "lab.cache_read_input_tokens": int(usage.get("cache_read_input_tokens") or 0),
                "lab.cache_creation_input_tokens": int(
                    usage.get("cache_creation_input_tokens") or 0
                ),
            }
        )
    return content, {
        "prompt_tokens": int(usage.get("prompt_tokens", 0)),
        "completion_tokens": int(usage.get("completion_tokens", 0)),
    }


def make_judge(
    *,
    model: str,
    system_prompt: str = JUDGE_SYSTEM_PROMPT,
    position_swap: bool = False,
    timeout: int = 120,
    scale: JudgeScale = "unit",
) -> Callable[..., tuple[float, str | None]]:
    """Return a judge callable. Optional position-swap averaging (for pair tasks).

    ``scale`` declares the rubric's numeric scale (``unit`` for 0-1, the
    default; ``one_to_five`` for an integer 1-5 rubric). The returned callable
    always yields a ``(float, str | None)`` in [0,1] — an unparseable reply is
    coerced to ``0.0`` with a flagged reasoning, never a spurious ``1.0``.
    Callers that need to distinguish "no score" from a genuine 0.0 (to emit
    ``NOANSWER``) should use :func:`run_judge` directly.
    """

    def judge(
        *,
        prompt: str,
        expected_format: Literal["score_only", "score_reasoning"] = "score_reasoning",
    ) -> tuple[float, str | None]:
        out_a = run_judge(
            model=model, prompt=prompt, scale=scale, system_prompt=system_prompt, timeout=timeout
        )
        score_a = out_a.score if out_a.score is not None else 0.0
        reason_a = out_a.reasoning
        if not position_swap:
            return score_a, reason_a

        # Naive position-swap: only useful for pairwise prompts that contain "A:" / "B:"
        if "A:" in prompt and "B:" in prompt:
            swapped = prompt.replace("A:", "<<TMP>>").replace("B:", "A:").replace("<<TMP>>", "B:")
            out_b = run_judge(
                model=model,
                prompt=swapped,
                scale=scale,
                system_prompt=system_prompt,
                timeout=timeout,
            )
            score_b = out_b.score if out_b.score is not None else 0.0
            avg = (score_a + (1.0 - score_b)) / 2.0  # B's score is for the swapped item
            return avg, (reason_a or "") + " | swap: " + (out_b.reasoning or "")
        return score_a, reason_a

    return judge
