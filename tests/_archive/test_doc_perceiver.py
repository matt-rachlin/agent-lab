"""Unit tests for `lab.bodies.doc_perceiver` (VLM-backed PDF reader skeleton).

The VLM channel is not wired (`lab.platform.vlm` TBD); tests pin the *skeleton*
properties: tool surface, read-only auth, return shape, behaviour on missing
files / disabled VLM backend. `run_agent` is mocked end-to-end.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from lab.bodies._archive.doc_perceiver.doc_perceiver import (
    _empty_perception,
    _parse_perception,
    perceive,
    perception_tools,
)
from lab.bodies._archive.doc_perceiver.tools import _pdf_render_impl, pdf_render
from lab.platform.agent_runtime import AgentResult


class _FakeSettings:
    litellm_key = "k"


# ---------------------------------------------------------------------------
# pdf_render
# ---------------------------------------------------------------------------


def test_pdf_render_requires_path() -> None:
    out = pdf_render(path="")
    assert out["ok"] is False
    assert out["error"] == "path required"


def test_pdf_render_missing_file(tmp_path: Path) -> None:
    out = pdf_render(path=str(tmp_path / "nope.pdf"))
    assert out["ok"] is False
    assert "not found" in (out["error"] or "")


def test_pdf_render_rejects_bad_page_range(tmp_path: Path) -> None:
    p = tmp_path / "x.pdf"
    p.write_bytes(b"%PDF-1.4 stub")
    out = pdf_render(path=str(p), page_range=(0, 0))
    assert out["ok"] is False
    assert "page_range" in (out["error"] or "")


def test_pdf_render_road_signal_when_backend_absent(monkeypatch: Any, tmp_path: Path) -> None:
    """When the rendering backend is unavailable, the tool surfaces a
    structured `ok=False` + ROAD error rather than a silent stub."""

    def _no_backend(*_a: Any, **_kw: Any) -> Any:
        raise NotImplementedError("ROAD: doc_perceiver needs pymupdf + Pillow installed.")

    monkeypatch.setattr("lab.bodies.doc_perceiver.tools._render_with_pymupdf", _no_backend)
    p = tmp_path / "x.pdf"
    p.write_bytes(b"%PDF-1.4 stub")
    out = _pdf_render_impl(path=str(p))
    assert out["ok"] is False
    assert "ROAD" in (out["error"] or "")


def test_pdf_render_success_via_fake_backend(monkeypatch: Any, tmp_path: Path) -> None:
    fake_images = [object(), object(), object()]
    monkeypatch.setattr(
        "lab.bodies.doc_perceiver.tools._render_with_pymupdf",
        lambda path, lo, hi: fake_images[: hi - lo + 1],
    )
    p = tmp_path / "x.pdf"
    p.write_bytes(b"%PDF-1.4 stub")
    out = pdf_render(path=str(p), page_range=(1, 3))
    assert out["ok"] is True
    assert out["n_pages"] == 3
    assert out["page_range"] == [1, 3]
    assert len(out["image_refs"]) == 3


# ---------------------------------------------------------------------------
# perception_tools surface
# ---------------------------------------------------------------------------


def test_perception_tools_surface() -> None:
    tools = perception_tools()
    assert [t.name for t in tools] == ["pdf_render"]
    assert tools[0].side_effect == "read"
    assert "path" in tools[0].parameters["properties"]


# ---------------------------------------------------------------------------
# _parse_perception
# ---------------------------------------------------------------------------


def test_parse_perception_handles_well_formed_json() -> None:
    parsed = _parse_perception(
        '{"text": "hello", "layout": ["h1"], "figures": [], "tables": [["a"]]}'
    )
    assert parsed["text"] == "hello"
    assert parsed["layout"] == ["h1"]
    assert parsed["tables"] == [["a"]]


def test_parse_perception_falls_back_to_text_for_non_json() -> None:
    parsed = _parse_perception("page 1 text")
    assert parsed["text"] == "page 1 text"
    assert parsed["layout"] == []


def test_parse_perception_empty_returns_documented_keys() -> None:
    p = _parse_perception("")
    assert p == _empty_perception()
    assert set(p.keys()) == {"text", "layout", "figures", "tables"}


# ---------------------------------------------------------------------------
# perceive() end-to-end with run_agent mocked
# ---------------------------------------------------------------------------


def test_perceive_returns_documented_shape_and_authz(monkeypatch: Any) -> None:
    captured: dict[str, Any] = {}
    fake = AgentResult(
        messages=[
            {"role": "system", "content": "s"},
            {"role": "user", "content": "u"},
            {
                "role": "assistant",
                "content": '{"text": "OK", "layout": ["h1", "p"], "figures": [], "tables": []}',
            },
        ],
        tool_calls=1,
        tool_results=[],
        stop_reason="stop",
    )

    def _fake_run_agent(**kwargs: Any) -> AgentResult:
        captured.update(kwargs)
        return fake

    monkeypatch.setattr("lab.bodies.doc_perceiver.doc_perceiver.get_settings", _FakeSettings)
    monkeypatch.setattr("lab.bodies.doc_perceiver.doc_perceiver.run_agent", _fake_run_agent)

    out = perceive(pdf_path="/tmp/x.pdf", model="qwen2.5-vl-7b", pages=(1, 2))
    # Documented shape:
    for k in ("text", "layout", "figures", "tables", "tool_calls", "stop"):
        assert k in out
    assert out["text"] == "OK"
    assert out["layout"] == ["h1", "p"]
    assert out["tool_calls"] == 1
    assert out["stop"] == "stop"
    # Auth gate:
    assert captured["allow_side_effects"] == {"read"}
    assert captured["actor"] == "doc_perceiver"
    # Tool surface:
    tool_names = [t.name for t in captured["tools"]]
    assert tool_names == ["pdf_render"]
