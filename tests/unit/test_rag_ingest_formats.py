"""WS4-M1: document ingestion — text / markdown / PDF + the parser seam."""

from __future__ import annotations

from pathlib import Path

import pytest

from lab.rag import ingest as ing
from lab.rag.ingest import (
    Block,
    Location,
    PdfDependencyError,
    SourceDocument,
    ingest,
    register_parser,
    registered_formats,
)


def _assert_blocks_roundtrip(doc: SourceDocument) -> None:
    """Every block's char span must slice its own text out of the canonical text."""
    for b in doc.blocks:
        loc = b.location
        assert doc.text[loc.char_start : loc.char_end] == b.text


# --------------------------------------------------------------------------- text


def test_ingest_text_from_path(tmp_path: Path) -> None:
    p = tmp_path / "note.txt"
    p.write_text("First paragraph here.\n\nSecond paragraph, longer.\n", encoding="utf-8")

    doc = ingest(p, "note-1")

    assert doc.format == "text"
    assert doc.source_id == "note-1"
    assert len(doc.blocks) == 2
    assert doc.blocks[0].text.strip() == "First paragraph here."
    assert doc.blocks[1].text.strip().startswith("Second paragraph")
    assert [b.location.block_index for b in doc.blocks] == [0, 1]
    _assert_blocks_roundtrip(doc)


def test_ingest_text_from_bytes_default_format() -> None:
    doc = ingest(b"just some plain bytes", "b1")
    assert doc.format == "text"
    assert doc.text == "just some plain bytes"
    _assert_blocks_roundtrip(doc)


def test_ingest_empty_text_keeps_covering_block() -> None:
    doc = ingest(b"   \n  ", "empty")
    assert len(doc.blocks) == 1
    _assert_blocks_roundtrip(doc)


# ----------------------------------------------------------------------- markdown


MD = """---
title: My Doc Title
tags: [a, b]
---

# Heading One

Intro text under heading one.

## Sub A

Content of sub A.

## Sub B

Content of sub B.
"""


def test_ingest_markdown_from_path(tmp_path: Path) -> None:
    p = tmp_path / "doc.md"
    p.write_text(MD, encoding="utf-8")

    doc = ingest(p, "doc-1")

    assert doc.format == "markdown"
    assert doc.title == "My Doc Title"  # from front-matter
    # Section paths captured for at least one block.
    assert any(b.location.section for b in doc.blocks)
    assert any(b.location.section == ("Heading One", "Sub A") for b in doc.blocks)
    _assert_blocks_roundtrip(doc)


def test_markdown_title_falls_back_to_first_heading() -> None:
    doc = ingest(b"# Only A Heading\n\nbody text\n", "d2", format="markdown")
    assert doc.title == "Only A Heading"
    _assert_blocks_roundtrip(doc)


def test_title_override() -> None:
    doc = ingest(b"# H\n\nbody\n", "d3", format="markdown", title="Overridden")
    assert doc.title == "Overridden"


def test_suffix_detection_markdown(tmp_path: Path) -> None:
    p = tmp_path / "x.markdown"
    p.write_text("# T\n\nbody\n", encoding="utf-8")
    assert ingest(p, "x").format == "markdown"


# ---------------------------------------------------------------------------- pdf


def test_pdf_missing_dependency_raises_clear_error(monkeypatch: pytest.MonkeyPatch) -> None:
    # Force the pymupdf loader to fail as if the dep were absent.
    monkeypatch.setattr(ing, "_PYMUPDF_MODNAMES", ("definitely_not_a_real_module_xyz",))
    with pytest.raises(PdfDependencyError, match="PDF ingestion needs pymupdf"):
        ingest(b"%PDF-1.4 fake", "pdf-1", format="pdf")


def _make_pdf(pages: list[str]) -> bytes:
    pymupdf = pytest.importorskip("pymupdf")
    doc = pymupdf.open()
    for text in pages:
        page = doc.new_page()
        page.insert_text((72, 72), text)
    data: bytes = doc.tobytes()
    doc.close()
    return data


def test_pdf_ingest_real(monkeypatch: pytest.MonkeyPatch) -> None:
    pytest.importorskip("pymupdf")
    data = _make_pdf(["Page one content.", "Page two content."])

    # magic-byte sniffing should route raw bytes to the pdf parser.
    doc = ingest(data, "pdf-real")

    assert doc.format == "pdf"
    assert len(doc.blocks) == 2
    assert doc.blocks[0].location.page == 1
    assert doc.blocks[1].location.page == 2
    assert "Page one" in doc.blocks[0].text
    assert "Page two" in doc.blocks[1].text
    _assert_blocks_roundtrip(doc)


# ------------------------------------------------------------------- parser seam


def test_register_parser_seam() -> None:
    def _upper_parser(data: bytes, source_id: str) -> SourceDocument:
        full = data.decode("utf-8").upper()
        return SourceDocument(
            source_id=source_id,
            format="shouty",
            title=source_id,
            blocks=[
                Block(
                    text=full,
                    location=Location(block_index=0, char_start=0, char_end=len(full)),
                )
            ],
            text=full,
        )

    register_parser("shouty", _upper_parser)
    assert "shouty" in registered_formats()

    doc = ingest(b"hello", "s1", format="shouty")
    assert doc.format == "shouty"
    assert doc.text == "HELLO"


def test_unknown_format_raises() -> None:
    with pytest.raises(ValueError, match="no parser registered"):
        ingest(b"x", "u1", format="no-such-format")
