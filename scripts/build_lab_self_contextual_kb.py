# EXP_PERSISTENCE_EXEMPT  # TODO 2026-06-20: migrate to lab.platform.exp_persistence.ExpRun
# LABJOBS_EXEMPT: batch KB build — no per-cell sweep loop.
"""Build a contextual-retrieval variant of the lab-self KB.

Wave 1 RAG #5 smoke test. Mirrors ``scripts/build_lab_self_kb.py`` but:
  * Runs the contextual chunker: each chunk's embedded text is prefixed
    with an LLM-authored "where does this chunk fit?" paragraph.
  * Records ``contextual_retrieval=True`` in the manifest's ChunkerSpec
    so kb_query / retrievers know the embedded text is summary-augmented.
  * Caches per-chunk summaries via :class:`lab.rag.cache.RagCache`
    (Tier 3) so re-runs over the same docs are free.

Default target dir: ``~/db/kb/lab-self-contextual/``.

Idempotent — re-running rebuilds the LanceDB table. The summary cache
makes the LLM phase a no-op after the first pass over each document.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
import time
from pathlib import Path
from typing import Any

from lab.core._jobs_shim import Job
from lab.rag import CHUNK_FORMAT_VERSION, DEFAULT_EMBED_DIMS, DEFAULT_EMBED_MODEL, KB_FORMAT_VERSION
from lab.rag.cache import RagCache
from lab.rag.chunker import DEFAULT_CONTEXTUAL_SUMMARIZER_MODEL, chunk_document_contextual
from lab.rag.embedder import build_bm25, embed_texts, sparse_for_text
from lab.rag.index import replace_table

# Reuse the source-discovery + frontmatter helpers from the plain builder.
sys.path.insert(0, str(Path(__file__).parent))
from build_lab_self_kb import (
    DOCS_ROOT,
    _authority_for,
    _doc_title,
    _iter_docs,
    _utcnow_iso,
)

DEFAULT_KB_NAME = "lab-self-contextual"
DEFAULT_KB_ROOT = Path("~/db/kb").expanduser()


def _chunk_one_doc_contextual(
    path: Path,
    *,
    cache: RagCache,
    summarizer_model: str,
) -> list[dict[str, Any]]:
    """Read + contextual-chunk one markdown doc. Returns row dicts."""

    text = path.read_text(encoding="utf-8", errors="replace")
    if not text.strip():
        return []
    rel = path.relative_to(DOCS_ROOT).as_posix()
    title = _doc_title(text, path)
    authority = _authority_for(path)
    sha = hashlib.sha256(text.encode("utf-8")).hexdigest()
    source_url = f"docs://lab/{rel}"
    retrieved = _utcnow_iso()
    chunks = chunk_document_contextual(
        doc_path=rel,
        full_text=text,
        doc_title=title,
        target_tokens=512,
        overlap_tokens=64,
        summarizer_model=summarizer_model,
        cache=cache,
    )
    rows: list[dict[str, Any]] = []
    for c in chunks:
        rows.append(
            {
                "chunk_id": c.chunk_id,
                "source_id": rel,
                "source_url": source_url,
                "source_sha256": sha,
                "retrieved_at": retrieved,
                "doc_path": c.doc_path,
                "section_path": list(c.section_path),
                "byte_start": int(c.byte_start),
                "byte_end": int(c.byte_end),
                "text": c.text,
                "title": title,
                "summary": "",
                "keywords": [],
                "prerequisites": [],
                "tokens": int(c.tokens),
                "chunk_format_version": int(CHUNK_FORMAT_VERSION),
                "authority": authority,
                "parent_chunk_id": "",
                "child_index": -1,
                "is_parent": False,
                "hype_questions": [],
                "hype_vectors": [],
            }
        )
    return rows


def _write_manifest(
    kb_dir: Path,
    *,
    name: str,
    doc_count: int,
    chunk_count: int,
    summarizer_model: str,
) -> None:
    """Write a manifest.yaml that records contextual_retrieval=True."""

    manifest = {
        "kb_format_version": KB_FORMAT_VERSION,
        "chunk_format_version": CHUNK_FORMAT_VERSION,
        "name": name,
        "slug": name,
        "description": (
            "Contextual-retrieval variant of lab-self. Each chunk's "
            "embedded text is prefixed with an LLM-authored locator "
            "paragraph (Anthropic 2024-09)."
        ),
        "created_at": _utcnow_iso(),
        "last_refreshed_at": _utcnow_iso(),
        "status": "sealed",
        "build": {
            "prompt": (
                "Lab self-knowledge KB built from docs/ via "
                "scripts/build_lab_self_contextual_kb.py — contextual retrieval."
            ),
            "budget": {
                "max_pages": 1000,
                "max_tokens_embedded": 5_000_000,
                "max_wall_minutes": 60,
            },
            "agent": {
                "model": "scripts/build_lab_self_contextual_kb.py",
                "agent_file": "scripts/build_lab_self_contextual_kb.py",
                "trace": "build.log",
            },
        },
        "models": {
            "embedding": {
                "provider": "ollama",
                "name": DEFAULT_EMBED_MODEL,
                "quantization": "Q8_0",
                "dimensions": DEFAULT_EMBED_DIMS,
                "revision": None,
            },
            "enrichment": {"provider": "none", "name": "none"},
            "chunker": {
                "name": "structural-markdown",
                "version": 1,
                "target_tokens": 512,
                "overlap_tokens": 64,
                "contextual_retrieval": True,
                "contextual_summarizer_model": summarizer_model,
            },
        },
        "stats": {
            "doc_count": doc_count,
            "chunk_count": chunk_count,
        },
    }
    out = kb_dir / "manifest.yaml"
    out.parent.mkdir(parents=True, exist_ok=True)
    import yaml

    out.write_text(yaml.safe_dump(manifest, sort_keys=False), encoding="utf-8")


def build(
    *,
    kb_name: str = DEFAULT_KB_NAME,
    summarizer_model: str = DEFAULT_CONTEXTUAL_SUMMARIZER_MODEL,
    dry_run: bool = False,
    max_docs: int | None = None,
) -> dict[str, int]:
    docs = _iter_docs()
    if max_docs is not None:
        docs = docs[:max_docs]
    print(f"[lab-self-ctx] found {len(docs)} docs under {DOCS_ROOT}/", flush=True)
    if not docs:
        raise SystemExit("no docs found")

    cache = RagCache(kb_name="lab-self-contextual")

    t0 = time.monotonic()
    all_rows: list[dict[str, Any]] = []
    for i, path in enumerate(docs, 1):
        rows = _chunk_one_doc_contextual(path, cache=cache, summarizer_model=summarizer_model)
        all_rows.extend(rows)
        if i % 5 == 0 or i == len(docs):
            snap = cache.stats_snapshot()
            print(
                f"[lab-self-ctx] chunked {i}/{len(docs)} docs; "
                f"rows so far: {len(all_rows)}; "
                f"ctx cache hits/misses: {snap['ctx_hit']}/{snap['ctx_miss']}",
                flush=True,
            )
    chunk_seconds = time.monotonic() - t0
    print(
        f"[lab-self-ctx] chunked {len(all_rows)} rows in {chunk_seconds:.1f}s",
        flush=True,
    )
    if dry_run:
        print("[lab-self-ctx] DRY RUN — skipping embed/index/manifest.", flush=True)
        return {"docs": len(docs), "chunks": len(all_rows), "embedded": 0}

    t0 = time.monotonic()
    texts = [r["text"] for r in all_rows]
    print(
        f"[lab-self-ctx] embedding {len(texts)} chunks with {DEFAULT_EMBED_MODEL}...",
        flush=True,
    )

    def _progress(done: int, total: int) -> None:
        if done % 100 == 0 or done == total:
            print(f"[lab-self-ctx]   embedded {done}/{total}", flush=True)

    embed_result = embed_texts(
        texts, model=DEFAULT_EMBED_MODEL, progress=_progress, use_cache=False
    )
    embed_seconds = time.monotonic() - t0
    dims = embed_result.dimensions
    print(
        f"[lab-self-ctx] embedded {len(embed_result.vectors)} vectors @ dim={dims} "
        f"in {embed_seconds:.1f}s",
        flush=True,
    )

    print("[lab-self-ctx] computing BM25 (sparse) postings...", flush=True)
    bm, doc_tokens_list = build_bm25(texts)
    for i, row in enumerate(all_rows):
        row["vector"] = embed_result.vectors[i]
        sparse = sparse_for_text(bm, doc_tokens_list[i])
        row["sparse_json"] = json.dumps(sparse)

    kb_dir = DEFAULT_KB_ROOT / kb_name
    print(f"[lab-self-ctx] writing LanceDB index at {kb_dir}/index/...", flush=True)
    kb_dir.mkdir(parents=True, exist_ok=True)
    replace_table(kb_dir, all_rows, dims)

    chunks_dir = kb_dir / "chunks"
    chunks_dir.mkdir(parents=True, exist_ok=True)
    chunks_path = chunks_dir / "chunks.jsonl"
    with chunks_path.open("w", encoding="utf-8") as fh:
        for r in all_rows:
            slim = {k: v for k, v in r.items() if k not in {"vector", "hype_vectors"}}
            fh.write(json.dumps(slim) + "\n")
    print(f"[lab-self-ctx] wrote {chunks_path}", flush=True)

    _write_manifest(
        kb_dir,
        name=kb_name,
        doc_count=len(docs),
        chunk_count=len(all_rows),
        summarizer_model=summarizer_model,
    )
    print(f"[lab-self-ctx] wrote manifest at {kb_dir}/manifest.yaml", flush=True)
    snap = cache.stats_snapshot()
    print(
        f"[lab-self-ctx] cache final: hits={snap['ctx_hit']} misses={snap['ctx_miss']}",
        flush=True,
    )
    return {
        "docs": len(docs),
        "chunks": len(all_rows),
        "embedded": len(embed_result.vectors),
        "dims": dims,
        "ctx_hits": snap["ctx_hit"],
        "ctx_misses": snap["ctx_miss"],
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--name", default=DEFAULT_KB_NAME)
    parser.add_argument(
        "--summarizer-model",
        default=DEFAULT_CONTEXTUAL_SUMMARIZER_MODEL,
        help="LiteLLM-routable model id for chunk-context summaries.",
    )
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument(
        "--max-docs",
        type=int,
        default=None,
        help="Cap the number of source docs (smoke-test knob).",
    )
    args = parser.parse_args()

    with Job(label="build-lab-self-contextual-kb"):
        try:
            stats = build(
                kb_name=args.name,
                summarizer_model=args.summarizer_model,
                dry_run=args.dry_run,
                max_docs=args.max_docs,
            )
        except KeyboardInterrupt:
            print("interrupted", file=sys.stderr)
            return 130
    print(f"[lab-self-ctx] done: {stats}", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
