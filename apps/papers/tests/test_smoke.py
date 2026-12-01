"""Headless smoke tests for paperq."""

from __future__ import annotations

import pytest
from papers import data
from papers.app import PapersApp


def test_parse_arxiv_id():
    assert data.parse_arxiv_id("https://arxiv.org/abs/2410.07194") == "2410.07194"
    assert data.parse_arxiv_id("not a paper") == ""
    assert data.parse_arxiv_id("2502.10980v3") == "2502.10980v3"


def test_scaffold_and_list(tmp_path, monkeypatch):
    monkeypatch.setattr(data, "PAPERS_DIR", tmp_path)
    # Stub out arxiv fetch to avoid network in tests
    monkeypatch.setattr(data, "fetch_arxiv_metadata", lambda _: {})
    p = data.scaffold_paper("2410.07194")
    assert p.path.exists()
    assert p.status == "queued"
    assert p.arxiv == "2410.07194"
    items = data.list_papers()
    assert len(items) == 1
    assert items[0].arxiv == "2410.07194"


def test_cycle_status(tmp_path, monkeypatch):
    monkeypatch.setattr(data, "PAPERS_DIR", tmp_path)
    monkeypatch.setattr(data, "fetch_arxiv_metadata", lambda _: {})
    p = data.scaffold_paper("title only no arxiv")
    assert p.status == "queued"
    new = data.cycle_status(p)
    assert new == "reading"
    new = data.cycle_status(p)
    assert new == "done"
    items = data.list_papers()
    assert items[0].status == "done"


@pytest.mark.asyncio
async def test_app_starts(tmp_path, monkeypatch):
    monkeypatch.setattr(data, "PAPERS_DIR", tmp_path)
    monkeypatch.setattr(data, "fetch_arxiv_metadata", lambda _: {})
    data.scaffold_paper("2410.07194")
    app = PapersApp()
    async with app.run_test() as pilot:
        await pilot.pause()
        assert len(app.papers) == 1
        # Filter to "done" → should be empty
        app.action_filter_status("done")
        await pilot.pause()
        assert len(app.papers) == 0
        app.action_filter_status("queued")
        await pilot.pause()
        assert len(app.papers) == 1
