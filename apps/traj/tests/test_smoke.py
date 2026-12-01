"""Headless smoke tests for traj."""

from __future__ import annotations

import pytest
from traj import data
from traj.app import JobsScreen, TrajApp, TrialsScreen


def test_list_jobs():
    jobs = data.list_jobs()
    assert isinstance(jobs, list)
    # Expect at least a handful — this box has harbor-jobs runs
    assert len(jobs) >= 1
    j0 = jobs[0]
    assert j0.name
    assert isinstance(j0.n_trials, int)


def test_list_trials_for_first_job():
    jobs = data.list_jobs()
    assert jobs
    trials = data.list_trials(jobs[0])
    assert isinstance(trials, list)


def test_load_trajectory_if_present():
    for j in data.list_jobs():
        for t in data.list_trials(j):
            if t.has_trajectory:
                tr = data.load_trajectory(t)
                assert not tr.err, tr.err
                assert tr.steps, "expected at least one step"
                first = tr.steps[0]
                assert first.step_id >= 0
                assert first.source
                return
    pytest.skip("no trajectory.json available")


@pytest.mark.asyncio
async def test_app_starts():
    app = TrajApp()
    async with app.run_test() as pilot:
        await pilot.pause()
        # Top screen should be JobsScreen
        assert isinstance(app.screen, JobsScreen)
        # Drill in if at least one job has trials.
        screen = app.screen
        if screen.jobs:
            screen.action_select()
            await pilot.pause()
            assert isinstance(app.screen, TrialsScreen)
