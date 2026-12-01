"""Unit tests for the FIM code-infilling task set — CPU-only, no models.

Covers the two properties the eval floor rests on:
  1. **determinism** — ids are content-stable; the suite loads identically.
  2. **machine-checkability** — every task's own canonical hole passes its own
     grader, and a deliberately-wrong fill fails.
"""

from __future__ import annotations

from lab.tasks.fim_infill import (
    FIM_SUITE,
    FimCategory,
    FimTask,
    derive_fim_id,
    grade_candidate,
    load_all,
    load_fim_infill,
    to_registry_tasks,
)


def test_suite_loads_and_is_sized() -> None:
    tasks = load_fim_infill()
    assert len(tasks) >= 100  # plan: ~100 code-infilling tasks
    assert all(t.suite == FIM_SUITE for t in tasks)
    assert load_all() == {FIM_SUITE: load_fim_infill()}


def test_ids_are_unique_and_deterministic() -> None:
    tasks = load_fim_infill()
    ids = [t.task_id for t in tasks]
    assert len(ids) == len(set(ids))
    # Recomputing the id from content reproduces the stored id.
    for t in tasks:
        assert t.task_id == derive_fim_id(t.category, t.prefix, t.hole, t.suffix)
    # A second load is byte-identical in ids + order (deterministic).
    assert [t.task_id for t in load_fim_infill()] == ids


def test_all_categories_present() -> None:
    cats = {t.category for t in load_fim_infill()}
    assert {
        FimCategory.RETURN_EXPR,
        FimCategory.EXPRESSION,
        FimCategory.CONDITION,
        FimCategory.LOOP_BODY,
        FimCategory.FUNCTION_BODY,
        FimCategory.STATEMENT,
    } <= cats


def test_every_task_is_machine_checkable() -> None:
    assert all(t.machine_checkable for t in load_fim_infill())


def test_canonical_hole_passes_its_own_grader() -> None:
    # The load-bearing property: the reference middle solves every task.
    tasks = load_fim_infill()
    failures = [
        (t.task_id, grade_candidate(t, t.hole).reason)
        for t in tasks
        if not grade_candidate(t, t.hole).passed
    ]
    assert not failures, f"{len(failures)} canonical fills failed: {failures[:5]}"


def test_wrong_fill_fails_exec_grader() -> None:
    # Find an exec task and feed a clearly-wrong body.
    exec_task = next(t for t in load_fim_infill() if t.kind == "exec")
    # A syntactically-valid but wrong fill: return a constant that breaks asserts.
    grade = grade_candidate(exec_task, "None")
    assert grade.passed is False
    assert grade.kind == "exec"


def test_exact_grader_normalizes_whitespace() -> None:
    exact = next(t for t in load_fim_infill() if t.kind == "exact")
    assert grade_candidate(exact, exact.hole).passed is True
    # Trailing whitespace is normalised away, so it still passes.
    assert grade_candidate(exact, exact.hole + "   ").passed is True
    # A different literal fails.
    assert grade_candidate(exact, exact.hole + "_wrong").passed is False


def test_exec_grader_times_out_on_infinite_loop() -> None:
    # A pathological fill must be graded (fail), never hang the suite.
    task = FimTask(
        suite="t",
        task_id="loop_body-deadbeef",
        category=FimCategory.LOOP_BODY,
        prefix="def spin():\n    while True:\n",
        hole="        pass",
        suffix="\n    return 1\n",
        kind="exec",
        harness="assert spin() == 1",
    )
    grade = grade_candidate(task, "        pass", timeout_s=1.0)
    assert grade.passed is False
    assert "timeout" in grade.reason


def test_reconstruct_and_registry_mapping() -> None:
    t = load_fim_infill()[0]
    assert t.reconstruct(t.hole) == f"{t.prefix}{t.hole}{t.suffix}"
    rows = to_registry_tasks(load_fim_infill())
    assert len(rows) == len(load_fim_infill())
    row = rows[0]
    assert row.suite == FIM_SUITE
    assert row.success_predicate is not None
    assert row.success_predicate["type"] == "fim_infill"
    assert "<FILL>" in row.input
    assert row.rubric is not None
    assert row.rubric.type == "custom"
