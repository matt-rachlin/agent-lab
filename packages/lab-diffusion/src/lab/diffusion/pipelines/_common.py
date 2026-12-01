"""Shared persist path for pipeline recipes: safety → store → C2PA → row.

Every recipe that produces an image funnels through :func:`persist_image` so the
ADR-075 output-safety scan, the content-addressed store write, the C2PA/watermark
provenance stamp, and the ``gen_artifacts`` row all happen in exactly one place.
Heavy imports (PIL is imported by the caller producing the image; provenance is
lazy inside) stay out of module scope.
"""

from __future__ import annotations

import hashlib
import io
import logging
from typing import TYPE_CHECKING, Any

from lab.diffusion.artifacts import ArtifactStore

if TYPE_CHECKING:  # pragma: no cover
    from lab.diffusion.artifacts import ArtifactRecord

__all__ = ["persist_image", "prompt_hash"]

_log = logging.getLogger("lab.diffusion.pipelines")


def prompt_hash(prompt: str) -> str:
    """SHA-256 of a prompt, recorded in the provenance manifest."""
    return hashlib.sha256(prompt.encode("utf-8")).hexdigest()


def persist_image(
    image: Any,  # a PIL.Image.Image
    *,
    store: ArtifactStore,
    generator_model: str,
    prompt: str,
    run_ref: str | None = None,
    cert_dir: str | None = None,
    edge_kind: str | None = None,
    parent_sha: str | None = None,
) -> str | None:
    """Safety-scan, content-address, C2PA-sign, and row-record one image.

    Returns the artifact SHA-256, or None if the output-safety gate refused it.
    ``edge_kind`` + ``parent_sha`` are accepted for lineage-aware recipes (refine,
    upscale, cutout); lineage rows are written best-effort when both are present.
    """
    from lab.diffusion import provenance, safety

    out_verdict = safety.check_output(image)
    if out_verdict.refused:
        _log.warning("output refused by safety: %s", out_verdict.category)
        return None

    buf = io.BytesIO()
    image.save(buf, format="PNG")
    record: ArtifactRecord = store.store_bytes(
        buf.getvalue(),
        "image",
        "png",
        width=getattr(image, "width", None),
        height=getattr(image, "height", None),
        run_ref=run_ref,
    )
    provenance.sign_asset(
        record.path,
        generator_model=generator_model,
        prompt_hash=prompt_hash(prompt),
        cert_dir=cert_dir,
    )
    try:
        artifact_id = store.insert_row(record)
        if edge_kind and parent_sha:
            _insert_lineage(artifact_id, parent_sha, edge_kind)
    except Exception:  # DB optional
        _log.debug("gen_artifacts/lineage row skipped (DB unavailable)", exc_info=True)
    return record.sha256


def _insert_lineage(artifact_id: int, parent_sha: str, edge_kind: str) -> None:
    from lab.core.pg_pool import pg_connection

    with pg_connection() as conn, conn.cursor() as cur:
        cur.execute("SELECT id FROM gen_artifacts WHERE sha256 = %s", (parent_sha,))
        parent = cur.fetchone()
        if parent is None:
            return
        cur.execute(
            "INSERT INTO gen_lineage (artifact_id, parent_artifact_id, edge_kind) "
            "VALUES (%s, %s, %s) ON CONFLICT DO NOTHING",
            (artifact_id, int(parent[0]), edge_kind),
        )
        conn.commit()
