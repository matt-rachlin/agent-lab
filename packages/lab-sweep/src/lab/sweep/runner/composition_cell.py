"""Composition-pipeline executor (ADR-014 §1, EXP-018 wiring).

Routes a sweep cell whose ``config.scaffold == "composition_pipeline"`` through
:func:`lab.platform.composition.pipeline`. Each stage name in
``config.extra["stages"]`` is resolved against :data:`STAGE_REGISTRY` to a
callable of shape ``(input) -> output``. The pipeline's per-stage outputs are
captured in the cell trace for attribution (ADR-014 §5).

This module is intentionally thin: the orchestration is in
:mod:`lab.platform.composition`; this file's job is the runner-side seam.
Adding a new stage = adding a registry entry below.

EXP-018 (after the 2026-06-16 pre-run amendment) composes
``researcher → verifier``:

- ``researcher`` reuses the existing :mod:`lab.bodies.synthesizer` end-to-end
  research + cited-answer body (returns ``{answer, citations, tool_results,
  ...}``).
- ``verifier`` (:mod:`lab.bodies.verifier`) is a constrained read-only stage
  with only ``quote`` (substring against cached fetches) and ``link_check``
  (URL liveness). It consumes the researcher's full output dict and produces
  ``{verified_answer, verified_citations, deviation_signals, ...}``.

The original ``scout`` / ``synthesizer`` stage names are kept as deprecation
stubs that fail loudly pointing at the renames.
"""

from __future__ import annotations

import contextlib
import json
import time
from collections.abc import Callable
from dataclasses import asdict
from typing import Any

from lab.observability.log import get_logger
from lab.observability.tracing import span
from lab.platform.composition import (
    IncompatibleCompositionError,
    PipelineResult,
    check_pipeline_verification,
    pipeline,
)
from lab.platform.stage_telemetry import (
    CellStageTokens,
    aggregate_stage_tokens,
    mlflow_stage_metrics,
)
from lab.sweep.runner.schedule import Cell, CellResult

log = get_logger(__name__)

#: A pipeline stage: ``(prev_output) -> output``. Matches
#: :data:`lab.platform.composition.Stage`.
Stage = Callable[[Any], Any]

#: A stage factory: given the cell + litellm_key, return a callable to use as a
#: pipeline stage. Indirection allows the factory to capture cell context
#: (model, run_id, experiment_slug) without leaking it into every stage's body.
StageFactory = Callable[[Cell, str], Stage]


class UnknownStageError(ValueError):
    """Raised when ``config.extra["stages"]`` names a stage with no registry entry."""


def _traced(name: str, cell: Cell, inner: Stage) -> Stage:
    """Wrap a stage callable in an OTel span (C6, wave 12).

    Span name: ``stage:<name>``. Attributes carry run_id, model,
    experiment_slug, and seed so live tracing can pivot per-cell or
    per-arm. Errors raised inside the stage are recorded on the span
    by :func:`lab.observability.tracing.span` and re-raised, so
    PipelineResult attribution downstream is unaffected.
    """

    def wrapped(input_data: Any) -> Any:
        with span(
            f"stage:{name}",
            **{
                "lab.stage": name,
                "lab.run_id": cell.run_id,
                "lab.model": cell.model_litellm_id,
                "lab.experiment_slug": cell.experiment_slug,
                "lab.seed": cell.seed,
            },
        ):
            return inner(input_data)

    return wrapped


def _stub_factory(name: str) -> StageFactory:
    """Return a factory that raises NotImplementedError at STAGE-BUILD time.

    Used for stages whose body adapter is queued but not yet implemented
    (analyst / maintainer / comms / ops). Codex GAPS composition_cell.py:386: the
    old form deferred the raise to stage *execution*, so a sweep that named one of
    these advertised stages built fine and only failed deep in a cell mid-run.
    Raising in the factory fails at pipeline construction — before any cell — with
    a clear, actionable message. (To make one usable: replace this with a real
    factory + register its verifier posture in BODY_VERIFICATION.)
    """

    def factory(_cell: Cell, _litellm_key: str) -> Stage:
        raise NotImplementedError(
            f"composition stage {name!r}: body→stage adapter not implemented — this stage is "
            "advertised in STAGE_REGISTRY but not usable in a sweep yet. See ADR-014 + "
            "composition_cell.py STAGE_REGISTRY."
        )

    return factory


def _augment_producer_keys(out: Any, *, model: str, calls: int) -> Any:
    """Additively stamp the frozen 2b.8 producer keys (``model`` / ``calls``)
    onto a stage's output dict when the body didn't already carry them.

    The synthesizer / verifier bodies already emit ``tokens_in`` / ``tokens_out``
    (F-032) but not ``model`` or a uniform ``calls`` key (they use
    ``tool_calls`` / ``verification_tool_calls``). ``STAGE_OUTPUT_TOKEN_KEYS``
    requires all four for
    :func:`lab.platform.stage_telemetry.aggregate_stage_tokens` to attribute the
    stage. ``model`` is only known at the cell level, and ``calls`` is normalized
    from the body's own count (= ``AgentResult.tool_calls``, orchestrator
    decision). ``setdefault`` keeps this purely additive — a body that already
    supplies the keys wins.

    Non-dict outputs (or None) pass through untouched: the aggregator marks them
    ``partial`` downstream.
    """
    if isinstance(out, dict):
        out.setdefault("model", model)
        out.setdefault("calls", calls)
    return out


def _first_str(input_data: Any, keys: tuple[str, ...]) -> str:
    """Coerce a stage's ``input_data`` to the single free-text argument a body
    entrypoint takes (slug / task / focus).

    A bare string passes through. A dict yields the first non-empty string value
    among ``keys`` (so an upstream stage can hand the body its argument
    explicitly, e.g. ``{"slug": ...}``); if none match, the dict is
    JSON-serialised so the body at least receives the full upstream payload.
    Anything else is JSON-serialised too. Mirrors the researcher / blackboard
    question-shaping seam (``input if isinstance(input, str) else json.dumps``).
    """
    if isinstance(input_data, str):
        return input_data
    if isinstance(input_data, dict):
        for key in keys:
            val = input_data.get(key)
            if isinstance(val, str) and val.strip():
                return val
    return json.dumps(input_data, default=str)


def _researcher_factory(cell: Cell, litellm_key: str) -> Stage:
    """Stage adapter for the researcher role (EXP-018 Stage 1, post-amendment).

    The researcher is the existing :func:`lab.bodies.synthesizer.synthesize`
    (NS-3 end-to-end research + grounded-citation body). It returns the full
    dict ``{answer, citations, tool_results, tool_calls, stop}``; the
    downstream verifier stage closes ``tool_results`` into its ``quote`` impl
    via :func:`lab.bodies.verifier.tools.verification_tools`.

    `litellm_key` is threaded through to the body because Settings has no key
    in sweep contexts (the runner reads it from `--key-file` instead).
    """
    # Lazy import: lab-bodies depends on lab-platform, lab-platform depends on
    # nothing in lab-sweep; this keeps the import graph clean for tests that
    # patch out the bodies.
    from lab.bodies.synthesizer.synthesizer import synthesize

    def stage(input_data: Any) -> Any:
        question = input_data if isinstance(input_data, str) else json.dumps(input_data)
        out = synthesize(
            question=question,
            model=cell.model_litellm_id,
            max_tool_calls=cell.config.extra.get("max_tool_calls", 16),
            timeout=cell.config.extra.get("stage_timeout_sec", 90),
            litellm_key=litellm_key,
        )
        calls = int(out.get("tool_calls", 0) or 0) if isinstance(out, dict) else 0
        return _augment_producer_keys(out, model=cell.model_litellm_id, calls=calls)

    return _traced("researcher", cell, stage)


def _verifier_factory(cell: Cell, litellm_key: str) -> Stage:
    """Stage adapter for the verifier role (EXP-018 Stage 2, post-amendment).

    Receives the researcher's full output dict as ``input_data`` (the pipeline
    threads stage[N-1]'s return value into stage[N], see
    :func:`lab.platform.composition.pipeline`). Calls
    :func:`lab.bodies.verifier.verify`, which builds the constrained
    ``{quote, link_check}`` tool list with the researcher's ``tool_results``
    bound via closure — no new searches possible.

    If ``input_data`` is not the expected dict shape, the stage raises
    ``TypeError``; :class:`PipelineResult` records it as
    ``error_stage_name='verifier'`` so attribution downstream can attribute the
    failure to the verifier's input contract (= a researcher fidelity failure
    per EXP-018 §Edge fidelity).
    """
    from lab.bodies.verifier.verifier import verify

    def stage(input_data: Any) -> Any:
        if not isinstance(input_data, dict):
            raise TypeError(
                f"verifier expected researcher_output dict; got {type(input_data).__name__}"
            )
        out = verify(
            researcher_output=input_data,
            model=cell.model_litellm_id,
            max_tool_calls=cell.config.extra.get("verifier_max_tool_calls", 8),
            timeout=cell.config.extra.get("stage_timeout_sec", 60),
            litellm_key=litellm_key,
        )
        calls = int(out.get("verification_tool_calls", 0) or 0) if isinstance(out, dict) else 0
        return _augment_producer_keys(out, model=cell.model_litellm_id, calls=calls)

    return _traced("verifier", cell, stage)


def _deprecated_factory(old_name: str, new_name: str) -> StageFactory:
    """Return a factory that raises when invoked, pointing at the rename.

    Kept for one release after the EXP-018 pre-run amendment so a stale sweep
    YAML naming ``scout`` or ``synthesizer`` fails with a clear, actionable
    error instead of a silent miss against the registry.
    """

    def factory(_cell: Cell, _litellm_key: str) -> Stage:
        def stage(_input: Any) -> Any:
            raise NotImplementedError(
                f"composition stage {old_name!r} was renamed to {new_name!r} "
                f"in the EXP-018 2026-06-16 pre-run amendment. "
                f"Update conf/sweep/*.yaml `extra.stages` to use {new_name!r}."
            )

        return stage

    return factory


#: Registry of stage factories. Add a new body by adding a row here.
#:
#: Post EXP-018 2026-06-16 pre-run amendment:
#:   ``researcher`` = NS-3 synthesizer; ``verifier`` = constrained read-only
#:   verification body. Old ``scout`` / ``synthesizer`` names route to
#:   deprecation stubs that point at the rename.
#:
#: analyst/maintainer/comms/ops are wired to their LAR bodies via
#: :func:`_analyst_factory` / :func:`_maintainer_factory` / :func:`_comms_factory`
#: / :func:`_ops_factory` — each adapts the body's agent entrypoint
#: (analyze_experiment / maintain / digest|triage / diagnose) into a stage,
#: threading ``litellm_key`` and mirroring the body's emitted claim to ``answer``.
#: All four are declared REQUIRED bodies in BODY_VERIFICATION, so the
#: compose-time gate requires a downstream verifier_stage when they are wired.
def _blackboard_factory(cell: Cell, litellm_key: str) -> Stage:
    """Stage adapter for the blackboard composition (EXP-033 arm B).

    Wraps :func:`lab.bodies.blackboard_researcher.blackboard_research` as
    a single-step pipeline stage: the input string is the research
    question; the stage returns a dict with the blackboard's final
    answer + board history, so attribution can inspect rounds taken.
    """
    from lab.bodies.blackboard_researcher.body import blackboard_research

    def stage(input_data: Any) -> Any:
        question = input_data if isinstance(input_data, str) else json.dumps(input_data)
        ans = blackboard_research(
            question=question,
            investigator_model=cell.model_litellm_id,
            synthesizer_model=cell.model_litellm_id,
            judge_model=cell.model_litellm_id,
            max_rounds=cell.config.extra.get("max_rounds", 4),
            timeout=cell.config.extra.get("stage_timeout_sec", 90),
            litellm_key=litellm_key,
        )
        return {
            "answer": ans.final_answer,
            "rounds_used": ans.rounds_run,
            "board_size": len(ans.board),
            "error": ans.error,
        }

    return _traced("blackboard", cell, stage)


def _supervisor_factory(cell: Cell, litellm_key: str) -> Stage:
    """Stage adapter for the supervisor composition (EXP-033 arm C, v2).

    Wraps :func:`lab.bodies.supervisor.supervise` as a single-step
    pipeline stage with a single hardcoded ``research`` specialist
    that calls :func:`lab.bodies.research_pipeline.answer`. EXP-033 v2
    pre-reg expects 3 specialists (researcher / fact-checker /
    summarizer) but only ``research`` has a clean entry-function in
    the body roster today — the other two are stubbed for v3.

    Returns ``{answer, plan, sub_results_count}`` so attribution can
    inspect plan + dispatch breakdown on failure.
    """
    from lab.bodies.research_pipeline.pipeline_body import answer as research_answer
    from lab.bodies.supervisor.body import supervise

    def _research_specialist(sub_task: str) -> str:
        return research_answer(
            question=sub_task,
            researcher_model=cell.model_litellm_id,
            verifier_model=cell.model_litellm_id,
            litellm_key=litellm_key,
        ).answer

    def stage(input_data: Any) -> Any:
        task = input_data if isinstance(input_data, str) else json.dumps(input_data)
        res = supervise(
            task=task,
            specialists={"research": _research_specialist},
            decomposer_model=cell.model_litellm_id,
            aggregator_model=cell.model_litellm_id,
            litellm_key=litellm_key,
        )
        plan_steps = len(res.plan.sub_tasks)
        return {
            "answer": res.final_answer,
            "plan_steps": plan_steps,
            "sub_results_count": len(res.sub_results),
            "decomposer_stop": res.decomposer_stop,
            "aggregator_stop": res.aggregator_stop,
        }

    return _traced("supervisor", cell, stage)


def _stats_consultant_factory(cell: Cell, litellm_key: str) -> Stage:
    """Stage adapter for the stats-consultant role (Wave 2A, math-reasoning
    runbook).

    Wraps :func:`lab.bodies.stats_consultant.consult` as a pipeline stage.
    The stage takes the prior-stage output (typically a dict from researcher /
    verifier, or a raw string), formulates a stats question from it, and
    returns ``{interpretation, test_used, result, confidence}`` so a
    downstream stage (or attribution) can reason about the verdict.

    Question shaping:

    - If ``input_data`` is a dict and carries a ``stats_question`` key, that
      string is used directly. This is the clean path — an upstream stage
      explicitly hands the math specialist its sub-question.
    - If ``input_data`` is a dict with ``answer`` / ``verified_answer``
      (researcher / verifier output), the stage asks the consultant to
      audit any quantitative claim in that answer.
    - If ``input_data`` is a string, it is treated as the question itself.
    - Otherwise the dict is JSON-serialised into the question prose as a
      fallback so the consultant can at least try to extract a sub-question.

    Data plumbing:

    - If the input dict carries a ``stats_data`` key whose value is a
      ``{label: [values]}`` dict, it is threaded into the consult's
      ``data`` parameter. Absent, the consult runs as a methodology /
      design question (no scipy arrays).

    The body's auto-fallback (`mode="auto"`) is preserved — if the model
    is one of the no-tool-support lanes, the prompt-parsing TIR loop is
    used transparently.

    Knobs (all from ``cell.config.extra``, with safe defaults):
      - ``stats_max_tool_calls`` (int, default 8)
      - ``stage_timeout_sec`` (int, default 60)
      - ``stats_mode`` (str, default ``"auto"``)
    """
    from lab.bodies.stats_consultant.body import consult

    def _question_from(input_data: Any) -> tuple[str, dict[str, list[float]] | None]:
        if isinstance(input_data, str):
            return input_data, None
        if isinstance(input_data, dict):
            data: dict[str, list[float]] | None = None
            stats_data = input_data.get("stats_data")
            if isinstance(stats_data, dict):
                # Coerce to dict[str, list[float]] best-effort; skip invalid
                # entries rather than fail the whole stage.
                clean: dict[str, list[float]] = {}
                for k, v in stats_data.items():
                    if isinstance(k, str) and isinstance(v, list):
                        try:
                            clean[k] = [float(x) for x in v]
                        except (TypeError, ValueError):
                            continue
                if clean:
                    data = clean
            explicit_q = input_data.get("stats_question")
            if isinstance(explicit_q, str) and explicit_q.strip():
                return explicit_q, data
            for key in ("verified_answer", "answer"):
                ans = input_data.get(key)
                if isinstance(ans, str) and ans.strip():
                    return (
                        "Audit any quantitative claim in the following "
                        f"answer for statistical correctness:\n\n{ans}"
                    ), data
            return json.dumps(input_data, default=str), data
        return json.dumps(input_data, default=str), None

    def stage(input_data: Any) -> Any:
        question, data = _question_from(input_data)
        consultation = consult(
            question=question,
            data=data,
            model=cell.model_litellm_id,
            max_tool_calls=cell.config.extra.get("stats_max_tool_calls", 8),
            timeout=cell.config.extra.get("stage_timeout_sec", 60),
            litellm_key=litellm_key,
            mode=cell.config.extra.get("stats_mode", "auto"),
        )
        return {
            "interpretation": consultation.interpretation,
            "test_used": consultation.test_used,
            "result": consultation.result,
            "confidence": consultation.confidence,
            "assumptions_checked": consultation.assumptions_checked,
            "consult_mode": consultation.mode,
            "tool_calls": consultation.tool_calls,
            "stop": consultation.stop,
            # Thread the answer through so a downstream stage can keep
            # composing — verifier expects {answer: ...} for attribution.
            "answer": consultation.interpretation,
        }

    return _traced("stats_consultant", cell, stage)


def _analyst_factory(cell: Cell, litellm_key: str) -> Stage:
    """Stage adapter for the analyst role (NS-1, ADR-012).

    Wraps :func:`lab.bodies.analyst.analyst.analyze_experiment` — the read-only
    experiment-analysis LAR body — as a pipeline stage. The stage input is the
    experiment slug to analyze: a bare string, or a dict carrying ``slug`` /
    ``analyst_slug`` (an upstream stage can hand it explicitly). The slug is
    BOUND into the analyst's SELECT-only read tools by the body, so the model
    never supplies it.

    Returns the body's ``{slug, model, tool_calls, stop, smells, writeup,
    verifier_verdict}`` dict, additionally mirroring ``writeup`` to ``answer``
    so a downstream verifier / consumer stage sees the emitted claim to audit
    (mirrors the stats-consultant seam). ``litellm_key`` is threaded through
    because ``Settings`` has no key in sweep contexts (runner reads
    ``--key-file``).
    """
    from lab.bodies.analyst.analyst import analyze_experiment

    def stage(input_data: Any) -> Any:
        slug = _first_str(input_data, ("slug", "analyst_slug"))
        out = analyze_experiment(
            slug=slug,
            model=cell.model_litellm_id,
            max_tool_calls=cell.config.extra.get("analyst_max_tool_calls", 12),
            timeout=cell.config.extra.get("stage_timeout_sec", 90),
            litellm_key=litellm_key,
        )
        calls = int(out.get("tool_calls", 0) or 0) if isinstance(out, dict) else 0
        result = {**out, "answer": out.get("writeup", "")} if isinstance(out, dict) else out
        return _augment_producer_keys(result, model=cell.model_litellm_id, calls=calls)

    return _traced("analyst", cell, stage)


def _maintainer_factory(cell: Cell, litellm_key: str) -> Stage:
    """Stage adapter for the maintainer role (NS-2, ADR-012 / ADR-013 WRITE path).

    Wraps :func:`lab.bodies.maintainer.maintainer.maintain` — the git-tracked
    scratch-workspace code-fixer — as a pipeline stage. The stage input is the
    scoped change ``task``: a bare string, or a dict carrying ``task`` /
    ``maintainer_task``. The workspace and test command are read from
    ``config.extra`` (``maintainer_workspace`` — REQUIRED for a real run — and
    ``maintainer_test_cmd``, default ``pytest -q``); the maintainer confines all
    writes to that workspace and runs the designated test command as the
    objective pass/fail signal.

    Returns the body's ``{task, passed, tool_calls, stop, diff_summary,
    verifier_verdict}`` dict, mirroring ``diff_summary`` to ``answer`` for a
    downstream consumer. ``litellm_key`` is threaded through (Settings carries no
    key in sweep contexts).
    """
    from lab.bodies.maintainer.maintainer import maintain

    def stage(input_data: Any) -> Any:
        task = _first_str(input_data, ("task", "maintainer_task"))
        out = maintain(
            task=task,
            workspace=str(cell.config.extra.get("maintainer_workspace", "")),
            test_cmd=str(cell.config.extra.get("maintainer_test_cmd", "pytest -q")),
            model=cell.model_litellm_id,
            max_tool_calls=cell.config.extra.get("maintainer_max_tool_calls", 24),
            timeout=cell.config.extra.get("stage_timeout_sec", 120),
            litellm_key=litellm_key,
        )
        calls = int(out.get("tool_calls", 0) or 0) if isinstance(out, dict) else 0
        result = {**out, "answer": out.get("diff_summary", "")} if isinstance(out, dict) else out
        return _augment_producer_keys(result, model=cell.model_litellm_id, calls=calls)

    return _traced("maintainer", cell, stage)


def _comms_factory(cell: Cell, litellm_key: str) -> Stage:
    """Stage adapter for the comms role (NS-4, ADR-012 LAR + ADR-013 authz).

    Wraps the comms body's two entrypoints —
    :func:`lab.bodies.comms.comms.digest` and
    :func:`lab.bodies.comms.comms.triage` — selected by
    ``config.extra["comms_action"]`` (``"digest"`` default, or ``"triage"``).
    Both read live lab state themselves (open-rec count / inbox stub), so the
    stage does not consume its upstream ``input_data``; it is a terminal
    reporting body. Irreversible sends (``ntfy_push`` / ``email_send``) stay
    fail-closed by default — the stage passes no approver, so nothing fires.

    Returns the selected body's dict (``{digest_text, push, recs, ...}`` or
    ``{drafts, send, ...}``) plus ``comms_action`` and an ``answer`` mirror of
    the emitted claim (the digest line, or the send disposition) for a
    downstream consumer. ``litellm_key`` is threaded through (Settings carries no
    key in sweep contexts).
    """
    from lab.bodies.comms.comms import digest, triage

    action = str(cell.config.extra.get("comms_action", "digest"))

    def stage(_input_data: Any) -> Any:
        if action == "triage":
            out = triage(
                model=cell.model_litellm_id,
                max_tool_calls=cell.config.extra.get("comms_max_tool_calls", 12),
                timeout=cell.config.extra.get("stage_timeout_sec", 90),
                litellm_key=litellm_key,
            )
            claim = str(out.get("send", "")) if isinstance(out, dict) else ""
        else:
            out = digest(
                model=cell.model_litellm_id,
                max_tool_calls=cell.config.extra.get("comms_max_tool_calls", 8),
                timeout=cell.config.extra.get("stage_timeout_sec", 90),
                litellm_key=litellm_key,
            )
            claim = str(out.get("digest_text", "")) if isinstance(out, dict) else ""
        calls = int(out.get("tool_calls", 0) or 0) if isinstance(out, dict) else 0
        result = {**out, "comms_action": action, "answer": claim} if isinstance(out, dict) else out
        return _augment_producer_keys(result, model=cell.model_litellm_id, calls=calls)

    return _traced("comms", cell, stage)


def _ops_factory(cell: Cell, litellm_key: str) -> Stage:
    """Stage adapter for the ops role (NS-5, ADR-012 LAR + ADR-013 authz).

    Wraps :func:`lab.bodies.ops.ops.diagnose` — the read-only homelab-health
    diagnostician — as a pipeline stage. The ``focus`` hint comes from the stage
    input when it is a non-empty string, else from ``config.extra["ops_focus"]``
    (default ``"all"``). The only mutating tool (``ops_restart_service``) is
    irreversible and stays fail-closed by default — the stage passes no approver,
    so ``applied`` is empty and no restart fires.

    Returns the body's ``{summary, findings, proposed_actions, applied,
    tool_calls, stop, verifier_verdict}`` dict, mirroring ``summary`` to
    ``answer`` for a downstream consumer. ``litellm_key`` is threaded through
    (Settings carries no key in sweep contexts).
    """
    from lab.bodies.ops.ops import diagnose

    def stage(input_data: Any) -> Any:
        if isinstance(input_data, str) and input_data.strip():
            focus = input_data
        else:
            focus = str(cell.config.extra.get("ops_focus", "all"))
        out = diagnose(
            focus=focus,
            model=cell.model_litellm_id,
            max_tool_calls=cell.config.extra.get("ops_max_tool_calls", 12),
            timeout=cell.config.extra.get("stage_timeout_sec", 90),
            litellm_key=litellm_key,
        )
        calls = int(out.get("tool_calls", 0) or 0) if isinstance(out, dict) else 0
        result = {**out, "answer": out.get("summary", "")} if isinstance(out, dict) else out
        return _augment_producer_keys(result, model=cell.model_litellm_id, calls=calls)

    return _traced("ops", cell, stage)


STAGE_REGISTRY: dict[str, StageFactory] = {
    "researcher": _researcher_factory,
    "verifier": _verifier_factory,
    "blackboard": _blackboard_factory,
    "supervisor": _supervisor_factory,
    "stats_consultant": _stats_consultant_factory,
    "synthesizer": _deprecated_factory("synthesizer", "researcher"),
    "scout": _deprecated_factory("scout", "researcher"),
    "analyst": _analyst_factory,
    "maintainer": _maintainer_factory,
    "comms": _comms_factory,
    "ops": _ops_factory,
}


#: Translation table: sweep-stage name → canonical body package name.
#:
#: Compose-time verification (ADR-014 amendment 2026-06-18 §2) is enforced via
#: :func:`lab.platform.composition.check_pipeline_verification`, which keys
#: postures by body package name (e.g. ``"synthesizer"``,
#: ``"blackboard_researcher"``). The sweep-runner :data:`STAGE_REGISTRY` keys
#: stage *roles* the YAML author writes (``"researcher"``, ``"blackboard"``,
#: etc.). This table maps stage → body so the gate can look up the posture.
#:
#: ``None`` means the stage is orchestration-only / has no canonical body in
#: :data:`lab.bodies._verification_registry.BODY_VERIFICATION`; the gate skips
#: those stages (e.g. ``ops``, deprecated names that raise at build time).
#:
#: Adding a new sweep stage: register it in :data:`STAGE_REGISTRY` AND map it
#: here, otherwise the verification gate silently skips it.
STAGE_TO_BODY: dict[str, str | None] = {
    # researcher = NS-3 synthesizer body (_researcher_factory calls
    # lab.bodies.synthesizer.synthesize). Posture: REQUIRED.
    "researcher": "synthesizer",
    # verifier stage = lab.bodies.verifier body. Posture: REQUIRED (it is
    # itself the verifier, so the gate's alias rule lets it self-satisfy).
    "verifier": "verifier",
    # blackboard stage = lab.bodies.blackboard_researcher body
    # (_blackboard_factory calls blackboard_research). Posture: REQUIRED.
    "blackboard": "blackboard_researcher",
    # supervisor stage = lab.bodies.supervisor body. Posture: REQUIRED.
    "supervisor": "supervisor",
    # stats_consultant stage = lab.bodies.stats_consultant body. Posture: REQUIRED.
    "stats_consultant": "stats_consultant",
    # synthesizer / scout were renamed in the EXP-018 2026-06-16 pre-run
    # amendment; both route to deprecation stubs in STAGE_REGISTRY that raise
    # at build time. No live body lookup, so the gate has nothing to check.
    "synthesizer": None,
    "scout": None,
    # analyst / maintainer / comms / ops are wired to their LAR bodies
    # (_analyst_factory / _maintainer_factory / _comms_factory / _ops_factory).
    # All four ARE declared REQUIRED bodies in BODY_VERIFICATION, so mapping them
    # to their body names makes the compose-time gate require a downstream
    # verifier_stage when a sweep wires one of them (e.g. stages: [analyst,
    # verifier]) — a bare single-stage pipeline of one of these fails the gate.
    "analyst": "analyst",
    "maintainer": "maintainer",
    "comms": "comms",
    "ops": "ops",
}


def _build_stages(cell: Cell, litellm_key: str) -> list[tuple[str, Stage]]:
    """Look up each stage name in :data:`STAGE_REGISTRY` and return the
    (name, callable) tuples that :func:`pipeline` accepts.

    Before resolving stage callables, runs the ADR-014 amendment 2026-06-18
    compose-time verification gate (:func:`check_pipeline_verification`)
    against the body-mapped subset of the stage list. Stage names are
    translated via :data:`STAGE_TO_BODY`; stages mapped to ``None`` (pure
    orchestration / deprecation stubs) are filtered out before the gate sees
    them — the gate enforces the REQUIRED→downstream-verifier rule on
    registered bodies only.

    Fail-fast on the verification gate is correct at dispatch time: better to
    surface a bad sweep YAML at the first cell than after 256 cells have
    burned budget. The :class:`IncompatibleCompositionError` is re-raised with
    the experiment slug + offending stage so the operator can locate the
    sweep YAML (the path itself is not threaded onto :class:`Cell`; slug +
    stages list uniquely identify the config).

    Raises :class:`UnknownStageError` if any stage name is not in
    :data:`STAGE_REGISTRY`. Raises :class:`IncompatibleCompositionError` if
    the (body-mapped) pipeline violates ADR-014 §5 verification rules.
    """
    raw = cell.config.extra.get("stages")
    if not isinstance(raw, list) or not raw:
        raise UnknownStageError(
            "composition_pipeline scaffold requires non-empty config.extra['stages']"
        )
    # Validate stage names first so the verification gate runs over a clean
    # list of strings (and so UnknownStageError still wins over a body-posture
    # error when both apply).
    stage_names: list[str] = []
    for name in raw:
        if not isinstance(name, str):
            raise UnknownStageError(
                f"composition_pipeline stage name must be str, got {type(name).__name__}: {name!r}"
            )
        if name not in STAGE_REGISTRY:
            known = ", ".join(sorted(STAGE_REGISTRY))
            raise UnknownStageError(
                f"composition_pipeline: unknown stage {name!r}. Known stages: {known}"
            )
        stage_names.append(name)

    # Compose-time verification gate (ADR-014 amendment 2026-06-18 §2-3).
    # Map sweep stages → body names, drop stages without a canonical body,
    # then run check_pipeline_verification against the live BODY_VERIFICATION
    # posture map. Lazy import keeps lab-sweep -> lab-bodies edge in the
    # function-call graph rather than the import graph (the workspace dep
    # direction already allows this edge, but importing inside the function
    # also keeps test fakes simpler).
    body_pipeline: list[str] = []
    for sname in stage_names:
        body = STAGE_TO_BODY.get(sname)
        if body is not None:
            body_pipeline.append(body)
    if body_pipeline:
        from lab.bodies.registry import posture_map

        postures = posture_map(body_pipeline)
        try:
            check_pipeline_verification(body_pipeline, body_postures=postures)
        except IncompatibleCompositionError as exc:
            # Re-raise with sweep-config locator context so the operator can
            # find the offending YAML. Cell carries experiment_slug + stages;
            # the slug is the sweep's identity (yaml path is recoverable via
            # ``conf/sweep/*<slug>*.yaml`` or the experiments table).
            raise IncompatibleCompositionError(
                f"sweep {cell.experiment_slug!r} pipeline {stage_names!r} "
                f"failed compose-time verification gate: {exc}"
            ) from exc

    out: list[tuple[str, Stage]] = []
    for name in stage_names:
        factory = STAGE_REGISTRY[name]
        out.append((name, factory(cell, litellm_key)))
    return out


def _build_cost_block(
    *,
    stage_names: list[str],
    stage_outputs: list[Any],
    model: str | None = None,
) -> dict[str, Any]:
    """Roll per-stage tokens up into the cell's structured ``cost`` block.

    F-032 followup #3 (2026-06-19): EXP-030 v4 wrote NULL ``cost_usd`` on
    every composition cell because no per-stage aggregation happened — the
    downstream cost_usd backfill (`_compute_cost_usd_if_missing`) had no
    totals to price. This builder emits a single block on the cell record
    so the scoreboard cost slot can be backfilled.

    Schema matches EXP-030b monitoring doc (`docs/exp/EXP-030b-monitoring.md`
    §pipeline-record output / shadow record):

        {
          "tokens_in_<stage>":  int,       # one pair per stage name
          "tokens_out_<stage>": int,
          ...
          "cost_usd":           float | None,
          "partial":            bool,      # True iff any stage couldn't emit tokens
        }

    `partial=True` means at least one stage's output dict didn't carry
    ``tokens_in`` / ``tokens_out`` (e.g., a no-network verifier arm whose
    body never returned usage). Token counts for that stage are absent
    from the block; downstream consumers (scoreboard, monitoring) should
    treat the cost as a floor, not a true total.

    Raises ``ValueError`` if every stage's tokens are missing — this is a
    broken pipeline state (run_agent gone silent on usage). The current
    aggregator returned ``None`` here and let the cell land cost-less,
    which is exactly the F-032 H5 failure mode; refuse instead so the
    operator notices.
    """
    # Pipeline may have errored mid-flight (stage_outputs shorter than
    # stage_names). Pair them by index up to the shorter list — partial
    # blocks are valid for error-path cells; the caller still wants a
    # cost roll-up for stages that completed before the failure. The
    # un-paired suffix counts as ``missing`` so partial is set correctly.
    pair_count = min(len(stage_names), len(stage_outputs))
    unpaired_stage_count = len(stage_names) - pair_count

    block: dict[str, Any] = {}
    total_in = 0
    total_out = 0
    any_emitted = False
    any_missing = unpaired_stage_count > 0

    for i in range(pair_count):
        name = stage_names[i]
        out = stage_outputs[i]
        if isinstance(out, dict) and ("tokens_in" in out or "tokens_out" in out):
            tin_raw = out.get("tokens_in")
            tout_raw = out.get("tokens_out")
            try:
                tin = int(tin_raw or 0)
            except (TypeError, ValueError):
                tin = 0
            try:
                tout = int(tout_raw or 0)
            except (TypeError, ValueError):
                tout = 0
            block[f"tokens_in_{name}"] = tin
            block[f"tokens_out_{name}"] = tout
            total_in += tin
            total_out += tout
            any_emitted = True
        else:
            any_missing = True

    # Stage-error short-circuit: stage_outputs may be empty (failure at index
    # 0). Treat as "no usage yet" rather than ValueError so the error-path
    # cell still lands; the persistence layer abstains on cost when totals
    # are None/0.
    if not any_emitted and pair_count > 0:
        raise ValueError(
            "composition cost block: no stage emitted tokens_in/tokens_out — "
            "every stage output is missing usage. This indicates a broken "
            "body adapter (run_agent results not threaded through). Stages: "
            f"{stage_names!r}."
        )

    cost_usd: float | None = None
    if any_emitted and model is not None:
        try:
            from lab.observability.cost import compute_cost_usd

            computed = compute_cost_usd(model, total_in, total_out)
            if computed is not None:
                cost_usd = float(computed)
        except Exception:
            cost_usd = None

    # If we never emitted (pair_count==0, i.e. cell errored before any stage
    # ran), return an empty block flagged partial so the schema is stable
    # for downstream consumers and the scoreboard can detect "no data".
    block["cost_usd"] = cost_usd
    block["partial"] = any_missing or not any_emitted
    return block


def _aggregate_stage_tokens(stage_outputs: list[Any]) -> tuple[int | None, int | None]:
    """Sum per-stage ``tokens_in`` / ``tokens_out`` across composition stages.

    F-032 followup (2026-06-18): the v4 EXP-030 sweep wrote NULL pipeline
    tokens on every cell because composition_cell never summed the per-stage
    counts back into the parent ``experiment_runs`` row. Single-agent cells
    had token totals (their own usage); pipeline cells did not, leaving
    ``cost_usd`` structurally unmeasurable.

    Each stage output is expected to be a dict carrying ``tokens_in`` /
    ``tokens_out`` int fields (set by the synthesizer / verifier / other
    body adapters from ``AgentResult.tokens_in/out``). Stages whose output
    is not a dict or is missing those keys contribute 0 — the aggregate
    still lands as long as at least one stage emitted usage.

    Returns ``(None, None)`` only when no stage emitted any usage field
    at all — we don't want to fabricate a ``0`` for a path that genuinely
    couldn't measure (the persistence layer uses ``None`` to mean "unknown"
    and skip cost computation rather than storing a misleading $0).
    """
    saw_any = False
    tin = 0
    tout = 0
    for out in stage_outputs:
        if not isinstance(out, dict):
            continue
        if "tokens_in" in out or "tokens_out" in out:
            saw_any = True
            with contextlib.suppress(TypeError, ValueError):
                tin += int(out.get("tokens_in") or 0)
            with contextlib.suppress(TypeError, ValueError):
                tout += int(out.get("tokens_out") or 0)
    if not saw_any:
        return None, None
    return tin, tout


def _build_cell_stage_tokens(stage_names: list[str], pr: PipelineResult) -> CellStageTokens | None:
    """Build the frozen :class:`CellStageTokens` from a pipeline result (2b.8).

    Threads ``pr.stage_wall_s`` (timed per stage by :func:`pipeline`) as the
    ``wall_s_by_stage`` telemetry. Returns ``None`` when
    :func:`aggregate_stage_tokens` raises ``ValueError`` — i.e. every stage was
    missing usage (the F-030/F-032 silent-null failure mode) or a stage collided
    with the reserved ``total`` name. On that path the runner simply omits the
    additive ``stage_tokens`` attachment (and MLflow rows); the cell still lands
    with its legacy ``cost`` block + ``tokens_in/out`` from ``_aggregate_stage_tokens``.
    """
    try:
        return aggregate_stage_tokens(
            stage_names,
            pr.stage_outputs,
            wall_s_by_stage=pr.stage_wall_s,
        )
    except ValueError as exc:
        log.warning("composition_stage_tokens_skipped", error=str(exc), stages=stage_names)
        return None


def _pipeline_result_to_cell_result(
    *,
    run_id: str,
    pr: PipelineResult,
    latency_ms: int,
    stage_names: list[str] | None = None,
    model: str | None = None,
) -> CellResult:
    """Map :class:`PipelineResult` to :class:`CellResult`.

    On success, the final output is rendered as the cell's response_text:

    - if it looks like the verifier dict (``{"verified_answer": ...}``,
      EXP-018 Stage 2), that field becomes response_text;
    - else if it looks like the synthesizer dict (``{"answer": ...}``),
      that field becomes response_text;
    - else if it's a string, used as-is;
    - else JSON-serialized as fallback.

    On error, the failing stage index/name + error string are recorded in
    ``error`` for ADR-014 §5 attribution downstream.
    """
    # F-032 followup #3: build the per-stage cost block. Best-effort —
    # if stage_names weren't threaded (older callers), skip the structured
    # block but still aggregate totals into the CellResult so persistence
    # can price the cell.
    cost_block: dict[str, Any] | None = None
    if stage_names is not None:
        try:
            cost_block = _build_cost_block(
                stage_names=stage_names,
                stage_outputs=pr.stage_outputs,
                model=model,
            )
        except ValueError as exc:
            # Broken body: every stage produced output but none emitted
            # usage. Log + abstain — let the cell land without a cost
            # block rather than crashing the runner.
            log.warning(
                "composition_cost_block_broken",
                run_id=run_id,
                error=str(exc),
                stages=stage_names,
            )
            cost_block = None

    # 2b.8 (F-030 gate #3): structured per-stage token telemetry, additive to
    # the flat ``cost`` block. ``None`` when stage_names weren't threaded or the
    # aggregate refused (all stages silent / reserved-name collision).
    cell_tok: CellStageTokens | None = (
        _build_cell_stage_tokens(stage_names, pr) if stage_names is not None else None
    )

    if pr.ok:
        if isinstance(pr.final_output, dict) and "verified_answer" in pr.final_output:
            response_text = str(pr.final_output["verified_answer"])
        elif isinstance(pr.final_output, dict) and "answer" in pr.final_output:
            response_text = str(pr.final_output["answer"])
        elif isinstance(pr.final_output, str):
            response_text = pr.final_output
        else:
            response_text = json.dumps(pr.final_output, default=str)
        # F-032 followup: aggregate per-stage tokens into the parent row so
        # ``_compute_cost_usd_if_missing`` can price pipeline cells.
        tokens_in, tokens_out = _aggregate_stage_tokens(pr.stage_outputs)
        pipeline_record: dict[str, Any] = {
            "stage_outputs": pr.stage_outputs,
            "final_output": pr.final_output,
        }
        if cost_block is not None:
            pipeline_record["cost"] = cost_block
        if cell_tok is not None:
            pipeline_record["stage_tokens"] = [asdict(s) for s in cell_tok.stages]
        return CellResult(
            run_id=run_id,
            status="done",
            tokens_in=tokens_in,
            tokens_out=tokens_out,
            latency_ms=latency_ms,
            cost_usd=cost_block.get("cost_usd") if cost_block else None,
            error=None,
            response_text=response_text,
            raw_response={"pipeline": pipeline_record},
        )
    # F-032 followup: even on stage error, sum tokens from stages that
    # completed before the failing one so partial-run cost still lands.
    err_tokens_in, err_tokens_out = _aggregate_stage_tokens(pr.stage_outputs)
    err_pipeline_record: dict[str, Any] = {
        "stage_outputs": pr.stage_outputs,
        "error_stage": pr.error_stage,
        "error_stage_name": pr.error_stage_name,
        "error": pr.error,
    }
    if cost_block is not None:
        err_pipeline_record["cost"] = cost_block
    if cell_tok is not None:
        err_pipeline_record["stage_tokens"] = [asdict(s) for s in cell_tok.stages]
    return CellResult(
        run_id=run_id,
        status="error",
        tokens_in=err_tokens_in,
        tokens_out=err_tokens_out,
        latency_ms=latency_ms,
        cost_usd=cost_block.get("cost_usd") if cost_block else None,
        error=(f"composition_pipeline stage[{pr.error_stage}]={pr.error_stage_name!r}: {pr.error}"),
        response_text=None,
        raw_response={"pipeline": err_pipeline_record},
    )


def _strip_nul(value: Any) -> Any:
    """Recursively strip NUL bytes (``\\x00``) from any strings inside `value`.

    Postgres JSONB rejects ``\\u0000`` ("unsupported Unicode escape sequence").
    Researcher's `tool_results` can contain NULs when ``fetch_url`` falls back
    to raw bytes on a binary fetch (e.g., an arxiv PDF). Other JSONB writes in
    the sweep runner round-trip those payloads through ``json.dumps``; we do
    the same here, but explicitly so the attribution row lands.
    """
    if isinstance(value, str):
        return value.replace("\x00", "")
    if isinstance(value, list):
        return [_strip_nul(v) for v in value]
    if isinstance(value, dict):
        return {k: _strip_nul(v) for k, v in value.items()}
    return value


def _persist_composition_attribution(*, cell: Cell, pr: PipelineResult) -> None:
    """Write the structural half of a composition_attribution row.

    The harness verdict (`attrib`, `rule_fired`, `labeled_at`) is filled in
    later by `lab analyze attribute SLUG` — see
    :func:`lab.analyze.attribution.label_pipeline_failures`. Splitting the
    write means the verdict can be re-derived from `stage_outputs` without
    re-running the sweep when the labeler's rules change.

    Best-effort: a DB failure logs a warning but does not crash the cell
    (the trace file + experiment_runs row still land).
    """
    import psycopg
    from psycopg.types.json import Json

    from lab.core.settings import get_settings

    sanitized_outputs = _strip_nul(pr.stage_outputs)

    try:
        with (
            psycopg.connect(get_settings().pg_dsn) as conn,
            conn.cursor() as cur,
        ):
            cur.execute(
                """
                INSERT INTO composition_attribution
                    (run_id, experiment_slug, pipeline_ok, stage_outputs,
                     error_stage, error_stage_name, error)
                VALUES
                    (%(run_id)s, %(slug)s, %(ok)s, %(outputs)s,
                     %(err_stage)s, %(err_stage_name)s, %(err)s)
                ON CONFLICT (run_id) DO UPDATE SET
                    pipeline_ok      = EXCLUDED.pipeline_ok,
                    stage_outputs    = EXCLUDED.stage_outputs,
                    error_stage      = EXCLUDED.error_stage,
                    error_stage_name = EXCLUDED.error_stage_name,
                    error            = EXCLUDED.error
                """,
                {
                    "run_id": cell.run_id,
                    "slug": cell.experiment_slug,
                    "ok": pr.ok,
                    "outputs": Json(sanitized_outputs),
                    "err_stage": pr.error_stage,
                    "err_stage_name": pr.error_stage_name,
                    "err": pr.error,
                },
            )
    except Exception as exc:
        log.warning(
            "composition_attribution_persist_failed",
            run_id=cell.run_id,
            error=str(exc),
        )


def _emit_stage_metrics_to_mlflow(*, cell: Cell, cell_tok: CellStageTokens) -> None:
    """Emit the frozen ``stage.<name>.<field>`` metrics into the cell's MLflow run.

    Uses :meth:`lab.observability.mlflow_mirror.MlflowMirror.log_run` — the same
    handle the runner's ``_mirror_cell_to_mlflow`` uses — keyed on
    ``cell.run_id``. ``log_run`` is idempotent on the run name, so this updates
    the cell's existing MLflow run in place (adding the per-stage rows +
    ``stage.total.*`` roll-up) rather than spawning a duplicate. Per-cell
    granularity is carried by the one-run-per-cell model (orchestrator decision:
    per-cell metrics); ``log_run`` exposes no ``step`` argument, so the cell
    index is encoded by the run identity rather than an MLflow step.

    Best-effort: any failure (mirror disabled, MLflow down, serialization) is
    swallowed — telemetry never blocks a cell. ``MlflowMirror.log_run`` already
    catches internally; the outer guard covers import / ``model_dump`` failures.
    """
    try:
        from lab.observability.mlflow_mirror import MlflowMirror

        metrics = mlflow_stage_metrics(cell_tok)
        if not metrics:
            return
        MlflowMirror().log_run(
            cell.experiment_slug,
            cell.run_id,
            model=cell.model_litellm_id,
            task=cell.task_slug,
            seed=cell.seed,
            config=cell.config.model_dump(),
            metrics=metrics,
        )
    except Exception as exc:  # pragma: no cover - defensive; mirror self-guards
        log.warning("composition_stage_metrics_mlflow_failed", run_id=cell.run_id, error=str(exc))


def _execute_composition_cell(
    *,
    cell: Cell,
    litellm_key: str,
    timeout: int,
    manifest_sha: str,
    model_default_extra: dict[str, Any] | None = None,
    skip_cell_lease: bool = False,
) -> CellResult:
    """Run a composition-pipeline cell.

    Resolves stage names against the registry, runs the pipeline with the
    task's input as initial_input, and maps the :class:`PipelineResult` to a
    :class:`CellResult`. Then:

    1. Uploads the cell's `raw_response` (including `pipeline.stage_outputs`)
       to MinIO via :func:`_persist_trace`, capturing the returned
       `s3://lab/runs/...` URI.
    2. Writes the `experiment_runs` row via :func:`_insert_run`.
    3. Writes the structural half of the attribution row via
       :func:`_persist_composition_attribution`.

    Without (1)/(2) the cell would never land in Postgres or MLflow — the
    other cell paths (single_turn / bfcl / agent) do their own persistence,
    composition was missing this seam before EXP-018.
    """
    _ = (model_default_extra, skip_cell_lease)
    from lab.sweep.runner.persistence import _insert_run, _persist_trace

    initial_input = cell.task_payload.get("input", "")
    started = time.perf_counter()
    try:
        stages = _build_stages(cell, litellm_key)
    except (UnknownStageError, IncompatibleCompositionError) as e:
        latency_ms = int((time.perf_counter() - started) * 1000)
        log.error("composition_cell_stage_resolution_failed", error=str(e), run_id=cell.run_id)
        err_result = CellResult(
            run_id=cell.run_id,
            status="error",
            tokens_in=None,
            tokens_out=None,
            latency_ms=latency_ms,
            cost_usd=None,
            error=str(e),
            response_text=None,
            raw_response=None,
        )
        _insert_run(cell=cell, result=err_result, manifest_sha=manifest_sha, trace_path=None)
        return err_result

    log.info(
        "composition_cell_dispatch",
        run_id=cell.run_id,
        stages=[name for name, _ in stages],
        model=cell.model_litellm_id,
    )
    pr = pipeline(stages, initial_input=initial_input)
    latency_ms = int((time.perf_counter() - started) * 1000)
    result = _pipeline_result_to_cell_result(
        run_id=cell.run_id,
        pr=pr,
        latency_ms=latency_ms,
        stage_names=[name for name, _ in stages],
        model=cell.model_litellm_id,
    )

    # F-032 followup #4 (2026-06-19): optional in-step rubric-judge apply.
    # Gated by ``cell.config.extra["judge_apply_inline"]``. When truthy, the
    # rubric stack (``not_empty`` + ``citation_url_check`` +
    # ``llm_judge_research_grounded`` + ``llm_judge_quality``) runs against
    # the just-produced response BEFORE the trace lands, and the
    # ``rubric_scores`` block is embedded in ``raw_response``. Also writes
    # into ``eval_results`` so the scoreboard mirror sees populated rows
    # without waiting for a separate ``lab eval apply`` step. Default OFF so
    # legacy sweeps that depend on the disjoint flow keep working.
    if cell.config.extra.get("judge_apply_inline") and result.status == "done":
        _apply_rubric_inline_to_cell(cell=cell, result=result)

    trace_path: str | None = None
    if result.raw_response is not None:
        try:
            trace_path = _persist_trace(
                run_id_=cell.run_id,
                payload={
                    "run_id": cell.run_id,
                    "experiment_slug": cell.experiment_slug,
                    "manifest_sha": manifest_sha,
                    "model": cell.model_litellm_id,
                    "task_slug": cell.task_slug,
                    "config": cell.config.model_dump(),
                    "seed": cell.seed,
                    "initial_input": initial_input,
                    "stages": [name for name, _ in stages],
                    "response_text": result.response_text,
                    "raw_response": result.raw_response,
                    "latency_ms": result.latency_ms,
                },
            )
        except Exception as exc:
            log.warning("trace_upload_failed", run_id=cell.run_id, error=str(exc))

    _insert_run(cell=cell, result=result, manifest_sha=manifest_sha, trace_path=trace_path)
    _persist_composition_attribution(cell=cell, pr=pr)

    # 2b.8 (F-030 gate #3): emit per-stage token metrics into the cell's MLflow
    # run (the same MlflowMirror handle _insert_run's mirror uses). Best-effort,
    # after the canonical Postgres write — never blocks the cell.
    cell_tok = _build_cell_stage_tokens([name for name, _ in stages], pr)
    if cell_tok is not None:
        _emit_stage_metrics_to_mlflow(cell=cell, cell_tok=cell_tok)
    return result


def _apply_rubric_inline_to_cell(*, cell: Cell, result: CellResult) -> None:
    """Run the EXP-030 v4 rubric stack against ``result`` and attach the
    ``rubric_scores`` block to ``result.raw_response``, then persist into
    ``eval_results`` (best-effort).

    Split out of :func:`_execute_composition_cell` so the seam is testable:
    swap the implementation via ``monkeypatch.setattr`` without rebuilding the
    full cell-execution scaffolding. Lazy-imports
    :mod:`lab.sweep.runner.judge_apply_inline` so a cell that never opts in
    doesn't pay the import cost (which pulls litellm via
    ``lab.eval.judge.make_judge``).

    Catches catastrophic failures (registry/import) so the inline apply
    cannot crash the cell — per-judge errors are already caught inside
    :func:`apply_rubric_inline`.
    """
    from lab.sweep.runner.judge_apply_inline import (
        DEFAULT_JUDGE_MODEL,
        _persist_rubric_eval_results,
        apply_rubric_inline,
    )

    judge_model = str(cell.config.extra.get("judge_apply_inline_model") or DEFAULT_JUDGE_MODEL)
    try:
        rubric_scores = apply_rubric_inline(cell=cell, cell_result=result, judge_model=judge_model)
    except Exception as exc:
        log.warning("judge_apply_inline_failed", run_id=cell.run_id, error=str(exc))
        rubric_scores = {
            "_error": {
                "score": None,
                "passed": None,
                "skipped": False,
                "skip_reason": None,
                "reasoning": None,
                "error": f"{type(exc).__name__}: {exc}",
            }
        }
    if result.raw_response is None:
        result.raw_response = {}
    result.raw_response["rubric_scores"] = rubric_scores
    _persist_rubric_eval_results(run_id=cell.run_id, rubric_scores=rubric_scores)


def _is_composition_cell(cell_config: Any) -> bool:
    """Return True iff this cell uses the composition_pipeline scaffold.

    ``cell_config`` is the :class:`RunConfig` from the SweepConfig YAML;
    duck-typed so test fixtures can pass a SimpleNamespace.
    """
    return getattr(cell_config, "scaffold", None) == "composition_pipeline"


__all__ = [
    "STAGE_REGISTRY",
    "STAGE_TO_BODY",
    "IncompatibleCompositionError",
    "Stage",
    "StageFactory",
    "UnknownStageError",
    "_apply_rubric_inline_to_cell",
    "_augment_producer_keys",
    "_build_cell_stage_tokens",
    "_build_cost_block",
    "_build_stages",
    "_emit_stage_metrics_to_mlflow",
    "_execute_composition_cell",
    "_is_composition_cell",
    "_pipeline_result_to_cell_result",
]
