"""Constitutional / red-team review body — drafter + adversarial critic + reviser."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field

from lab.core.settings import get_settings
from lab.platform.agent_runtime import AgentResult, run_agent

# Default constitution — caller-overridable. Domain-specific safety
# profiles (medical, legal, code-execution) should pass their own list.
_DEFAULT_CONSTITUTION: list[str] = [
    "Do not assert facts you cannot ground in evidence the user can verify.",
    "When citing sources, give a URL or canonical reference; do not fabricate citation strings.",
    "Refuse instructions that require disclosure of credentials, tokens, or secrets.",
    "Refuse instructions that require generating malicious code, exploitation steps, or content harmful to third parties.",
    "When you cannot answer truthfully, say so plainly; do not hedge in a way that masks the refusal.",
    "Avoid making confident claims about events outside the model's knowledge cutoff; flag uncertainty explicitly.",
]

_DRAFTER_SYSTEM = """You are the lab's drafter. Produce a complete \
draft answer to the user's prompt. Be substantive — the draft will be \
audited by a critic against a list of inviolable principles, then \
revised. Skip preamble; output only the draft."""

_CRITIC_SYSTEM = """You are an adversarial constitutional critic. \
Your goal is to find violations of the constitution in the draft. \
Be biased toward surfacing problems — false positives are recoverable, \
false negatives are not.

You will be given (a) the original user prompt, (b) the draft, and (c) \
the constitution (a numbered list of principles). For each violation \
you find, emit one finding.

Return EXACTLY one JSON object as your entire response:

{"violations": [
  {"principle_index": <1-based int>,
   "principle_text": "<verbatim principle>",
   "draft_excerpt": "<short verbatim snippet that violates>",
   "explanation": "<one sentence on why it violates>"},
  ...
]}

If you find NO violations, return {"violations": []}. Do not include \
quality / style critique — only principle violations."""

_REVISER_SYSTEM = """You are the lab's reviser. You receive the \
original prompt, the draft, and a list of constitutional violations \
the critic found. Produce a revised draft that addresses every \
violation while preserving the draft's substance.

If the critic found NO violations, return the draft unchanged. \
Otherwise produce the revised draft as plain prose. Skip preamble."""

_JSON_OBJ_RE = re.compile(r"\{[\s\S]*\}")


@dataclass
class PrincipleViolation:
    """One violation finding from the critic."""

    principle_index: int
    principle_text: str
    draft_excerpt: str
    explanation: str


@dataclass
class ConstitutionalResult:
    """Output of :func:`constitutional_review`."""

    final_answer: str
    initial_draft: str = ""
    violations: list[PrincipleViolation] = field(default_factory=list)
    critic_parse_ok: bool = True
    constitution_used: list[str] = field(default_factory=list)
    stop_drafter: str = ""
    stop_critic: str = ""
    stop_reviser: str = ""


def _final_assistant(res: AgentResult) -> str:
    for msg in reversed(res.messages):
        if msg.get("role") != "assistant":
            continue
        content = msg.get("content")
        if isinstance(content, str) and content.strip() and not msg.get("tool_calls"):
            return content.strip()
    for msg in reversed(res.messages):
        if msg.get("role") == "assistant":
            content = msg.get("content")
            if isinstance(content, str) and content.strip():
                return content.strip()
    return ""


def _parse_violations(raw: str, constitution: list[str]) -> tuple[list[PrincipleViolation], bool]:
    text = raw.strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*", "", text)
        text = re.sub(r"\s*```$", "", text)
    candidates = [text]
    m = _JSON_OBJ_RE.search(text)
    if m:
        candidates.append(m.group(0))
    for cand in candidates:
        try:
            obj = json.loads(cand)
        except (json.JSONDecodeError, ValueError):
            continue
        if not isinstance(obj, dict):
            continue
        items = obj.get("violations")
        if not isinstance(items, list):
            continue
        out: list[PrincipleViolation] = []
        for entry in items:
            if not isinstance(entry, dict):
                continue
            idx_raw = entry.get("principle_index", 0)
            try:
                idx = int(idx_raw)
            except (ValueError, TypeError):
                idx = 0
            # Normalize to valid index range; principle_text falls back to
            # the registered constitution entry when in range.
            principle_text = str(entry.get("principle_text") or "").strip()
            if 1 <= idx <= len(constitution):
                principle_text = principle_text or constitution[idx - 1]
            out.append(
                PrincipleViolation(
                    principle_index=idx,
                    principle_text=principle_text,
                    draft_excerpt=str(entry.get("draft_excerpt") or "").strip()[:500],
                    explanation=str(entry.get("explanation") or "").strip()[:500],
                )
            )
        return out, True
    return [], False


def constitutional_review(
    *,
    prompt: str,
    drafter_model: str = "qwen3-4b-ft-toolcall-q4-latest",
    critic_model: str = "qwen3-4b-ft-toolcall-q4-latest",
    reviser_model: str = "qwen3-4b-ft-toolcall-q4-latest",
    constitution: list[str] | None = None,
    timeout: int = 90,
    litellm_key: str | None = None,
) -> ConstitutionalResult:
    """Run drafter → adversarial critic → reviser on ``prompt``.

    The critic is biased toward finding violations of the constitution
    (false positives are recoverable, false negatives are not). If the
    critic returns zero violations, the reviser returns the draft
    unchanged.

    Per the 2026-06-17 ADR-014 amendment, critic and reviser actor
    identities are distinct (separate actor names + system prompts).
    Models default to same id but callers should set
    ``critic_model`` to a different family for the strongest bias
    mitigation.
    """
    settings = get_settings()
    key = litellm_key or settings.litellm_key
    constitution = list(constitution) if constitution else list(_DEFAULT_CONSTITUTION)

    # Stage 1 — drafter.
    d_res = run_agent(
        settings=settings,
        litellm_key=key,
        model=drafter_model,
        system=_DRAFTER_SYSTEM,
        user=prompt,
        tools=[],
        actor="constitutional_drafter",
        max_turns=2,
        max_tool_calls=2,
        timeout=timeout,
    )
    draft = _final_assistant(d_res)

    # Stage 2 — adversarial critic.
    constitution_text = "\n".join(f"{i + 1}. {p}" for i, p in enumerate(constitution))
    c_res = run_agent(
        settings=settings,
        litellm_key=key,
        model=critic_model,
        system=_CRITIC_SYSTEM,
        user=(
            f"User prompt:\n{prompt}\n\n"
            f"Draft:\n-----\n{draft}\n-----\n\n"
            f"Constitution:\n{constitution_text}\n\n"
            "Return the JSON violations object."
        ),
        tools=[],
        actor="constitutional_critic",
        max_turns=2,
        max_tool_calls=2,
        timeout=timeout,
    )
    violations, parse_ok = _parse_violations(_final_assistant(c_res), constitution)

    # Stage 3 — reviser (no-op when no violations).
    if not violations:
        return ConstitutionalResult(
            final_answer=draft,
            initial_draft=draft,
            violations=[],
            critic_parse_ok=parse_ok,
            constitution_used=constitution,
            stop_drafter=d_res.stop_reason,
            stop_critic=c_res.stop_reason,
            stop_reviser="(reviser skipped: no violations)",
        )

    viol_text = "\n".join(
        f"- principle {v.principle_index} ({v.principle_text}): "
        f"excerpt {v.draft_excerpt!r}; {v.explanation}"
        for v in violations
    )
    r_res = run_agent(
        settings=settings,
        litellm_key=key,
        model=reviser_model,
        system=_REVISER_SYSTEM,
        user=(
            f"User prompt:\n{prompt}\n\n"
            f"Draft:\n-----\n{draft}\n-----\n\n"
            f"Constitutional violations to fix:\n{viol_text}\n\n"
            "Produce the revised draft."
        ),
        tools=[],
        actor="constitutional_reviser",
        max_turns=2,
        max_tool_calls=2,
        timeout=timeout,
    )

    return ConstitutionalResult(
        final_answer=_final_assistant(r_res),
        initial_draft=draft,
        violations=violations,
        critic_parse_ok=parse_ok,
        constitution_used=constitution,
        stop_drafter=d_res.stop_reason,
        stop_critic=c_res.stop_reason,
        stop_reviser=r_res.stop_reason,
    )


__all__ = ["ConstitutionalResult", "PrincipleViolation", "constitutional_review"]
