"""Task registry parsing tests (no DB)."""

from __future__ import annotations

from pathlib import Path

import pytest

from lab.tasks.registry import Task, load_tasks

YAML_DICT_FORMAT = """
suite: ut
category: ut
tasks:
  - slug: a1
    input: "what is 2+2?"
    gold_answer: "4"
  - slug: a2
    difficulty: hard
    input: "harder one"
    rubric:
      type: regex
      pattern: "answer"
"""


def test_load_yaml_with_dict_root(tmp_path: Path) -> None:
    p = tmp_path / "tasks.yaml"
    p.write_text(YAML_DICT_FORMAT, encoding="utf-8")
    rows = load_tasks(p)
    assert len(rows) == 2
    assert rows[0].suite == "ut"
    assert rows[0].slug == "a1"
    assert rows[0].gold_answer == "4"
    assert rows[1].difficulty == "hard"
    assert rows[1].rubric is not None
    assert rows[1].rubric.type == "regex"


def test_extra_forbid() -> None:
    from pydantic import ValidationError

    with pytest.raises(ValidationError):
        Task.model_validate(
            {
                "suite": "x",
                "slug": "y",
                "input": "z",
                "surprise": "rejected",
            }
        )


def test_load_unknown_extension(tmp_path: Path) -> None:
    p = tmp_path / "tasks.xyz"
    p.write_text("ignore", encoding="utf-8")
    with pytest.raises(ValueError, match="unsupported"):
        load_tasks(p)


SUITE_WITH_HELD_OUT = """
suite: held-suite
held_out: true
category: hc
tasks:
  - slug: t1
    input: "q1"
    gold_answer: "a1"
  - slug: t2
    input: "q2"
    gold_answer: "a2"
"""


def test_suite_level_held_out_loads(tmp_path: Path) -> None:
    """A top-level `held_out` is suite metadata: it must not break ingestion.

    It is consumed at the suite level (not propagated to tasks), so the
    extra="forbid" Task schema never sees it. Task-level fields still flow
    through (category is a real default).
    """
    p = tmp_path / "held.yaml"
    p.write_text(SUITE_WITH_HELD_OUT, encoding="utf-8")
    rows = load_tasks(p)
    assert len(rows) == 2
    assert rows[0].suite == "held-suite"
    # category is a genuine Task field and still flows down as a default.
    assert rows[0].category == "hc"
    # held_out is NOT a Task field — it must not have leaked onto the task.
    assert not hasattr(rows[0], "held_out")


SUITE_WITH_CONTAMINATION_META = """
suite: contam-suite
metadata:
  contamination_check:
    status: not_run
    method: none
    result: unknown
    notes: backfilled placeholder
tasks:
  - slug: t1
    input: "q1"
    gold_answer: "a1"
"""


def test_suite_level_metadata_loads(tmp_path: Path) -> None:
    """A top-level `metadata` block (contamination-check.md §6) is suite
    metadata: consumed at the suite level, never propagated onto the
    extra="forbid" Task schema."""
    p = tmp_path / "contam.yaml"
    p.write_text(SUITE_WITH_CONTAMINATION_META, encoding="utf-8")
    rows = load_tasks(p)
    assert len(rows) == 1
    assert rows[0].suite == "contam-suite"
    assert not hasattr(rows[0], "metadata")


SUITE_WITH_UNKNOWN_TOPLEVEL = """
suite: bad-suite
surprise_suite_key: true
tasks:
  - slug: t1
    input: "q1"
    gold_answer: "a1"
"""


def test_unknown_top_level_key_still_fails_loud(tmp_path: Path) -> None:
    """An unrecognized top-level key is NOT in the bounded suite-meta set, so it
    flows into the per-task default merge and trips extra="forbid" loudly."""
    from pydantic import ValidationError

    p = tmp_path / "bad.yaml"
    p.write_text(SUITE_WITH_UNKNOWN_TOPLEVEL, encoding="utf-8")
    with pytest.raises(ValidationError):
        load_tasks(p)


def test_unknown_task_level_key_still_fails_loud(tmp_path: Path) -> None:
    """A stray per-task key is still rejected — extra="forbid" is not loosened."""
    from pydantic import ValidationError

    bad = """
suite: s
held_out: true
tasks:
  - slug: t1
    input: "q1"
    gold_answer: "a1"
    bogus_task_key: nope
"""
    p = tmp_path / "bad_task.yaml"
    p.write_text(bad, encoding="utf-8")
    with pytest.raises(ValidationError):
        load_tasks(p)
