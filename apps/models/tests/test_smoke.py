"""Headless smoke tests for the models TUI."""

from __future__ import annotations

import pytest
from lab_models import data
from lab_models.app import ModelsApp


def test_pin_roundtrip(tmp_path, monkeypatch):
    pins = tmp_path / "pins.txt"
    monkeypatch.setattr(data, "PINS_FILE", pins)
    assert data.load_pins() == set()
    assert data.toggle_pin("foo:bar") is True
    assert "foo:bar" in data.load_pins()
    assert data.toggle_pin("foo:bar") is False
    assert "foo:bar" not in data.load_pins()


def test_collect_at_least_one_source():
    items = data.collect_all()
    sources = {m.source for m in items}
    # At least ollama or HF cache should yield items on this box.
    assert any(s in sources for s in ("ollama", "hf-cache", "local-gguf", "llama-swap"))


@pytest.mark.asyncio
async def test_app_starts():
    app = ModelsApp()
    async with app.run_test() as pilot:
        await pilot.pause()
        assert isinstance(app.items, list)
        n_total = len(app.items)
        assert n_total > 0
        # Switch to ollama only.
        app.action_src("ollama")
        await pilot.pause()
        assert all(m.source == "ollama" for m in app.items)
        # Filter
        app.filter_text = "qwen"
        app._reload()
        await pilot.pause()
        assert all(
            "qwen" in m.name.lower() or "qwen" in m.family.lower() or "qwen" in m.quant.lower()
            for m in app.items
        )


@pytest.mark.asyncio
async def test_filter_matches_family_and_quant(monkeypatch):
    """Regression: filter must match name OR family OR quant.

    2026-07-10 codex window-1 review caught the filter silently narrowed to
    name-only — exactly what the old weak assertion checked. Pin all three
    fields with synthetic items so the shortcut can't reappear.
    """
    from lab_models import data as data_mod
    from lab_models.app import ModelsApp

    ref = data_mod.collect_all()[0]
    mk = lambda **kw: type(ref)(**{**ref.__dict__, **kw})  # noqa: E731
    synthetic = [
        mk(name="alpha-model", family="phi", quant="Q4_K_M"),
        mk(name="beta-model", family="llama", quant="Q8_0"),
    ]
    monkeypatch.setattr("lab_models.app.collect_all", lambda: synthetic)
    app = ModelsApp()
    async with app.run_test() as pilot:
        await pilot.pause()
        app.filter_text = "phi"  # family-only hit
        app._reload()
        assert [m.name for m in app.items] == ["alpha-model"]
        app.filter_text = "q8"  # quant-only hit
        app._reload()
        assert [m.name for m in app.items] == ["beta-model"]
