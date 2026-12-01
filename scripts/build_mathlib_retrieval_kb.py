"""Build the Mathlib retrieval KB for EXP-046 (Dispatch dep #5).

Walks the Mathlib4 clone at the path configured in
``conf/runtime/mathlib_retrieval.yaml`` (or via ``--smoke`` for a
bounded slice), extracts each declaration (theorem / lemma / def) by
regex on the ``.lean`` source, embeds the declaration signature with
the configured embedder (default ``Qwen/Qwen3-Embedding-0.6B``), and
writes the rows to the lab's lancedb-backed KB store.

The embedder is loaded lazily; dense embeddings are the only retrieval
signal at this layer (BM25 sparse is available at query time via
``lab.rag.hybrid_query`` if the chunker emits ``text`` properly).

Usage:

    # Smoke build (~5,000 chunks, 4 Mathlib subdirs, ~3-5 min wall)
    python scripts/build_mathlib_retrieval_kb.py --smoke

    # Full build (~150,000 chunks, recursive, multi-hour wall)
    python scripts/build_mathlib_retrieval_kb.py --full
"""

from __future__ import annotations

import argparse
import hashlib
import logging
import os
import re
import sys
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

import yaml

REPO_ROOT = Path(__file__).resolve().parent.parent
CONFIG_PATH = REPO_ROOT / "conf" / "runtime" / "mathlib_retrieval.yaml"
Summarizer = Callable[[str, str, str], str]

logger = logging.getLogger(__name__)
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

# Match `theorem NAME ...`, `lemma NAME ...`, `def NAME ...`. The capture
# stops at the first `:=` (proof body start) or before the next `theorem`/
# `lemma`/`def` declaration. This is intentionally regex-only — a real
# Lean parser is out of scope.
_DECL_RE = re.compile(
    r"^\s*(?:@\[[^\]]*\]\s*)?(theorem|lemma|def)\s+(\S+)\s*([^\n]*(?:\n(?!\s*(?:@\[|theorem|lemma|def|inductive|structure|instance|end|namespace)).*)*)",
    re.MULTILINE,
)


def _load_config(path: Path = CONFIG_PATH) -> dict[str, Any]:
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise ValueError(f"bad config: {path}")
    return raw


def _expand_home(p: str) -> Path:
    return Path(os.path.expanduser(p))


def _walk_lean_files(root: Path, subdirs: list[str] | None, recurse: bool) -> list[Path]:
    """List .lean files under ``root``. If ``subdirs`` given, restrict to
    those subtrees; else walk recursively from ``root/Mathlib``."""
    out: list[Path] = []
    if subdirs:
        for sd in subdirs:
            target = root / sd
            if not target.exists():
                logger.warning("subdir not found: %s", target)
                continue
            out.extend(sorted(target.rglob("*.lean")))
    elif recurse:
        out.extend(sorted((root / "Mathlib").rglob("*.lean")))
    return out


# Hard cap on per-declaration signature length. Mathlib sometimes has
# theorems whose hypothesis list spans 10k+ chars, which OOMs the
# embedder's attention pass (we hit this on the first full-build attempt
# 2026-06-19: OOM at 25 min, 9.96 GB VRAM, qwen3 attention sdpa). Long
# signatures don't usefully embed as one chunk anyway — the dense vec
# saturates on the early tokens.
MAX_SIGNATURE_CHARS = 4000


def _extract_decls(
    lean_text: str, source_path: Path, *, source_root: Path | None = None
) -> list[dict[str, Any]]:
    rel = source_path.relative_to(source_root).as_posix() if source_root else source_path.name
    decls: list[dict[str, Any]] = []
    for m in _DECL_RE.finditer(lean_text):
        kind = m.group(1)
        name = m.group(2)
        body = m.group(3).strip()
        # Cut at `:=` to drop the proof body (signatures are what we
        # retrieve on; the proof is the LLM's job).
        if ":=" in body:
            body = body.split(":=", 1)[0].rstrip()
        signature = f"{kind} {name} {body}"
        # Truncate to MAX_SIGNATURE_CHARS to prevent embedder OOM on
        # Mathlib's long-hypothesis theorems.
        if len(signature) > MAX_SIGNATURE_CHARS:
            signature = signature[:MAX_SIGNATURE_CHARS] + " ...[truncated]"
        decls.append(
            {
                "decl_kind": kind,
                "decl_name": name,
                "signature": signature,
                "source_file": rel,
            }
        )
    return decls


def _contextualize_decls(
    rows: list[dict[str, Any]],
    config: dict[str, Any],
    *,
    summarizer: Summarizer | None = None,
    cache: Any = None,
) -> list[dict[str, Any]]:
    """Add a contextual prepend while retaining stable declaration identity."""
    from lab.rag import chunker

    contextual = config.get("contextual") or {}
    driver = contextual.get("driver") or {}
    model_id = str(driver.get("model_id") or "")
    expected_prompt_sha = str(contextual.get("prompt_sha256") or "")
    actual_prompt_sha = hashlib.sha256(
        chunker._CONTEXTUAL_SYSTEM_PROMPT.encode("utf-8")
    ).hexdigest()
    if not model_id or expected_prompt_sha != actual_prompt_sha:
        raise ValueError(
            "contextual config must pin driver.model_id and the current prompt_sha256 "
            f"({actual_prompt_sha})"
        )

    out: list[dict[str, Any]] = []
    skipped = 0
    for row in rows:
        chunks = chunker.chunk_document_contextual(
            doc_path=str(row["source_file"]),
            full_text=str(row["signature"]),
            doc_title=str(row["source_file"]),
            target_tokens=4096,
            overlap_tokens=0,
            summarizer_model=model_id,
            cache=cache,
            summarizer=summarizer,
        )
        # A malformed/empty declaration signature can yield 0 chunks (or, rarely,
        # >1). Skip it rather than aborting the whole (multi-hour) build over one
        # pathological decl — it would be a useless retrieval target anyway. The
        # skip count is logged for the finding's transparency record.
        if len(chunks) != 1:
            logger.warning(
                "skipping %s: expected 1 contextual chunk, got %d (malformed/empty signature)",
                row["decl_name"],
                len(chunks),
            )
            skipped += 1
            continue
        embedding_text = chunks[0].text
        # Fail closed (see test_..._fail_closed): a summary equal to the raw
        # signature means the contextual driver produced NO prepend — a systemic
        # signal worth stopping the build for, not a skippable per-decl data issue
        # (unlike the >1/0-chunk case above, which is one malformed declaration).
        if contextual.get("require_summary", True) and embedding_text == row["signature"]:
            raise RuntimeError(f"contextual summary missing for {row['decl_name']}")
        out.append({**row, "embedding_text": embedding_text})
    if skipped:
        logger.warning(
            "contextual build: skipped %d/%d decls with no single contextual chunk",
            skipped,
            len(rows),
        )
    return out


def _load_embedder(model_dir: str | Path) -> Any:
    """Lazy import + load sentence-transformers.

    The caller is expected to hold the GPU lease (see :func:`main`).
    """
    # Set PyTorch CUDA allocator to expandable_segments to reduce
    # fragmentation; this dramatically helps on the 3080 Ti's 12 GB
    # envelope when input lengths vary widely (Mathlib decl signatures
    # range from <100 chars to >10k).
    os.environ.setdefault("PYTORCH_CUDA_ALLOC_CONF", "expandable_segments:True")

    from sentence_transformers import (  # pyright: ignore[reportMissingImports]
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
    checkpoint_every: int = 25000,
    checkpoint_path: Path | None = None,
) -> list[list[float]]:
    """Embed in batches; returns a list of lists for lancedb.

    ``progress_cb`` (optional) is called as ``progress_cb(done, total)``
    after each batch.

    batch_size lowered from 16 -> 8 (2026-06-20 second OOM fix). The
    previous 16 still OOM'd at ~79% on 200k chunks because PyTorch's
    allocator accumulates fragmentation over the long sweep — smaller
    activations per batch + more aggressive empty_cache reduces peak.

    ``checkpoint_every`` writes partial embeddings to
    ``checkpoint_path.with_suffix('.npz')`` every N chunks so a crash
    mid-build doesn't waste the work done so far. Set to 0 to disable.
    """
    import gc

    import numpy as np
    import torch  # pyright: ignore[reportMissingImports]

    out: list[list[float]] = []
    total = len(texts)
    for i in range(0, total, batch_size):
        batch = texts[i : i + batch_size]
        try:
            vecs = model.encode(
                batch,
                normalize_embeddings=True,
                convert_to_numpy=True,
            )
        except torch.cuda.OutOfMemoryError:
            # Fall back to per-item encoding for this batch; OOM-safe.
            logger.warning("OOM on batch %d/%d; falling back to per-item", i, total)
            torch.cuda.empty_cache()
            vecs = []
            for t in batch:
                vecs.append(model.encode([t], normalize_embeddings=True, convert_to_numpy=True)[0])
                torch.cuda.empty_cache()
        for v in vecs:
            out.append([float(x) for x in v])
        # Reclaim fragmented memory every batch — cheap, prevents creep.
        # More aggressive than before: every 8 batches not every 32.
        if i % (batch_size * 8) == 0:
            torch.cuda.empty_cache()
        # Checkpoint partial results so a crash doesn't lose 30 min of work.
        if (
            checkpoint_path is not None
            and checkpoint_every > 0
            and len(out) > 0
            and len(out) % checkpoint_every == 0
        ):
            ckpt = checkpoint_path.with_suffix(".npz")
            np.savez_compressed(ckpt, embeddings=np.asarray(out, dtype=np.float32))
            logger.info("checkpointed %d embeddings to %s", len(out), ckpt)
            # Force GC + empty cache after a major checkpoint.
            gc.collect()
            torch.cuda.empty_cache()
        if progress_cb is not None:
            progress_cb(len(out), total)
    return out


def _write_kb(
    kb_dir: Path,
    rows: list[dict[str, Any]],
    embeddings: list[list[float]],
    dims: int,
    config: dict[str, Any],
) -> None:
    """Write the lancedb table + manifest."""
    from lab.rag.index import replace_table

    kb_dir.mkdir(parents=True, exist_ok=True)
    lancedb_rows: list[dict[str, Any]] = []
    retrieved_at = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    for row, vec in zip(rows, embeddings, strict=True):
        lancedb_rows.append(
            {
                "chunk_id": f"{row['source_file']}::{row['decl_name']}",
                "source_id": row["source_file"],
                "source_url": "",
                "source_sha256": "",
                "retrieved_at": retrieved_at,
                "doc_path": row["source_file"],
                "section_path": [row["decl_kind"], row["decl_name"]],
                "byte_start": 0,
                "byte_end": len(row["signature"]),
                "text": row.get("embedding_text", row["signature"]),
                "title": f"{row['decl_kind']} {row['decl_name']}",
                "summary": "",
                "keywords": [],
                "prerequisites": [],
                "vector": vec,
                "sparse_json": "",
                "tokens": len(row["signature"].split()),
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
            "Mathlib4 retrieval KB for EXP-046 (theorem_prover) and any "
            "lean_check-using sweep. Built from declaration signatures."
        ),
        "created_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "last_refreshed_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "status": "active",
        "build": {
            "embedder": config.get("embedder", {}),
            "source": config.get("source", {}),
            "contextual": config.get("contextual", {"enabled": False}),
        },
        "models": {
            "embedding": {
                "name": config.get("embedder", {}).get("model_id", ""),
                "revision": config.get("embedder", {}).get("revision", ""),
                "dimensions": dims,
            }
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
    p.add_argument("--smoke", action="store_true", help="Smoke build (bounded slice).")
    p.add_argument("--full", action="store_true", help="Full Mathlib build (multi-hour).")
    p.add_argument("--config", type=Path, default=CONFIG_PATH)
    p.add_argument(
        "--contextual",
        action="store_true",
        help="Prepend pinned LLM context according to config.contextual.",
    )
    p.add_argument("--out", type=Path, default=None, help="Override configured KB output path.")
    p.add_argument(
        "--max-chunks",
        type=int,
        default=None,
        help="Hard cap on chunks (overrides config budget).",
    )
    args = p.parse_args(argv)

    if args.smoke == args.full:
        print("ERROR: pass exactly one of --smoke / --full", file=sys.stderr)
        return 2

    cfg = _load_config(args.config)
    mode = "smoke" if args.smoke else "full"

    source = cfg["source"]
    root = Path(source["local_clone"])
    subdirs = source["smoke_subdirs"] if mode == "smoke" else None
    recurse = bool(source.get("full_recurse", True)) if mode == "full" else False

    from lab.platform.exp_persistence import ExpRun

    out_dir = REPO_ROOT / "analysis" / "exp-051" / "kb-build"
    with ExpRun(
        exp_slug="EXP-051-kb-build",
        out_dir=out_dir,
        run_label=f"mathlib4-{mode}{'-contextual' if args.contextual else ''}",
        params={"mode": mode, "contextual": args.contextual, "config": str(args.config)},
    ) as run:
        labjob = run.job
        files = _walk_lean_files(root, subdirs=subdirs, recurse=recurse)
        logger.info("walking %d .lean files (mode=%s)", len(files), mode)

        # Phase 1: walk + extract decls. Per-file bar.
        walk_bar = labjob.bar("walk_lean_files", total=len(files)) if labjob is not None else None
        max_chunks = args.max_chunks or cfg["build"]["budget"][f"{mode}_max_chunks"]
        rows: list[dict[str, Any]] = []
        for idx, f in enumerate(files):
            try:
                text = f.read_text(encoding="utf-8", errors="ignore")
            except OSError as exc:  # pragma: no cover
                logger.warning("read failure on %s: %s", f, exc)
                continue
            file_rows = _extract_decls(text, f, source_root=root)
            rows.extend(file_rows)
            run.record_cell(
                {
                    "cell_id": f"extract:{f.relative_to(root).as_posix()}",
                    "status": "complete",
                    "n_declarations": len(file_rows),
                }
            )
            if walk_bar is not None and (idx % 100 == 0 or idx == len(files) - 1):
                walk_bar.update(
                    idx + 1,
                    message=f"{f.name} ({len(rows)} decls)",
                )
            if len(rows) >= max_chunks:
                logger.info("hit max-chunks budget (%d); stopping at %s", max_chunks, f.name)
                rows = rows[:max_chunks]
                if walk_bar is not None:
                    walk_bar.update(len(files), message=f"budget hit @ {idx + 1}")
                break
        logger.info("extracted %d declarations", len(rows))

        if not rows:
            print("ERROR: no declarations extracted; check the source paths", file=sys.stderr)
            return 3

        if args.contextual:
            from lab.rag.cache import RagCache

            rows = _contextualize_decls(
                rows,
                cfg,
                cache=RagCache(kb_name=str(cfg.get("kb", {}).get("name", "mathlib4-contextual"))),
            )

        # Phase 2-4: hold the GPU lease for the entire embed+write window so a
        # sweep can't claim the card mid-build.
        from lab.platform.gpu_coordination import with_gpu_for

        with with_gpu_for("mathlib-retrieval-embedder", vram_threshold_mb=2000):
            # Phase 2: load embedder.
            if labjob is not None:
                labjob.log(f"loading embedder ({cfg['embedder']['model_id']})")
            model = _load_embedder(cfg["embedder"]["local_dir"])
            dims = int(cfg["embedder"]["dimensions"])

            # Phase 3: embed all signatures with per-batch bar.
            t0 = time.monotonic()
            texts = [r.get("embedding_text", r["signature"]) for r in rows]
            logger.info("embedding %d signatures @ dims=%d ...", len(texts), dims)
            embed_bar = labjob.bar("embed_decls", total=len(texts)) if labjob is not None else None

            def _embed_progress(done: int, total: int) -> None:
                if embed_bar is not None:
                    pct = int(100 * done / max(1, total))
                    embed_bar.update(done, message=f"{pct}% ({done}/{total})")

            kb_path = args.out or _expand_home(cfg["build"][f"{mode}_kb_path"])
            # Checkpoint partial embeddings into the KB dir so a crash mid-build
            # doesn't waste 30 min of work. The next run can resume from the
            # latest .npz if it matches the chunk count.
            kb_path.mkdir(parents=True, exist_ok=True)
            ckpt_path = kb_path / "embed-progress"
            vecs = _embed_batches(
                model,
                texts,
                batch_size=8,
                progress_cb=_embed_progress,
                checkpoint_every=25000,
                checkpoint_path=ckpt_path,
            )
            wall = time.monotonic() - t0
            logger.info("embedded in %.1fs (%.1f ms/chunk)", wall, 1000 * wall / max(1, len(texts)))

            # Phase 4: write KB.
            if labjob is not None:
                labjob.log(f"writing KB (n={len(rows)})")
            _write_kb(kb_path, rows, vecs, dims, cfg)
            if labjob is not None:
                labjob.log(f"DONE: {len(rows)} chunks -> {kb_path}")
            run.write_final({"status": "complete", "n_chunks": len(rows), "kb_path": str(kb_path)})
            return 0


if __name__ == "__main__":
    raise SystemExit(main())
