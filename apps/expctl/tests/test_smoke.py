"""Headless smoke tests for expctl."""

from __future__ import annotations

import pytest

from expctl import data
from expctl.app import ExpctlApp


def test_data_layer_loads():
    exp = data.list_items("exp")
    find = data.list_items("finding")
    adr = data.list_items("adr")
    assert len(exp) > 0, "expected at least one experiment"
    assert len(find) > 0, "expected at least one finding"
    assert len(adr) > 0, "expected at least one ADR"
    # spot-check slug formats
    assert any(i.slug.startswith("EXP-") for i in exp)
    assert any(i.slug.startswith("F-") for i in find)
    assert any(i.slug.startswith("ADR-") for i in adr)


@pytest.mark.asyncio
async def test_app_starts_and_switches():
    app = ExpctlApp()
    async with app.run_test() as pilot:
        await pilot.pause()
        assert len(app.items) > 0
        assert app.kind == "exp"

        # Action calls (bypassing key routing which differs in headless mode)
        app.action_switch("finding")
        await pilot.pause()
        assert app.kind == "finding"
        assert len(app.items) > 0

        app.action_switch("adr")
        await pilot.pause()
        assert app.kind == "adr"
        assert len(app.items) > 0

        # Filter
        app.filter_text = "ADR-001"
        app._reload()  # noqa: SLF001
        await pilot.pause()
        assert app.items, "filter should still match something"
        assert all("ADR-001" in i.slug or "ADR-001" in i.title for i in app.items)
