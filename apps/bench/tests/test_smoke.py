"""Headless smoke tests for bench TUI."""

from __future__ import annotations

import pytest
from bench import data
from bench.app import BenchApp


def test_list_experiments():
    exps = data.list_experiments()
    assert isinstance(exps, list)
    assert len(exps) > 0


def test_fetch_matrix_small():
    m = data.fetch_matrix(top_n_experiments=4, runs_per_exp=20)
    assert isinstance(m.experiments, list)
    assert isinstance(m.models, list)


def test_scoreboard_rows_smoke():
    rows = data.scoreboard_rows(data.list_experiments())
    assert isinstance(rows, list)


@pytest.mark.asyncio
async def test_app_starts():
    app = BenchApp()
    async with app.run_test() as pilot:
        await pilot.pause()
        # Should not raise; both tables exist
        assert app.matrix_table.row_count >= 0
