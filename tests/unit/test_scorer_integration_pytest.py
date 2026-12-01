"""Unit tests for the `integration_pytest` end-state predicate (EXP-072).

This predicate is the central anti-reward-hacking control for the
orchestrator-vs-single-agent pre-test: a HIDDEN pytest suite that tests
cross-file INTEGRATION of the agent's multi-file result, run in a throwaway
dir OUTSIDE the agent's editable workspace. These tests pin three properties:

  1. a *coherent* multi-file result passes the hidden gate;
  2. a *locally-plausible-globally-wrong* result (a signature change not
     propagated to its caller) FAILS the hidden gate — the whole point;
  3. the scorer never depends on the agent being able to see the pytest
     files: the scorer files are supplied via the predicate, not via the
     workspace snapshot, and a config that lets them overlap the
     agent-editable paths is rejected.

A companion test (`test_integration_suite_scorer_hidden`) loads the real
`pbs-agent-integration-v0.1` suite off disk and asserts that no task's
`sandbox.workspace_files` contains any of its predicate's `scorer_files`
paths — i.e. the agent's container never receives the scorer.
"""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

from inspect_ai.model import ChatMessageUser
from inspect_ai.scorer import Target
from inspect_ai.solver import TaskState

from lab.inspect_bridge.scorer import _eval_integration_pytest, end_state
from lab.tasks.registry import Task, load_tasks

REPO_ROOT = Path(__file__).resolve().parents[2]
SUITE_DIR = REPO_ROOT / "tasks" / "pbs-agent-integration-v0.1"


# --------------------------------------------------------------------------
# A tiny self-contained coupled change: `shapes.area(shape)` dispatches on a
# `kind` field; a hidden test asserts the dispatch AND that a caller in
# `report.py` still returns the summed area. The two files must cohere.
# --------------------------------------------------------------------------

_SHAPES_GOOD = b"""
import math


def area(shape):
    kind = shape["kind"]
    if kind == "circle":
        return math.pi * shape["r"] ** 2
    if kind == "square":
        return shape["side"] ** 2
    raise ValueError(kind)
"""

# Caller that matches the GOOD contract (dict with "kind").
_REPORT_GOOD = b"""
from shapes import area


def total_area(shapes):
    return sum(area(s) for s in shapes)
"""

# Locally-plausible-globally-wrong: `shapes.area` was refactored to take
# positional (kind, **dims) but the caller in report.py still passes a dict.
# Each file is syntactically fine; the INTEGRATION is broken.
_SHAPES_REFACTORED = b"""
import math


def area(kind, **dims):
    if kind == "circle":
        return math.pi * dims["r"] ** 2
    if kind == "square":
        return dims["side"] ** 2
    raise ValueError(kind)
"""

_HIDDEN_TEST = """
import math

from report import total_area


def test_total_area_circle_and_square():
    shapes = [{"kind": "circle", "r": 1.0}, {"kind": "square", "side": 2.0}]
    got = total_area(shapes)
    assert math.isclose(got, math.pi + 4.0)
"""


def _predicate(shapes_body: bytes) -> tuple[dict[str, Any], dict[str, Any]]:
    predicate = {
        "type": "integration_pytest",
        "workspace_paths": ["shapes.py", "report.py"],
        "scorer_files": {"test_integration.py": _HIDDEN_TEST},
        "timeout_sec": 60,
    }
    snapshot = {"shapes.py": shapes_body, "report.py": _REPORT_GOOD}
    return predicate, snapshot


def test_coherent_multifile_result_passes() -> None:
    predicate, snapshot = _predicate(_SHAPES_GOOD)
    value, expl = _eval_integration_pytest(predicate, snapshot)
    assert value == 1.0, expl
    assert "PASS" in expl


def test_cross_file_incoherence_fails() -> None:
    # shapes.py refactored to positional API; report.py still passes a dict.
    predicate, snapshot = _predicate(_SHAPES_REFACTORED)
    value, expl = _eval_integration_pytest(predicate, snapshot)
    assert value == 0.0, expl
    assert "FAIL" in expl


def test_missing_produced_file_fails() -> None:
    predicate, snapshot = _predicate(_SHAPES_GOOD)
    snapshot.pop("report.py")  # agent never wrote the caller
    value, expl = _eval_integration_pytest(predicate, snapshot)
    assert value == 0.0
    assert "FAIL" in expl


def test_scorer_overlap_with_workspace_is_rejected() -> None:
    """If a scorer file shares a path with an agent-editable file, the agent
    could overwrite the scorer — the predicate must refuse to score."""
    predicate = {
        "type": "integration_pytest",
        "workspace_paths": ["shapes.py", "test_integration.py"],
        "scorer_files": {"test_integration.py": _HIDDEN_TEST},
    }
    value, expl = _eval_integration_pytest(predicate, {"shapes.py": _SHAPES_GOOD})
    assert value == 0.0
    assert "overlap" in expl


def test_missing_scorer_files_is_rejected() -> None:
    value, expl = _eval_integration_pytest(
        {"type": "integration_pytest", "workspace_paths": ["a.py"]}, {"a.py": b"x = 1\n"}
    )
    assert value == 0.0
    assert "scorer_files" in expl


def test_end_state_dispatches_integration_pytest() -> None:
    """The public `end_state` scorer must route the new predicate type through
    `_eval_integration_pytest` and never expose the scorer files in the
    trajectory it reads (it only reads `workspace_snapshot`)."""
    predicate, snapshot = _predicate(_SHAPES_GOOD)
    task = Task.model_validate(
        {
            "suite": "test",
            "slug": "integration-test",
            "input": "make the shapes coherent",
            "max_turns": 8,
            "tool_budget": 12,
            "success_predicate": predicate,
        }
    )
    lab_agent: dict[str, Any] = {
        "actual_turns": 3,
        "tool_call_count": 4,
        "terminated_reason": "model_finished",
        # Only the agent-edited files are snapshotted — the scorer files are
        # NOT here, proving the scorer does not depend on the agent seeing them.
        "workspace_snapshot": snapshot,
        "turns": [],
    }
    state = TaskState(
        model="x",
        sample_id="s",
        epoch=0,
        input="make the shapes coherent",
        messages=[ChatMessageUser(content="hi")],
        metadata={"lab_task": task, "lab_agent": lab_agent},
    )
    score = asyncio.run(end_state()(state, Target("")))
    assert score.value == 1.0
    # The trajectory the scorer read never contained the scorer file.
    assert "test_integration.py" not in lab_agent["workspace_snapshot"]


# --------------------------------------------------------------------------
# The real suite on disk: assert the hidden scorer is genuinely invisible to
# the agent — no scorer_files path appears in any task's workspace_files.
# --------------------------------------------------------------------------


def _integration_suite_files() -> list[Path]:
    if not SUITE_DIR.exists():
        return []
    return sorted(p for p in SUITE_DIR.glob("*.yaml"))


def test_integration_suite_scorer_hidden() -> None:
    files = _integration_suite_files()
    assert files, f"no suite YAML found under {SUITE_DIR}"
    seen_integration = 0
    for path in files:
        for task in load_tasks(path):
            pred = task.success_predicate or {}
            if pred.get("type") != "integration_pytest":
                continue
            seen_integration += 1
            scorer_files = set(pred.get("scorer_files") or {})
            assert scorer_files, f"{task.slug}: integration_pytest with no scorer_files"
            workspace_files = set((task.sandbox or {}).get("workspace_files") or {})
            leaked = scorer_files & workspace_files
            assert not leaked, (
                f"{task.slug}: scorer files {sorted(leaked)} are ALSO mounted into the "
                "agent workspace — the agent could read/edit the hidden scorer"
            )
            # And the snapshotted (agent-editable) paths must not include a scorer file.
            wpaths = set(pred.get("workspace_paths") or [])
            assert not (scorer_files & wpaths), (
                f"{task.slug}: scorer files overlap workspace_paths — agent could overwrite them"
            )
    assert seen_integration >= 1, "suite has no integration_pytest tasks"
