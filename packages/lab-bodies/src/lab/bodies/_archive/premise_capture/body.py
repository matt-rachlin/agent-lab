"""Premise-capture body — formal-encoding round-trip audit.

The body's contract: trust the solver only if the round-trip back to
natural language captures every premise from the original problem. If
the judge flags a dropped premise, ``trust_verdict`` is ``False`` and
the caller must refuse to act on the solver's verdict.
"""

from __future__ import annotations

import json
import re
from typing import Literal

from pydantic import BaseModel, Field

from lab.core.settings import get_settings
from lab.eval.framework import Judge
from lab.platform.agent_runtime import AgentResult, run_agent

#: Supported formal flavors. ``auto`` triggers detection.
FormalFlavor = Literal["smtlib", "fol", "lean", "auto"]
FORMAL_FLAVORS: tuple[str, ...] = ("smtlib", "fol", "lean", "auto")

_JSON_OBJECT_RE = re.compile(r"\{[\s\S]*\}")

# Detection patterns. SMT-LIB is the most syntactically distinctive
# (S-expression with declare-fun / assert), then Lean (theorem / lemma
# headers with ``:=``), then FOL (unicode quantifier glyphs or the ASCII
# ``forall`` / ``exists`` keywords). Default fallback is ``fol`` — the
# loosest flavor, which still produces a sensible translator prompt.
_SMTLIB_PATTERNS = (
    re.compile(r"\(\s*declare-fun\b"),
    re.compile(r"\(\s*declare-const\b"),
    re.compile(r"\(\s*assert\b"),
    re.compile(r"\(\s*check-sat\b"),
    re.compile(r"\(\s*set-logic\b"),
)
_LEAN_PATTERNS = (
    re.compile(r"\btheorem\s+\w+.*?:=", re.DOTALL),
    re.compile(r"\blemma\s+\w+.*?:=", re.DOTALL),
    re.compile(r"\bdef\s+\w+\s*:.*?:=", re.DOTALL),
    re.compile(r":=\s*by\b"),
)
_FOL_PATTERNS = (
    re.compile("[∀∃]"),  # FOL quantifiers (forall, exists)
    re.compile(r"\bforall\b", re.IGNORECASE),
    re.compile(r"\bexists\b", re.IGNORECASE),
    re.compile("[∧∨¬⇒→]"),  # noqa: RUF001 — FOL connective glyphs intentional
)


def detect_formal_flavor(encoding: str) -> FormalFlavor:
    """Best-effort flavor detection. SMT-LIB > Lean > FOL > fallback ``fol``.

    Order matters: an SMT-LIB string with embedded ``forall`` should
    still classify as ``smtlib``; a Lean snippet with ``∀`` should
    classify as ``lean``. The fallback keeps the translator prompt
    usable on unrecognized inputs rather than failing closed.
    """
    if not encoding:
        return "fol"
    if any(p.search(encoding) for p in _SMTLIB_PATTERNS):
        return "smtlib"
    if any(p.search(encoding) for p in _LEAN_PATTERNS):
        return "lean"
    if any(p.search(encoding) for p in _FOL_PATTERNS):
        return "fol"
    return "fol"


_TRANSLATOR_SYSTEM_BY_FLAVOR: dict[str, str] = {
    "smtlib": (
        "You translate Z3 / SMT-LIB 2 formal encodings back into "
        "natural-language problem statements. You read the "
        "`(declare-fun ...)` and `(assert ...)` blocks and produce ONE "
        "paragraph of plain English that re-states the same problem a "
        "non-technical reader could understand. Preserve EVERY assert "
        "as a separate clause. Do not solve, do not interpret intent "
        "beyond what the asserts state — just translate. Skip preamble."
    ),
    "fol": (
        "You translate first-order logic encodings back into "
        "natural-language problem statements. You read the quantified "
        "formulae and produce ONE paragraph of plain English that "
        "re-states the same problem. Preserve EVERY quantifier and "
        "EVERY connective as a separate English clause. Do not solve, "
        "do not interpret intent beyond what the formulae state — just "
        "translate. Skip preamble."
    ),
    "lean": (
        "You translate Lean 4 theorem statements back into "
        "natural-language problem statements. You read the `theorem` / "
        "`lemma` header and any hypotheses and produce ONE paragraph of "
        "plain English that re-states the same goal. Preserve EVERY "
        "hypothesis as a separate clause. Do not write a proof, do not "
        "interpret intent beyond what the statement says — just "
        "translate. Skip preamble."
    ),
}

_JUDGE_SYSTEM = (
    "You are an impartial equivalence judge. You compare an ORIGINAL "
    "natural-language problem statement against a ROUND-TRIP "
    "back-translation produced from a formal encoding of that problem. "
    "Your job: decide whether the round-trip captures every premise "
    "from the original, and if not, list the dropped premises. "
    "Respond with a single JSON object: "
    '{"equivalent": <true|false>, '
    '"score": <float 0.0-1.0>, '
    '"dropped_premises": [<string>, ...], '
    '"reasoning": "<one short sentence>"}. '
    "Never include text outside the JSON."
)


class PremiseCaptureResult(BaseModel):
    """Output of :func:`premise_capture`.

    ``trust_verdict`` is the load-bearing field: downstream solvers /
    pipelines should refuse to treat ``solver_verdict`` as authoritative
    whenever ``trust_verdict`` is ``False``.
    """

    round_trip_nl: str = Field(description="Back-translation of the formal encoding.")
    equivalent: bool = Field(
        description="Whether the judge ruled round-trip equivalent to the original."
    )
    dropped_premises: list[str] = Field(
        default_factory=list,
        description="Premises present in original_nl but absent from round_trip_nl.",
    )
    trust_verdict: bool = Field(
        description=(
            "Whether downstream consumers should trust ``solver_verdict``. "
            "``False`` whenever equivalence failed or any premise was dropped."
        )
    )
    reason: str = Field(default="", description="Judge's one-line reason.")
    flavor: str = Field(
        default="fol",
        description="Detected (or supplied) formal flavor: smtlib / fol / lean.",
    )
    solver_verdict: str = Field(default="", description="Echoed solver verdict for audit.")
    judge_score: float = Field(
        default=0.0, description="Raw judge equivalence score in [0.0, 1.0]."
    )


def _final_assistant(res: AgentResult) -> str:
    """Pluck the last non-empty assistant message string. Mirrors CoVe."""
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


def _parse_judge_payload(
    raw: str | None,
) -> tuple[bool | None, list[str], str]:
    """Pull ``equivalent`` + ``dropped_premises`` + ``reasoning`` out of the
    judge's JSON. Tolerates fenced code blocks and trailing prose. Returns
    ``(None, [], raw_or_empty)`` when nothing parseable shows up — the body
    treats unparseable judge output as a failed-closed non-equivalence in
    its trust calculation.
    """
    if not raw:
        return None, [], ""
    text = raw.strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*", "", text)
        text = re.sub(r"\s*```$", "", text)
    candidates = [text]
    match = _JSON_OBJECT_RE.search(text)
    if match:
        candidates.append(match.group(0))
    for cand in candidates:
        try:
            obj = json.loads(cand)
        except (json.JSONDecodeError, ValueError):
            continue
        if not isinstance(obj, dict):
            continue
        eq_raw = obj.get("equivalent")
        equivalent: bool | None
        if isinstance(eq_raw, bool):
            equivalent = eq_raw
        elif isinstance(eq_raw, str):
            equivalent = eq_raw.strip().lower() in {"true", "yes", "1"}
        else:
            equivalent = None
        dropped_raw = obj.get("dropped_premises") or []
        if isinstance(dropped_raw, list):
            dropped = [str(p).strip() for p in dropped_raw if str(p).strip()]
        else:
            dropped = []
        reasoning = str(obj.get("reasoning") or "").strip()
        return equivalent, dropped, reasoning
    return None, [], raw.strip()


def _default_judge(*, model: str, timeout: int) -> Judge:
    """Construct a default judge keyed on the lab's LiteLLM proxy.

    Imported lazily so test code that injects its own ``judge`` never
    has to pay the import cost of :mod:`lab.eval.judge`, and so this
    body remains importable in environments where the judge module's
    transitive deps aren't installed.
    """
    from lab.eval.judge import make_judge

    return make_judge(model=model, system_prompt=_JUDGE_SYSTEM, timeout=timeout)


def _translate(
    *,
    formal_encoding: str,
    flavor: str,
    translator_model: str,
    timeout: int,
    litellm_key: str | None,
) -> str:
    """Run the formal → NL translator agent and return its final text."""
    settings = get_settings()
    key = litellm_key if litellm_key is not None else settings.litellm_key
    system = _TRANSLATOR_SYSTEM_BY_FLAVOR.get(flavor, _TRANSLATOR_SYSTEM_BY_FLAVOR["fol"])
    res = run_agent(
        settings=settings,
        litellm_key=key,
        model=translator_model,
        system=system,
        user=(
            f"Formal flavor: {flavor}.\n\n"
            f"Encoding:\n-----\n{formal_encoding}\n-----\n\n"
            "Write the natural-language back-translation."
        ),
        tools=[],
        actor="premise_capture_translator",
        max_turns=2,
        max_tool_calls=2,
        timeout=timeout,
    )
    return _final_assistant(res)


def premise_capture(
    *,
    original_nl: str,
    formal_encoding: str,
    solver_verdict: str,
    judge: Judge | None = None,
    flavor: FormalFlavor = "auto",
    translator_model: str = "qwen3-4b-ft-toolcall-q4-latest",
    judge_model: str = "gpt-oss-20b-cloud",
    timeout: int = 90,
    litellm_key: str | None = None,
) -> PremiseCaptureResult:
    """Audit a formal-encoding round-trip against the original NL problem.

    The body emits ``trust_verdict=False`` whenever the judge flags
    non-equivalence OR returns a non-empty ``dropped_premises`` list OR
    fails to return parseable JSON. This is the conservative read: if
    we can't prove the encoding captured every premise, we refuse to
    trust the solver. Callers should propagate ``trust_verdict`` into
    downstream pipelines (e.g. an Inspect scorer or a planning agent
    deciding whether to act on a Z3 UNSAT).

    Args:
        original_nl: The original natural-language problem statement.
        formal_encoding: The formal logic encoding (SMT-LIB, FOL, Lean).
        solver_verdict: The solver's verdict string ("UNSAT", "SAT",
            "VALID", "PROVED", etc.). Echoed into the result for audit.
        judge: Optional callable matching the :class:`lab.eval.framework.Judge`
            protocol. When ``None`` a default LiteLLM-backed judge is
            constructed against ``judge_model``.
        flavor: Formal flavor. ``"auto"`` (default) triggers
            :func:`detect_formal_flavor`.
        translator_model: LiteLLM model id for the formal → NL agent.
        judge_model: LiteLLM model id for the default judge.
        timeout: Per-stage timeout in seconds.
        litellm_key: Optional override for the LiteLLM proxy key.
    """
    detected: FormalFlavor = detect_formal_flavor(formal_encoding) if flavor == "auto" else flavor
    round_trip_nl = _translate(
        formal_encoding=formal_encoding,
        flavor=detected,
        translator_model=translator_model,
        timeout=timeout,
        litellm_key=litellm_key,
    )

    j = judge if judge is not None else _default_judge(model=judge_model, timeout=timeout)
    judge_prompt = (
        "ORIGINAL natural-language problem:\n-----\n"
        f"{original_nl}\n-----\n\n"
        "ROUND-TRIP back-translation from the formal encoding:\n-----\n"
        f"{round_trip_nl}\n-----\n\n"
        f"Solver verdict on the formal encoding: {solver_verdict}\n\n"
        "Is the round-trip semantically equivalent to the original? "
        "Which premises from the ORIGINAL are NOT captured in the "
        "round-trip? Reply with the JSON object specified in your "
        "system instructions."
    )
    score, reasoning = j(prompt=judge_prompt)
    equivalent_opt, dropped, reason = _parse_judge_payload(reasoning)

    # Conservative fallback: when the judge fails to emit a parseable
    # `equivalent` field, lean on the score against a strict-equivalence
    # threshold. Score == 1.0 → equivalent; anything less is treated as
    # non-equivalent so trust_verdict defaults to False.
    equivalent = score >= 0.999 if equivalent_opt is None else equivalent_opt

    trust_verdict = equivalent and not dropped
    return PremiseCaptureResult(
        round_trip_nl=round_trip_nl,
        equivalent=equivalent,
        dropped_premises=dropped,
        trust_verdict=trust_verdict,
        reason=reason or f"judge_score={score:.3f}",
        flavor=detected,
        solver_verdict=solver_verdict,
        judge_score=float(score),
    )


__all__ = [
    "FORMAL_FLAVORS",
    "FormalFlavor",
    "PremiseCaptureResult",
    "_parse_judge_payload",
    "detect_formal_flavor",
    "premise_capture",
]
