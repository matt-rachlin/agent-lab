"""Body-scoped KB pipeline: ``build_recipe`` → ingest→chunk→embed→seal → digest.

Charter gap #2 (Bundle-owned knowledge). This module takes a :class:`BuildRecipe`
(sources + chunking config + embedder id), drives the existing lab-rag machinery
(:mod:`lab.rag.chunker`, :mod:`lab.rag.embedder`, :mod:`lab.rag.index`), seals a
LanceDB build at a **content-addressed** location, and returns a :class:`SealedKB`
whose ``digest`` an Agent-System Bundle manifest embeds by reference. This is what
makes a Bundle a self-contained artifact: body + tools + its *own* knowledge.

Design — content addressing (matches ``lab.heddle.bundle.manifest.compute_digest``):

* The **digest is computed over the deterministic build inputs**, not the sealed
  float vectors — ``sha256:`` over canonical JSON of (schema tag, embedder id/dims,
  chunk config, resolved sources by content-sha, and the deterministic chunk table).
  Chunk ids are derived from ``(source_id, byte range, text)`` — never a random ULID —
  so the same recipe over the same source bytes yields the same digest even across
  embedder float jitter. Same recipe ⇒ same digest; any source/config byte change ⇒
  a new digest ⇒ a new sealed KB directory.
* The sealed KB lands at ``<kb_root>/<name>/<digest12>/`` so two builds of the same
  recipe collapse onto one directory and a changed recipe never clobbers the old KB.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, model_validator

from lab.rag import (
    CHUNK_FORMAT_VERSION,
    DEFAULT_EMBED_DIMS,
    DEFAULT_EMBED_MODEL,
    KB_FORMAT_VERSION,
)
from lab.rag import (
    kb_root as default_kb_root,
)
from lab.rag._util import utcnow_iso
from lab.rag.chunker import ChunkMode, chunk_document
from lab.rag.embedder import EmbedResult, build_bm25, embed_texts, sparse_for_text
from lab.rag.index import replace_table
from lab.rag.manifest import (
    ChunkerSpec,
    EmbeddingModel,
    Manifest,
    Models,
    SourceEntry,
    Stats,
    write_manifest,
)

#: A callable that turns a batch of texts into an :class:`EmbedResult`. The
#: default wraps :func:`lab.rag.embedder.embed_texts`; tests inject a
#: deterministic fake so no model is loaded. The whole build path routes its
#: embeddings through this seam.
EmbedFn = Callable[[list[str]], EmbedResult]

#: Bumped on any change to how the content digest is computed. Folded into the
#: digest payload so a digest-algorithm change mints new addresses.
BUILD_SCHEMA = "kb-build/1"


class _Frozen(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class RecipeSource(_Frozen):
    """One source document in a recipe.

    Provide exactly one of ``text`` (inline content) or ``path`` (a file read at
    build time). ``source_id`` is the stable logical name the KB rows carry.
    """

    source_id: str
    text: str | None = None
    path: str | None = None
    title: str = ""
    authority: str = "community"

    @model_validator(mode="after")
    def _exactly_one_origin(self) -> RecipeSource:
        if (self.text is None) == (self.path is None):
            raise ValueError(
                f"source {self.source_id!r} must set exactly one of text/path "
                f"(got text={self.text is not None}, path={self.path is not None})"
            )
        return self


class BuildRecipe(_Frozen):
    """The declarative input to :func:`seal_kb` — sources + chunking + embedder.

    A recipe is *the spec* for a body-scoped KB. It is content-addressable: the
    same recipe over the same source bytes produces the same sealed KB digest.
    """

    name: str
    sources: tuple[RecipeSource, ...]
    target_tokens: int = 512
    overlap_tokens: int = 64
    mode: Literal["flat", "parent_child"] = "flat"
    embedder_model: str = DEFAULT_EMBED_MODEL
    embedder_dims: int = DEFAULT_EMBED_DIMS

    @model_validator(mode="after")
    def _non_empty(self) -> BuildRecipe:
        if not self.sources:
            raise ValueError("a build_recipe needs at least one source")
        ids = [s.source_id for s in self.sources]
        if len(set(ids)) != len(ids):
            raise ValueError(f"duplicate source_id in recipe {self.name!r}: {ids}")
        return self

    def resolved_sources(self) -> list[dict[str, Any]]:
        """Resolve each source to its content + sha256 (reads ``path`` sources).

        Returns dicts with ``source_id``, ``text``, ``sha256``, ``title``,
        ``authority`` — sorted by ``source_id`` for a deterministic order.
        """
        out: list[dict[str, Any]] = []
        for s in self.sources:
            if s.text is not None:
                text = s.text
            else:
                assert s.path is not None  # guarded by RecipeSource validator
                text = Path(s.path).expanduser().read_text(encoding="utf-8", errors="replace")
            out.append(
                {
                    "source_id": s.source_id,
                    "text": text,
                    "sha256": hashlib.sha256(text.encode("utf-8")).hexdigest(),
                    "title": s.title or s.source_id,
                    "authority": s.authority,
                }
            )
        out.sort(key=lambda d: str(d["source_id"]))
        return out

    def canonical_json(self) -> str:
        """The compact, content-referential recipe stored in ``KnowledgeBaseRef.build_recipe``.

        Sources are pinned by ``sha256`` (not full text) so the recipe stays small
        and self-describing while the sealed LanceDB — addressed by digest — holds
        the actual content.
        """
        payload = {
            "schema": BUILD_SCHEMA,
            "name": self.name,
            "target_tokens": self.target_tokens,
            "overlap_tokens": self.overlap_tokens,
            "mode": self.mode,
            "embedder_model": self.embedder_model,
            "embedder_dims": self.embedder_dims,
            "sources": [
                {
                    "source_id": s["source_id"],
                    "sha256": s["sha256"],
                    "title": s["title"],
                    "authority": s["authority"],
                }
                for s in self.resolved_sources()
            ],
        }
        return json.dumps(payload, sort_keys=True, separators=(",", ":"))


@dataclass(frozen=True)
class SealedKB:
    """The result of a sealed body-scoped KB build.

    ``digest`` is the ``sha256:``-form content address the ASB manifest embeds;
    ``recipe_json`` is the canonical recipe for ``KnowledgeBaseRef.build_recipe``;
    ``kb_dir`` is the on-disk content-addressed LanceDB location.
    """

    name: str
    digest: str
    recipe_json: str
    kb_dir: Path
    doc_count: int
    chunk_count: int
    dims: int


def _deterministic_chunk_id(source_id: str, byte_start: int, byte_end: int, text: str) -> str:
    """A reproducible chunk id — never a random ULID, so the build is byte-stable."""
    h = hashlib.sha256(f"{source_id}\x00{byte_start}\x00{byte_end}\x00{text}".encode())
    return h.hexdigest()[:24]


def _chunk_rows(recipe: BuildRecipe, resolved: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Chunk every resolved source into LanceDB-ready row dicts (no embeddings yet)."""
    mode = ChunkMode.PARENT_CHILD if recipe.mode == "parent_child" else ChunkMode.FLAT
    retrieved = utcnow_iso()
    rows: list[dict[str, Any]] = []
    for src in resolved:
        source_id = str(src["source_id"])
        text = str(src["text"])
        if not text.strip():
            continue
        chunks = chunk_document(
            doc_path=source_id,
            full_text=text,
            target_tokens=recipe.target_tokens,
            overlap_tokens=recipe.overlap_tokens,
            mode=mode,
        )
        # The chunker mints random ULID chunk ids and children reference their
        # parent by that ULID. Re-key every chunk to a deterministic id derived
        # from its content, and carry the same remap onto ``parent_chunk_id`` so
        # parent-child linkage survives (and the sealed table is reproducible).
        id_map = {
            c.chunk_id: _deterministic_chunk_id(source_id, c.byte_start, c.byte_end, c.text)
            for c in chunks
        }
        for c in chunks:
            cid = id_map[c.chunk_id]
            parent_id = id_map.get(c.parent_id, "") if c.parent_id else ""
            rows.append(
                {
                    "chunk_id": cid,
                    "source_id": source_id,
                    "source_url": f"kb://{recipe.name}/{source_id}",
                    "source_sha256": str(src["sha256"]),
                    "retrieved_at": retrieved,
                    "doc_path": c.doc_path,
                    "section_path": list(c.section_path),
                    "byte_start": int(c.byte_start),
                    "byte_end": int(c.byte_end),
                    "text": c.text,
                    "title": str(src["title"]),
                    "summary": "",
                    "keywords": [],
                    "prerequisites": [],
                    "tokens": int(c.tokens),
                    "chunk_format_version": int(CHUNK_FORMAT_VERSION),
                    "authority": str(src["authority"]),
                    "parent_chunk_id": parent_id,
                    "child_index": int(c.child_index) if c.child_index is not None else -1,
                    "is_parent": bool(c.is_parent),
                    "hype_questions": [],
                    "hype_vectors": [],
                }
            )
    return rows


def compute_kb_digest(recipe: BuildRecipe, rows: list[dict[str, Any]]) -> str:
    """Content address of the build — ``sha256:`` over its deterministic inputs.

    Excludes the float vectors (embedder-jitter-sensitive) and includes the
    reproducible chunk table, so ``same recipe + same source bytes ⇒ same digest``.
    """
    chunk_table = sorted(
        (
            {
                "chunk_id": r["chunk_id"],
                "source_id": r["source_id"],
                "section_path": r["section_path"],
                "byte_start": r["byte_start"],
                "byte_end": r["byte_end"],
                "tokens": r["tokens"],
                "text_sha256": hashlib.sha256(str(r["text"]).encode("utf-8")).hexdigest(),
                "parent_chunk_id": r["parent_chunk_id"],
                "child_index": r["child_index"],
                "is_parent": r["is_parent"],
            }
            for r in rows
        ),
        key=lambda d: str(d["chunk_id"]),
    )
    payload = {
        "schema": BUILD_SCHEMA,
        "chunk_format_version": int(CHUNK_FORMAT_VERSION),
        "embedder_model": recipe.embedder_model,
        "embedder_dims": recipe.embedder_dims,
        "target_tokens": recipe.target_tokens,
        "overlap_tokens": recipe.overlap_tokens,
        "mode": recipe.mode,
        "sources": [
            {"source_id": s["source_id"], "sha256": s["sha256"]} for s in recipe.resolved_sources()
        ],
        "chunks": chunk_table,
    }
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return "sha256:" + hashlib.sha256(canonical).hexdigest()


def _digest12(digest: str) -> str:
    """The short hex slug used in the content-addressed directory name."""
    return digest.split(":", 1)[-1][:12]


def _write_kb_manifest(
    kb_dir: Path,
    *,
    recipe: BuildRecipe,
    digest: str,
    resolved: list[dict[str, Any]],
    embed: EmbedResult,
    doc_count: int,
    chunk_count: int,
) -> None:
    """Write a sealed lab-rag ``manifest.yaml`` so the KB is a first-class RAG KB."""
    manifest = Manifest(
        kb_format_version=KB_FORMAT_VERSION,
        chunk_format_version=CHUNK_FORMAT_VERSION,
        name=recipe.name,
        slug=recipe.name,
        description=f"Body-scoped KB sealed from build_recipe {recipe.name!r} ({BUILD_SCHEMA}).",
        status="sealed",
        kb_version=digest,
        models=Models(
            embedding=EmbeddingModel(
                provider="ollama",
                name=recipe.embedder_model,
                dimensions=embed.dimensions,
            ),
            chunker=ChunkerSpec(
                target_tokens=recipe.target_tokens,
                overlap_tokens=recipe.overlap_tokens,
                mode=recipe.mode,
            ),
        ),
        sources=[
            SourceEntry(
                id=str(s["source_id"]),
                url=f"kb://{recipe.name}/{s['source_id']}",
                type="webfetch",
                fetcher="kb_pipeline",
                sha256=str(s["sha256"]),
                bytes=len(str(s["text"]).encode("utf-8")),
                authority="community",
                inclusion_rationale="declared in build_recipe",
            )
            for s in resolved
        ],
        stats=Stats(
            source_count=doc_count,
            chunk_count=chunk_count,
        ),
    )
    write_manifest(kb_dir / "manifest.yaml", manifest)


def seal_kb(
    recipe: BuildRecipe,
    *,
    kb_root: Path | str | None = None,
    embed_fn: EmbedFn | None = None,
) -> SealedKB:
    """Run ``recipe`` through ingest→chunk→embed→seal and return a :class:`SealedKB`.

    Steps: resolve sources → chunk (reusing :func:`lab.rag.chunker.chunk_document`)
    → compute the content digest over the deterministic chunk table → embed via
    ``embed_fn`` (default: real Ollama :func:`~lab.rag.embedder.embed_texts`) →
    BM25 sparse → seal a LanceDB table at ``<kb_root>/<name>/<digest12>/`` → write
    the sealed manifest + ``chunks.jsonl``.

    ``embed_fn`` is the injection seam for tests (a deterministic fake avoids
    loading a model). No feature flag disables embedding on the production path —
    the default embedder is always the real one.
    """
    root = (
        Path(kb_root).expanduser() if kb_root is not None else Path(default_kb_root()).expanduser()
    )
    resolved = recipe.resolved_sources()
    rows = _chunk_rows(recipe, resolved)
    if not rows:
        raise ValueError(
            f"recipe {recipe.name!r} produced no chunks — refusing to seal an empty KB"
        )

    digest = compute_kb_digest(recipe, rows)
    kb_dir = root / recipe.name / _digest12(digest)
    kb_dir.mkdir(parents=True, exist_ok=True)

    texts = [str(r["text"]) for r in rows]
    embed = (
        embed_fn or (lambda ts: embed_texts(ts, model=recipe.embedder_model, use_cache=False))
    )(texts)
    if len(embed.vectors) != len(rows):
        raise RuntimeError(f"embedder returned {len(embed.vectors)} vectors for {len(rows)} chunks")

    bm, doc_tokens = build_bm25(texts)
    for i, row in enumerate(rows):
        row["vector"] = list(embed.vectors[i])
        row["sparse_json"] = json.dumps(sparse_for_text(bm, doc_tokens[i]))

    replace_table(kb_dir, rows, embed.dimensions)

    chunks_path = kb_dir / "chunks" / "chunks.jsonl"
    chunks_path.parent.mkdir(parents=True, exist_ok=True)
    with chunks_path.open("w", encoding="utf-8") as fh:
        for r in rows:
            slim = {k: v for k, v in r.items() if k not in {"vector", "hype_vectors"}}
            fh.write(json.dumps(slim) + "\n")

    doc_count = len(resolved)
    _write_kb_manifest(
        kb_dir,
        recipe=recipe,
        digest=digest,
        resolved=resolved,
        embed=embed,
        doc_count=doc_count,
        chunk_count=len(rows),
    )

    return SealedKB(
        name=recipe.name,
        digest=digest,
        recipe_json=recipe.canonical_json(),
        kb_dir=kb_dir,
        doc_count=doc_count,
        chunk_count=len(rows),
        dims=embed.dimensions,
    )


# --------------------------------------------------------------------------- #
# Retrieval-eval certification
# --------------------------------------------------------------------------- #


@dataclass(frozen=True)
class Probe:
    """One certification probe: a query and the ``source_id`` it should retrieve."""

    query: str
    expected_source_id: str


@dataclass(frozen=True)
class CertResult:
    """Certification outcome over a probe set."""

    n_probes: int
    recall_at_1: float
    recall_at_k: float
    k: int
    hits: tuple[bool, ...]

    @property
    def passed(self) -> bool:
        """A KB certifies iff every probe recalls its source within top-k."""
        return self.n_probes > 0 and self.recall_at_k >= 1.0


def certify_kb(
    kb_dir: Path,
    probes: list[Probe],
    *,
    k: int = 5,
    model: str | None = None,
) -> CertResult:
    """Certify a sealed KB against a probe set via :func:`lab.rag.index.hybrid_query`.

    Runs each probe query and checks whether a hit belonging to the expected
    ``source_id`` appears in the top-1 / top-k. Matching is by the row's
    ``source_url`` (``kb://<name>/<source_id>``), which :func:`seal_kb` sets.

    Reuses the real retrieval path (dense + BM25 fusion); in tests the query
    embedding is routed through the same fake embedder as the build via a
    monkeypatch of :func:`lab.rag.index.embed_texts`.
    """
    from lab.rag.index import hybrid_query

    if not probes:
        return CertResult(n_probes=0, recall_at_1=0.0, recall_at_k=0.0, k=k, hits=())

    hits_at_1 = 0
    hits_at_k = 0
    per_probe: list[bool] = []
    for probe in probes:
        results = hybrid_query(kb_dir, probe.query, k=k, model=model, rerank=False)
        suffix = f"/{probe.expected_source_id}"
        ranked_ids = [h.source_url for h in results]
        got_k = any(url.endswith(suffix) for url in ranked_ids[:k])
        got_1 = bool(ranked_ids) and ranked_ids[0].endswith(suffix)
        if got_1:
            hits_at_1 += 1
        if got_k:
            hits_at_k += 1
        per_probe.append(got_k)

    n = len(probes)
    return CertResult(
        n_probes=n,
        recall_at_1=hits_at_1 / n,
        recall_at_k=hits_at_k / n,
        k=k,
        hits=tuple(per_probe),
    )
