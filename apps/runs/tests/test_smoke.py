"""Headless smoke tests for runs TUI."""

from __future__ import annotations

import pytest
from lab_runs import data
from lab_runs.app import ExperimentsScreen, RunsApp, RunsScreen


def test_list_experiments():
    exps = data.list_experiments()
    assert isinstance(exps, list)
    assert len(exps) >= 1, "expected at least one experiment in MLflow"
    e = exps[0]
    assert e.experiment_id
    assert e.name


def test_list_runs_for_some_experiment():
    exps = data.list_experiments()
    # Find one with runs
    for e in exps:
        rs = data.list_runs(e.experiment_id, max_results=5)
        if rs:
            assert rs[0].run_id
            assert isinstance(rs[0].metrics, dict)
            return
    pytest.skip("no experiment with runs")


def test_diff_runs():
    exps = data.list_experiments()
    for e in exps:
        rs = data.list_runs(e.experiment_id, max_results=5)
        if len(rs) >= 2:
            rows = data.diff_runs(rs[0], rs[1])
            assert isinstance(rows, list)
            return
    pytest.skip("not enough runs to diff")


@pytest.mark.asyncio
async def test_app_starts():
    app = RunsApp()
    async with app.run_test() as pilot:
        await pilot.pause()
        assert isinstance(app.screen, ExperimentsScreen)
        # Drill in if any experiment has runs.
        scr = app.screen
        for i, e in enumerate(scr.experiments):
            rs = data.list_runs(e.experiment_id, max_results=1)
            if rs:
                scr.table.move_cursor(row=i)
                await pilot.pause()
                scr.action_select()
                await pilot.pause()
                assert isinstance(app.screen, RunsScreen)
                return
