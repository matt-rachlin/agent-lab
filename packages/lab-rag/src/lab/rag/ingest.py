"""Document ingestion + a per-vertical KB-build interface (WS4-M1).

Turns raw source material (plain text, markdown, PDF) into a
:class:`SourceDocument`: an ordered list of :class:`Block` s, each carrying a
:class:`Location` (page / section / char-span / block-index) back into a single
canonical ``text`` string. That canonical string is what the provenance-aware
chunker (:mod:`lab.rag.provenance_chunk`) chunks, so every chunk resolves to an
exact verbatim source span — precisely what the WS2 document-grounding
verifier (V1) checks a citation against.

Format dispatch is table-driven. Plain text and markdown are handled fully.
PDF is handled via ``pymupdf`` (a declared ``lab-rag`` dependency); if the
import ever fails at runtime, :func:`ingest` raises a clear
:class:`PdfDependencyError` rather than a cryptic ``ImportError``. New parsers
(OCR / scanned-form / table extractors — later WS4 milestones) register through
:func:`register_parser` without touching this module.

:func:`build_kb` is the thin per-vertical wrapper that hands the
provenance-carrying chunks to the existing ``lab-rag`` embedder + LanceDB index
(:mod:`lab.rag.embedder` / :mod:`lab.rag.index`). It reuses those modules
verbatim; the only new thing it contributes is provenance-preserving rows.
"""

from __future__ import annotations

import importlib
import json
import re
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any

from pydantic import BaseModel

from lab.rag import CHUNK_FORMAT_VERSION, DEFAULT_EMBED_MODEL
from lab.rag._util import sha256_bytes, utcnow_iso
from lab.rag.chunker import _split_into_sections, strip_frontmatter
from lab.rag.embedder import EmbedResult, build_bm25, embed_texts, sparse_for_text
from lab.rag.index import replace_table

if TYPE_CHECKING:
    from lab.rag.provenance_chunk import ProvenanceChunk


# ---------------------------------------------------------------------------
# Data model.
# ---------------------------------------------------------------------------


class Location(BaseModel):
    """Where a span sits in its source document.

    ``char_start`` / ``char_end`` are half-open character offsets into the
    owning :class:`SourceDocument`'s canonical ``text`` (so
    ``text[char_start:char_end]`` is the verbatim span). ``block_index`` is the
    ordinal of the enclosing :class:`Block`. ``page`` is 1-based (PDF only;
    ``None`` for text/markdown). ``section`` is the markdown heading path
    (empty for text/PDF).
    """

    block_index: int
    char_start: int
    char_end: int
    page: int | None = None
    section: tuple[str, ...] = ()


class Block(BaseModel):
    """One parsed unit of a source document (a paragraph, a markdown section,
    or a PDF page), with its :class:`Location`.
    """

    text: str
    location: Location


class SourceDocument(BaseModel):
    """A parsed document: ordered :class:`Block` s over a canonical ``text``.

    Invariant maintained by every built-in parser::

        text[b.location.char_start : b.location.char_end] == b.text   # for all blocks

    ``text`` (not the concatenation of blocks) is the authority — blocks index
    into it. The provenance chunker chunks ``text`` directly, which is what
    keeps chunk spans and block spans in the same coordinate system.
    """

    source_id: str
    format: str
    title: str
    blocks: list[Block]
    text: str

    def full_text(self) -> str:
        """The canonical document text the chunker operates on."""
        return self.text


# ---------------------------------------------------------------------------
# Parser registry.
# ---------------------------------------------------------------------------

#: A parser maps ``(raw_bytes, source_id)`` to a :class:`SourceDocument`.
Parser = Callable[[bytes, str], SourceDocument]

_PARSERS: dict[str, Parser] = {}


def register_parser(fmt: str, fn: Parser) -> None:
    """Register (or override) the parser for ``fmt``.

    The clean seam for later WS4 parsers (OCR, scanned-form, table). Example::

        register_parser("scanned-pdf", my_ocr_parser)
        doc = ingest(raw_bytes, "invoice-42", format="scanned-pdf")
    """
    _PARSERS[fmt] = fn


def registered_formats() -> list[str]:
    """Sorted list of formats with a registered parser."""
    return sorted(_PARSERS)


# ---------------------------------------------------------------------------
# Plain text.
# ---------------------------------------------------------------------------

_PARA_SEP = re.compile(r"\n[ \t]*\n")


def _text_blocks(full_text: str) -> list[Block]:
    """Split plain text into paragraph blocks, preserving char offsets."""
    blocks: list[Block] = []
    pos = 0
    bi = 0
    for m in _PARA_SEP.finditer(full_text):
        seg = full_text[pos : m.start()]
        if seg.strip():
            blocks.append(
                Block(
                    text=seg,
                    location=Location(block_index=bi, char_start=pos, char_end=m.start()),
                )
            )
            bi += 1
        pos = m.end()
    tail = full_text[pos:]
    if tail.strip():
        blocks.append(
            Block(
                text=tail,
                location=Location(block_index=bi, char_start=pos, char_end=len(full_text)),
            )
        )
    if not blocks:
        # Whitespace-only / empty doc: keep a single covering block so the
        # SourceDocument still round-trips.
        blocks.append(
            Block(
                text=full_text,
                location=Location(block_index=0, char_start=0, char_end=len(full_text)),
            )
        )
    return blocks


def _parse_text(data: bytes, source_id: str) -> SourceDocument:
    full = data.decode("utf-8", errors="replace")
    return SourceDocument(
        source_id=source_id,
        format="text",
        title=source_id,
        blocks=_text_blocks(full),
        text=full,
    )


# ---------------------------------------------------------------------------
# Markdown.
# ---------------------------------------------------------------------------

_FM_TITLE_RE = re.compile(r"^title:\s*['\"]?(.+?)['\"]?\s*$", re.MULTILINE)
_H1_RE = re.compile(r"^#\s+(.+?)\s*$", re.MULTILINE)


def _markdown_title(full_text: str, source_id: str) -> str:
    """Prefer YAML front-matter ``title``, then the first ``# `` heading,
    then the ``source_id``.
    """
    body, _ = strip_frontmatter(full_text)
    if body != full_text:
        fm_block = full_text[: len(full_text) - len(body)]
        m = _FM_TITLE_RE.search(fm_block)
        if m:
            return m.group(1).strip()
    h = _H1_RE.search(body)
    if h:
        return h.group(1).strip()
    return source_id


def _markdown_blocks(full_text: str) -> list[Block]:
    """One block per markdown heading-section (reusing the chunker's own
    section splitter so blocks line up with how the chunker sees the doc).
    Char offsets point back into ``full_text`` (front-matter included).
    """
    body, base = strip_frontmatter(full_text)
    sections = _split_into_sections(body)
    blocks: list[Block] = []
    for i, sec in enumerate(sections):
        blocks.append(
            Block(
                text=sec.text,
                location=Location(
                    block_index=i,
                    char_start=base + sec.start,
                    char_end=base + sec.end,
                    section=tuple(sec.path),
                ),
            )
        )
    if not blocks:
        blocks.append(
            Block(
                text=full_text,
                location=Location(block_index=0, char_start=0, char_end=len(full_text)),
            )
        )
    return blocks


def _parse_markdown(data: bytes, source_id: str) -> SourceDocument:
    full = data.decode("utf-8", errors="replace")
    return SourceDocument(
        source_id=source_id,
        format="markdown",
        title=_markdown_title(full, source_id),
        blocks=_markdown_blocks(full),
        text=full,
    )


# ---------------------------------------------------------------------------
# PDF (via pymupdf — a declared lab-rag dependency).
# ---------------------------------------------------------------------------


class PdfDependencyError(RuntimeError):
    """Raised when PDF ingestion is requested but ``pymupdf`` can't be imported."""


#: Module names tried, in order, to load PyMuPDF. Overridable in tests to
#: exercise the missing-dependency path without uninstalling the package.
_PYMUPDF_MODNAMES: tuple[str, ...] = ("pymupdf", "fitz")


def _load_pymupdf() -> Any:
    last: ImportError | None = None
    for name in _PYMUPDF_MODNAMES:
        try:
            return importlib.import_module(name)
        except ImportError as exc:
            last = exc
    raise PdfDependencyError(
        f"PDF ingestion needs pymupdf (a declared lab-rag dependency); import failed: {last}"
    )


def _parse_pdf(data: bytes, source_id: str) -> SourceDocument:
    pymupdf = _load_pymupdf()
    doc = pymupdf.open(stream=data, filetype="pdf")
    try:
        meta = doc.metadata or {}
        title = (meta.get("title") or "").strip() or source_id
        blocks: list[Block] = []
        parts: list[str] = []
        cursor = 0
        sep = "\n\n"
        for pno in range(doc.page_count):
            page = doc.load_page(pno)
            page_text = str(page.get_text())
            if cursor > 0:
                parts.append(sep)
                cursor += len(sep)
            start = cursor
            parts.append(page_text)
            cursor += len(page_text)
            blocks.append(
                Block(
                    text=page_text,
                    location=Location(
                        block_index=pno,
                        char_start=start,
                        char_end=cursor,
                        page=pno + 1,
                    ),
                )
            )
        full = "".join(parts)
    finally:
        doc.close()
    return SourceDocument(
        source_id=source_id,
        format="pdf",
        title=title,
        blocks=blocks,
        text=full,
    )


register_parser("text", _parse_text)
register_parser("markdown", _parse_markdown)
register_parser("pdf", _parse_pdf)


# ---------------------------------------------------------------------------
# Format detection + dispatch.
# ---------------------------------------------------------------------------

_SUFFIX_FORMAT: dict[str, str] = {
    ".txt": "text",
    ".text": "text",
    ".md": "markdown",
    ".markdown": "markdown",
    ".mdown": "markdown",
    ".pdf": "pdf",
}


def _format_from_suffix(suffix: str) -> str | None:
    return _SUFFIX_FORMAT.get(suffix.lower())


def _sniff_format(data: bytes) -> str | None:
    if data[:5] == b"%PDF-":
        return "pdf"
    return None


def _read_source(source: str | Path | bytes | bytearray) -> tuple[bytes, str | None]:
    """Return ``(raw_bytes, inferred_format)``.

    ``str`` / ``Path`` are read from disk (format inferred from suffix, then
    magic bytes). ``bytes`` are used verbatim (format inferred from magic bytes
    only — the caller should pass ``format=`` for raw text vs markdown).
    """
    if isinstance(source, (bytes, bytearray)):
        data = bytes(source)
        return data, _sniff_format(data)
    path = Path(source)
    data = path.read_bytes()
    return data, _format_from_suffix(path.suffix) or _sniff_format(data)


def ingest(
    source: str | Path | bytes | bytearray,
    source_id: str,
    *,
    format: str | None = None,
    title: str | None = None,
) -> SourceDocument:
    """Parse ``source`` into a :class:`SourceDocument`.

    Parameters
    ----------
    source:
        A filesystem path (``str`` / :class:`~pathlib.Path`) or raw ``bytes``.
    source_id:
        Stable identifier carried onto every chunk's provenance (a citation
        key). Not necessarily a path.
    format:
        Explicit format (``"text"`` / ``"markdown"`` / ``"pdf"`` / a
        custom-registered one). When omitted, inferred from the path suffix
        and/or magic bytes; falls back to ``"text"``.
    title:
        Override the parser-derived title.

    Raises
    ------
    PdfDependencyError:
        If PDF ingestion is requested but ``pymupdf`` can't be imported.
    ValueError:
        If no parser is registered for the resolved format.
    """
    data, inferred = _read_source(source)
    fmt = format or inferred or "text"
    parser = _PARSERS.get(fmt)
    if parser is None:
        raise ValueError(f"no parser registered for format {fmt!r}; known: {registered_formats()}")
    doc = parser(data, source_id)
    if title is not None:
        doc = doc.model_copy(update={"title": title})
    return doc


# ---------------------------------------------------------------------------
# Per-vertical KB build (thin wrapper over embedder + index).
# ---------------------------------------------------------------------------

#: An embedder maps a list of chunk texts to an :class:`EmbedResult`.
Embedder = Callable[[list[str]], EmbedResult]


@dataclass
class KbBuildResult:
    kb_dir: Path
    source_count: int
    chunk_count: int
    dims: int


def _default_embedder(model: str) -> Embedder:
    def _embed(texts: list[str]) -> EmbedResult:
        return embed_texts(texts, model=model, use_cache=False)

    return _embed


def _row_for(
    pc: ProvenanceChunk,
    doc: SourceDocument,
    *,
    sha: str,
    retrieved_at: str,
    authority: str,
) -> dict[str, Any]:
    """Build a LanceDB row matching :func:`lab.rag.index._schema`, carrying the
    chunk's provenance (``source_id`` + char span + section path).
    """
    loc = pc.location
    chunk = pc.chunk
    return {
        "chunk_id": chunk.chunk_id,
        "source_id": pc.source_id,
        "source_url": f"kb://{pc.source_id}",
        "source_sha256": sha,
        "retrieved_at": retrieved_at,
        "doc_path": doc.source_id,
        "section_path": list(loc.section),
        "byte_start": int(loc.char_start),
        "byte_end": int(loc.char_end),
        "text": chunk.text,
        "title": doc.title,
        "summary": "",
        "keywords": [],
        "prerequisites": [],
        "tokens": int(chunk.tokens),
        "chunk_format_version": int(CHUNK_FORMAT_VERSION),
        "authority": authority,
        "parent_chunk_id": chunk.parent_id or "",
        "child_index": chunk.child_index if chunk.child_index is not None else -1,
        "is_parent": bool(chunk.is_parent),
        "hype_questions": [],
        "hype_vectors": [],
    }


def _write_min_manifest(
    kb_dir: Path,
    *,
    source_count: int,
    chunk_count: int,
    dims: int,
    embed_model: str,
) -> None:
    from lab.rag.manifest import Manifest, write_manifest

    manifest = Manifest(
        name=kb_dir.name,
        slug=kb_dir.name,
        description="Built via lab.rag.ingest.build_kb (provenance-preserving).",
        status="sealed",
    )
    manifest.models.embedding.name = embed_model
    manifest.models.embedding.dimensions = dims
    manifest.stats.source_count = source_count
    manifest.stats.chunk_count = chunk_count
    write_manifest(kb_dir / "manifest.yaml", manifest)


def build_kb(
    docs: list[SourceDocument],
    kb_dir: str | Path,
    *,
    embedder: Embedder | None = None,
    embed_model: str = DEFAULT_EMBED_MODEL,
    authority: str = "community",
    target_tokens: int = 512,
    overlap_tokens: int = 64,
    write_manifest: bool = True,
) -> KbBuildResult:
    """Chunk ``docs`` provenance-preserving, embed, and write the LanceDB index.

    Reuses :mod:`lab.rag.embedder` (dense + BM25 sparse) and
    :mod:`lab.rag.index` (LanceDB writer). Every emitted row carries its
    ``source_id`` + char span + section path, so a later
    :func:`lab.rag.provenance_chunk.resolve_span` (or a V1 citation check)
    resolves to the exact source text.

    ``embedder`` is a test/ablation seam: pass a callable to avoid the live
    Ollama round-trip. Defaults to the lab's Ollama embedder.
    """
    from lab.rag.provenance_chunk import provenance_chunks

    kb_dir = Path(kb_dir)
    rows: list[dict[str, Any]] = []
    for doc in docs:
        sha = sha256_bytes(doc.text.encode("utf-8"))
        retrieved_at = utcnow_iso()
        for pc in provenance_chunks(
            doc, target_tokens=target_tokens, overlap_tokens=overlap_tokens
        ):
            rows.append(_row_for(pc, doc, sha=sha, retrieved_at=retrieved_at, authority=authority))

    if not rows:
        raise ValueError("build_kb: no chunks produced from the supplied documents")

    texts = [r["text"] for r in rows]
    embed = embedder or _default_embedder(embed_model)
    result = embed(texts)
    if len(result.vectors) != len(rows):
        raise ValueError(
            f"build_kb: embedder returned {len(result.vectors)} vectors for {len(rows)} chunks"
        )
    dims = result.dimensions

    bm, doc_tokens = build_bm25(texts)
    for i, row in enumerate(rows):
        row["vector"] = result.vectors[i]
        row["sparse_json"] = json.dumps(sparse_for_text(bm, doc_tokens[i]))

    kb_dir.mkdir(parents=True, exist_ok=True)
    replace_table(kb_dir, rows, dims)
    if write_manifest:
        _write_min_manifest(
            kb_dir,
            source_count=len(docs),
            chunk_count=len(rows),
            dims=dims,
            embed_model=embed_model,
        )

    return KbBuildResult(
        kb_dir=kb_dir,
        source_count=len(docs),
        chunk_count=len(rows),
        dims=dims,
    )


__all__ = [
    "Block",
    "Embedder",
    "KbBuildResult",
    "Location",
    "Parser",
    "PdfDependencyError",
    "SourceDocument",
    "build_kb",
    "ingest",
    "register_parser",
    "registered_formats",
]
