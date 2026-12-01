"""Provenance-preserving chunking (WS4-M2).

Wraps the existing markdown-structural chunker (:mod:`lab.rag.chunker`) so that
every emitted chunk carries a :class:`~lab.rag.ingest.Location` back to the
*exact* source span it came from — the ``source_id`` plus the character span
(and page, for PDFs) into the owning :class:`~lab.rag.ingest.SourceDocument`.

The load-bearing property, which the WS2 document-grounding verifier (V1)
checks a citation against::

    src_id, loc, exact = resolve_span(pchunk)
    assert exact == pchunk.text          # verbatim round-trip
    assert exact == doc.text[loc.char_start : loc.char_end]

This holds because :func:`lab.rag.chunker.chunk_document` (FLAT mode) records
character offsets into the document text such that
``full_text[chunk.byte_start:chunk.byte_end] == chunk.text``, and this module
carries those offsets through unchanged. The underlying chunker is not modified
— it is wrapped.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from lab.rag.chunker import Chunk, chunk_document
from lab.rag.ingest import Location

if TYPE_CHECKING:
    from lab.rag.ingest import Block, SourceDocument


@dataclass
class ProvenanceChunk:
    """A chunk plus its provenance back to the source document.

    ``source_text`` is a shared reference to the owning document's canonical
    text (all chunks from one document share the same immutable ``str``, so
    this costs one pointer per chunk, not a copy). :func:`resolve_span` slices
    it to recover the verbatim span, proving the citation resolves independently
    of the (possibly transformed) chunk body.
    """

    chunk: Chunk
    source_id: str
    location: Location
    source_text: str = field(repr=False)

    @property
    def chunk_id(self) -> str:
        return self.chunk.chunk_id

    @property
    def text(self) -> str:
        return self.chunk.text

    def verify(self) -> bool:
        """True iff the resolved source span matches the chunk text verbatim."""
        _, _, exact = resolve_span(self)
        return exact == self.chunk.text


def _containing_block(blocks: list[Block], char_pos: int) -> Block | None:
    """The block whose char span contains ``char_pos``.

    Falls back to the last block that starts at or before ``char_pos`` (handles
    a chunk boundary landing on an inter-block separator), then to the first
    block, then to ``None`` for an empty document.
    """
    fallback: Block | None = None
    for b in blocks:
        loc = b.location
        if loc.char_start <= char_pos < loc.char_end:
            return b
        if loc.char_start <= char_pos:
            fallback = b
    if fallback is not None:
        return fallback
    return blocks[0] if blocks else None


def _locate(chunk: Chunk, doc: SourceDocument) -> Location:
    """Map a chunk's char span to a :class:`Location`.

    ``section`` comes from the chunker's own ``section_path`` (more precise than
    the enclosing block's). ``page`` / ``block_index`` come from the block that
    contains the chunk's start offset.
    """
    block = _containing_block(doc.blocks, chunk.byte_start)
    block_index = block.location.block_index if block is not None else -1
    page = block.location.page if block is not None else None
    return Location(
        block_index=block_index,
        char_start=chunk.byte_start,
        char_end=chunk.byte_end,
        page=page,
        section=tuple(chunk.section_path),
    )


def provenance_chunks(
    doc: SourceDocument,
    *,
    target_tokens: int = 512,
    overlap_tokens: int = 64,
    hard_cap_factor: int = 2,
    min_merge_tokens: int = 80,
) -> list[ProvenanceChunk]:
    """Chunk ``doc`` (FLAT mode) and attach provenance to every chunk.

    FLAT mode is deliberate: it preserves the ``text == source[span]`` identity
    that :func:`resolve_span` and the V1 verifier rely on. (Contextual /
    parent-child modes prepend or restructure text, breaking that identity — a
    separate concern from citable spans.)
    """
    chunks = chunk_document(
        doc_path=doc.source_id,
        full_text=doc.text,
        target_tokens=target_tokens,
        overlap_tokens=overlap_tokens,
        hard_cap_factor=hard_cap_factor,
        min_merge_tokens=min_merge_tokens,
    )
    out: list[ProvenanceChunk] = []
    for c in chunks:
        out.append(
            ProvenanceChunk(
                chunk=c,
                source_id=doc.source_id,
                location=_locate(c, doc),
                source_text=doc.text,
            )
        )
    return out


def resolve_span(pchunk: ProvenanceChunk) -> tuple[str, Location, str]:
    """Resolve a chunk to ``(source_id, location, exact_text)``.

    ``exact_text`` is sliced from the source document's canonical text using the
    chunk's stored char span — so it is the verbatim source span, byte-for-byte
    what a citation must point at. This is the function the V1 document-grounding
    verifier calls to fetch the span a claim cites.
    """
    loc = pchunk.location
    exact = pchunk.source_text[loc.char_start : loc.char_end]
    return pchunk.source_id, loc, exact


__all__ = [
    "ProvenanceChunk",
    "provenance_chunks",
    "resolve_span",
]
