# EXP_PERSISTENCE_EXEMPT  # TODO 2026-06-22: builder, not a cell-loop sweep; migrate if it grows EXP-shaped.
"""Build the ``lab-papers`` knowledge base from ``~/lab/papers/``.

Sibling of the ``lab-self`` KB. Where lab-self indexes the lab's own
charter / ADRs / EXPs / findings / runbooks (internal), ``lab-papers``
indexes the user-curated paper reading queue at ``~/lab/papers/`` —
arxiv-prefixed markdown summaries (e.g. ``2402.02057-lookahead-decoding.md``).

Feeds:
    * the paperq TUI's "find papers about X" surface,
    * any research-assistant agent answering "what does the literature
      already say about X" before web search.

Layout written:

    ~/db/kb/lab-papers/
        manifest.yaml          # KB manifest (v1, status: sealed)
        index/                 # LanceDB table with embeddings + BM25

Idempotent: re-runs rebuild the LanceDB table from scratch via
``lab.rag.index.replace_table``. The embedder is Ollama's
``qwen3-embedding:8b-q8_0`` (same as lab-self for embedding-space
parity at query time).

GPU coordination: gated on ``gpu_lease.wait_for_gpu_free`` so the
embedding step queues behind any active sweep / build (EXP-046c on
pueue 290 and the lean-tactics build on pueue 291 at the time of
authoring). Pass ``--gpu-timeout-min`` to set the wait (default 30).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from lab.rag import CHUNK_FORMAT_VERSION, DEFAULT_EMBED_DIMS, DEFAULT_EMBED_MODEL, KB_FORMAT_VERSION
from lab.rag.chunker import chunk_document
from lab.rag.embedder import build_bm25, embed_texts, sparse_for_text
from lab.rag.index import replace_table

DEFAULT_KB_NAME = "lab-papers"
DEFAULT_KB_ROOT = Path("~/db/kb").expanduser()
PAPERS_ROOT = Path("~/lab/papers").expanduser()

# Filenames look like "2402.02057-lookahead-decoding.md" — the leading
# token before the first dash is the arxiv id. Used to synthesize the
# source_url so each chunk links back to its arxiv abstract page.
_ARXIV_ID_RE = re.compile(r"^(\d{4}\.\d{4,5})(?:-|$)")


def _iter_papers() -> list[Path]:
    """Walk ``~/lab/papers/`` for ``.md`` files (recursive, in case
    subdirs get added later)."""
    if not PAPERS_ROOT.is_dir():
        raise SystemExit(f"papers root not found: {PAPERS_ROOT}")
    return sorted(p for p in PAPERS_ROOT.rglob("*.md") if p.is_file())


def _frontmatter_field(text: str, field: str) -> str | None:
    """Pluck a single top-level frontmatter field. Returns None if missing."""
    m = re.match(r"^---\n(.*?)\n---\n", text, re.DOTALL)
    if not m:
        return None
    block = m.group(1)
    pat = re.compile(rf"^{re.escape(field)}:\s*['\"]?(.+?)['\"]?\s*$", re.MULTILINE)
    fm = pat.search(block)
    return fm.group(1).strip() if fm else None


def _doc_title(text: str, path: Path) -> str:
    """Prefer frontmatter ``title``; fall back to first H1; then filename stem."""
    fm = _frontmatter_field(text, "title")
    if fm:
        return fm
    for line in text.splitlines()[:60]:
        if line.startswith("# "):
            return line[2:].strip()
    return path.stem


def _arxiv_id(path: Path) -> str | None:
    m = _ARXIV_ID_RE.match(path.name)
    return m.group(1) if m else None


def _source_url(path: Path) -> str:
    """Synthesize an arxiv abs URL when the filename starts with an arxiv id;
    otherwise a local-style URL so the chunk still has a citable handle."""
    aid = _arxiv_id(path)
    if aid:
        return f"https://arxiv.org/abs/{aid}"
    rel = path.relative_to(PAPERS_ROOT).as_posix()
    return f"papers://lab/{rel}"


def _utcnow_iso() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _chunk_one_paper(path: Path) -> list[dict[str, Any]]:
    """Read + chunk one paper. Returns a list of row dicts (no embedding)."""
    text = path.read_text(encoding="utf-8", errors="replace")
    if not text.strip():
        return []
    rel = path.relative_to(PAPERS_ROOT).as_posix()
    title = _doc_title(text, path)
    sha = hashlib.sha256(text.encode("utf-8")).hexdigest()
    source_url = _source_url(path)
    retrieved = _utcnow_iso()
    chunks = chunk_document(doc_path=rel, full_text=text, target_tokens=512, overlap_tokens=64)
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
                # Curated external sources: useful but not authoritative
                # like lab's own ADRs / runbooks. ``community`` matches the
                # lab-self convention for exp/log/scout.
                "authority": "community",
                "parent_chunk_id": "",
                "child_index": -1,
                "is_parent": False,
                "hype_questions": [],
                "hype_vectors": [],
            }
        )
    return rows


def _write_manifest(kb_dir: Path, *, name: str, doc_count: int, chunk_count: int) -> None:
    """Write a minimal v1 manifest matching the lab-self shape so the
    kb-builder MCP server's typed Manifest model accepts it."""
    manifest = {
        "kb_format_version": int(KB_FORMAT_VERSION),
        "chunk_format_version": int(CHUNK_FORMAT_VERSION),
        "name": name,
        "slug": name,
        "description": (
            "User-curated paper reading queue under ~/lab/papers/. "
            "Indexes arxiv-prefixed markdown notes (titles, abstracts, "
            "and reading-summary bullets). Use this for 'what does the "
            "literature already say about X' before web search; pair "
            "with lab-self for 'what does the lab itself already know'."
        ),
        "created_at": _utcnow_iso(),
        "last_refreshed_at": _utcnow_iso(),
        "status": "sealed",
        "build": {
            "prompt": "Lab papers KB built from ~/lab/papers/ via scripts/build_lab_papers_kb.py",
            "budget": {
                "max_pages": 2000,
                "max_tokens_embedded": 5_000_000,
                "max_wall_minutes": 60,
            },
            "agent": {
                "model": "scripts/build_lab_papers_kb.py",
                "agent_file": "scripts/build_lab_papers_kb.py",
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


def _wait_for_gpu(timeout_sec: int) -> None:
    """Block until GPU usage drops below threshold or ``timeout_sec``
    elapses. Ollama would otherwise evict a loaded model (e.g. EXP-046c's
    deepseek-r1:7b) to make room for qwen3-embedding:8b-q8_0, which would
    crash the active sweep mid-flight."""
    try:
        from lab.platform.gpu_probe import gpu_busy, wait_for_gpu_free
    except ImportError:
        print("[lab-papers] gpu_lease not available; skipping wait", flush=True)
        return
    # Lower threshold than the default 2000 MB so a small sentence-
    # transformer load (e.g. the lean-tactics build's qwen3-0.6b at
    # ~1.5 GB) still counts as "busy" — we don't want to compete with
    # ANY in-flight embedding work.
    threshold = 500
    if not gpu_busy(threshold_mb=threshold):
        return
    minutes = timeout_sec // 60
    print(
        f"[lab-papers] GPU busy; waiting up to {minutes} min for it to free "
        f"(threshold={threshold} MB)...",
        flush=True,
    )
    if not wait_for_gpu_free(threshold_mb=threshold, timeout_sec=timeout_sec):
        raise RuntimeError(f"GPU still busy after {minutes} min wait; aborting lab-papers build")
    print("[lab-papers] GPU free; proceeding", flush=True)


def build(
    *, kb_name: str = DEFAULT_KB_NAME, dry_run: bool = False, gpu_timeout_sec: int = 1800
) -> dict[str, int]:
    """Build the lab-papers KB. Returns a stats dict."""
    papers = _iter_papers()
    print(f"[lab-papers] found {len(papers)} papers under {PAPERS_ROOT}/", flush=True)
    if not papers:
        raise SystemExit("no papers found — refusing to build empty KB")

    # labjobs progress for live visibility.
    try:
        from lab.platform.labjobs import Job
    except Exception:
        Job = None  # type: ignore[misc,assignment]

    labjob = Job("lab-papers KB build") if Job is not None else None
    if labjob is not None:
        labjob.__enter__()

    try:
        chunk_bar = labjob.bar("chunk_papers", total=len(papers)) if labjob is not None else None
        t0 = time.monotonic()
        all_rows: list[dict[str, Any]] = []
        for i, path in enumerate(papers, 1):
            rows = _chunk_one_paper(path)
            all_rows.extend(rows)
            if chunk_bar is not None and (i % 10 == 0 or i == len(papers)):
                chunk_bar.update(i, message=f"{path.name} ({len(all_rows)} rows)")
        chunk_seconds = time.monotonic() - t0
        print(
            f"[lab-papers] chunked {len(all_rows)} rows from {len(papers)} "
            f"papers in {chunk_seconds:.1f}s",
            flush=True,
        )
        if dry_run:
            print("[lab-papers] DRY RUN — not embedding, not writing manifest/index.", flush=True)
            return {"docs": len(papers), "chunks": len(all_rows), "embedded": 0}

        _wait_for_gpu(gpu_timeout_sec)

        t0 = time.monotonic()
        texts = [r["text"] for r in all_rows]
        print(
            f"[lab-papers] embedding {len(texts)} chunks with {DEFAULT_EMBED_MODEL}...",
            flush=True,
        )
        embed_bar = labjob.bar("embed_chunks", total=len(texts)) if labjob is not None else None

        def _progress(done: int, total: int) -> None:
            if embed_bar is not None and (done % 50 == 0 or done == total):
                embed_bar.update(done, message=f"{done}/{total}")

        embed_result = embed_texts(
            texts, model=DEFAULT_EMBED_MODEL, progress=_progress, use_cache=False
        )
        embed_seconds = time.monotonic() - t0
        dims = embed_result.dimensions
        print(
            f"[lab-papers] embedded {len(embed_result.vectors)} vectors @ dim={dims} "
            f"in {embed_seconds:.1f}s",
            flush=True,
        )

        print("[lab-papers] computing BM25 (sparse) postings...", flush=True)
        bm, doc_tokens_list = build_bm25(texts)
        for i, row in enumerate(all_rows):
            row["vector"] = embed_result.vectors[i]
            sparse = sparse_for_text(bm, doc_tokens_list[i])
            row["sparse_json"] = json.dumps(sparse)

        kb_dir = DEFAULT_KB_ROOT / kb_name
        print(f"[lab-papers] writing LanceDB index at {kb_dir}/index/...", flush=True)
        kb_dir.mkdir(parents=True, exist_ok=True)
        replace_table(kb_dir, all_rows, dims)
        _write_manifest(kb_dir, name=kb_name, doc_count=len(papers), chunk_count=len(all_rows))
        if labjob is not None:
            labjob.log(f"done: {len(all_rows)} chunks -> {kb_dir}")
        print(f"[lab-papers] wrote {len(all_rows)} chunks to {kb_dir}", flush=True)
        return {"docs": len(papers), "chunks": len(all_rows), "embedded": len(embed_result.vectors)}
    finally:
        if labjob is not None:
            labjob.__exit__(None, None, None)


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--name", default=DEFAULT_KB_NAME, help="KB name (default: lab-papers)")
    p.add_argument(
        "--dry-run",
        action="store_true",
        help="Walk + chunk only; skip embedding, write nothing.",
    )
    p.add_argument(
        "--gpu-timeout-min",
        type=int,
        default=30,
        help=(
            "Minutes to wait for the GPU to free before aborting (default 30). "
            "Pass a multi-hour value (e.g. 3000) to queue behind a long-running "
            "sweep like EXP-046c (pueue 290) and the lean-tactics build "
            "(pueue 291)."
        ),
    )
    args = p.parse_args(argv)
    stats = build(
        kb_name=args.name, dry_run=args.dry_run, gpu_timeout_sec=args.gpu_timeout_min * 60
    )
    print(
        f"[lab-papers] done: docs={stats['docs']} chunks={stats['chunks']} "
        f"embedded={stats['embedded']}",
        flush=True,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
