"""Content-addressed artifact store for generated media (plan §2.2).

Files are content-addressed by SHA-256 and laid out on /home (555 GB free),
never on /data RAID0. The same bytes always land at the same path, so writes are
idempotent and identical outputs de-duplicate for free. Metadata rows go in the
Postgres ``gen_artifacts`` table (migration 022) so Heddle's gallery + ad-hoc SQL
can read the store without importing this package.

The content-addressing layer is pure filesystem + stdlib and unit-testable
against a tmp dir. The Postgres write path (:meth:`ArtifactStore.insert_row`) is
isolated behind ``lab.core.pg_pool`` so it is integration-marked / mockable.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

from lab.core.settings import get_settings

#: Fallback store root when settings carries none. On /home per ADR-074 rule 6 /
#: plan §2.2 ("Files live on /home ... never on /data RAID0").
DEFAULT_STORE_ROOT: Path = Path("~/lab-diffusion-store").expanduser()


def content_address(data: bytes) -> str:
    """Return the SHA-256 hex digest used as an artifact's content address."""
    return hashlib.sha256(data).hexdigest()


@dataclass(slots=True)
class ArtifactRecord:
    """A stored artifact's metadata — mirrors the ``gen_artifacts`` columns.

    ``id`` is ``None`` until a row is inserted; ``path`` is the content-addressed
    location under the store root.
    """

    sha256: str
    modality: str
    path: Path
    bytes: int
    thumb_path: Path | None = None
    width: int | None = None
    height: int | None = None
    duration: float | None = None
    run_ref: str | None = None
    exp_slug: str | None = None
    created_at: datetime = field(default_factory=lambda: datetime.now(UTC))
    id: int | None = None


def _resolve_root(root: Path | None) -> Path:
    if root is not None:
        return root.expanduser()
    # settings-driven (LAB_DIFFUSION_STORE_ROOT), default ~/lab-diffusion-store.
    configured = getattr(get_settings(), "diffusion_store_root", None)
    return Path(configured).expanduser() if configured else DEFAULT_STORE_ROOT


class ArtifactStore:
    """Content-addressed store rooted on /home, with a Postgres metadata mirror.

    Layout: ``<root>/<modality>/<sha[:2]>/<sha[2:4]>/<sha><ext>``. The two-level
    fan-out keeps any single directory small across large artifact counts.
    """

    def __init__(self, root: Path | None = None) -> None:
        self.root = _resolve_root(root)

    def path_for(self, sha: str, modality: str, ext: str) -> Path:
        """The content-addressed path for ``sha`` (no I/O)."""
        suffix = ext if ext.startswith(".") or ext == "" else f".{ext}"
        return self.root / modality / sha[:2] / sha[2:4] / f"{sha}{suffix}"

    def store_bytes(
        self,
        data: bytes,
        modality: str,
        ext: str,
        *,
        width: int | None = None,
        height: int | None = None,
        duration: float | None = None,
        run_ref: str | None = None,
        exp_slug: str | None = None,
    ) -> ArtifactRecord:
        """Write ``data`` content-addressed; return its :class:`ArtifactRecord`.

        Idempotent: if the target path already exists (identical content) the
        file is not rewritten. Never overwrites with different content — the
        content address guarantees the bytes match.
        """
        sha = content_address(data)
        dest = self.path_for(sha, modality, ext)
        if not dest.exists():
            dest.parent.mkdir(parents=True, exist_ok=True)
            tmp = dest.with_suffix(dest.suffix + ".tmp")
            tmp.write_bytes(data)
            tmp.replace(dest)  # atomic publish
        return ArtifactRecord(
            sha256=sha,
            modality=modality,
            path=dest,
            bytes=len(data),
            width=width,
            height=height,
            duration=duration,
            run_ref=run_ref,
            exp_slug=exp_slug,
        )

    def store_file(
        self,
        src: Path,
        modality: str,
        *,
        run_ref: str | None = None,
        exp_slug: str | None = None,
    ) -> ArtifactRecord:
        """Content-address an existing file, preserving its suffix."""
        data = src.read_bytes()
        return self.store_bytes(
            data,
            modality,
            src.suffix,
            run_ref=run_ref,
            exp_slug=exp_slug,
        )

    # ── Postgres mirror (integration path) ───────────────────────────────────
    def insert_row(self, record: ArtifactRecord) -> int:
        """Insert ``record`` into ``gen_artifacts``; return the new row id.

        Uses the shared ``lab.core.pg_pool`` connection. Kept separate from the
        filesystem path so the content-addressing logic is unit-testable without
        a database and this method is exercised under the ``integration`` marker.
        """
        from lab.core.pg_pool import pg_connection

        sql = """
            INSERT INTO gen_artifacts
                (sha256, modality, path, thumb_path, bytes, width, height,
                 duration, created_at, run_ref, exp_slug)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT (sha256) DO UPDATE SET sha256 = EXCLUDED.sha256
            RETURNING id
        """
        with pg_connection() as conn, conn.cursor() as cur:
            cur.execute(
                sql,
                (
                    record.sha256,
                    record.modality,
                    str(record.path),
                    str(record.thumb_path) if record.thumb_path else None,
                    record.bytes,
                    record.width,
                    record.height,
                    record.duration,
                    record.created_at,
                    record.run_ref,
                    record.exp_slug,
                ),
            )
            row = cur.fetchone()
            conn.commit()
        if row is None:  # pragma: no cover - RETURNING always yields on upsert
            raise RuntimeError("gen_artifacts insert returned no id")
        record.id = int(row[0])
        return record.id


__all__ = [
    "DEFAULT_STORE_ROOT",
    "ArtifactRecord",
    "ArtifactStore",
    "content_address",
]
