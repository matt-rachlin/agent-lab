"""Stage 0b #8 (spec D1) — agent + composition eval-validity gate.

Covers the pure clause logic in
:mod:`lab.sweep.runner.agent_validity` and the DB-touching advance wrapper
:func:`lab.sweep.runner.persistence._advance_agent_validity` (with
``record_transition`` and the score loader monkeypatched — no live DB).
"""

from __future__ import annotations

from typing import Any

import pytest

from lab.sweep.config import RunConfig
from lab.sweep.runner import persistence as P
from lab.sweep.runner.agent_validity import (
    AgentTraceEvidence,
    SuiteValidityDeclaration,
    agent_validity,
    build_agent_evidence,
    build_suite_declaration,
)
from lab.sweep.runner.schedule import Cell, CellResult

# --------------------------------------------------------------------------
# helpers
# --------------------------------------------------------------------------

_SAMPLING = {"temperature": 0.0, "top_p": 1.0, "max_tokens": 512}


def _agent_evidence(**kw: Any) -> AgentTraceEvidence:
    base: dict[str, Any] = {
        "path": "agent",
        "executed_steps": 3,
        "tool_calls": 2,
        "terminated_reason": "stop",
        "error": None,
        "emitted_output": True,
        "tools_declared": True,
    }
    base.update(kw)
    return AgentTraceEvidence(**base)


def _decl(**kw: Any) -> SuiteValidityDeclaration:
    base: dict[str, Any] = {"suite": "constraint", "construct_note": "constraint adherence"}
    base.update(kw)
    return SuiteValidityDeclaration(**base)


def _clause(rep: Any, name: str) -> Any:
    return next(c for c in rep.clauses if c.name == name)


# --------------------------------------------------------------------------
# happy path: mechanically-graded suite advances
# --------------------------------------------------------------------------


def test_mechanical_suite_passes_all_clauses() -> None:
    rep = agent_validity(
        evidence=_agent_evidence(),
        declaration=_decl(held_out=True),
        request_sampling=_SAMPLING,
        score=1.0,
        primary_scorer="end_state",
        score_breakdown={"end_state": 1.0, "budget_respected": 1.0},
    )
    assert rep.passed, rep.blocked_on
    assert rep.emitted is True
    assert rep.correct is True
    # judge-integrity is N/A for a mechanically-graded suite (no judge scorer).
    assert _clause(rep, "judge_integrity").status == "n/a"
    assert _clause(rep, "contamination").status == "satisfied"
    assert len(rep.clauses) == 9


# --------------------------------------------------------------------------
# clause 1 — request fidelity
# --------------------------------------------------------------------------


def test_missing_sampling_params_fails_request_fidelity() -> None:
    rep = agent_validity(
        evidence=_agent_evidence(),
        declaration=_decl(held_out=True),
        request_sampling={"temperature": 0.0},  # no max_tokens
        score=1.0,
        primary_scorer="end_state",
    )
    assert not rep.passed
    assert _clause(rep, "request_fidelity").status == "failed"
    assert "request_fidelity" in rep.blocked_on


# --------------------------------------------------------------------------
# clause 2 — preconditions, fail-loud
# --------------------------------------------------------------------------


def test_tool_task_with_zero_steps_and_no_error_fails_precondition() -> None:
    rep = agent_validity(
        evidence=_agent_evidence(executed_steps=0, tool_calls=0, error=None, emitted_output=False),
        declaration=_decl(held_out=True),
        request_sampling=_SAMPLING,
        score=0.0,
    )
    assert not rep.passed
    assert _clause(rep, "preconditions").status == "failed"


def test_no_tools_declared_marks_precondition_na() -> None:
    rep = agent_validity(
        evidence=_agent_evidence(tools_declared=False),
        declaration=_decl(held_out=True),
        request_sampling=_SAMPLING,
        score=1.0,
    )
    assert _clause(rep, "preconditions").status == "n/a"
    assert rep.passed


# --------------------------------------------------------------------------
# clause 3 — emission / correctness decomposition
# --------------------------------------------------------------------------


def test_done_run_with_no_emission_fails() -> None:
    rep = agent_validity(
        evidence=_agent_evidence(executed_steps=0, emitted_output=False, tools_declared=False),
        declaration=_decl(held_out=True),
        request_sampling=_SAMPLING,
        score=0.0,
        is_done=True,
    )
    assert _clause(rep, "emission_correctness").status == "failed"
    assert rep.emitted is False


def test_emission_and_correctness_are_separated() -> None:
    # Emitted a trajectory but scored 0 — that is a capability miss, NOT an
    # emission failure; the emission clause still passes.
    rep = agent_validity(
        evidence=_agent_evidence(),
        declaration=_decl(held_out=True),
        request_sampling=_SAMPLING,
        score=0.0,
    )
    assert _clause(rep, "emission_correctness").status == "satisfied"
    assert rep.emitted is True
    assert rep.correct is False


# --------------------------------------------------------------------------
# clause 4 — contamination
# --------------------------------------------------------------------------


def test_contamination_held_out_declared_satisfies() -> None:
    rep = agent_validity(
        evidence=_agent_evidence(),
        declaration=_decl(held_out=True),
        request_sampling=_SAMPLING,
        score=1.0,
    )
    assert _clause(rep, "contamination").status == "satisfied"


def test_contamination_overlap_declared_blocks() -> None:
    rep = agent_validity(
        evidence=_agent_evidence(),
        declaration=_decl(held_out=False),
        request_sampling=_SAMPLING,
        score=1.0,
    )
    assert _clause(rep, "contamination").status == "blocked"
    assert not rep.passed


def test_contamination_probe_large_drop_blocks() -> None:
    rep = agent_validity(
        evidence=_agent_evidence(),
        declaration=_decl(contamination_probe=(0.9, 0.5)),
        request_sampling=_SAMPLING,
        score=1.0,
    )
    assert _clause(rep, "contamination").status == "blocked"


def test_contamination_undeclared_is_na() -> None:
    rep = agent_validity(
        evidence=_agent_evidence(),
        declaration=_decl(),  # no held_out, no probe
        request_sampling=_SAMPLING,
        score=1.0,
    )
    assert _clause(rep, "contamination").status == "n/a"
    assert rep.passed


# --------------------------------------------------------------------------
# clause 5 — judge integrity (the EXP-030-line blocker)
# --------------------------------------------------------------------------


def test_judged_suite_without_gold_agreement_blocks() -> None:
    rep = agent_validity(
        evidence=_agent_evidence(),
        declaration=_decl(suite="research-agent", held_out=True, judged=True),
        request_sampling=_SAMPLING,
        score=0.8,
        primary_scorer="trajectory_judge",
    )
    assert _clause(rep, "judge_integrity").status == "blocked"
    assert "judge_integrity" in rep.blocked_on
    assert not rep.passed


def test_judged_suite_inferred_from_scorer_name_blocks() -> None:
    # No explicit `judged` flag — inferred from a judge scorer in the breakdown.
    rep = agent_validity(
        evidence=_agent_evidence(),
        declaration=_decl(suite="research-agent", held_out=True),
        request_sampling=_SAMPLING,
        score=0.8,
        primary_scorer="llm_judge_quality",
        score_breakdown={"llm_judge_quality": 0.8},
    )
    assert _clause(rep, "judge_integrity").status == "blocked"


def test_judged_suite_with_calibration_satisfies() -> None:
    rep = agent_validity(
        evidence=_agent_evidence(),
        declaration=_decl(
            suite="research-agent", held_out=True, judged=True, judge_gold_agreement=0.92
        ),
        request_sampling=_SAMPLING,
        score=0.8,
        primary_scorer="trajectory_judge",
    )
    assert _clause(rep, "judge_integrity").status == "satisfied"
    assert rep.passed


def test_judge_below_floor_fails() -> None:
    rep = agent_validity(
        evidence=_agent_evidence(),
        declaration=_decl(
            suite="research-agent", held_out=True, judged=True, judge_gold_agreement=0.55
        ),
        request_sampling=_SAMPLING,
        score=0.8,
        primary_scorer="trajectory_judge",
    )
    assert _clause(rep, "judge_integrity").status == "failed"


# --------------------------------------------------------------------------
# clause 6 — template / tokenizer round-trip
# --------------------------------------------------------------------------


def test_template_parse_failure_fails() -> None:
    rep = agent_validity(
        evidence=_agent_evidence(
            error="chat template parse_error", terminated_reason="parse_error"
        ),
        declaration=_decl(held_out=True),
        request_sampling=_SAMPLING,
        score=0.0,
    )
    assert _clause(rep, "template_roundtrip").status == "failed"


# --------------------------------------------------------------------------
# clause 7 — baseline sanity
# --------------------------------------------------------------------------


def test_baseline_out_of_range_blocks() -> None:
    rep = agent_validity(
        evidence=_agent_evidence(),
        declaration=_decl(held_out=True, baseline_range=(0.2, 0.6)),
        request_sampling=_SAMPLING,
        score=0.95,
    )
    assert _clause(rep, "baseline_sanity").status == "blocked"


def test_baseline_within_range_satisfies() -> None:
    rep = agent_validity(
        evidence=_agent_evidence(),
        declaration=_decl(held_out=True, baseline_range=(0.2, 0.6)),
        request_sampling=_SAMPLING,
        score=0.45,
    )
    assert _clause(rep, "baseline_sanity").status == "satisfied"


# --------------------------------------------------------------------------
# clause 8 — telemetry integrity (F-017 "unclear" analogue)
# --------------------------------------------------------------------------


def test_done_but_error_populated_fails_telemetry() -> None:
    rep = agent_validity(
        evidence=_agent_evidence(error="boom"),
        declaration=_decl(held_out=True),
        request_sampling=_SAMPLING,
        score=1.0,
        is_done=True,
    )
    assert _clause(rep, "telemetry_integrity").status == "failed"


# --------------------------------------------------------------------------
# clause 9 — construct validity
# --------------------------------------------------------------------------


def test_construct_note_absent_is_na_and_does_not_block() -> None:
    rep = agent_validity(
        evidence=_agent_evidence(),
        declaration=SuiteValidityDeclaration(suite="constraint", held_out=True),
        request_sampling=_SAMPLING,
        score=1.0,
    )
    assert _clause(rep, "construct_validity").status == "n/a"
    assert rep.passed  # N/A never blocks


# --------------------------------------------------------------------------
# evidence extraction
# --------------------------------------------------------------------------


def test_build_agent_evidence_from_lab_agent_trace() -> None:
    ev = build_agent_evidence(
        {
            "trajectory_key": "s3://lab/runs/x/trace.jsonl",
            "lab_agent": {
                "turns": [{"tool_calls": 1}, {"tool_calls": 0}],
                "actual_turns": 2,
                "tool_call_count": 1,
                "terminated_reason": "stop",
                "error": None,
            },
        },
        task_payload={"suite": "agent", "tools": [{"name": "shell"}]},
    )
    assert ev is not None
    assert ev.path == "agent"
    assert ev.executed_steps == 2
    assert ev.tool_calls == 1
    assert ev.tools_declared is True
    assert ev.emitted_output is True


def test_build_agent_evidence_from_pipeline_trace() -> None:
    ev = build_agent_evidence(
        {
            "pipeline": {
                "stage_outputs": [{"answer": "a", "tool_calls": 3}, {"verified_answer": "a"}],
                "final_output": {"verified_answer": "a"},
            }
        },
        task_payload={"suite": "composition"},
    )
    assert ev is not None
    assert ev.path == "composition"
    assert ev.executed_steps == 2
    assert ev.tool_calls == 3
    assert ev.emitted_output is True


def test_build_agent_evidence_inert_for_single_turn() -> None:
    # A single-turn raw_response (litellm choices) is neither lab_agent nor
    # pipeline — the gate must be inert (returns None).
    assert (
        build_agent_evidence({"choices": [{"message": {"content": "hi"}}]}, task_payload={}) is None
    )
    assert build_agent_evidence(None, task_payload=None) is None


def test_build_suite_declaration_reads_extra_keys() -> None:
    decl = build_suite_declaration(
        suite="research-agent",
        extra={
            "validity_judged": True,
            "validity_judge_gold_agreement": 0.9,
            "validity_held_out": True,
            "validity_construct_note": "grounded citation quality",
            "validity_baseline_range": [0.3, 0.7],
            "validity_contamination": {"acc_original": 0.9, "acc_perturbed": 0.85},
        },
    )
    assert decl.judged is True
    assert decl.judge_gold_agreement == 0.9
    assert decl.held_out is True
    assert decl.construct_note == "grounded citation quality"
    assert decl.baseline_range == (0.3, 0.7)
    assert decl.contamination_probe == (0.9, 0.85)


# --------------------------------------------------------------------------
# _advance_agent_validity — DB-touching wrapper (record_transition mocked)
# --------------------------------------------------------------------------


def _cell(**extra: Any) -> Cell:
    return Cell(
        run_id="run-1",
        experiment_id=1,
        experiment_slug="exp-test",
        model_id=1,
        model_litellm_id="m",
        model_backend="local",
        task_id=1,
        task_slug="t",
        task_payload={"suite": "constraint", "tools": [{"name": "shell"}]},
        config=RunConfig(name="c", extra=extra),
        config_hash="h",
        seed=0,
    )


def _agent_result(status: str = "done") -> CellResult:
    return CellResult(
        run_id="run-1",
        status=status,
        tokens_in=10,
        tokens_out=10,
        latency_ms=100,
        cost_usd=None,
        error=None,
        response_text=None,
        raw_response={
            "trajectory_key": "s3://x",
            "lab_agent": {
                "turns": [{"tool_calls": 1}],
                "actual_turns": 1,
                "tool_call_count": 1,
                "terminated_reason": "stop",
                "error": None,
            },
        },
    )


def test_advance_agent_validity_records_transition_on_pass(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[dict[str, Any]] = []

    def fake_record(run_id: str, to_level: str, **kw: Any) -> str:
        calls.append({"run_id": run_id, "to_level": to_level, **kw})
        return "hash"

    monkeypatch.setattr("lab.platform.trust.record_transition", fake_record)
    monkeypatch.setattr(
        P, "_load_agent_scores", lambda _rid: (1.0, "end_state", {"end_state": 1.0})
    )

    cell = _cell(validity_held_out=True, validity_construct_note="constraint adherence")
    P._advance_agent_validity(cell=cell, config=cell.config, result=_agent_result())

    assert len(calls) == 1
    assert calls[0]["to_level"] == "validity_passed"
    assert calls[0]["actor"] == "system:agent_gate"
    ev = calls[0]["evidence"]
    assert ev["gate"] == "agent_validity"
    assert ev["clauses"]["judge_integrity"]["status"] == "n/a"


def test_advance_agent_validity_holds_when_judge_pending(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[Any] = []
    monkeypatch.setattr(
        "lab.platform.trust.record_transition",
        lambda *a, **k: calls.append((a, k)),
    )
    # Judge-graded suite, no gold agreement -> blocked -> no transition recorded.
    monkeypatch.setattr(
        P, "_load_agent_scores", lambda _rid: (0.8, "trajectory_judge", {"trajectory_judge": 0.8})
    )

    cell = _cell(validity_held_out=True, validity_construct_note="quality")
    P._advance_agent_validity(cell=cell, config=cell.config, result=_agent_result())
    assert calls == []


def test_advance_agent_validity_inert_for_non_agent_trace(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[Any] = []
    monkeypatch.setattr(
        "lab.platform.trust.record_transition", lambda *a, **k: calls.append((a, k))
    )
    # If the loader were reached it would hit the DB; make it explode so we
    # prove the inert early-return happens BEFORE any score load.
    monkeypatch.setattr(
        P, "_load_agent_scores", lambda _rid: (_ for _ in ()).throw(AssertionError("reached"))
    )
    cell = _cell()
    st_result = CellResult(
        run_id="run-1",
        status="done",
        tokens_in=1,
        tokens_out=1,
        latency_ms=1,
        cost_usd=None,
        error=None,
        response_text="hi",
        raw_response={"choices": [{"message": {"content": "hi"}}]},
    )
    P._advance_agent_validity(cell=cell, config=cell.config, result=st_result)
    assert calls == []


def test_advance_agent_validity_inert_for_error_cell(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[Any] = []
    monkeypatch.setattr(
        "lab.platform.trust.record_transition", lambda *a, **k: calls.append((a, k))
    )
    monkeypatch.setattr(P, "_load_agent_scores", lambda _rid: (None, None, {}))
    cell = _cell(validity_held_out=True)
    P._advance_agent_validity(cell=cell, config=cell.config, result=_agent_result(status="error"))
    assert calls == []
