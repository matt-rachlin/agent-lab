"""kb_query MCP tool + the ``multi_query`` flag.

Phase 12 wired ``multi_query`` through to ``hybrid_query``; CF-04 (2026-07-16)
hard-disables the opt-in — the older boolean multi-query expansion path is not
certified (EXP-057 is the scheduled value gate), so ``multi_query=True`` is
now *refused* rather than run. The default (``multi_query=False``) path is
unchanged and still propagates the flag verbatim to ``hybrid_query``.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from lab.agent.tools import kb_query as kb_query_mod
from lab.rag.index import Hit


def _stage(tmp_path: Path, name: str) -> Path:
    kb_dir = tmp_path / name
    kb_dir.mkdir()
    (kb_dir / "manifest.yaml").write_text("name: t\nslug: t\n", encoding="utf-8")
    return kb_dir


def test_multi_query_default_false(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    _stage(tmp_path, "bash")
    monkeypatch.setenv("LAB_KB_ROOT", str(tmp_path))
    monkeypatch.setattr("lab.rag.index.count_rows", lambda _d: 5)
    captured: dict[str, Any] = {}

    def fake(*_a: Any, **kw: Any) -> list[Hit]:
        captured.update(kw)
        return []

    monkeypatch.setattr("lab.rag.index.hybrid_query", fake)
    kb_query_mod.kb_query(kb_name="bash", question="hi")
    assert captured["multi_query"] is False


def test_multi_query_true_is_refused(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """CF-04: ``multi_query=True`` refuses (uncertified) — never reaches hybrid_query."""
    _stage(tmp_path, "bash")
    monkeypatch.setenv("LAB_KB_ROOT", str(tmp_path))
    monkeypatch.setattr("lab.rag.index.count_rows", lambda _d: 5)
    reached = False

    def fake(*_a: Any, **_kw: Any) -> list[Hit]:
        nonlocal reached
        reached = True
        return []

    monkeypatch.setattr("lab.rag.index.hybrid_query", fake)
    out = kb_query_mod.kb_query(kb_name="bash", question="hi", multi_query=True)
    assert out["hits"] == []
    assert out.get("kb_status") == "rewrite_disabled"
    assert "EXP-057" in out["error"]
    assert reached is False, "hybrid_query must not run for an uncertified multi_query opt-in"
