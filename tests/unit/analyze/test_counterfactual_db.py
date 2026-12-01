"""Unit tests for the DB-driven counterfactual replay (B10 v1).

Covers:
- ``rehydrate_stages_from_run`` against a mocked DB row + mocked trace.
- The ``lab analyze counterfactual`` CLI wiring with replay + persist mocked.
- The 011 migration applies cleanly against a fresh sqlite-compatible subset
  smoke check (parses, contains expected DDL, registers a schema_migrations
  row).

The full Postgres path (with composition_attribution + experiment_runs joins)
is covered by end-to-end smoke runs documented in the runbook; here we keep
unit-isolation so the inner-loop stays fast.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any
from unittest.mock import MagicMock, patch

import pytest

from lab.analyze.counterfactual import (
    _summarize_substitute,
    rehydrate_stages_from_run,
    replay_run_with_swap,
)

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _make_db_row(
    *,
    stages: list[str] = ["researcher", "verifier"],  # noqa: B006
    scaffold: str = "composition_pipeline",
) -> tuple[Any, ...]:
    """A fixture row matching the SELECT in rehydrate_stages_from_run."""
    return (
        "RUN123",  # run_id
        7,  # experiment_id
        13,  # model_id
        21,  # task_id
        {  # config (JSONB)
            "name": "arm-pipeline",
            "scaffold": scaffold,
            "extra": {"stages": stages},
        },
        "CFGHASH",
        42,  # seed
        "s3://lab/runs/2026-06/17/RUN123/trace.jsonl",
        "minimax-m3-cloud",
        "openai",
        "EXP-FAKE",
        "task-foo",
        {"input": "hi"},
    )


# ---------------------------------------------------------------------------
# rehydrate_stages_from_run
# ---------------------------------------------------------------------------


def test_rehydrate_builds_stages_from_db_row() -> None:
    """Happy path: DB row drives stage list rebuild via STAGE_REGISTRY."""
    cursor = MagicMock()
    cursor.fetchone.return_value = _make_db_row()
    cursor.__enter__ = MagicMock(return_value=cursor)
    cursor.__exit__ = MagicMock(return_value=False)

    conn = MagicMock()
    conn.cursor.return_value = cursor
    conn.__enter__ = MagicMock(return_value=conn)
    conn.__exit__ = MagicMock(return_value=False)

    with (
        patch("psycopg.connect", return_value=conn),
        patch(
            "lab.analyze.counterfactual._read_trace_stage_outputs",
            return_value=[{"answer": "A"}, {"verified_answer": "A"}],
        ),
    ):
        stages, originals = rehydrate_stages_from_run("RUN123", litellm_key="K")

    assert [name for name, _ in stages] == ["researcher", "verifier"]
    assert originals == [{"answer": "A"}, {"verified_answer": "A"}]


def test_rehydrate_rejects_non_composition_scaffold() -> None:
    """A single_turn run can't be replayed as a pipeline."""
    cursor = MagicMock()
    cursor.fetchone.return_value = _make_db_row(scaffold="single_turn")
    cursor.__enter__ = MagicMock(return_value=cursor)
    cursor.__exit__ = MagicMock(return_value=False)

    conn = MagicMock()
    conn.cursor.return_value = cursor
    conn.__enter__ = MagicMock(return_value=conn)
    conn.__exit__ = MagicMock(return_value=False)

    with (
        patch("psycopg.connect", return_value=conn),
        pytest.raises(ValueError, match="not composition_pipeline"),
    ):
        rehydrate_stages_from_run("RUN123")


def test_rehydrate_missing_run_raises() -> None:
    cursor = MagicMock()
    cursor.fetchone.return_value = None
    cursor.__enter__ = MagicMock(return_value=cursor)
    cursor.__exit__ = MagicMock(return_value=False)

    conn = MagicMock()
    conn.cursor.return_value = cursor
    conn.__enter__ = MagicMock(return_value=conn)
    conn.__exit__ = MagicMock(return_value=False)

    with (
        patch("psycopg.connect", return_value=conn),
        pytest.raises(ValueError, match="not found in experiment_runs"),
    ):
        rehydrate_stages_from_run("MISSING")


# ---------------------------------------------------------------------------
# replay_run_with_swap (orchestration with rehydration mocked)
# ---------------------------------------------------------------------------


def test_replay_run_with_swap_diff_shape() -> None:
    """Smoke: with rehydration mocked, replay_run_with_swap produces a
    diff dict with the expected keys + flip == stayed_ok for a trivial
    no-op stage chain."""

    def _identity(x: Any) -> Any:
        return x

    fake_stages = [("researcher", _identity), ("verifier", _identity)]

    # composition_attribution row: original succeeded.
    attr_cursor = MagicMock()
    attr_cursor.fetchone.return_value = (True, None, None, None)
    attr_cursor.__enter__ = MagicMock(return_value=attr_cursor)
    attr_cursor.__exit__ = MagicMock(return_value=False)

    attr_conn = MagicMock()
    attr_conn.cursor.return_value = attr_cursor
    attr_conn.__enter__ = MagicMock(return_value=attr_conn)
    attr_conn.__exit__ = MagicMock(return_value=False)

    with (
        patch(
            "lab.analyze.counterfactual.rehydrate_stages_from_run",
            return_value=(fake_stages, ["A", "A"]),
        ),
        patch("psycopg.connect", return_value=attr_conn),
    ):
        res = replay_run_with_swap("RUN123", stage_index=0, substitute="SWAP")

    assert res["run_id"] == "RUN123"
    assert res["stage_index_swapped"] == 0
    assert res["substitute_summary"] == "SWAP"
    # verifier (identity) returns SWAP, so replay succeeds.
    assert res["replay_outputs"] == ["SWAP"]
    assert res["diff"]["flip"] == "stayed_ok"


def test_replay_run_with_swap_out_of_range() -> None:
    fake_stages = [("a", lambda x: x)]
    # replay_run_with_swap opens a psycopg connection to fetch the attribution
    # row *before* the range check; mock it (like the sibling above) so the
    # out-of-range ValueError is reached off-box without a live DB. Without this
    # the test hits a real psycopg.connect and fails on a DB-less runner.
    attr_cursor = MagicMock()
    attr_cursor.fetchone.return_value = None
    attr_cursor.__enter__ = MagicMock(return_value=attr_cursor)
    attr_cursor.__exit__ = MagicMock(return_value=False)
    attr_conn = MagicMock()
    attr_conn.cursor.return_value = attr_cursor
    attr_conn.__enter__ = MagicMock(return_value=attr_conn)
    attr_conn.__exit__ = MagicMock(return_value=False)
    with (
        patch(
            "lab.analyze.counterfactual.rehydrate_stages_from_run",
            return_value=(fake_stages, []),
        ),
        patch("psycopg.connect", return_value=attr_conn),
        pytest.raises(ValueError, match="out of range"),
    ):
        replay_run_with_swap("RUN123", stage_index=99, substitute="x")


# ---------------------------------------------------------------------------
# _summarize_substitute
# ---------------------------------------------------------------------------


def test_summarize_substitute_truncates() -> None:
    assert _summarize_substitute("x" * 500, limit=10) == "x" * 10


def test_summarize_substitute_json_for_dict() -> None:
    s = _summarize_substitute({"k": "v"})
    assert s.startswith("{")
    assert '"k"' in s


# ---------------------------------------------------------------------------
# CLI wiring
# ---------------------------------------------------------------------------


def test_cli_counterfactual_wires_through() -> None:
    """`lab analyze counterfactual <run> --swap-stage N --substitute S`
    must call replay_run_with_swap + persist_counterfactual once each."""
    from typer.testing import CliRunner

    from lab.cli import app

    runner = CliRunner()

    fake_result = {
        "run_id": "RUN123",
        "stage_index_swapped": 0,
        "substitute_summary": "SWAP",
        "original_outputs": [],
        "replay_outputs": [],
        "diff": {
            "flip": "fail_to_ok",
            "original_ok": False,
            "replay_ok": True,
            "original_error": "boom",
            "replay_error": None,
            "original_error_stage": "verifier",
            "replay_error_stage": None,
        },
    }

    with (
        patch(
            "lab.analyze.counterfactual.replay_run_with_swap",
            return_value=fake_result,
        ) as m_replay,
        patch(
            "lab.analyze.counterfactual.persist_counterfactual",
            return_value=7,
        ) as m_persist,
        patch(
            "lab.analyze.counterfactual._load_litellm_key",
            return_value="K",
        ),
    ):
        result = runner.invoke(
            app,
            [
                "analyze",
                "counterfactual",
                "RUN123",
                "--swap-stage",
                "0",
                "--substitute",
                "SWAP",
            ],
        )

    assert result.exit_code == 0, result.output
    assert "fail_to_ok" in result.output
    assert "replay_id   7" in result.output
    m_replay.assert_called_once()
    m_persist.assert_called_once()


# ---------------------------------------------------------------------------
# Migration shape
# ---------------------------------------------------------------------------


def test_migration_011_applies_cleanly_shape() -> None:
    """The 011 migration file exists, parses (BEGIN/COMMIT brackets), and
    creates the composition_counterfactuals table + registers itself in
    schema_migrations."""
    sql_path = (
        Path(__file__).resolve().parents[3]
        / "packages"
        / "lab-core"
        / "src"
        / "lab"
        / "migrations"
        / "011_composition_counterfactuals.sql"
    )
    assert sql_path.exists(), f"missing migration: {sql_path}"
    text = sql_path.read_text(encoding="utf-8")
    assert "BEGIN;" in text
    assert "COMMIT;" in text
    assert "CREATE TABLE IF NOT EXISTS composition_counterfactuals" in text
    assert "REFERENCES experiment_runs(run_id)" in text
    assert "schema_migrations" in text
    assert "'011_composition_counterfactuals'" in text
    # The flip column must constrain to the four classes diff_pipeline_results emits.
    for flip in ("ok_to_fail", "fail_to_ok", "stayed_ok", "stayed_fail"):
        assert flip in text, f"flip class {flip!r} missing from 011 migration"
