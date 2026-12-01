"""Headless smoke tests for today."""

from __future__ import annotations

from datetime import date

import pytest
from today import log, suggestions
from today.app import TodayApp


def test_load_existing_log():
    # Load a known existing log (2026-06-14).
    lf = log.load(date(2026, 6, 14))
    assert not lf.is_new
    assert lf.h1
    # Should have Intent today + Did at minimum
    assert lf.sections.get("Intent today"), "missing Intent section"
    assert lf.sections.get("Did"), "missing Did section"


def test_scaffold_new_log(tmp_path, monkeypatch):
    monkeypatch.setattr(log, "LOG_DIR", tmp_path)
    d = date(2030, 1, 1)
    lf = log.load(d)
    assert lf.is_new
    assert lf.h1 == "2030-01-01"
    assert set(lf.sections.keys()) == set(log.SECTIONS)


def test_roundtrip_save_load(tmp_path, monkeypatch):
    monkeypatch.setattr(log, "LOG_DIR", tmp_path)
    d = date(2030, 1, 2)
    lf = log.load(d)
    lf.sections["Intent today"] = "- ship the thing"
    lf.sections["Did"] = "- shipped it"
    log.save(lf, today=d)
    again = log.load(d)
    assert not again.is_new
    assert "- ship the thing" in again.sections["Intent today"]
    assert "- shipped it" in again.sections["Did"]


def test_collect_suggestions_smoke():
    sug = suggestions.collect(date.today())
    # commits may be 0 today, but the call should never raise
    assert isinstance(sug.commits, list)
    assert isinstance(sug.runs, list)
    assert isinstance(sug.touched, list)


@pytest.mark.asyncio
async def test_app_starts(tmp_path, monkeypatch):
    # Sandbox writes
    monkeypatch.setattr(log, "LOG_DIR", tmp_path)
    app = TodayApp(target_date=date(2030, 1, 3))
    async with app.run_test() as pilot:
        await pilot.pause()
        # Editor has 5 text areas
        assert len(app.text_areas) == 5
        # Write into "Intent today"
        ta = app.text_areas["Intent today"]
        ta.load_text("- hello")
        await pilot.pause()  # let TextArea.Changed events flush
        # Save
        app.action_save()
        await pilot.pause()
        # File should exist now and contain the bullet
        assert (tmp_path / "2030-01-03.md").exists()
        text = (tmp_path / "2030-01-03.md").read_text()
        assert "- hello" in text
