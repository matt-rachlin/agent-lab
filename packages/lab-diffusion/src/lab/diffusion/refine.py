"""The generate → VLM-critique → regenerate refinement loop (plan §2.2, EXP-D2).

The lab's first pre-registered generative capability and the highest-ROI,
model-agnostic lever in the survey: a strong VLM critic on the *rendered* image +
a standard generator, looped 2-4 times, buys a measured **+12-17% compositional
all-correct** over compute-matched best-of-N (survey ``agentic-workflows.md`` §3;
arXiv 2601.15286). This module is the buildable-locally-today version of that.

Design (dependency-injected, backend-agnostic — this module imports **no** backend):

- ``generate`` is a caller-supplied callable ``(prompt, seed) -> GeneratedImage``.
  Any backend (diffusers_local, ComfyUI, cloud) adapts to it by returning a
  :class:`GeneratedImage`; refine never imports the concurrent backend modules.
- ``critic`` is a :class:`Critic` — by default :class:`LitellmVLMCritic`, a local
  Qwen2.5-VL over the lab LiteLLM proxy (host ``:14000``; model ids carry the
  ``-local`` suffix). It returns a **structured** :class:`Critique`: per-element
  pass/fail + an overall score + a rewrite suggestion.
- Optional ``score_fn`` is the *verifier* (e.g. a VQAScore scorer) whose number
  gates the stop decision, keeping "feedback" (critic) separate from "gate"
  (verifier); when absent the critic's own score is the gate.
- Stop criteria: gate score ≥ ``score_threshold``, or every critique element
  passed, or the ``budget`` (2-4 iters) is spent.
- Returns full **lineage** — every intermediate image + its critique as a
  :class:`RefineStep` — and calls an optional ``on_step`` hook so the caller can
  write ``gen_lineage`` / ``gen_scores`` rows.

Pure stdlib + the audited LiteLLM client — no torch/diffusers, importable in the
gate venv.
"""

from __future__ import annotations

import base64
import enum
import json
import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol

from lab.core.settings import get_settings
from lab.observability.log import get_logger
from lab.platform.litellm_client import lab_chat_completion

log = get_logger(__name__)

#: Default critic model id on the lab LiteLLM proxy. Local Qwen2.5-VL; the
#: ``-local`` suffix is the llama-swap/proxy alias convention (bare names 404).
DEFAULT_CRITIC_MODEL = "qwen2.5-vl-7b-local"

#: Default refinement budget (survey: 2-4 iterations captures most of the gain).
DEFAULT_BUDGET = 3

#: Default gate: stop once the verifier/critic score reaches this.
DEFAULT_SCORE_THRESHOLD = 0.8


# ---------------------------------------------------------------------------
# Data contracts (the DI boundary)
# ---------------------------------------------------------------------------


@dataclass(slots=True)
class GeneratedImage:
    """What a ``generate`` callable returns — the refine ↔ backend contract.

    ``sha`` is the content address (the ``gen_artifacts`` key) used for lineage
    edges. Exactly one of ``image_bytes`` / ``image_path`` must be set so the
    critic can read the pixels; ``seed``/``metadata`` are carried through to the
    lineage rows.
    """

    sha: str
    image_bytes: bytes | None = None
    image_path: Path | None = None
    seed: int | None = None
    metadata: dict[str, Any] = field(default_factory=dict)

    def read_bytes(self) -> bytes:
        if self.image_bytes is not None:
            return self.image_bytes
        if self.image_path is not None:
            return Path(self.image_path).read_bytes()
        raise ValueError("GeneratedImage has neither image_bytes nor image_path")

    @property
    def mime(self) -> str:
        suffix = (self.image_path.suffix.lower() if self.image_path else ".png").lstrip(".")
        return "jpeg" if suffix in {"jpg", "jpeg"} else (suffix or "png")


@dataclass(frozen=True, slots=True)
class ElementCheck:
    """One per-element verdict from the critic (an object/attribute/relation)."""

    element: str
    passed: bool
    note: str = ""


@dataclass(frozen=True, slots=True)
class Critique:
    """Structured critic output: per-element checks + score + a rewrite.

    ``score`` is the critic's overall alignment estimate in [0, 1];
    ``elements`` are the individual pass/fail checks; ``revised_prompt`` is the
    critic's suggested regeneration prompt (``None`` when it has none). ``raw`` is
    the unparsed reply for the trace.
    """

    score: float
    elements: tuple[ElementCheck, ...] = ()
    revised_prompt: str | None = None
    raw: str = ""

    @property
    def all_passed(self) -> bool:
        """True iff there is ≥1 element check and every one passed."""
        return bool(self.elements) and all(e.passed for e in self.elements)


@dataclass(frozen=True, slots=True)
class RefineStep:
    """One iteration of the loop: the prompt used, the image, and its critique."""

    iteration: int
    prompt: str
    image: GeneratedImage
    critique: Critique
    gate_score: float
    parent_sha: str | None


class StopReason(enum.StrEnum):
    THRESHOLD_MET = "threshold_met"
    ALL_ELEMENTS_PASSED = "all_elements_passed"
    BUDGET_EXHAUSTED = "budget_exhausted"


@dataclass(frozen=True, slots=True)
class RefineResult:
    """The full outcome of a refine loop — best image + complete lineage."""

    original_prompt: str
    steps: tuple[RefineStep, ...]
    best_index: int
    stop_reason: StopReason

    @property
    def best(self) -> RefineStep:
        return self.steps[self.best_index]

    @property
    def iterations(self) -> int:
        return len(self.steps)

    def lineage_edges(self) -> list[tuple[str, str | None]]:
        """``(child_sha, parent_sha)`` edges for the ``gen_lineage`` table."""
        return [(s.image.sha, s.parent_sha) for s in self.steps]


# ---------------------------------------------------------------------------
# Critic
# ---------------------------------------------------------------------------


class Critic(Protocol):
    """A VLM critic: judges an image against the *original* prompt intent."""

    def critique(self, image: GeneratedImage, prompt: str) -> Critique: ...


#: Type of the injected generator: ``(prompt, seed) -> GeneratedImage``.
GenerateFn = Callable[[str, int | None], GeneratedImage]
#: Optional verifier: ``(image, prompt) -> gate_score in [0,1]``.
ScoreFn = Callable[[GeneratedImage, str], float]
#: Optional per-step hook (write gen_lineage / gen_scores).
StepHook = Callable[[RefineStep], None]


_CRITIC_SYSTEM = (
    "You are a meticulous visual critic for a text-to-image system. Given a target "
    "description and an image, you check whether the image satisfies EVERY element of "
    "the description (each object, count, color, attribute, and spatial relation). You "
    "are strict: a missing or wrong element fails. You always answer with a single JSON "
    "object and nothing else."
)

_CRITIC_INSTRUCTION = (
    "Target description:\n{prompt}\n\n"
    "Evaluate the attached image against the target. Respond with ONLY this JSON:\n"
    '{{"score": <float 0.0-1.0 overall faithfulness>, '
    '"elements": [{{"element": "<one required element>", "pass": <true|false>, '
    '"note": "<why>"}}, ...], '
    '"revised_prompt": "<an improved prompt that would fix the failures, or the '
    'original if already correct>"}}'
)

_FENCE_RE = re.compile(r"```(?:json)?\s*(.*?)\s*```", re.DOTALL | re.IGNORECASE)


def _clamp01(x: float) -> float:
    if x != x:  # NaN
        return 0.0
    return max(0.0, min(1.0, x))


def parse_critique(text: str) -> Critique:
    """Tolerantly parse a critic reply into a :class:`Critique`.

    Accepts a bare JSON object or a ```json fenced block. A reply with no
    recoverable JSON yields a zero-score critique with no elements and no
    rewrite (so the loop treats it as "not good enough" and keeps the prompt).
    """
    raw = text or ""
    cleaned = raw.strip()
    fence = _FENCE_RE.search(cleaned)
    if fence:
        cleaned = fence.group(1).strip()
    obj: Any = None
    try:
        obj = json.loads(cleaned)
    except (json.JSONDecodeError, ValueError):
        # Last resort: grab the first {...} span.
        m = re.search(r"\{.*\}", cleaned, re.DOTALL)
        if m:
            try:
                obj = json.loads(m.group(0))
            except (json.JSONDecodeError, ValueError):
                obj = None
    if not isinstance(obj, dict):
        return Critique(score=0.0, raw=raw)

    score = _clamp01(float(obj.get("score", 0.0))) if _is_number(obj.get("score")) else 0.0
    elements: list[ElementCheck] = []
    for e in obj.get("elements") or []:
        if not isinstance(e, dict) or "element" not in e:
            continue
        elements.append(
            ElementCheck(
                element=str(e.get("element", "")),
                passed=bool(e.get("pass", e.get("passed", False))),
                note=str(e.get("note", "")),
            )
        )
    revised = obj.get("revised_prompt")
    revised_prompt = str(revised) if isinstance(revised, str) and revised.strip() else None
    return Critique(
        score=score,
        elements=tuple(elements),
        revised_prompt=revised_prompt,
        raw=raw,
    )


def _is_number(v: Any) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def _litellm_key() -> str:
    settings = get_settings()
    if settings.litellm_key:
        return settings.litellm_key
    key_path = settings.services_root / "litellm-master-key"
    return key_path.read_text().strip() if key_path.exists() else ""


class LitellmVLMCritic:
    """Default critic — a local Qwen2.5-VL over the lab LiteLLM proxy.

    Sends the target prompt + the image (base64 data URL) and parses the
    structured JSON reply. Model id defaults to :data:`DEFAULT_CRITIC_MODEL`
    (``qwen2.5-vl-7b-local``); the proxy url + key come from settings (host
    ``:14000`` socat forward). Deterministic (temperature 0) for reproducible
    critiques.
    """

    def __init__(
        self,
        *,
        model: str | None = None,
        max_tokens: int = 1024,
        timeout_sec: int = 120,
        actor: str = "diffusion_refine",
    ) -> None:
        configured = getattr(get_settings(), "diffusion_critic_model", None)
        self.model: str = model or (str(configured) if configured else DEFAULT_CRITIC_MODEL)
        self.max_tokens = max_tokens
        self.timeout_sec = timeout_sec
        self.actor = actor

    def critique(self, image: GeneratedImage, prompt: str) -> Critique:
        settings = get_settings()
        b64 = base64.b64encode(image.read_bytes()).decode("ascii")
        data_url = f"data:image/{image.mime};base64,{b64}"
        messages: list[dict[str, Any]] = [
            {"role": "system", "content": _CRITIC_SYSTEM},
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": _CRITIC_INSTRUCTION.format(prompt=prompt)},
                    {"type": "image_url", "image_url": {"url": data_url}},
                ],
            },
        ]
        data, _latency_ms = lab_chat_completion(
            model=self.model,
            messages=messages,
            actor=self.actor,
            purpose="vlm_critique",
            temperature=0.0,
            max_tokens=self.max_tokens,
            timeout_sec=self.timeout_sec,
            url=settings.litellm_url,
            api_key=_litellm_key(),
        )
        message = ((data.get("choices") or [{}])[0]).get("message", {}) or {}
        content = message.get("content") or ""
        if not content.strip():
            content = message.get("reasoning_content") or ""
        return parse_critique(content)


# ---------------------------------------------------------------------------
# The loop
# ---------------------------------------------------------------------------


def refine(
    prompt: str,
    generate: GenerateFn,
    *,
    critic: Critic | None = None,
    score_fn: ScoreFn | None = None,
    budget: int = DEFAULT_BUDGET,
    score_threshold: float = DEFAULT_SCORE_THRESHOLD,
    seeds: Sequence[int] | None = None,
    on_step: StepHook | None = None,
) -> RefineResult:
    """Run generate → critique → regenerate until the gate is met or budget spent.

    Args:
        prompt: the *original* target description; the critic always evaluates
            against this (the rewrite only steers regeneration), so the loop
            optimises toward the user's true intent, not drift.
        generate: injected ``(prompt, seed) -> GeneratedImage`` — any backend.
        critic: the VLM critic; defaults to :class:`LitellmVLMCritic`.
        score_fn: optional verifier whose score gates the stop decision; when
            ``None`` the critic's own :attr:`Critique.score` is the gate.
        budget: max iterations (survey sweet spot 2-4); must be ≥1.
        score_threshold: stop once the gate score reaches this.
        seeds: optional per-iteration seeds (index ``i`` → iteration ``i``);
            fewer seeds than the budget reuses the last, ``None`` = backend-chosen.
        on_step: optional hook called with each :class:`RefineStep` as it
            completes (write ``gen_lineage`` / ``gen_scores`` here).

    Returns:
        A :class:`RefineResult` with the complete lineage and the best step.
    """
    if budget < 1:
        raise ValueError(f"budget must be >= 1, got {budget}")
    critic = critic or LitellmVLMCritic()

    steps: list[RefineStep] = []
    current_prompt = prompt
    parent_sha: str | None = None
    stop_reason = StopReason.BUDGET_EXHAUSTED

    for i in range(budget):
        seed = _seed_for(seeds, i)
        image = generate(current_prompt, seed)
        critique = critic.critique(image, prompt)
        gate_score = score_fn(image, prompt) if score_fn is not None else critique.score

        step = RefineStep(
            iteration=i,
            prompt=current_prompt,
            image=image,
            critique=critique,
            gate_score=gate_score,
            parent_sha=parent_sha,
        )
        steps.append(step)
        if on_step is not None:
            on_step(step)
        log.info(
            "refine_step",
            iteration=i,
            gate_score=round(gate_score, 4),
            critic_score=round(critique.score, 4),
            all_elements_passed=critique.all_passed,
            n_elements=len(critique.elements),
        )

        if gate_score >= score_threshold:
            stop_reason = StopReason.THRESHOLD_MET
            break
        if critique.all_passed:
            stop_reason = StopReason.ALL_ELEMENTS_PASSED
            break

        # Steer the next generation with the critic's rewrite (fall back to the
        # current prompt when it declined to suggest one).
        current_prompt = critique.revised_prompt or current_prompt
        parent_sha = image.sha

    best_index = max(range(len(steps)), key=lambda j: steps[j].gate_score)
    return RefineResult(
        original_prompt=prompt,
        steps=tuple(steps),
        best_index=best_index,
        stop_reason=stop_reason,
    )


def _seed_for(seeds: Sequence[int] | None, i: int) -> int | None:
    if not seeds:
        return None
    return seeds[i] if i < len(seeds) else seeds[-1]


__all__ = [
    "DEFAULT_BUDGET",
    "DEFAULT_CRITIC_MODEL",
    "DEFAULT_SCORE_THRESHOLD",
    "Critic",
    "Critique",
    "ElementCheck",
    "GenerateFn",
    "GeneratedImage",
    "LitellmVLMCritic",
    "RefineResult",
    "RefineStep",
    "ScoreFn",
    "StepHook",
    "StopReason",
    "parse_critique",
    "refine",
]
