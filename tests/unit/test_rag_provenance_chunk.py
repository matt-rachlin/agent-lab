"""WS4-M2: provenance-preserving chunking + citable-span round-trip."""

from __future__ import annotations

from pathlib import Path

from lab.rag.embedder import EmbedResult
from lab.rag.index import count_rows
from lab.rag.ingest import build_kb, ingest
from lab.rag.provenance_chunk import provenance_chunks, resolve_span

LONG_MD = (
    """# Alpha

"""
    + ("Alpha body sentence number {}. ".replace("{}", "x") * 40)
    + """

## Beta

"""
    + ("Beta body sentence. " * 40)
    + """

## Gamma

"""
    + ("Gamma body sentence. " * 40)
    + "\n"
)


def _make_doc(tmp_path: Path, text: str, name: str, fmt: str = "markdown"):
    p = tmp_path / name
    p.write_text(text, encoding="utf-8")
    return ingest(p, name, format=fmt)


def test_provenance_roundtrip_markdown(tmp_path: Path) -> None:
    doc = _make_doc(tmp_path, LONG_MD, "long.md")
    pcs = provenance_chunks(doc, target_tokens=40, overlap_tokens=8)

    assert len(pcs) > 1  # long doc must split into multiple chunks

    for pc in pcs:
        src_id, loc, exact = resolve_span(pc)
        assert src_id == doc.source_id
        # The resolved span is verbatim the chunk text.
        assert exact == pc.text
        # And it is exactly the source slice.
        assert exact == doc.text[loc.char_start : loc.char_end]
        # The exact span must appear verbatim in the original source.
        assert exact in doc.text
        assert pc.verify()


def test_provenance_roundtrip_plain_text(tmp_path: Path) -> None:
    body = "\n\n".join(f"Paragraph {i} with some words in it." for i in range(30))
    doc = _make_doc(tmp_path, body, "para.txt", fmt="text")
    pcs = provenance_chunks(doc, target_tokens=30, overlap_tokens=4)

    assert pcs
    for pc in pcs:
        _, loc, exact = resolve_span(pc)
        assert exact == pc.text
        assert exact == doc.text[loc.char_start : loc.char_end]


def test_provenance_carries_section_path(tmp_path: Path) -> None:
    doc = _make_doc(tmp_path, LONG_MD, "sec.md")
    pcs = provenance_chunks(doc, target_tokens=40)
    sections = {pc.location.section for pc in pcs}
    # Beta / Gamma are ## sub-headings under the # Alpha heading.
    assert ("Alpha", "Beta") in sections
    assert ("Alpha", "Gamma") in sections


def test_provenance_page_for_pdf(tmp_path: Path) -> None:
    import pytest

    pymupdf = pytest.importorskip("pymupdf")
    pdf = pymupdf.open()
    for text in ("First page words here. " * 20, "Second page words here. " * 20):
        page = pdf.new_page()
        page.insert_text((72, 72), text)
    data = pdf.tobytes()
    pdf.close()

    doc = ingest(data, "pdf-prov")
    pcs = provenance_chunks(doc, target_tokens=30)
    assert pcs
    pages = {pc.location.page for pc in pcs}
    # Every chunk resolves to a page number (PDF provenance).
    assert None not in pages
    for pc in pcs:
        _, loc, exact = resolve_span(pc)
        assert exact == doc.text[loc.char_start : loc.char_end]


# ------------------------------------------------------------------ build_kb wiring


def _stub_embedder(dims: int):
    def _embed(texts: list[str]) -> EmbedResult:
        # Deterministic, offline vectors — no Ollama call.
        vecs: list[list[float]] = []
        for t in texts:
            base = float(len(t) % 7 + 1)
            vecs.append([base + i for i in range(dims)])
        return EmbedResult(model="stub", dimensions=dims, vectors=vecs)

    return _embed


def test_build_kb_wires_into_index(tmp_path: Path) -> None:
    doc1 = _make_doc(tmp_path, LONG_MD, "kb1.md")
    doc2 = _make_doc(
        tmp_path,
        "\n\n".join(f"Doc two paragraph {i}." for i in range(10)),
        "kb2.txt",
        fmt="text",
    )
    kb_dir = tmp_path / "kb"

    result = build_kb(
        [doc1, doc2],
        kb_dir,
        embedder=_stub_embedder(8),
        target_tokens=40,
    )

    assert result.dims == 8
    assert result.chunk_count > 0
    assert result.source_count == 2
    # Rows actually landed in the LanceDB table.
    assert count_rows(kb_dir) == result.chunk_count
    # Manifest was written and is queryable.
    assert (kb_dir / "manifest.yaml").is_file()


def test_build_kb_provenance_in_rows(tmp_path: Path) -> None:
    import lancedb

    doc = _make_doc(tmp_path, LONG_MD, "prov.md")
    kb_dir = tmp_path / "kb2"
    build_kb([doc], kb_dir, embedder=_stub_embedder(4), target_tokens=40)

    tbl = lancedb.connect(str(kb_dir / "index")).open_table("chunks")
    rows = tbl.to_arrow().to_pylist()
    assert rows
    for r in rows:
        # Every row carries provenance back to the source span.
        assert r["source_id"] == "prov.md"
        assert r["byte_end"] > r["byte_start"]
        assert doc.text[r["byte_start"] : r["byte_end"]] == r["text"]


def test_build_kb_empty_raises(tmp_path: Path) -> None:
    import pytest

    empty = ingest(b"", "empty-doc", format="text")
    # A whitespace/empty doc yields no chunks -> build refuses.
    with pytest.raises(ValueError, match="no chunks produced"):
        build_kb([empty], tmp_path / "kbx", embedder=_stub_embedder(4))
