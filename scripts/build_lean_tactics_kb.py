# EXP_PERSISTENCE_EXEMPT  # TODO 2026-06-22: builder, not a cell-loop sweep; migrate if it grows EXP-shaped.
"""Build the lean-tactics retrieval KB.

Sibling of the mathlib4 KB: where mathlib4 indexes declaration
*signatures* (the right shape for "find a lemma near my goal"),
this KB indexes tactic *documentation* — the ``/-! ... -/`` module
docstrings and ``/-- ... -/`` declaration docstrings under
``Mathlib/Tactic/``. The right shape for "what tactic should I reach
for / what does this tactic actually do".

Sources:
    * Mathlib/Tactic/**/*.lean docstrings (local clone at the pinned
      SHA in conf/runtime/lean_tactics.yaml).

The embedder is loaded lazily and gated on
``lab.platform.gpu_probe.wait_for_gpu_free()`` so a concurrent EXP
(EXP-046c is the canonical case at the time of authoring) gets to land
before the build claims the GPU.

Usage:

    # Smoke: top-level Mathlib/Tactic files only (~60), bounded to 800
    # chunks. CPU-only chunking finishes in seconds; embedding waits
    # for the GPU.
    python scripts/build_lean_tactics_kb.py --smoke

    # Full: all of Mathlib/Tactic, recursive (~349 files at the pinned
    # SHA), budget 50k chunks.
    python scripts/build_lean_tactics_kb.py --full

Pre-reg: none — this is infrastructure. The KB feeds future
experiments (EXP-046 successors, agent-based theorem-prover-style
runs) and the paperq / lab-research agents.
"""

from __future__ import annotations

import argparse
import logging
import os
import re
import sys
import time
from pathlib import Path
from typing import Any

import yaml

REPO_ROOT = Path(__file__).resolve().parent.parent
CONFIG_PATH = REPO_ROOT / "conf" / "runtime" / "lean_tactics.yaml"

logger = logging.getLogger(__name__)
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

# Lean has two doc-comment forms:
#   /-- ... -/   attached to the next public declaration
#   /-! ... -/   section/module docstring (rendered by mathlib4_docs as
#                a free-standing markdown block above the decls)
#
# The regex is non-greedy across the body and tolerates nested * inside.
# Match the leading marker then capture until the matching close.
_DOC_RE = re.compile(r"/-([-!])(.*?)-/", re.DOTALL)

# When a /-- ... -/ block is followed by a declaration keyword, capture
# the kind + name so the chunk can be titled meaningfully. The set of
# keywords here is the tactic-defining surface: macro/elab/syntax/
# register_hint/theorem/lemma/def/instance/initialize.
_NEXT_DECL_RE = re.compile(
    r"\s*(?:@\[[^\]]*\]\s*)*"
    r"(?:public\s+|private\s+|protected\s+)*"
    r"(?:meta\s+|partial\s+|noncomputable\s+)*"
    r"(macro|elab|syntax|register_hint|theorem|lemma|def|instance|initialize)\s+"
    r"(\S+)?",
)

# Markdown headings inside /-! ... -/ blocks; first heading wins for title.
_H1_RE = re.compile(r"^\s*#\s+(.+?)$", re.MULTILINE)


def _load_config(path: Path = CONFIG_PATH) -> dict[str, Any]:
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise ValueError(f"bad config: {path}")
    return raw


def _expand_home(p: str) -> Path:
    return Path(os.path.expanduser(p))


def _walk_tactic_files(root: Path, tactic_root: str, recurse: bool, smoke_max: int) -> list[Path]:
    """List tactic .lean files. Smoke mode: only direct children of
    ``tactic_root`` (no nested subdirs), capped at ``smoke_max``."""
    base = root / tactic_root
    if not base.exists():
        logger.warning("tactic root not found: %s", base)
        return []
    if recurse:
        return sorted(base.rglob("*.lean"))
    direct = sorted(p for p in base.glob("*.lean") if p.is_file())
    return direct[:smoke_max]


def _extract_doc_blocks(
    text: str, source_file: str, min_chars: int, max_chars: int
) -> list[dict[str, Any]]:
    """Pull every doc comment out of a .lean file as a chunk dict.

    Drops the copyright header (first ``/- ... -/`` block; uses ``/-``
    not ``/--`` or ``/-!`` so it's already excluded by the regex). Drops
    blocks shorter than ``min_chars``. Truncates blocks longer than
    ``max_chars``.
    """
    out: list[dict[str, Any]] = []
    file_stem = Path(source_file).stem
    seen_count = 0
    for m in _DOC_RE.finditer(text):
        marker = m.group(1)  # "-" for /-- or "!" for /-!
        body_raw = m.group(2).strip()
        if len(body_raw) < min_chars:
            continue
        body = body_raw[:max_chars]
        seen_count += 1
        kind = "section" if marker == "!" else "decl"
        # Title heuristic:
        #   section: first H1 markdown heading, else file stem
        #   decl: kind + name of the next declaration after the comment
        title = ""
        if kind == "section":
            h = _H1_RE.search(body)
            title = h.group(1).strip() if h else f"section: {file_stem}"
        else:
            tail = text[m.end() : m.end() + 240]
            dm = _NEXT_DECL_RE.match(tail)
            if dm:
                decl_kind = dm.group(1)
                decl_name = dm.group(2) or "<anon>"
                title = f"{decl_kind} {decl_name}"
            else:
                title = f"decl: {file_stem}#{seen_count}"
        out.append(
            {
                "kind": kind,
                "title": title,
                "text": body,
                "source_file": source_file,
                "block_index": seen_count,
            }
        )
    return out


def _load_embedder(model_dir: str | Path, gpu_timeout_sec: int) -> Any:
    """Lazy import + load sentence-transformers.

    The caller is expected to hold the GPU lease (see :func:`main`).
    ``gpu_timeout_sec`` is retained for CLI backward compatibility but the
    wait now happens outside this function via ``lab.platform.gpu_coordination``.
    """
    # Retained for CLI backward compatibility; the actual wait is in main().
    _ = gpu_timeout_sec

    os.environ.setdefault("PYTORCH_CUDA_ALLOC_CONF", "expandable_segments:True")

    from sentence_transformers import (  # type: ignore[import]  # pyright: ignore[reportMissingImports]
        SentenceTransformer,
    )

    model_dir = str(model_dir)
    if not Path(model_dir).exists():
        raise FileNotFoundError(
            f"embedder not vendored at {model_dir}; "
            "run `huggingface-cli download Qwen/Qwen3-Embedding-0.6B "
            f"--local-dir {model_dir}`"
        )
    return SentenceTransformer(model_dir, device="cuda", revision="main")


def _embed_batches(
    model: Any,
    texts: list[str],
    batch_size: int = 8,
    progress_cb: Any = None,
) -> list[list[float]]:
    """Batched encode with the same OOM-fallback pattern as the mathlib4
    builder. Docstrings are shorter than full Lean signatures so a
    larger batch would be safe in principle, but we keep parity for
    fragmentation behavior across builds."""
    import gc

    import torch  # type: ignore[import]  # pyright: ignore[reportMissingImports]

    out: list[list[float]] = []
    total = len(texts)
    for i in range(0, total, batch_size):
        batch = texts[i : i + batch_size]
        try:
            vecs = model.encode(batch, normalize_embeddings=True, convert_to_numpy=True)
        except torch.cuda.OutOfMemoryError:
            logger.warning("OOM on batch %d/%d; falling back to per-item", i, total)
            torch.cuda.empty_cache()
            vecs = []
            for t in batch:
                vecs.append(model.encode([t], normalize_embeddings=True, convert_to_numpy=True)[0])
                torch.cuda.empty_cache()
        for v in vecs:
            out.append([float(x) for x in v])
        if i % (batch_size * 8) == 0:
            torch.cuda.empty_cache()
        if progress_cb is not None:
            progress_cb(len(out), total)
        gc.collect()
    return out


def _write_kb(
    kb_dir: Path,
    rows: list[dict[str, Any]],
    embeddings: list[list[float]],
    sparse_jsons: list[str],
    dims: int,
    config: dict[str, Any],
) -> None:
    """Write the lancedb table + manifest. Schema matches the lab's
    chunk_format_version=3 contract used by lab-self / mathlib4."""
    from lab.rag.index import replace_table

    kb_dir.mkdir(parents=True, exist_ok=True)
    lancedb_rows: list[dict[str, Any]] = []
    retrieved_at = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    for row, vec, sparse in zip(rows, embeddings, sparse_jsons, strict=True):
        chunk_id = f"{row['source_file']}::{row['kind']}#{row['block_index']}"
        lancedb_rows.append(
            {
                "chunk_id": chunk_id,
                "source_id": row["source_file"],
                "source_url": "",
                "source_sha256": "",
                "retrieved_at": retrieved_at,
                "doc_path": row["source_file"],
                "section_path": [row["kind"], row["title"]],
                "byte_start": 0,
                "byte_end": len(row["text"]),
                "text": row["text"],
                "title": row["title"],
                "summary": "",
                "keywords": [],
                "prerequisites": [],
                "vector": vec,
                "sparse_json": sparse,
                "tokens": len(row["text"].split()),
                "chunk_format_version": 3,
                "authority": "official",
                "parent_chunk_id": "",
                "child_index": 0,
                "is_parent": False,
                "hype_questions": [],
                "hype_vectors": [],
            }
        )
    replace_table(kb_dir, lancedb_rows, dims)

    manifest = {
        "kb_format_version": 1,
        "chunk_format_version": 3,
        "name": str(kb_dir.name),
        "slug": str(kb_dir.name),
        "description": (
            "Lean / Mathlib4 tactic documentation KB. Indexes /-! ... -/ "
            "module docstrings and /-- ... -/ declaration docstrings "
            "under Mathlib/Tactic/. Sibling of the mathlib4 KB (which "
            "indexes declaration signatures); use this one for 'what "
            "tactic should I reach for / what does this tactic do'."
        ),
        "created_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "last_refreshed_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "status": "sealed",
        "build": {
            "embedder": config.get("embedder", {}),
            "source": config.get("source", {}),
        },
        "stats": {
            "n_chunks": len(rows),
            "dims": dims,
        },
    }
    (kb_dir / "manifest.yaml").write_text(yaml.safe_dump(manifest, sort_keys=False))
    logger.info("wrote %d chunks to %s", len(rows), kb_dir)


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--smoke", action="store_true", help="Smoke build (top-level Tactic files).")
    p.add_argument("--full", action="store_true", help="Full Mathlib/Tactic build.")
    p.add_argument("--config", type=Path, default=CONFIG_PATH)
    p.add_argument(
        "--max-chunks",
        type=int,
        default=None,
        help="Hard cap on chunks (overrides config budget).",
    )
    p.add_argument(
        "--cpu-only",
        action="store_true",
        help=(
            "Run the chunking phase only — write a rows-debug JSON next "
            "to the KB and skip embedder load + lancedb write. Useful for "
            "validating extraction before the GPU is free."
        ),
    )
    p.add_argument(
        "--gpu-timeout-min",
        type=int,
        default=30,
        help=(
            "Minutes to wait for the GPU to free before aborting (default 30). "
            "Pass a multi-hour value (e.g. 3000) to queue the embedding step "
            "behind a long-running sweep like EXP-046c."
        ),
    )
    args = p.parse_args(argv)

    if args.smoke == args.full:
        print("ERROR: pass exactly one of --smoke / --full", file=sys.stderr)
        return 2

    cfg = _load_config(args.config)
    mode = "smoke" if args.smoke else "full"

    source = cfg["source"]
    root = Path(source["local_clone"])
    tactic_root = source["tactic_root"]
    recurse = bool(source.get("full_recurse", True)) if mode == "full" else False
    smoke_max = int(source.get("smoke_files_max", 60))

    try:
        from lab.platform.labjobs import Job
    except Exception:
        Job = None  # type: ignore[misc,assignment]

    labjob = Job(f"lean-tactics KB build ({mode})") if Job is not None else None
    if labjob is not None:
        labjob.__enter__()

    try:
        files = _walk_tactic_files(root, tactic_root, recurse=recurse, smoke_max=smoke_max)
        logger.info("walking %d .lean files (mode=%s)", len(files), mode)
        if not files:
            print(f"ERROR: no .lean files under {root}/{tactic_root}", file=sys.stderr)
            return 3

        walk_bar = labjob.bar("walk_lean_files", total=len(files)) if labjob is not None else None
        max_chunks = args.max_chunks or cfg["build"]["budget"][f"{mode}_max_chunks"]
        min_chars = int(cfg["chunking"]["min_chars_per_chunk"])
        max_chars = int(cfg["chunking"]["max_chars_per_chunk"])
        rows: list[dict[str, Any]] = []
        for idx, f in enumerate(files):
            try:
                text = f.read_text(encoding="utf-8", errors="ignore")
            except OSError as exc:
                logger.warning("read failure on %s: %s", f, exc)
                continue
            rel = str(f.relative_to(root))
            rows.extend(_extract_doc_blocks(text, rel, min_chars, max_chars))
            if walk_bar is not None and (idx % 25 == 0 or idx == len(files) - 1):
                walk_bar.update(idx + 1, message=f"{f.name} ({len(rows)} blocks)")
            if len(rows) >= max_chunks:
                logger.info("hit max-chunks budget (%d); stopping at %s", max_chunks, f.name)
                rows = rows[:max_chunks]
                if walk_bar is not None:
                    walk_bar.update(len(files), message=f"budget hit @ {idx + 1}")
                break
        logger.info("extracted %d docstring blocks", len(rows))

        if not rows:
            print("ERROR: no doc blocks extracted", file=sys.stderr)
            return 3

        kb_path = _expand_home(cfg["build"][f"{mode}_kb_path"])

        if args.cpu_only:
            # Write the extracted rows as JSON next to the KB target dir
            # so the user can audit chunk quality before paying GPU.
            import json

            kb_path.mkdir(parents=True, exist_ok=True)
            debug_path = kb_path / "chunks-debug.json"
            debug_path.write_text(
                json.dumps([dict(r) for r in rows], indent=2, ensure_ascii=False),
                encoding="utf-8",
            )
            logger.info(
                "--cpu-only: wrote %d chunks to %s; SKIPPED embed/index", len(rows), debug_path
            )
            return 0

        embedder_cfg = cfg["embedder"]
        gpu_wait_sec = args.gpu_timeout_min * 60

        # Hold the GPU lease for the entire embed+write window so a sweep can't
        # claim the card mid-build.
        from lab.platform.gpu_coordination import with_gpu_for

        with with_gpu_for(
            "lean-tactics-embedder",
            vram_threshold_mb=2000,
            wait_sec=gpu_wait_sec,
        ):
            model = _load_embedder(embedder_cfg["local_dir"], gpu_timeout_sec=gpu_wait_sec)

            embed_bar = labjob.bar("embed_chunks", total=len(rows)) if labjob is not None else None

            def _progress(done: int, total: int) -> None:
                if embed_bar is not None and (done % 64 == 0 or done == total):
                    embed_bar.update(done, message=f"{done}/{total}")

            texts = [r["text"] for r in rows]
            embeddings = _embed_batches(model, texts, batch_size=8, progress_cb=_progress)

            # BM25 (sparse) postings for hybrid query. Mirrors
            # build_lab_papers_kb / build_lab_self_kb; the original lean-
            # tactics builder skipped this so every query landed with
            # sparse_score=0 and the model-tactic-name keyword signal
            # (e.g. "linarith", "ring") was lost.
            import json as _json

            from lab.rag.embedder import build_bm25, sparse_for_text

            logger.info("computing BM25 (sparse) postings over %d chunks", len(texts))
            bm, doc_tokens_list = build_bm25(texts)
            sparse_jsons = [
                _json.dumps(sparse_for_text(bm, doc_tokens_list[i])) for i in range(len(texts))
            ]

            _write_kb(
                kb_dir=kb_path,
                rows=rows,
                embeddings=embeddings,
                sparse_jsons=sparse_jsons,
                dims=int(embedder_cfg["dimensions"]),
                config=cfg,
            )
            if labjob is not None:
                labjob.log(f"done: {len(rows)} chunks -> {kb_path}")
            return 0
    finally:
        if labjob is not None:
            labjob.__exit__(None, None, None)


if __name__ == "__main__":
    raise SystemExit(main())
