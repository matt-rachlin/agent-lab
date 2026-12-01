"""Headless smoke tests for vram."""

from __future__ import annotations

import pytest
from vram import data
from vram.app import VramApp


def test_collect_gpu():
    g = data.collect_gpu()
    # nvidia-smi must be available on this host
    assert g.ok, f"gpu collection failed: {g.err}"
    assert g.mem_total_mib > 0
    assert 0 <= g.util_gpu_pct <= 100


def test_collect_snapshot():
    snap = data.collect_snapshot()
    assert snap.gpu.ok
    # procs may be empty if nothing is on GPU, but the call should not raise
    assert isinstance(snap.procs, list)
    assert isinstance(snap.models, list)


@pytest.mark.asyncio
async def test_app_starts():
    app = VramApp()
    async with app.run_test() as pilot:
        await pilot.pause()
        # snapshot should have been collected by on_mount
        assert app.snapshot is not None
        assert app.snapshot.gpu.ok
        # Manual refresh action
        app.action_refresh()
        await pilot.pause()
        assert app.snapshot is not None
