"""Contract tests for the diffusion domain backend surface (plan §5).

Covers the ``labdiffusion`` read/enqueue helper, the ``/api/diffusion/*`` routes,
the thumbnail no-traversal guard, the 202-queued + idempotent-retry semantics, and
the optional ``DiffusionAdapter`` deltas. Shape tests run with EMPTY tables (the
degraded shape) unconditionally; the seeded-row tests insert into db ``lab`` on a
single connection that is rolled back at the end (nothing is committed) — they skip
cleanly when Postgres is unreachable.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import psycopg
import pytest
from lab.heddle.server import labdiffusion
from psycopg.types.json import Json


# --------------------------------------------------------------------------- #
# helpers
# --------------------------------------------------------------------------- #
class _SharedConn:
    """A ``_conn()`` stand-in that hands the helper an already-open connection
    without committing or closing it on ``with`` exit — so a whole test runs in
    one uncommitted transaction that the fixture rolls back (insert+rollback)."""

    def __init__(self, conn: psycopg.Connection) -> None:
        self._conn = conn

    def __enter__(self) -> psycopg.Connection:
        return self._conn

    def __exit__(self, *_exc: object) -> None:
        return None


def _returning_id(cur: psycopg.Cursor) -> int:
    row = cur.fetchone()
    assert row is not None
    return int(row[0])


def _lab_pg_available() -> bool:
    try:
        with psycopg.connect(labdiffusion._lab_dsn(), connect_timeout=2):
            return True
    except Exception:
        return False


@pytest.fixture
def seeded(monkeypatch: pytest.MonkeyPatch) -> Iterator[dict[str, Any]]:
    """Seed one parent+child artifact, a score, a lineage edge, a job, and a model
    on a single rolled-back connection, with ``labdiffusion._conn`` pointed at it."""
    if not _lab_pg_available():
        pytest.skip("lab Postgres unreachable")
    conn = psycopg.connect(labdiffusion._lab_dsn(), connect_timeout=2)
    conn.autocommit = False
    tag = uuid.uuid4().hex[:12]
    ids: dict[str, Any] = {}
    try:
        with conn.cursor() as cur:
            cur.execute(
                """INSERT INTO gen_artifacts
                   (sha256, modality, path, thumb_path, bytes, width, height)
                   VALUES (%s, 'image', %s, %s, 4096, 1024, 1024) RETURNING id""",
                (f"sha-parent-{tag}", f"/store/{tag}/parent.png", f"/store/{tag}/parent.thumb.png"),
            )
            ids["artifact_id"] = _returning_id(cur)
            cur.execute(
                """INSERT INTO gen_artifacts (sha256, modality, path, bytes)
                   VALUES (%s, 'image', %s, 2048) RETURNING id""",
                (f"sha-child-{tag}", f"/store/{tag}/child.png"),
            )
            ids["child_id"] = _returning_id(cur)
            cur.execute(
                """INSERT INTO gen_lineage (artifact_id, parent_artifact_id, edge_kind)
                   VALUES (%s, %s, 'refine')""",
                (ids["child_id"], ids["artifact_id"]),
            )
            cur.execute(
                """INSERT INTO gen_scores (artifact_id, metric, value, judge_model)
                   VALUES (%s, 'VQAScore', 0.87, 'qwen2.5-vl-3b')""",
                (ids["artifact_id"],),
            )
            cur.execute(
                """INSERT INTO gen_jobs (request_json, backend, model_id, seed, status)
                   VALUES (%s, 'diffusers_local', 'z-image-turbo', 42, 'running') RETURNING id""",
                (Json({"prompt": "a cat astronaut", "modality": "image"}),),
            )
            ids["job_id"] = _returning_id(cur)
            ids["model_id"] = f"test-model-{tag}"
            cur.execute(
                """INSERT INTO gen_models
                   (id, family, modality, path, license_id, commercial_ok, output_rights,
                    provenance_source, format, jurisdiction_exclusions, internal_only)
                   VALUES (%s, 'z-image', 'image', %s, 'apache-2.0', 'true', 'owned',
                           'hf-canonical', 'safetensors', %s, false)""",
                (ids["model_id"], f"/models/{tag}", ["KR"]),
            )
        monkeypatch.setattr(labdiffusion, "_conn", lambda: _SharedConn(conn))
        yield ids
    finally:
        conn.rollback()
        conn.close()


# --------------------------------------------------------------------------- #
# degraded / empty-table shapes (run unconditionally)
# --------------------------------------------------------------------------- #
def test_list_artifacts_degraded_shape() -> None:
    out = labdiffusion.list_artifacts(limit=10, offset=0)
    assert set(out) == {
        "artifacts",
        "total",
        "limit",
        "offset",
        "modality",
        "modality_counts",
    }
    assert isinstance(out["artifacts"], list)
    assert isinstance(out["modality_counts"], dict)
    assert out["limit"] == 10


def test_list_artifacts_clamps_limit() -> None:
    assert labdiffusion.list_artifacts(limit=99999)["limit"] == 500
    assert labdiffusion.list_artifacts(limit=0)["limit"] == 1
    assert labdiffusion.list_artifacts(offset=-5)["offset"] == 0


def test_list_models_degraded_shape() -> None:
    assert isinstance(labdiffusion.list_models(), list)


def test_list_jobs_degraded_shape() -> None:
    out = labdiffusion.list_jobs(limit=5)
    assert set(out) == {"jobs", "status", "limit", "total", "offset"}
    assert isinstance(out["jobs"], list)


def test_job_detail_unknown_returns_not_exists() -> None:
    assert labdiffusion.job_detail(9223372036854775000)["exists"] is False


def test_artifact_lineage_unknown_returns_not_exists() -> None:
    out = labdiffusion.artifact_lineage(9223372036854775000)
    assert out["exists"] is False
    assert out["parents"] == []
    assert out["children"] == []


# --------------------------------------------------------------------------- #
# thumbnail / image path safety — NO traversal
# --------------------------------------------------------------------------- #
def test_safe_resolve_rejects_paths_outside_store(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = (tmp_path / "store").resolve()
    root.mkdir()

    def _root() -> Path:
        return root

    monkeypatch.setattr(labdiffusion, "_store_root", _root)

    # a real file inside the store resolves
    inside = root / "a.png"
    inside.write_bytes(b"png")
    assert labdiffusion._safe_resolve(str(inside)) == str(inside.resolve())

    # absolute path outside the store → rejected
    outside = tmp_path / "secret.txt"
    outside.write_text("secret")
    assert labdiffusion._safe_resolve(str(outside)) is None

    # classic traversal escape from inside the store → rejected
    assert labdiffusion._safe_resolve(str(root / ".." / "secret.txt")) is None

    # a well-known system path → rejected
    assert labdiffusion._safe_resolve("/etc/passwd") is None

    # a path inside the store that does not exist → None (not a regular file)
    assert labdiffusion._safe_resolve(str(root / "missing.png")) is None

    # empty / None candidate → None
    assert labdiffusion._safe_resolve(None) is None
    assert labdiffusion._safe_resolve("") is None


# --------------------------------------------------------------------------- #
# 202-queued + idempotent retry (submit_job helper, direct)
# --------------------------------------------------------------------------- #
def test_submit_job_enqueues_and_is_idempotent(seeded: dict[str, Any]) -> None:
    key = f"idem-{uuid.uuid4().hex[:10]}"
    first = labdiffusion.submit_job(prompt="a fox", modality="image", idempotency_key=key)
    assert first["ok"] is True
    assert first["status"] == "queued"
    assert first["idempotent_replay"] is False
    assert first["run_ref"] == f"gen-job:{first['job_id']}"

    # same key while still queued → replay of the same job, no new row
    again = labdiffusion.submit_job(prompt="a fox", modality="image", idempotency_key=key)
    assert again["job_id"] == first["job_id"]
    assert again["idempotent_replay"] is True

    # no key → always a fresh job id
    fresh = labdiffusion.submit_job(prompt="a fox", modality="image")
    assert fresh["ok"] is True
    assert fresh["job_id"] != first["job_id"]
    assert fresh["idempotent_replay"] is False


def test_submit_job_failure_is_fail_closed(monkeypatch: pytest.MonkeyPatch) -> None:
    # A broken connection factory → submit reports ok=False, never pretends queued.
    def _boom() -> Any:
        raise RuntimeError("pg down")

    monkeypatch.setattr(labdiffusion, "_conn", _boom)
    out = labdiffusion.submit_job(prompt="x")
    assert out["ok"] is False
    assert "error" in out


# --------------------------------------------------------------------------- #
# seeded-row shapes (insert + rollback, integration)
# --------------------------------------------------------------------------- #
def test_seeded_gallery_joins_scores_and_urls(seeded: dict[str, Any]) -> None:
    out = labdiffusion.list_artifacts(limit=200, modality="image")
    row = next(a for a in out["artifacts"] if a["id"] == seeded["artifact_id"])
    assert row["thumb_url"] == f"/api/diffusion/artifacts/{seeded['artifact_id']}/thumbnail"
    assert row["image_url"] == f"/api/diffusion/artifacts/{seeded['artifact_id']}/image"
    assert row["width"] == 1024
    metrics = {s["metric"]: s["value"] for s in row["scores"]}
    assert metrics["VQAScore"] == pytest.approx(0.87)


def test_seeded_models_carry_license_fields(seeded: dict[str, Any]) -> None:
    models = labdiffusion.list_models(modality="image")
    m = next(x for x in models if x["id"] == seeded["model_id"])
    assert m["license_id"] == "apache-2.0"
    assert m["commercial_ok"] == "true"
    assert m["derivative_inherits"] is True
    assert m["jurisdiction_exclusions"] == ["KR"]
    assert m["format"] == "safetensors"
    assert m["internal_only"] is False


def test_seeded_jobs_carry_real_run_ref(seeded: dict[str, Any]) -> None:
    out = labdiffusion.list_jobs(status="running")
    job = next(j for j in out["jobs"] if j["id"] == seeded["job_id"])
    # FE2: run_ref is a real durable id (the job id), never a bare actor name.
    assert job["run_ref"] == f"gen-job:{seeded['job_id']}"
    assert job["model_id"] == "z-image-turbo"
    assert job["prompt"] == "a cat astronaut"
    assert job["modality"] == "image"


def test_seeded_job_detail_returns_request(seeded: dict[str, Any]) -> None:
    detail = labdiffusion.job_detail(seeded["job_id"])
    assert detail["exists"] is True
    assert detail["request"]["prompt"] == "a cat astronaut"
    assert detail["run_ref"] == f"gen-job:{seeded['job_id']}"


def test_seeded_lineage_parents_and_children(seeded: dict[str, Any]) -> None:
    child = labdiffusion.artifact_lineage(seeded["child_id"])
    assert child["exists"] is True
    assert len(child["parents"]) == 1
    assert child["parents"][0]["parent_artifact_id"] == seeded["artifact_id"]
    assert child["parents"][0]["edge_kind"] == "refine"

    parent = labdiffusion.artifact_lineage(seeded["artifact_id"])
    assert len(parent["children"]) == 1
    assert parent["children"][0]["artifact_id"] == seeded["child_id"]


# --------------------------------------------------------------------------- #
# thumbnail contract per modality (regression: mp4/wav bytes served into an <img>)
# --------------------------------------------------------------------------- #
def test_thumb_candidate_only_falls_back_to_path_for_images() -> None:
    """A real thumb always wins; only an image may stand in as its own thumbnail.

    Regression: the fallback used to be modality-blind, so a video/audio artifact
    with no generated still advertised a thumb_url whose route then served mp4/wav
    bytes — the Gallery rendered a broken <img> for every non-image artifact.
    """
    # a generated thumb is used whatever the modality
    assert labdiffusion._thumb_candidate("video", "/s/a.mp4", "/s/a.png") == "/s/a.png"
    assert labdiffusion._thumb_candidate("audio", "/s/a.wav", "/s/a.png") == "/s/a.png"
    # an image doubles as its own thumbnail
    assert labdiffusion._thumb_candidate("image", "/s/a.png", None) == "/s/a.png"
    # a non-image with no thumb has NO thumbnail — never the raw media file
    assert labdiffusion._thumb_candidate("video", "/s/a.mp4", None) is None
    assert labdiffusion._thumb_candidate("audio", "/s/a.wav", None) is None
    assert labdiffusion._thumb_candidate("3d", "/s/a.glb", None) is None
    # nothing at all
    assert labdiffusion._thumb_candidate("image", None, None) is None


def _insert_artifact(modality: str, path: str, thumb_path: str | None) -> int:
    with labdiffusion._conn() as conn, conn.cursor() as cur:
        cur.execute(
            """INSERT INTO gen_artifacts (sha256, modality, path, thumb_path, bytes)
               VALUES (%s, %s, %s, %s, 128) RETURNING id""",
            (f"sha-{uuid.uuid4().hex[:16]}", modality, path, thumb_path),
        )
        return _returning_id(cur)


def test_seeded_video_without_thumb_advertises_no_thumb_url(seeded: dict[str, Any]) -> None:
    """A thumbless video offers image_url (it plays) but NO thumb_url (it can't render)."""
    vid = _insert_artifact("video", f"/store/{uuid.uuid4().hex[:8]}/clip.mp4", None)
    out = labdiffusion.list_artifacts(limit=500, modality="video")
    row = next(a for a in out["artifacts"] if a["id"] == vid)
    assert row["thumb_url"] is None
    assert row["image_url"] == f"/api/diffusion/artifacts/{vid}/image"


def test_seeded_video_with_thumb_advertises_thumb_url(seeded: dict[str, Any]) -> None:
    """Once a poster still exists, the video DOES advertise a thumbnail."""
    tag = uuid.uuid4().hex[:8]
    vid = _insert_artifact("video", f"/store/{tag}/clip.mp4", f"/store/{tag}/clip.png")
    out = labdiffusion.list_artifacts(limit=500, modality="video")
    row = next(a for a in out["artifacts"] if a["id"] == vid)
    assert row["thumb_url"] == f"/api/diffusion/artifacts/{vid}/thumbnail"


def test_seeded_video_thumbnail_route_refuses_media_fallback(
    seeded: dict[str, Any], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The /thumbnail file lookup 404s for a thumbless video even when the mp4 is
    perfectly resolvable — it must never hand the media file back as an image."""
    root = (tmp_path / "store").resolve()
    root.mkdir()
    clip = root / "clip.mp4"
    clip.write_bytes(b"\x00\x00\x00\x18ftypmp42")
    monkeypatch.setattr(labdiffusion, "_store_root", lambda: root)
    vid = _insert_artifact("video", str(clip), None)
    # the full media resolves...
    assert labdiffusion.artifact_file_path(vid, thumb=False) == str(clip.resolve())
    # ...but there is no thumbnail to serve.
    assert labdiffusion.artifact_file_path(vid, thumb=True) is None


def test_seeded_artifact_file_path_clamped_to_store(
    seeded: dict[str, Any], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The seeded artifact's stored path is /store/... which is NOT under the real
    # store root → the guard rejects it even though the id is valid.
    assert labdiffusion.artifact_file_path(seeded["artifact_id"], thumb=True) is None

    # Point the store root at a tmp dir and rewrite the row's path to a real file
    # inside it → now it resolves (still via the same guarded resolver).
    root = (tmp_path / "store").resolve()
    root.mkdir()
    real = root / "img.png"
    real.write_bytes(b"png")

    def _root() -> Path:
        return root

    monkeypatch.setattr(labdiffusion, "_store_root", _root)
    with labdiffusion._conn() as conn, conn.cursor() as cur:
        cur.execute(
            "UPDATE gen_artifacts SET path = %s, thumb_path = NULL WHERE id = %s",
            (str(real), seeded["artifact_id"]),
        )
    assert labdiffusion.artifact_file_path(seeded["artifact_id"], thumb=False) == str(
        real.resolve()
    )
    assert labdiffusion.artifact_file_path(seeded["artifact_id"], thumb=True) == str(real.resolve())


# --------------------------------------------------------------------------- #
# REST routes (TestClient over the real app factory)
# --------------------------------------------------------------------------- #
def test_rest_diffusion_read_endpoints_shapes() -> None:
    pytest.importorskip("fastapi")
    from fastapi.testclient import TestClient
    from lab.heddle.server.app import build_app

    with TestClient(build_app()) as client:
        g = client.get("/api/diffusion/gallery").json()
        assert set(g) == {
            "artifacts",
            "total",
            "limit",
            "offset",
            "modality",
            "modality_counts",
        }
        assert isinstance(client.get("/api/diffusion/models").json(), list)
        j = client.get("/api/diffusion/jobs").json()
        assert set(j) == {"jobs", "status", "limit", "total", "offset"}
        assert isinstance(client.get("/api/diffusion/jobs?status=queued").json()["jobs"], list)


def test_rest_diffusion_404s() -> None:
    pytest.importorskip("fastapi")
    from fastapi.testclient import TestClient
    from lab.heddle.server.app import build_app

    big = 9223372036854775000
    with TestClient(build_app()) as client:
        assert client.get(f"/api/diffusion/jobs/{big}").status_code == 404
        assert client.get(f"/api/diffusion/artifacts/{big}/lineage").status_code == 404
        assert client.get(f"/api/diffusion/artifacts/{big}/thumbnail").status_code == 404
        assert client.get(f"/api/diffusion/artifacts/{big}/image").status_code == 404


def test_rest_diffusion_submit_requires_control() -> None:
    pytest.importorskip("fastapi")
    from fastapi.testclient import TestClient
    from lab.heddle.server.app import build_app

    # TestClient default host is non-loopback → the control gate 403s the write.
    with TestClient(build_app()) as client:
        resp = client.post("/api/diffusion/jobs", json={"prompt": "a cat"})
        assert resp.status_code == 403


def test_rest_diffusion_submit_returns_202(monkeypatch: pytest.MonkeyPatch) -> None:
    pytest.importorskip("fastapi")
    from fastapi.testclient import TestClient
    from lab.heddle.server.app import build_app

    def _fake_submit(**_kw: object) -> dict[str, object]:
        return {
            "ok": True,
            "job_id": 777,
            "status": "queued",
            "run_ref": "gen-job:777",
            "idempotent_replay": False,
        }

    monkeypatch.setattr(labdiffusion, "submit_job", _fake_submit)

    with TestClient(build_app(), client=("127.0.0.1", 12345)) as client:
        resp = client.post("/api/diffusion/jobs", json={"prompt": "a cat", "modality": "image"})
        assert resp.status_code == 202
        body = resp.json()
        assert body["job_id"] == 777
        assert body["status"] == "queued"
        assert body["run_ref"] == "gen-job:777"


def test_rest_diffusion_submit_503_on_enqueue_failure(monkeypatch: pytest.MonkeyPatch) -> None:
    pytest.importorskip("fastapi")
    from fastapi.testclient import TestClient
    from lab.heddle.server.app import build_app

    monkeypatch.setattr(labdiffusion, "submit_job", lambda **_kw: {"ok": False, "error": "pg down"})

    with TestClient(build_app(), client=("127.0.0.1", 12345)) as client:
        resp = client.post("/api/diffusion/jobs", json={"prompt": "a cat"})
        assert resp.status_code == 503


# --------------------------------------------------------------------------- #
# envelope routing + adapter deltas
# --------------------------------------------------------------------------- #
def test_diffusion_source_routes_to_gallery_topic() -> None:
    from lab.heddle.server.envelope import HeddleEvent, Source, topics_for

    ev = HeddleEvent(source=Source.DIFFUSION, entity="gen-job:5", type="diffusion.job.running")
    topics = topics_for(ev)
    assert "gallery" in topics
    assert "fleet" in topics


def test_diffusion_adapter_emits_on_new_and_status_change(monkeypatch: pytest.MonkeyPatch) -> None:
    from lab.heddle.server.adapters.diffusion import DiffusionAdapter

    rows: list[tuple[int, str, str, str | None]] = [(9, "queued", "diffusers_local", "z-image")]

    adapter = DiffusionAdapter()
    monkeypatch.setattr(adapter, "_recent_jobs", lambda: list(rows))

    first = adapter.poll()
    assert len(first) == 1
    assert first[0].type == "diffusion.job.queued"
    assert first[0].entity == "gen-job:9"

    # unchanged → no duplicate
    assert adapter.poll() == []

    # status transition → a fresh event
    rows[0] = (9, "running", "diffusers_local", "z-image")
    second = adapter.poll()
    assert len(second) == 1
    assert second[0].type == "diffusion.job.running"


def test_diffusion_adapter_defensive_on_db_error() -> None:
    # With no monkeypatch, _recent_jobs hits PG; a down/absent table yields [].
    from lab.heddle.server.adapters.diffusion import DiffusionAdapter

    assert isinstance(DiffusionAdapter().poll(), list)
