"""Integration test for the artifact-store Postgres write path (gen_artifacts).

Marked ``integration`` (excluded from the default unit run) per repo convention.
Skips cleanly when db ``lab`` / the migration-022 ``gen_artifacts`` table is not
available, so it is a no-op until ``just db-migrate`` has applied migration 022.
"""

from __future__ import annotations

from pathlib import Path

import psycopg
import pytest
from lab.diffusion.artifacts import ArtifactStore

from lab.core.settings import get_settings

pytestmark = pytest.mark.integration


def _gen_artifacts_available() -> bool:
    try:
        with psycopg.connect(get_settings().pg_dsn, connect_timeout=2) as conn:
            row = conn.execute("SELECT to_regclass('public.gen_artifacts')").fetchone()
        return bool(row and row[0])
    except Exception:
        return False


def test_insert_row_roundtrip(tmp_path: Path) -> None:
    if not _gen_artifacts_available():
        pytest.skip("db lab / gen_artifacts (migration 022) not available")

    store = ArtifactStore(root=tmp_path)
    # Unique-per-run content so the sha doesn't collide across CI runs.
    data = f"diffusion-artifact-test-{tmp_path.name}".encode()
    rec = store.store_bytes(data, "image", "png", width=8, height=8, run_ref="pytest")
    try:
        row_id = store.insert_row(rec)
        assert row_id > 0
        assert rec.id == row_id
        with psycopg.connect(get_settings().pg_dsn) as conn:
            got = conn.execute(
                "SELECT sha256, modality, bytes, run_ref FROM gen_artifacts WHERE id = %s",
                (row_id,),
            ).fetchone()
        assert got is not None
        assert got[0] == rec.sha256
        assert got[1] == "image"
        assert got[2] == len(data)
        assert got[3] == "pytest"
    finally:
        with psycopg.connect(get_settings().pg_dsn) as conn:
            conn.execute("DELETE FROM gen_artifacts WHERE sha256 = %s", (rec.sha256,))
            conn.commit()
