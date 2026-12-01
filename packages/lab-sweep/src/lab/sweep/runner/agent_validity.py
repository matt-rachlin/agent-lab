"""Agent + composition eval-validity gate (Stage 0b #8, spec D1).

The single-turn and BFCL paths already have validity gates
(``_advance_single_turn_validity`` / ``_advance_bfcl_validity`` in
:mod:`lab.sweep.runner.persistence`). This module is the third and richest
member of that family: the gate for the **agent** path
(:func:`lab.sweep.runner.agent_cell._execute_agent_cell`, an Inspect
trajectory) and the **composition** path
(:func:`lab.sweep.runner.composition_cell._execute_composition_cell`, a
multi-stage pipeline).

The agent path differs from single-turn in three ways that this gate is built
around (see the D1 contract in
``docs/protocols/research-agent-stage0.md``):

1. **The trajectory is the artefact** — the evidence is a sequence of turns /
   stages with tool calls, not a single completion. Emission is "did the
   harness actually run and produce output", separated from correctness.
2. **Judged predicates are common** — many agent suites are graded by an LLM
   judge. Judge scores are only admissible with a calibrated gold-agreement
   record (F-015). The gate can say *"blocked on judge-integrity"* — pending an
   authored gold set — rather than silently pass, and it says *N/A* for a
   mechanically-graded suite (the constraint suite).
3. **Contamination is declared at the suite level** — the gate accepts a
   held-out-split declaration (or a perturbation-probe result) rather than
   re-deriving it per cell.

The gate advances a run ``raw -> validity_passed`` only when **every** D1 clause
is ``satisfied`` or explicitly ``n/a`` (with a reason). A ``blocked`` clause
(e.g. judge calibration pending) or a ``failed`` clause (e.g. a silent
zero-emission run) holds the run at ``raw`` and is logged with the per-clause
breakdown. The per-clause outcome is persisted into ``trust_transitions``
evidence on advance, mirroring the two existing gates.

This module is pure (no DB, no MinIO): it computes a report from evidence that
the caller has already extracted. The DB-touching advance wrapper
``_advance_agent_validity`` lives next to its siblings in ``persistence.py``.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Literal

from lab.platform.trust import baseline_sanity, contamination_signal, judge_integrity

ClauseStatus = Literal["satisfied", "n/a", "blocked", "failed"]

#: Statuses that permit the run to advance to ``validity_passed``.
_OK_STATUSES: frozenset[ClauseStatus] = frozenset({"satisfied", "n/a"})

#: Inspect scorer names (and substrings) that mark a suite judge-graded. A cell
#: scored by any of these needs a calibrated gold-agreement record before its
#: score is admissible. ``faithfulness`` is a model-graded RAG scorer; anything
#: containing ``judge`` (``trajectory_judge``, ``llm_judge_quality``,
#: ``llm_judge_research_grounded``, ``rubric_judge``, ...) is a judge.
_JUDGE_SCORERS: frozenset[str] = frozenset({"faithfulness"})


def _looks_judged(primary_scorer: str | None, score_breakdown: dict[str, Any] | None) -> bool:
    """Infer whether the scoring path used an LLM judge from the scorer names."""
    names: list[str] = []
    if primary_scorer:
        names.append(primary_scorer)
    if score_breakdown:
        names.extend(str(k) for k in score_breakdown)
    for n in names:
        low = n.lower()
        if "judge" in low or low in _JUDGE_SCORERS:
            return True
    return False


def _opt_float(value: Any) -> float | None:
    """Coerce to float, or ``None`` when unparseable / missing."""
    if value is None:
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


@dataclass
class Clause:
    """One D1 validity clause outcome."""

    name: str
    status: ClauseStatus
    detail: str

    @property
    def ok(self) -> bool:
        """True iff this clause does not hold the run at ``raw``."""
        return self.status in _OK_STATUSES


@dataclass
class AgentValidityReport:
    """Decomposed validity verdict for one agent / composition cell."""

    clauses: list[Clause]
    emitted: bool
    correct: bool | None = None

    @property
    def passed(self) -> bool:
        """True iff every clause is ``satisfied`` or ``n/a``."""
        return all(c.ok for c in self.clauses)

    @property
    def blocked_on(self) -> list[str]:
        """Names of the clauses (``blocked`` / ``failed``) that hold the run."""
        return [c.name for c in self.clauses if not c.ok]

    def as_evidence(self) -> dict[str, Any]:
        """Serialise the per-clause outcome for ``trust_transitions`` evidence."""
        return {
            "gate": "agent_validity",
            "emitted": self.emitted,
            "correct": self.correct,
            "clauses": {c.name: {"status": c.status, "detail": c.detail} for c in self.clauses},
        }


@dataclass
class AgentTraceEvidence:
    """Normalised evidence pulled from an agent or composition cell trace.

    Both paths reduce to the same shape so the gate body is path-agnostic:

    - ``executed_steps`` — agent turns, or pipeline stages that ran.
    - ``tool_calls`` — total tool invocations across the trajectory.
    - ``terminated_reason`` — agent stop reason (or the failing stage name for
      composition), used for telemetry / template-parse checks.
    - ``error`` — the cell-level error string, if any.
    - ``emitted_output`` — the model produced a final output / non-empty
      trajectory (emission, separated from correctness).
    - ``tools_declared`` — the task declared tools (a fail-loud precondition).
    """

    path: Literal["agent", "composition"]
    executed_steps: int
    tool_calls: int
    terminated_reason: str | None
    error: str | None
    emitted_output: bool
    tools_declared: bool


@dataclass
class SuiteValidityDeclaration:
    """Suite-level validity declarations (sourced from the sweep config).

    These are the parts of the contract that are not derivable from a single
    trajectory: whether the suite is judge-graded and calibrated, whether it
    uses a held-out split, its construct-validity note, and any baseline range.
    All optional — an absent declaration produces an ``n/a`` clause (with a
    reason) rather than a false pass, except for judge-integrity on a
    judge-graded suite, which ``block``s until a gold-agreement record exists.
    """

    suite: str
    judged: bool | None = None
    judge_gold_agreement: float | None = None
    held_out: bool | None = None
    construct_note: str | None = None
    baseline_range: tuple[float | None, float | None] | None = None
    contamination_probe: tuple[float, float] | None = None
    contamination_max_drop: float = 0.15
    min_judge_agreement: float = 0.8


def build_agent_evidence(
    raw_response: dict[str, Any] | None, *, task_payload: dict[str, Any] | None
) -> AgentTraceEvidence | None:
    """Extract :class:`AgentTraceEvidence` from a cell's ``raw_response``.

    Returns ``None`` when ``raw_response`` is neither an agent trajectory
    (``{"lab_agent": ...}``) nor a composition pipeline (``{"pipeline": ...}``)
    — the marker that makes the gate **inert** for the single-turn / BFCL paths.
    """
    raw = raw_response or {}
    tools_declared = bool((task_payload or {}).get("tools"))

    if "lab_agent" in raw:
        la = raw.get("lab_agent") or {}
        turns = la.get("turns") or []
        steps = _as_int(
            la.get("actual_turns"), default=len(turns) if isinstance(turns, list) else 0
        )
        tool_calls = _as_int(la.get("tool_call_count"), default=0)
        emitted = steps >= 1 or bool(la.get("final_output"))
        return AgentTraceEvidence(
            path="agent",
            executed_steps=steps,
            tool_calls=tool_calls,
            terminated_reason=(
                str(la["terminated_reason"]) if la.get("terminated_reason") else None
            ),
            error=(str(la["error"]) if la.get("error") else None),
            emitted_output=emitted,
            tools_declared=tools_declared,
        )

    if "pipeline" in raw:
        pl = raw.get("pipeline") or {}
        outs = pl.get("stage_outputs") or []
        steps = len(outs) if isinstance(outs, list) else 0
        tool_calls = 0
        if isinstance(outs, list):
            for o in outs:
                if isinstance(o, dict) and isinstance(o.get("tool_calls"), int):
                    tool_calls += o["tool_calls"]
        emitted = bool(pl.get("final_output")) or steps >= 1
        err_stage = pl.get("error_stage_name")
        return AgentTraceEvidence(
            path="composition",
            executed_steps=steps,
            tool_calls=tool_calls,
            terminated_reason=(str(err_stage) if err_stage else None),
            error=(str(pl["error"]) if pl.get("error") else None),
            emitted_output=emitted,
            tools_declared=tools_declared,
        )

    return None


def _as_int(value: Any, *, default: int) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def build_suite_declaration(
    *, suite: str, extra: dict[str, Any] | None
) -> SuiteValidityDeclaration:
    """Build a :class:`SuiteValidityDeclaration` from ``config.extra`` knobs.

    Recognised keys (all optional; absent -> ``None`` / default):

    - ``validity_judged`` (bool) — force judge-graded classification.
    - ``validity_judge_gold_agreement`` (float) — judge<->gold agreement.
    - ``validity_min_judge_agreement`` (float) — calibration floor (default 0.8).
    - ``validity_held_out`` (bool) — the suite uses a held-out split.
    - ``validity_construct_note`` (str) — what the metric actually measures.
    - ``validity_baseline_range`` ([lo, hi]) — expected aggregate range.
    - ``validity_contamination`` ({acc_original, acc_perturbed, max_drop}) — a
      perturbation-probe result.
    """
    ex = extra or {}

    baseline_range: tuple[float | None, float | None] | None = None
    br = ex.get("validity_baseline_range")
    if isinstance(br, (list, tuple)) and len(br) == 2:
        baseline_range = (_opt_float(br[0]), _opt_float(br[1]))

    probe: tuple[float, float] | None = None
    max_drop = 0.15
    cp = ex.get("validity_contamination")
    if isinstance(cp, dict) and "acc_original" in cp and "acc_perturbed" in cp:
        orig = _opt_float(cp.get("acc_original"))
        pert = _opt_float(cp.get("acc_perturbed"))
        if orig is not None and pert is not None:
            probe = (orig, pert)
            max_drop = _opt_float(cp.get("max_drop")) or 0.15

    judged_raw = ex.get("validity_judged")
    judged = bool(judged_raw) if isinstance(judged_raw, bool) else None

    held_raw = ex.get("validity_held_out")
    held_out = bool(held_raw) if isinstance(held_raw, bool) else None

    note = ex.get("validity_construct_note")
    construct_note = str(note) if isinstance(note, str) and note.strip() else None

    return SuiteValidityDeclaration(
        suite=suite,
        judged=judged,
        judge_gold_agreement=_opt_float(ex.get("validity_judge_gold_agreement")),
        held_out=held_out,
        construct_note=construct_note,
        baseline_range=baseline_range,
        contamination_probe=probe,
        contamination_max_drop=max_drop,
        min_judge_agreement=_opt_float(ex.get("validity_min_judge_agreement")) or 0.8,
    )


# Terminated-reason / error substrings that indicate a chat-template or
# tokenizer round-trip failure (the response could not be parsed).
_TEMPLATE_FAIL_MARKERS: tuple[str, ...] = ("template", "tokenizer", "parse_error", "unparseable")


def _template_failed(error: str | None, terminated_reason: str | None) -> bool:
    hay = f"{error or ''} {terminated_reason or ''}".lower()
    return any(m in hay for m in _TEMPLATE_FAIL_MARKERS)


def agent_validity(
    *,
    evidence: AgentTraceEvidence,
    declaration: SuiteValidityDeclaration,
    request_sampling: dict[str, Any] | None,
    score: float | None = None,
    primary_scorer: str | None = None,
    score_breakdown: dict[str, Any] | None = None,
    is_done: bool = True,
) -> AgentValidityReport:
    """Compute the D1 validity report for one agent / composition cell.

    Nine clauses, one per D1 bullet. A clause is ``satisfied`` (met), ``n/a``
    (not applicable, with a reason — still permits advance), ``blocked``
    (required but pending, e.g. an unauthored judge gold set — holds the run),
    or ``failed`` (a real measurement violation — holds the run).
    """
    clauses: list[Clause] = []
    suite = declaration.suite

    # emitted / correct are computed once; reused by the emission clause and
    # exposed on the report so downstream can decompose format vs capability.
    emitted = evidence.emitted_output
    correct: bool | None = (score > 0) if score is not None else None

    # 1. Request fidelity — sampling params must be recorded in the trace.
    rs = request_sampling or {}
    if "temperature" not in rs or "max_tokens" not in rs:
        clauses.append(
            Clause(
                "request_fidelity",
                "failed",
                "sampling params (temperature/max_tokens) not recorded in trace",
            )
        )
    else:
        clauses.append(
            Clause(
                "request_fidelity",
                "satisfied",
                f"sampling recorded: temperature={rs.get('temperature')}, "
                f"top_p={rs.get('top_p')}, max_tokens={rs.get('max_tokens')}",
            )
        )

    # 2. Preconditions, fail-loud — a tool-using task must actually have run.
    if evidence.tools_declared:
        if evidence.executed_steps < 1 and evidence.error is None:
            clauses.append(
                Clause(
                    "preconditions",
                    "failed",
                    "tool-using task but trajectory shows 0 executed steps and no "
                    "error (silent no-op would score a false 0)",
                )
            )
        else:
            clauses.append(
                Clause(
                    "preconditions",
                    "satisfied",
                    f"tool-using task executed {evidence.executed_steps} step(s), "
                    f"{evidence.tool_calls} tool call(s)",
                )
            )
    else:
        clauses.append(
            Clause("preconditions", "n/a", "no tools declared for task; tool precondition N/A")
        )

    # 3. Emission / correctness decomposition.
    if is_done and not emitted:
        clauses.append(
            Clause(
                "emission_correctness",
                "failed",
                "'done' run produced no trajectory output — a decode/format miss "
                "would be misread as a capability 0",
            )
        )
    else:
        clauses.append(
            Clause(
                "emission_correctness",
                "satisfied",
                f"emission separated from correctness (emitted={emitted}, correct={correct})",
            )
        )

    # 4. Contamination check (suite-level held-out declaration or a probe).
    if declaration.contamination_probe is not None:
        orig, pert = declaration.contamination_probe
        sig = contamination_signal(orig, pert, max_drop=declaration.contamination_max_drop)
        if sig:
            clauses.append(Clause("contamination", "blocked", sig[0]))
        else:
            clauses.append(
                Clause(
                    "contamination",
                    "satisfied",
                    f"perturbation probe: no significant drop ({orig:.2f} -> {pert:.2f})",
                )
            )
    elif declaration.held_out is True:
        clauses.append(Clause("contamination", "satisfied", "suite declares a held-out eval split"))
    elif declaration.held_out is False:
        clauses.append(
            Clause(
                "contamination",
                "blocked",
                f"suite '{suite}' declares eval overlaps the training mix and no "
                "perturbation probe is wired (see contamination-check protocol)",
            )
        )
    else:
        clauses.append(
            Clause(
                "contamination",
                "n/a",
                f"no held-out declaration or perturbation probe for suite '{suite}'; "
                "contamination-check runs at the campaign/aggregate level",
            )
        )

    # 5. Judge integrity (only for judge-graded suites).
    judged = declaration.judged
    if judged is None:
        judged = _looks_judged(primary_scorer, score_breakdown)
    if not judged:
        clauses.append(
            Clause(
                "judge_integrity",
                "n/a",
                "mechanically-graded suite; no LLM judge in the scoring path",
            )
        )
    else:
        agr = declaration.judge_gold_agreement
        sig = judge_integrity(agr, min_agreement=declaration.min_judge_agreement)
        if not sig:
            clauses.append(
                Clause(
                    "judge_integrity",
                    "satisfied",
                    f"judge calibrated: gold agreement {agr:.2f} >= "
                    f"floor {declaration.min_judge_agreement:.2f}",
                )
            )
        elif agr is None:
            clauses.append(
                Clause(
                    "judge_integrity",
                    "blocked",
                    f"no gold-agreement record for the judge on suite '{suite}' "
                    "(gold set not yet authored) — judged score not admissible (F-015)",
                )
            )
        else:
            clauses.append(Clause("judge_integrity", "failed", sig[0]))

    # 6. Template / tokenizer round-trip.
    if _template_failed(evidence.error, evidence.terminated_reason):
        clauses.append(
            Clause(
                "template_roundtrip",
                "failed",
                "response failed to parse (chat template / stop tokens likely "
                f"dropped): reason={evidence.terminated_reason!r}",
            )
        )
    elif evidence.executed_steps >= 1 or emitted:
        clauses.append(
            Clause(
                "template_roundtrip",
                "satisfied",
                f"model produced {evidence.executed_steps} parsed step(s); "
                "chat template round-tripped",
            )
        )
    else:
        clauses.append(
            Clause(
                "template_roundtrip",
                "n/a",
                "no executed steps to assert template round-trip (error path)",
            )
        )

    # 7. Baseline sanity (aggregate-level; per-cell only if a range is declared).
    if declaration.baseline_range is not None and score is not None:
        lo, hi = declaration.baseline_range
        sig = baseline_sanity(score, lo, hi)
        if sig:
            clauses.append(Clause("baseline_sanity", "blocked", sig[0]))
        else:
            clauses.append(
                Clause(
                    "baseline_sanity",
                    "satisfied",
                    f"score {score:.3f} within expected [{lo}, {hi}]",
                )
            )
    else:
        clauses.append(
            Clause(
                "baseline_sanity",
                "n/a",
                f"no per-suite baseline range configured for '{suite}' (aggregate check)",
            )
        )

    # 8. Telemetry integrity — diagnostic fields must not contradict each other.
    issues: list[str] = []
    if is_done and evidence.error:
        issues.append("status 'done' but error field is populated")
    if evidence.tool_calls < 0:
        issues.append("negative tool_call_count")
    if evidence.executed_steps < 0:
        issues.append("negative executed_steps")
    if issues:
        clauses.append(Clause("telemetry_integrity", "failed", "; ".join(issues)))
    else:
        clauses.append(
            Clause(
                "telemetry_integrity",
                "satisfied",
                f"diagnostics consistent (steps={evidence.executed_steps}, "
                f"tool_calls={evidence.tool_calls}, reason={evidence.terminated_reason!r})",
            )
        )

    # 9. Construct-validity note.
    if declaration.construct_note:
        clauses.append(
            Clause("construct_validity", "satisfied", f"construct: {declaration.construct_note}")
        )
    else:
        clauses.append(
            Clause(
                "construct_validity",
                "n/a",
                f"construct-validity note not authored for suite '{suite}'; "
                "metric meaning undocumented (flagged, does not block)",
            )
        )

    return AgentValidityReport(clauses=clauses, emitted=emitted, correct=correct)


__all__ = [
    "AgentTraceEvidence",
    "AgentValidityReport",
    "Clause",
    "ClauseStatus",
    "SuiteValidityDeclaration",
    "agent_validity",
    "build_agent_evidence",
    "build_suite_declaration",
]
