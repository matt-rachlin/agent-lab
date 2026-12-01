"""Dry tests for the ADR-070 Seam B router arm in the EXP-072 driver.

These exercise ``run_router_cell`` + ``_trace_cell`` with FAKE arm runners (no
model, no container, no git workspace) — the point is to prove the router
decides per task, runs the chosen arm's code path, and that every cell's
``RouterVerdict.to_log()`` lands in the trace-row shape ExpRun records. The real
arm code paths (``run_single_arm`` / ``run_multi_arm``) are covered by the
EXP-072 dispatch, not here.
"""

from __future__ import annotations

import scripts.exp072_orchestrator_integration as e

# The category the experiment config escalates on; the fixture task uses it.
_ESCALATE_CAT = "invariant"


def _task(slug: str = "integ-invariant-merge-order") -> e.TaskSpec:
    """A real TaskSpec with 4 interdependent files in the escalation category."""
    return e.TaskSpec(
        slug=slug,
        category=_ESCALATE_CAT,
        difficulty="hard",
        input="Make the coupled invariant hold across every file.",
        system=None,
        workspace_files={"a.py": "", "b.py": "", "c.py": "", "d.py": ""},
        predicate={"type": "integration_pytest", "workspace_paths": ["a.py"]},
        max_turns=16,
        tool_budget=20,
    )


def _fake_runner(arm: str, marker_passed: bool) -> object:
    """A runner that records its calls and returns a canned CellResult for `arm`."""

    calls: list[tuple[str, int]] = []

    def _run(spec: e.TaskSpec, seed: int) -> e.CellResult:
        calls.append((spec.slug, seed))
        return e.CellResult(
            task_slug=spec.slug,
            arm=arm,
            seed=seed,
            passed=marker_passed,
            status="done",
            tokens_out=100,
        )

    _run.calls = calls  # type: ignore[attr-defined]
    return _run


# --------------------------------------------------------------------------
# Default (deployed) config: router picks single for every task.
# --------------------------------------------------------------------------
def test_router_default_config_selects_single_and_logs_verdict() -> None:
    single = _fake_runner(e.ARM_SINGLE, marker_passed=True)
    multi = _fake_runner(e.ARM_MULTI, marker_passed=False)
    cell, router_log = e.run_router_cell(
        _task(),
        seed=3,
        router_config=None,  # deployed DEFAULT-SINGLE
        prior_pass_rate=0.0,  # floor baseline — still single by doctrine
        token_budget=24_000,
        single_runner=single,  # type: ignore[arg-type]
        multi_runner=multi,  # type: ignore[arg-type]
    )
    assert cell.arm == e.ARM_SINGLE
    assert single.calls == [("integ-invariant-merge-order", 3)]  # type: ignore[attr-defined]
    assert multi.calls == []  # type: ignore[attr-defined]
    # The verdict.to_log() projection landed in the router_log.
    assert router_log["router_decision"] == "single"
    assert router_log["router_selected_arm"] == "single_arm"
    assert router_log["sig_coupling_category"] == _ESCALATE_CAT


# --------------------------------------------------------------------------
# Experiment config: router can select multi (the in-EXP branch).
# --------------------------------------------------------------------------
def test_router_experiment_config_selects_multi_for_forced_category() -> None:
    exp_cfg = e.build_experiment_router_config(
        escalate_category=_ESCALATE_CAT,
        escalate_below_pass_rate=0.5,
        min_file_count=3,
    )
    single = _fake_runner(e.ARM_SINGLE, marker_passed=False)
    multi = _fake_runner(e.ARM_MULTI, marker_passed=True)
    cell, router_log = e.run_router_cell(
        _task(),
        seed=1,
        router_config=exp_cfg,
        prior_pass_rate=0.417,  # measured weak baseline <= 0.5 → escalate
        token_budget=24_000,
        single_runner=single,  # type: ignore[arg-type]
        multi_runner=multi,  # type: ignore[arg-type]
    )
    assert cell.arm == e.ARM_MULTI
    assert multi.calls == [("integ-invariant-merge-order", 1)]  # type: ignore[attr-defined]
    assert single.calls == []  # type: ignore[attr-defined]
    assert router_log["router_decision"] == "multi"
    assert router_log["router_selected_arm"] == "multi_arm"


def test_router_experiment_config_stays_single_off_category() -> None:
    # Experiment escalates only `invariant`; a `rename` task stays single.
    exp_cfg = e.build_experiment_router_config(
        escalate_category=_ESCALATE_CAT,
        escalate_below_pass_rate=0.5,
        min_file_count=3,
    )
    single = _fake_runner(e.ARM_SINGLE, marker_passed=True)
    multi = _fake_runner(e.ARM_MULTI, marker_passed=False)
    off = _task(slug="integ-rename-ledger-posting")
    off = e.TaskSpec(**{**off.__dict__, "category": "rename"})
    cell, router_log = e.run_router_cell(
        off,
        seed=0,
        router_config=exp_cfg,
        prior_pass_rate=0.1,
        token_budget=24_000,
        single_runner=single,  # type: ignore[arg-type]
        multi_runner=multi,  # type: ignore[arg-type]
    )
    assert cell.arm == e.ARM_SINGLE
    assert router_log["router_decision"] == "single"


# --------------------------------------------------------------------------
# Every router verdict lands in the trace-row shape (decision-logging completeness).
# --------------------------------------------------------------------------
def test_trace_cell_merges_router_log_into_the_recorded_row() -> None:
    single = _fake_runner(e.ARM_SINGLE, marker_passed=True)
    multi = _fake_runner(e.ARM_MULTI, marker_passed=False)
    cell, router_log = e.run_router_cell(
        _task(),
        seed=5,
        router_config=None,
        prior_pass_rate=None,
        token_budget=24_000,
        single_runner=single,  # type: ignore[arg-type]
        multi_runner=multi,  # type: ignore[arg-type]
    )
    row = e._trace_cell(cell, router_log)
    # Base trace fields present…
    for key in ("task_slug", "arm", "seed", "passed", "status", "tokens_out"):
        assert key in row
    # …plus the full router verdict projection merged in.
    for key in ("router_decision", "router_confidence", "router_selected_arm", "sig_file_count"):
        assert key in row, key
    # And every merged value is a flat scalar (ExpRun trace rows are scalar).
    assert all(isinstance(v, str | int | float | bool | type(None)) for v in row.values())


def test_trace_cell_without_router_log_is_the_plain_row() -> None:
    cell = e.CellResult(task_slug="t", arm=e.ARM_SINGLE, seed=0, passed=True, status="done")
    row = e._trace_cell(cell)
    assert row["task_slug"] == "t"
    assert not any(k.startswith("router_") for k in row)


# --------------------------------------------------------------------------
# Determinism at the seam: same (task, config) → identical verdict log.
# --------------------------------------------------------------------------
def test_router_cell_verdict_is_deterministic() -> None:
    exp_cfg = e.build_experiment_router_config(
        escalate_category=_ESCALATE_CAT,
        escalate_below_pass_rate=0.5,
        min_file_count=3,
    )
    logs = []
    for _ in range(4):
        _, router_log = e.run_router_cell(
            _task(),
            seed=2,
            router_config=exp_cfg,
            prior_pass_rate=0.417,
            token_budget=24_000,
            single_runner=_fake_runner(e.ARM_SINGLE, marker_passed=False),  # type: ignore[arg-type]
            multi_runner=_fake_runner(e.ARM_MULTI, marker_passed=True),  # type: ignore[arg-type]
        )
        logs.append(router_log)
    assert all(log == logs[0] for log in logs)
    assert logs[0]["router_decision"] == "multi"
