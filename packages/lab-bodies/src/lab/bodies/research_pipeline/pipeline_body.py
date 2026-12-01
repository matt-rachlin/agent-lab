"""Research-pipeline body — first production deployable multi-agent.

Drives :mod:`lab.bodies.synthesizer` (Stage 1, researcher) then
:mod:`lab.bodies.verifier` (Stage 2, constrained audit) through
:func:`lab.platform.composition.pipeline`. Returns a single
:class:`PipelineAnswer` the caller can render.

Why a thin re-wrap of the composition primitives instead of a new
agent: the EXP-018 sweep already validated this exact shape's structural
behavior (126/128 pipeline cells cleared end-to-end). The remaining
question is "is this useful enough to call from a CLI" — answered by
shipping it.

Stages can be tiered independently per ADR-026: pass
`researcher_model` / `verifier_model` to route either stage to a
cloud-tier model when the user wants the cloud-mid lift. Stage tier is
classified by `lab.platform.model_tier.classify_tier`; the runner
spend-checks each tier-1+ call.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from lab.bodies.synthesizer.synthesizer import search_tools, synthesize
from lab.bodies.verifier.verifier import verify
from lab.platform.agent_runtime import Tool
from lab.platform.composition import PipelineResult, pipeline


def default_researcher_tools() -> list[Tool]:
    """Researcher-stage default tool list (scout SEARCH/FETCH + kb_query).

    Re-exported from :func:`lab.bodies.synthesizer.synthesizer.search_tools`
    so `kb_query` is default-on for the researcher stage of the pipeline
    per F-028 #2 / 2026-06-18 agent-build plan Phase 0 #1. Named at the body
    level for discoverability + regression-test target.
    """
    return search_tools()


@dataclass
class PipelineAnswer:
    """Final output of `research_pipeline.answer`.

    The fields mirror what the user actually wants to see:

    - ``answer`` — verifier's verified prose (or, when verifier ran but
      stripped everything, the researcher's original answer with a
      ``verifier_stripped_all_citations`` flag).
    - ``citations`` — verifier-verified URL set when verifier ran clean;
      researcher's grounded citation set otherwise.
    - ``researcher_output`` / ``verifier_output`` — raw stage dicts for
      audit / downstream attribution.
    - ``pipeline_ok`` — true iff both stages completed without raising.
    - ``error`` — the stage error string when ``pipeline_ok`` is false.
    """

    answer: str
    citations: list[str]
    researcher_output: dict[str, Any]
    verifier_output: dict[str, Any] | None
    pipeline_ok: bool
    #: True iff the returned answer is the verifier's verified surface with
    #: verified citations. False when the pipeline fell back to the researcher's
    #: unverified answer (verifier stripped every citation, or ran no verifier) —
    #: distinct from ``pipeline_ok`` (the stages ran without raising). Consumers
    #: MUST NOT treat ``pipeline_ok and not verified`` as a verified result.
    verified: bool = False
    error: str | None = None
    error_stage: str | None = None
    notes: list[str] = field(default_factory=list)


def _wrap_researcher(
    question: str,
    *,
    model: str,
    max_tool_calls: int,
    timeout: int,
    litellm_key: str | None,
) -> Any:
    """Stage callable: `(prev_output_ignored) -> researcher_dict`. The
    pipeline's first stage gets the question as `initial_input` via the
    runner-side seam in EXP-018; here we close over `question`."""

    def stage(_: Any) -> dict[str, Any]:
        return synthesize(
            question=question,
            model=model,
            max_tool_calls=max_tool_calls,
            timeout=timeout,
            litellm_key=litellm_key,
        )

    return stage


def _wrap_verifier(
    *,
    model: str,
    max_tool_calls: int,
    timeout: int,
    litellm_key: str | None,
) -> Any:
    """Stage callable: `(researcher_output_dict) -> verifier_dict`."""

    def stage(researcher_output: Any) -> dict[str, Any]:
        if not isinstance(researcher_output, dict):
            raise TypeError(
                f"verifier expected researcher_output dict; got {type(researcher_output).__name__}"
            )
        return verify(
            researcher_output=researcher_output,
            model=model,
            max_tool_calls=max_tool_calls,
            timeout=timeout,
            litellm_key=litellm_key,
        )

    return stage


def _coalesce_answer(pr: PipelineResult) -> tuple[str, list[str], list[str], bool]:
    """Pick the answer + citations + notes + a ``verified`` flag from a successful
    PipelineResult.

    - If verifier produced any verified_citations, use its verified_answer +
      verified_citations (verified=True, unless the verifier itself flagged the
      min-output gate).
    - If verifier ran but stripped every citation, fall back to researcher's
      answer — but return verified=False (Codex pipeline_body.py:119): restoring
      the rejected evidence and presenting it as a clean pipeline result hid that
      NONE of it was supported.
    - If the verifier stage is absent, the answer is likewise unverified.
    """
    researcher = pr.stage_outputs[0] if pr.stage_outputs else {}
    verifier = pr.stage_outputs[1] if len(pr.stage_outputs) > 1 else None
    notes: list[str] = []
    if verifier is None:
        notes.append("no_verifier_stage: answer is unverified")
        return researcher.get("answer", ""), list(researcher.get("citations") or []), notes, False
    vc = list(verifier.get("verified_citations") or [])
    if vc:
        verified = bool(verifier.get("verified", True))  # verifier may flag its own gate
        return verifier.get("verified_answer", ""), vc, notes, verified
    notes.append("verifier_stripped_all_citations: falling back to researcher's UNVERIFIED answer")
    return researcher.get("answer", ""), list(researcher.get("citations") or []), notes, False


def answer(
    *,
    question: str,
    researcher_model: str = "kimi-k2.6-cloud",
    verifier_model: str = "kimi-k2.6-cloud",
    researcher_max_tool_calls: int = 16,
    verifier_max_tool_calls: int = 8,
    researcher_timeout: int = 90,
    verifier_timeout: int = 60,
    litellm_key: str | None = None,
) -> PipelineAnswer:
    """Answer `question` via the researcher → verifier composition.

    Defaults are the local stack (tier 0). Pass cloud `*_model` ids to
    route either stage to tier 1; ADR-026 spend gating applies per stage.

    Returns a :class:`PipelineAnswer`. Inspect `pipeline_ok` to branch on
    success vs. stage error; inspect `notes` for the "verifier stripped
    everything" case.
    """
    stages = [
        (
            "researcher",
            _wrap_researcher(
                question,
                model=researcher_model,
                max_tool_calls=researcher_max_tool_calls,
                timeout=researcher_timeout,
                litellm_key=litellm_key,
            ),
        ),
        (
            "verifier",
            _wrap_verifier(
                model=verifier_model,
                max_tool_calls=verifier_max_tool_calls,
                timeout=verifier_timeout,
                litellm_key=litellm_key,
            ),
        ),
    ]
    pr: PipelineResult = pipeline(stages, initial_input=question)
    researcher_output = pr.stage_outputs[0] if pr.stage_outputs else {}
    verifier_output = pr.stage_outputs[1] if len(pr.stage_outputs) > 1 else None
    if not pr.ok:
        return PipelineAnswer(
            answer="",
            citations=[],
            researcher_output=researcher_output if isinstance(researcher_output, dict) else {},
            verifier_output=verifier_output if isinstance(verifier_output, dict) else None,
            pipeline_ok=False,
            error=pr.error,
            error_stage=pr.error_stage_name,
        )
    final_answer, citations, notes, verified = _coalesce_answer(pr)
    return PipelineAnswer(
        answer=final_answer,
        citations=citations,
        researcher_output=researcher_output if isinstance(researcher_output, dict) else {},
        verifier_output=verifier_output if isinstance(verifier_output, dict) else None,
        pipeline_ok=True,
        verified=verified,
        error=None,
        notes=notes,
    )


__all__ = ["PipelineAnswer", "answer", "default_researcher_tools"]
