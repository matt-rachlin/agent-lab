"""Headless smoke tests for docs TUI."""

from __future__ import annotations

import pytest
from lab_docs import data
from lab_docs.app import DocsApp, DocsScreen


def test_list_docs():
    docs = data.list_docs()
    assert isinstance(docs, list)
    assert len(docs) >= 10, "expected many docs in docs.db"
    assert all(d.doc_id for d in docs)


def test_summary_counts():
    c = data.summary_counts()
    assert c["total"] > 0
    assert c["orphans"] >= 0
    assert c["gap"] >= 0


def test_links_for_first_doc_with_deps():
    docs = data.list_docs()
    for d in docs:
        if d.n_deps_out > 0:
            out = data.get_outgoing_deps(d.doc_id)
            assert len(out) == d.n_deps_out
            return
    pytest.skip("no docs with outgoing deps")


@pytest.mark.asyncio
async def test_app_starts_and_views():
    app = DocsApp()
    async with app.run_test() as pilot:
        await pilot.pause()
        assert isinstance(app.screen, DocsScreen)
        scr = app.screen
        assert len(scr.docs) > 0
        n_all = len(scr.docs)
        # Orphans view
        scr.action_view("orphans")
        await pilot.pause()
        assert all(d.is_orphan for d in scr.docs)
        # Gap view
        scr.action_view("gap")
        await pilot.pause()
        assert all(d.is_gap for d in scr.docs)
        # Back to all
        scr.action_view("all")
        await pilot.pause()
        assert len(scr.docs) == n_all
