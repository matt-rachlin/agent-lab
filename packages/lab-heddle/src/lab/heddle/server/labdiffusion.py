"""Read + enqueue helpers over the diffusion domain's ``gen_*`` tables (Phase 8).

Straight reads off Postgres db ``lab`` for the Gallery, Model/LoRA registry, and
Generation-queue views, plus a single control-gated *enqueue* action wrapper
(``submit_job``) that durably records a queued job so it is visible on the very
next poll (the F3 spawn→visible race is designed out by making the durable INSERT
the enqueue). Every read is defensive: a missing table or a down PG returns an
empty/degraded shape, never raises into a request — mirrors ``labdata.py``.

The ``gen_*`` schema is migration ``022_diffusion_artifacts`` (ADR-074). Files
themselves live content-addressed under ``settings.diffusion_store_root`` on
/home; these rows carry only metadata + the store path, and the thumbnail/image
routes serve them clamped to that root (no path traversal).
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import psycopg
from psycopg.types.json import Json

#: Job status vocabulary (mirrors the migration 022 CHECK constraint).
_JOB_STATUSES = frozenset({"queued", "running", "succeeded", "failed"})

#: Modalities whose full artifact doubles as its own thumbnail. An image renders
#: directly in an ``<img>``; an mp4/wav/glb does NOT, so a video/audio/3d artifact
#: without a generated ``thumb_path`` has NO thumbnail and must say so (advertising
#: one made the Gallery serve mp4 bytes into an ``<img>`` → a broken-image tile).
_SELF_THUMBNAILING = frozenset({"image"})


def _thumb_candidate(modality: str | None, path: str | None, thumb_path: str | None) -> str | None:
    """The file that may serve as ``artifact``'s thumbnail, or None if it has none.

    A real ``thumb_path`` always wins. Failing that, only a self-thumbnailing
    modality (image) may fall back to its full ``path`` — for time-based/binary
    modalities the fallback would hand an ``<img>`` a non-image payload.
    """
    if thumb_path:
        return thumb_path
    if modality in _SELF_THUMBNAILING and path:
        return path
    return None


def _lab_dsn() -> str:
    return os.environ.get("LAB_PG_DSN", "postgresql:///lab")


def _conn() -> psycopg.Connection:
    return psycopg.connect(_lab_dsn(), connect_timeout=5)


def _iso(value: Any) -> str | None:
    return value.isoformat() if value is not None else None


# --------------------------------------------------------------------------- #
# Store-root path safety (thumbnail / image static serving)
# --------------------------------------------------------------------------- #
def _store_root() -> Path:
    """The content-addressed artifact store root (settings-driven, /home)."""
    from lab.core.settings import get_settings

    return get_settings().diffusion_store_root.expanduser().resolve()


def _is_within(path: Path, root: Path) -> bool:
    try:
        path.relative_to(root)
    except ValueError:
        return False
    return True


def _safe_resolve(candidate: str | None) -> str | None:
    """Resolve a stored file path, clamped to the store root.

    Returns the real path only if it resolves to a regular file *inside*
    ``diffusion_store_root``. Guards both client-side traversal (the routes take
    an int id, so there is none) and a poisoned DB row pointing outside the store.
    """
    if not candidate:
        return None
    root = _store_root()
    try:
        resolved = Path(candidate).expanduser().resolve()
    except Exception:
        return None
    if not _is_within(resolved, root):
        return None
    if not resolved.is_file():
        return None
    return str(resolved)


# --------------------------------------------------------------------------- #
# Gallery — generated artifacts (§5 Gallery view)
# --------------------------------------------------------------------------- #
def _scores_for(cur: psycopg.Cursor, artifact_ids: list[int]) -> dict[int, list[dict[str, Any]]]:
    """Latest score per (artifact, metric) for a batch of artifact ids."""
    if not artifact_ids:
        return {}
    cur.execute(
        """
        SELECT artifact_id, metric, value, judge_model, metric_version
        FROM gen_scores
        WHERE artifact_id = ANY(%s)
        ORDER BY artifact_id, id DESC
        """,
        (artifact_ids,),
    )
    out: dict[int, list[dict[str, Any]]] = {}
    seen: set[tuple[int, str]] = set()
    for aid, metric, value, judge, version in cur.fetchall():
        key = (int(aid), metric)
        if key in seen:  # id DESC → first row per (artifact, metric) is the latest
            continue
        seen.add(key)
        out.setdefault(int(aid), []).append(
            {
                "metric": metric,
                "value": float(value) if value is not None else None,
                "judge_model": judge,
                "metric_version": version,
            }
        )
    return out


def list_artifacts(
    *, limit: int = 60, offset: int = 0, modality: str | None = None
) -> dict[str, Any]:
    """Paged artifact grid with thumbnail/image URLs + joined scores (§5 Gallery)."""
    limit = max(1, min(int(limit), 500))
    offset = max(0, int(offset))
    where = ""
    params: list[Any] = []
    if modality:
        where = "WHERE modality = %s"
        params.append(modality)
    rows_sql = f"""
        SELECT id, sha256, modality, path, thumb_path, bytes, width, height,
               duration, created_at, run_ref, exp_slug
        FROM gen_artifacts
        {where}
        ORDER BY created_at DESC, id DESC
        LIMIT %s OFFSET %s
    """
    count_sql = f"SELECT count(*) FROM gen_artifacts {where}"
    degraded = {
        "artifacts": [],
        "total": 0,
        "limit": limit,
        "offset": offset,
        "modality": modality,
        "modality_counts": {},
    }
    try:
        with _conn() as conn, conn.cursor() as cur:
            cur.execute(count_sql, params)
            count_row = cur.fetchone()
            total = int(count_row[0]) if count_row else 0
            # Whole-table per-modality totals so the tab bar is accurate no
            # matter which page/filter is loaded (the client used to count only
            # the loaded page, so non-image tabs read as empty).
            cur.execute("SELECT modality, count(*) FROM gen_artifacts GROUP BY modality")
            modality_counts = {str(k): int(v) for k, v in cur.fetchall()}
            cur.execute(rows_sql, [*params, limit, offset])
            rows = cur.fetchall()
            scores = _scores_for(cur, [int(r[0]) for r in rows])
    except Exception:
        return degraded
    artifacts = [
        {
            "id": int(r[0]),
            "sha256": r[1],
            "modality": r[2],
            "thumb_url": (
                f"/api/diffusion/artifacts/{int(r[0])}/thumbnail"
                if _thumb_candidate(r[2], r[3], r[4])
                else None
            ),
            "image_url": f"/api/diffusion/artifacts/{int(r[0])}/image" if r[3] else None,
            "bytes": int(r[5]) if r[5] is not None else None,
            "width": r[6],
            "height": r[7],
            "duration": float(r[8]) if r[8] is not None else None,
            "created_at": _iso(r[9]),
            "run_ref": r[10],
            "exp_slug": r[11],
            "scores": scores.get(int(r[0]), []),
        }
        for r in rows
    ]
    return {
        "artifacts": artifacts,
        "total": total,
        "limit": limit,
        "offset": offset,
        "modality": modality,
        "modality_counts": modality_counts,
    }


def artifact_file_path(artifact_id: int, *, thumb: bool) -> str | None:
    """Safe on-disk path for an artifact's thumbnail (or full image), or None.

    ``thumb=True`` prefers ``thumb_path`` and falls back to the full ``path``
    ONLY for a self-thumbnailing modality (image), matching the ``thumb_url``
    contract in :func:`list_artifacts` — a video/audio/3d artifact with no
    generated thumb has none, and the route 404s rather than serving mp4/wav
    bytes as an image. ``thumb=False`` always serves the full ``path``. The
    returned path is clamped to the store root by :func:`_safe_resolve`.
    """
    try:
        with _conn() as conn, conn.cursor() as cur:
            cur.execute(
                "SELECT path, thumb_path, modality FROM gen_artifacts WHERE id = %s",
                (int(artifact_id),),
            )
            row = cur.fetchone()
    except Exception:
        return None
    if not row:
        return None
    path, thumb_path, modality = row
    candidate = _thumb_candidate(modality, path, thumb_path) if thumb else path
    return _safe_resolve(candidate)


# --------------------------------------------------------------------------- #
# Model / LoRA registry mirror (§5 Model/LoRA registry view)
# --------------------------------------------------------------------------- #
def list_models(*, modality: str | None = None) -> list[dict[str, Any]]:
    """Registry mirror incl. the ADR-074 license field set (§5 Model registry)."""
    where = ""
    params: list[Any] = []
    if modality:
        where = "WHERE modality = %s"
        params.append(modality)
    sql = f"""
        SELECT id, family, modality, params, quant, path, vram_class, license_id,
               commercial_ok, revenue_or_mau_gate, output_rights, derivative_inherits,
               base_model, jurisdiction_exclusions, provenance_source, format,
               scanned, provenance_reviewed, internal_only, updated_at
        FROM gen_models
        {where}
        ORDER BY family, id
    """
    try:
        with _conn() as conn, conn.cursor() as cur:
            cur.execute(sql, params)
            rows = cur.fetchall()
    except Exception:
        return []
    return [
        {
            "id": r[0],
            "family": r[1],
            "modality": r[2],
            "params": r[3],
            "quant": r[4],
            "path": r[5],
            "vram_class": r[6],
            "license_id": r[7],
            "commercial_ok": r[8],
            "revenue_or_mau_gate": r[9],
            "output_rights": r[10],
            "derivative_inherits": bool(r[11]),
            "base_model": r[12],
            "jurisdiction_exclusions": list(r[13] or []),
            "provenance_source": r[14],
            "format": r[15],
            "scanned": bool(r[16]),
            "provenance_reviewed": bool(r[17]),
            "internal_only": bool(r[18]),
            "updated_at": _iso(r[19]),
        }
        for r in rows
    ]


# --------------------------------------------------------------------------- #
# Generation queue — jobs (§5 Generation queue view)
# --------------------------------------------------------------------------- #
def _job_row(r: tuple[Any, ...]) -> dict[str, Any]:
    """Shape one gen_jobs row. ``run_ref`` is ALWAYS a real durable id (the job's
    own id if the request didn't stamp one) — never a bare actor name (FE2)."""
    req = r[1] if isinstance(r[1], dict) else {}
    job_id = int(r[0])
    run_ref = req.get("run_ref") or f"gen-job:{job_id}"
    prompt = req.get("prompt")
    return {
        "id": job_id,
        "backend": r[2],
        "model_id": r[3],
        "seed": r[4],
        "status": r[5],
        "started_at": _iso(r[6]),
        "finished_at": _iso(r[7]),
        "gpu_lease_held_ms": r[8],
        "error": r[9],
        "cost_usd": float(r[10]) if r[10] is not None else None,
        "modality": req.get("modality"),
        "prompt": (prompt[:200] if isinstance(prompt, str) else None),
        "run_ref": run_ref,
    }


def list_jobs(*, status: str | None = None, limit: int = 100, offset: int = 0) -> dict[str, Any]:
    """Recent generation jobs, newest first, optional status filter (§5 GenQueue)."""
    limit = max(1, min(int(limit), 500))
    offset = max(0, int(offset))
    where = ""
    params: list[Any] = []
    if status:
        where = "WHERE status = %s"
        params.append(status)
    sql = f"""
        SELECT id, request_json, backend, model_id, seed, status, started_at,
               finished_at, gpu_lease_held_ms, error, cost_usd
        FROM gen_jobs
        {where}
        ORDER BY id DESC
        LIMIT %s OFFSET %s
    """
    count_sql = f"SELECT count(*) FROM gen_jobs {where}"
    try:
        with _conn() as conn, conn.cursor() as cur:
            cur.execute(sql, [*params, limit, offset])
            rows = cur.fetchall()
            cur.execute(count_sql, params)
            total_row = cur.fetchone()
    except Exception:
        return {"jobs": [], "status": status, "limit": limit, "total": 0, "offset": offset}
    total = int(total_row[0]) if total_row else 0
    return {
        "jobs": [_job_row(r) for r in rows],
        "status": status,
        "limit": limit,
        "total": total,
        "offset": offset,
    }


def job_detail(job_id: int) -> dict[str, Any]:
    """Full detail for one job incl. the parsed request (§5 GenQueue drill-in).

    Returns ``{"exists": False}`` for an unknown id so the route can 404.
    """
    sql = """
        SELECT id, request_json, backend, model_id, seed, status, started_at,
               finished_at, gpu_lease_held_ms, error, cost_usd
        FROM gen_jobs WHERE id = %s
    """
    try:
        with _conn() as conn, conn.cursor() as cur:
            cur.execute(sql, (int(job_id),))
            row = cur.fetchone()
    except Exception:
        return {"exists": False}
    if not row:
        return {"exists": False}
    detail = _job_row(row)
    detail["exists"] = True
    detail["request"] = row[1] if isinstance(row[1], dict) else {}
    return detail


def submit_job(
    *,
    prompt: str,
    backend: str = "diffusers_local",
    model_id: str | None = None,
    seed: int | None = None,
    modality: str = "image",
    request: dict[str, Any] | None = None,
    idempotency_key: str | None = None,
) -> dict[str, Any]:
    """Durably enqueue a generation job (the control-gated write action wrapper).

    The INSERT is the enqueue: the row lands ``status='queued'`` and is visible on
    the very next ``list_jobs`` poll, so there is no spawn→visible 404 window (F3).
    Idempotent client retry: when ``idempotency_key`` is supplied and a still-open
    (queued/running) job already carries it, that job is returned unchanged with
    ``idempotent_replay=True`` — a network-retried submit never double-enqueues.

    Fail-closed: any DB error returns ``{"ok": False, ...}`` (the route surfaces a
    503) rather than pretending a job was queued.
    """
    req = dict(request or {})
    req["prompt"] = prompt
    req["modality"] = modality
    if idempotency_key:
        req["idempotency_key"] = idempotency_key
    try:
        with _conn() as conn, conn.cursor() as cur:
            if idempotency_key:
                cur.execute(
                    """
                    SELECT id, status FROM gen_jobs
                    WHERE request_json->>'idempotency_key' = %s
                      AND status IN ('queued', 'running')
                    ORDER BY id DESC LIMIT 1
                    """,
                    (idempotency_key,),
                )
                existing = cur.fetchone()
                if existing:
                    jid = int(existing[0])
                    return {
                        "ok": True,
                        "job_id": jid,
                        "status": existing[1],
                        "run_ref": f"gen-job:{jid}",
                        "idempotent_replay": True,
                    }
            cur.execute(
                """
                INSERT INTO gen_jobs (request_json, backend, model_id, seed, status)
                VALUES (%s, %s, %s, %s, 'queued')
                RETURNING id
                """,
                (Json(req), backend, model_id, seed),
            )
            inserted = cur.fetchone()
            if inserted is None:
                return {"ok": False, "error": "insert returned no id"}
            job_id = int(inserted[0])
    except Exception as exc:
        return {"ok": False, "error": str(exc)[:200]}
    return {
        "ok": True,
        "job_id": job_id,
        "status": "queued",
        "run_ref": f"gen-job:{job_id}",
        "idempotent_replay": False,
    }


# --------------------------------------------------------------------------- #
# Lineage (§5 Gallery / Workflow — refine loops, i2v chains)
# --------------------------------------------------------------------------- #
def artifact_lineage(artifact_id: int) -> dict[str, Any]:
    """Directed lineage edges for one artifact (parents + children).

    Returns ``{"exists": False, ...}`` for an unknown artifact so the route 404s.
    """
    empty: dict[str, Any] = {
        "artifact_id": int(artifact_id),
        "exists": False,
        "parents": [],
        "children": [],
    }
    try:
        with _conn() as conn, conn.cursor() as cur:
            cur.execute("SELECT 1 FROM gen_artifacts WHERE id = %s", (int(artifact_id),))
            if cur.fetchone() is None:
                return empty
            # parents: edges where this artifact is the (derived) child.
            cur.execute(
                """
                SELECT artifact_id, parent_artifact_id, edge_kind, created_at
                FROM gen_lineage WHERE artifact_id = %s ORDER BY id
                """,
                (int(artifact_id),),
            )
            parents = [_edge(e) for e in cur.fetchall()]
            # children: edges where this artifact is the parent.
            cur.execute(
                """
                SELECT artifact_id, parent_artifact_id, edge_kind, created_at
                FROM gen_lineage WHERE parent_artifact_id = %s ORDER BY id
                """,
                (int(artifact_id),),
            )
            children = [_edge(e) for e in cur.fetchall()]
    except Exception:
        return empty
    return {
        "artifact_id": int(artifact_id),
        "exists": True,
        "parents": parents,
        "children": children,
    }


def _edge(e: tuple[Any, ...]) -> dict[str, Any]:
    return {
        "artifact_id": int(e[0]),
        "parent_artifact_id": int(e[1]),
        "edge_kind": e[2],
        "created_at": _iso(e[3]),
    }
