"""Write a content-addressed ``manifest.json`` for one knowledge base.

Part of the ADR-024 execution (remove DVC, favor MinIO + manifest hashes).
DVC's per-file content addressing is replaced by a plain JSON manifest that
records, for every file under a KB's ``index/`` and ``chunks/`` trees:

    * ``path``   — path relative to the KB directory (POSIX)
    * ``size``   — bytes
    * ``sha256`` — content hash

When the corpus has been uploaded to MinIO, pass ``--bucket``/``--prefix``
(and ``--uploaded`` once the objects are confirmed present) to additionally
record ``s3_url`` per file plus a top-level ``upload`` block. This is what
``kbs/bash/manifest.json`` carries after the corpus lands in ``lab-corpora``;
the other production KBs get a local-only manifest (no ``upload`` block) so
they at least have per-file provenance and can be integrity-checked.

Usage::

    # Local-only manifest (no upload record):
    uv run python scripts/kb_manifest.py ~/db/kb/lab-papers

    # Manifest recording a completed MinIO upload:
    uv run python scripts/kb_manifest.py kbs/bash \\
        --bucket lab-corpora --prefix bash --uploaded

Idempotent: rewrites the manifest from scratch each run.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

# Trees within a KB directory whose files are content-addressed. Both are
# optional — some KBs ship only ``index/`` (chunks embedded inline).
_TRACKED_SUBDIRS = ("index", "chunks")

# Follow symlinks when resolving the KB dir: kbs/<name>/index is often a
# symlink into /data/lab/code (and vice-versa for ~/db/kb/<name>).
_HASH_CHUNK = 1 << 20  # 1 MiB


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for block in iter(lambda: fh.read(_HASH_CHUNK), b""):
            h.update(block)
    return h.hexdigest()


def _collect_files(kb_dir: Path) -> list[Path]:
    """Regular files under the tracked subdirs, sorted for determinism."""
    files: list[Path] = []
    for sub in _TRACKED_SUBDIRS:
        root = kb_dir / sub
        if not root.exists():
            continue
        # ``root`` itself may be a symlink into another tree — resolve then walk.
        for dirpath, _dirnames, filenames in os.walk(root, followlinks=True):
            for name in filenames:
                p = Path(dirpath) / name
                if p.is_file():
                    files.append(p)
    return sorted(files)


def build_manifest(
    kb_dir: Path,
    *,
    name: str,
    bucket: str | None,
    prefix: str | None,
    uploaded: bool,
) -> dict[str, Any]:
    files = _collect_files(kb_dir)
    if not files:
        raise SystemExit(
            f"no files under {kb_dir}/{{{','.join(_TRACKED_SUBDIRS)}}} — nothing to hash"
        )

    # labjobs progress (hashing multi-GB indexes can exceed 2 s).
    try:
        from lab.platform.labjobs import Job
    except Exception:
        Job = None  # type: ignore[misc,assignment]

    labjob = Job(f"kb-manifest {name}") if Job is not None else None
    if labjob is not None:
        labjob.__enter__()

    try:
        bar = labjob.bar("hash", total=len(files)) if labjob is not None else None
        entries: list[dict[str, Any]] = []
        total_bytes = 0
        for i, f in enumerate(files, 1):
            rel = f.relative_to(kb_dir).as_posix()
            size = f.stat().st_size
            sha = _sha256(f)
            total_bytes += size
            entry: dict[str, Any] = {"path": rel, "size": size, "sha256": sha}
            if bucket is not None:
                pfx = f"{prefix}/" if prefix else ""
                entry["s3_url"] = f"s3://{bucket}/{pfx}{rel}"
            entries.append(entry)
            if bar is not None and (i % 20 == 0 or i == len(files)):
                bar.update(i, message=rel)
    finally:
        if labjob is not None:
            labjob.__exit__(None, None, None)

    manifest: dict[str, Any] = {
        "kb": name,
        "manifest_version": 1,
        "generated_at": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "file_count": len(entries),
        "total_bytes": total_bytes,
        "files": entries,
    }
    if bucket is not None:
        manifest["upload"] = {
            "store": "minio",
            "bucket": bucket,
            "prefix": prefix or "",
            "uploaded": uploaded,
            "s3_root": f"s3://{bucket}/{prefix + '/' if prefix else ''}",
        }
    return manifest


def main() -> None:
    ap = argparse.ArgumentParser(description="Write a content-addressed manifest.json for a KB.")
    ap.add_argument("kb_dir", type=Path, help="KB directory (contains index/ and/or chunks/)")
    ap.add_argument("--name", help="KB slug (default: basename of kb_dir)")
    ap.add_argument("--bucket", help="MinIO bucket the corpus is uploaded to (records s3_url)")
    ap.add_argument("--prefix", help="Object-key prefix within the bucket (default: KB name)")
    ap.add_argument(
        "--uploaded",
        action="store_true",
        help="Mark the upload block as confirmed-present in MinIO",
    )
    ap.add_argument(
        "--out",
        type=Path,
        help="Manifest output path (default: <kb_dir>/manifest.json)",
    )
    args = ap.parse_args()

    kb_dir: Path = args.kb_dir.expanduser().resolve()
    if not kb_dir.is_dir():
        raise SystemExit(f"not a directory: {kb_dir}")
    name = args.name or kb_dir.name
    prefix = args.prefix if args.prefix is not None else (name if args.bucket else None)

    manifest = build_manifest(
        kb_dir,
        name=name,
        bucket=args.bucket,
        prefix=prefix,
        uploaded=args.uploaded,
    )

    out = args.out or (kb_dir / "manifest.json")
    tmp = out.with_suffix(out.suffix + ".tmp")
    tmp.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    tmp.replace(out)
    up = manifest.get("upload", {})
    where = f" → {up['bucket']}/{up['prefix']}" if up else " (local-only)"
    print(
        f"[kb-manifest] {name}: {manifest['file_count']} files, "
        f"{manifest['total_bytes'] / 1e6:.1f} MB{where} → {out}",
        flush=True,
    )


if __name__ == "__main__":
    main()
