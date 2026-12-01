# EXP_PERSISTENCE_EXEMPT  # TODO 2026-06-20: migrate to lab.platform.exp_persistence.ExpRun
"""Build the `lab-self` knowledge base from the lab's own docs/.

Wave 1 item 4 from plan-master-2026-06-17. Indexes the lab's charter,
ADRs, experiments, findings, runbooks, logs, plans, protocols, SOPs,
model cards, and reports so any body with kb_query can ask
"what does the lab already know about X" before hitting web search.

Layout produced:

    ~/db/kb/lab-self/
        manifest.yaml          # KB manifest (v1)
        chunks/chunks.jsonl    # raw chunks (no embeddings)
        index/                 # LanceDB table with embeddings + BM25

Skips ``docs/research/*`` because those are external research surveys,
not lab-internal state.

Idempotent: re-running rebuilds the LanceDB table from scratch.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from lab.rag import CHUNK_FORMAT_VERSION, DEFAULT_EMBED_DIMS, DEFAULT_EMBED_MODEL, KB_FORMAT_VERSION
from lab.rag.chunker import chunk_document
from lab.rag.embedder import build_bm25, embed_texts, sparse_for_text
from lab.rag.index import replace_table

#: Where the KB lands. ~/db/kb/<name>/ matches LAB_KB_ROOT default.
DEFAULT_KB_NAME = "lab-self"
DEFAULT_KB_ROOT = Path("~/db/kb").expanduser()
#: Docs root.
DOCS_ROOT = Path("/data/lab/code/docs")

#: Directories under docs/ that ARE the lab-self corpus. Anything not on this
#: allowlist is skipped (e.g. docs/research/ — external surveys).
LAB_SELF_DIRS: tuple[str, ...] = (
    "adr",
    "exp",
    "findings",
    "runbooks",
    "log",
    "plans",
    "postmortems",
    "protocols",
    "sops",
    "model-cards",
    "models",
    "reports",
    "datasets",
    "references",
    "writeups",
    "scout",
)
#: Top-level files (immediate children of docs/) that are part of lab-self.
LAB_SELF_TOP_FILES: tuple[str, ...] = (
    "charter.md",
    "domains.md",
    "index.md",
    "roadmap-2026-06.md",
    "steward-architecture.md",
)


def _iter_docs() -> list[Path]:
    """Walk docs/ and yield every .md path on the lab-self allowlist."""
    out: list[Path] = []
    for name in LAB_SELF_TOP_FILES:
        p = DOCS_ROOT / name
        if p.is_file():
            out.append(p)
    for d in LAB_SELF_DIRS:
        root = DOCS_ROOT / d
        if not root.is_dir():
            continue
        out.extend(p for p in root.rglob("*.md") if p.is_file())
    return sorted(out)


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
    """Prefer frontmatter title; fall back to first heading; then filename."""
    fm = _frontmatter_field(text, "title")
    if fm:
        return fm
    for line in text.splitlines()[:80]:
        if line.startswith("# "):
            return line[2:].strip()
    return path.stem


def _authority_for(path: Path) -> str:
    """Map doc category → authority tag (used for kb_query authority filtering).

    ADRs / findings / runbooks / charter / sops / plans / protocols are
    'official' — they're the lab's authoritative decisions / playbooks.
    Experiments and logs are 'community' — they're state, not norms.
    """
    parts = path.relative_to(DOCS_ROOT).parts
    top = parts[0]
    if top in {"adr", "findings", "runbooks", "sops", "protocols", "plans"}:
        return "official"
    if top in {"log", "exp", "scout", "postmortems"}:
        return "community"
    if path.name in LAB_SELF_TOP_FILES:
        return "official"
    return "community"


def _utcnow_iso() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _chunk_one_doc(path: Path) -> list[dict[str, Any]]:
    """Read + chunk one markdown doc. Returns a list of row dicts (no embedding)."""
    text = path.read_text(encoding="utf-8", errors="replace")
    if not text.strip():
        return []
    rel = path.relative_to(DOCS_ROOT).as_posix()
    title = _doc_title(text, path)
    authority = _authority_for(path)
    sha = hashlib.sha256(text.encode("utf-8")).hexdigest()
    source_url = f"docs://lab/{rel}"  # internal URL — readable, kb-only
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
                # vector/sparse_json filled in by the embedding pass.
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


def _write_manifest(kb_dir: Path, *, name: str, doc_count: int, chunk_count: int) -> None:
    """Write a minimal v1 manifest.yaml so kb_query sees the KB as queryable."""
    manifest = {
        "kb_format_version": KB_FORMAT_VERSION,
        "chunk_format_version": CHUNK_FORMAT_VERSION,
        "name": name,
        "slug": name,
        "description": (
            "The lab's own corpus — charter, ADRs, experiments, findings, "
            "runbooks, logs, plans, protocols, SOPs, model cards. Use this "
            "to answer 'what does the lab already know about X' before web "
            "search."
        ),
        "created_at": _utcnow_iso(),
        "last_refreshed_at": _utcnow_iso(),
        "status": "sealed",
        "build": {
            "prompt": "Lab self-knowledge KB built from docs/ via scripts/build_lab_self_kb.py",
            "budget": {
                "max_pages": 1000,
                "max_tokens_embedded": 5_000_000,
                "max_wall_minutes": 60,
            },
            "agent": {
                "model": "scripts/build_lab_self_kb.py",
                "agent_file": "scripts/build_lab_self_kb.py",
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
    # Minimal YAML emit so we don't pull in ruamel for this script.
    import yaml

    out.write_text(yaml.safe_dump(manifest, sort_keys=False), encoding="utf-8")


def _wait_for_gpu(timeout_sec: int) -> None:
    """Block until GPU usage drops below threshold or ``timeout_sec`` elapses.

    Mirrors ``build_lab_papers_kb._wait_for_gpu``: Ollama would otherwise evict
    a loaded model to make room for qwen3-embedding:8b-q8_0 (~10 GB), crashing
    any active sweep mid-flight. A tight 500 MB threshold means we queue behind
    even a small sentence-transformer load, not just a big one.
    """
    try:
        from lab.platform.gpu_probe import gpu_busy, wait_for_gpu_free
    except ImportError:
        print("[lab-self] gpu_lease not available; skipping wait", flush=True)
        return
    threshold = 500
    if not gpu_busy(threshold_mb=threshold):
        return
    minutes = timeout_sec // 60
    print(
        f"[lab-self] GPU busy; waiting up to {minutes} min for it to free "
        f"(threshold={threshold} MB)...",
        flush=True,
    )
    if not wait_for_gpu_free(threshold_mb=threshold, timeout_sec=timeout_sec):
        raise RuntimeError(f"GPU still busy after {minutes} min wait; aborting lab-self build")
    print("[lab-self] GPU free; proceeding", flush=True)


def build(
    *, kb_name: str = DEFAULT_KB_NAME, dry_run: bool = False, gpu_timeout_sec: int = 1800
) -> dict[str, int]:
    """Build the lab-self KB. Returns a stats dict."""
    docs = _iter_docs()
    print(f"[lab-self] found {len(docs)} docs under {DOCS_ROOT}/", flush=True)
    if not docs:
        raise SystemExit("no docs found — refusing to build empty KB")

    # labjobs card: chunking + a GPU embedding pass over the lab's own corpus is
    # minutes of model work; register it so it's visible on the board (ADR-077).
    from lab.platform.labjobs import Job

    with Job.submit(
        title="lab-self KB build",
        kind="pipeline",
        description=(
            "Chunk + embed the lab's own docs/ (charter, ADRs, EXPs, findings, "
            "runbooks, logs) into the lab-self LanceDB KB."
        ),
        links={"kb": kb_name},
    ) as job:
        chunk_bar = job.bar("chunk_docs", total=len(docs))
        t0 = time.monotonic()
        all_rows: list[dict[str, Any]] = []
        for i, path in enumerate(docs, 1):
            rows = _chunk_one_doc(path)
            all_rows.extend(rows)
            if i % 20 == 0 or i == len(docs):
                chunk_bar.update(i, message=f"{path.name} ({len(all_rows)} rows)")
                print(
                    f"[lab-self] chunked {i}/{len(docs)} docs; rows so far: {len(all_rows)}",
                    flush=True,
                )
        chunk_seconds = time.monotonic() - t0
        print(f"[lab-self] chunked {len(all_rows)} rows in {chunk_seconds:.1f}s", flush=True)
        if dry_run:
            print("[lab-self] DRY RUN — not embedding, not writing manifest/index.", flush=True)
            return {"docs": len(docs), "chunks": len(all_rows), "embedded": 0}

        # Queue behind any in-flight GPU work before loading the embedder.
        _wait_for_gpu(gpu_timeout_sec)

        # Embed in batches via Ollama. The embedder handles 4B fallback if 8B
        # OOMs; we keep batch small so a single failure doesn't waste a lot.
        t0 = time.monotonic()
        texts = [r["text"] for r in all_rows]
        print(f"[lab-self] embedding {len(texts)} chunks with {DEFAULT_EMBED_MODEL}...", flush=True)
        embed_bar = job.bar("embed_chunks", total=len(texts))

        def _progress(done: int, total: int) -> None:
            if done % 100 == 0 or done == total:
                embed_bar.update(done, message=f"{done}/{total}")
                print(f"[lab-self]   embedded {done}/{total}", flush=True)

        embed_result = embed_texts(
            texts, model=DEFAULT_EMBED_MODEL, progress=_progress, use_cache=False
        )
        embed_seconds = time.monotonic() - t0
        dims = embed_result.dimensions
        print(
            f"[lab-self] embedded {len(embed_result.vectors)} vectors @ dim={dims} "
            f"in {embed_seconds:.1f}s",
            flush=True,
        )

        # BM25 (sparse) for hybrid query.
        print("[lab-self] computing BM25 (sparse) postings...", flush=True)
        bm, doc_tokens_list = build_bm25(texts)
        for i, row in enumerate(all_rows):
            row["vector"] = embed_result.vectors[i]
            sparse = sparse_for_text(bm, doc_tokens_list[i])
            row["sparse_json"] = json.dumps(sparse)

        kb_root = DEFAULT_KB_ROOT
        kb_dir = kb_root / kb_name
        print(f"[lab-self] writing LanceDB index at {kb_dir}/index/...", flush=True)
        kb_dir.mkdir(parents=True, exist_ok=True)
        replace_table(kb_dir, all_rows, dims)

        # Also dump raw chunks.jsonl for inspection / reproducibility.
        chunks_dir = kb_dir / "chunks"
        chunks_dir.mkdir(parents=True, exist_ok=True)
        chunks_path = chunks_dir / "chunks.jsonl"
        with chunks_path.open("w", encoding="utf-8") as fh:
            for r in all_rows:
                # Don't write the vector to JSONL — too big and recoverable.
                slim = {k: v for k, v in r.items() if k not in {"vector", "hype_vectors"}}
                fh.write(json.dumps(slim) + "\n")
        print(f"[lab-self] wrote {chunks_path}", flush=True)

        _write_manifest(kb_dir, name=kb_name, doc_count=len(docs), chunk_count=len(all_rows))
        print(f"[lab-self] wrote manifest at {kb_dir}/manifest.yaml", flush=True)
        job.log(f"done: {len(all_rows)} chunks -> {kb_dir}")
        return {
            "docs": len(docs),
            "chunks": len(all_rows),
            "embedded": len(embed_result.vectors),
            "dims": dims,
        }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--name", default=DEFAULT_KB_NAME, help="KB name (slug).")
    parser.add_argument(
        "--dry-run", action="store_true", help="Chunk only; skip embedding/index/manifest."
    )
    parser.add_argument(
        "--gpu-timeout-min",
        type=int,
        default=30,
        help="Minutes to wait for the GPU to free before aborting the embed step (default 30).",
    )
    args = parser.parse_args()
    try:
        stats = build(
            kb_name=args.name, dry_run=args.dry_run, gpu_timeout_sec=args.gpu_timeout_min * 60
        )
    except KeyboardInterrupt:
        print("interrupted", file=sys.stderr)
        return 130
    print(f"[lab-self] done: {stats}", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
