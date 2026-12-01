"""Headless smoke tests for sweep TUI."""

from __future__ import annotations

import pytest
from lab_sweep_tui import data
from lab_sweep_tui.app import SweepApp


def test_list_configs():
    cs = data.list_configs()
    assert isinstance(cs, list)
    assert len(cs) >= 10
    sample = cs[0]
    assert sample.slug
    assert sample.path.exists()


def test_get_status():
    st = data.get_status()
    assert isinstance(st.running, list)


@pytest.mark.asyncio
async def test_app_starts():
    app = SweepApp()
    async with app.run_test() as pilot:
        await pilot.pause()
        assert len(app.configs) > 0
        # Toggle dry-run
        app.action_toggle_dry()
        await pilot.pause()
        assert app.dry_run
