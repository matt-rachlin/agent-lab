"""exprun_runs marker write + read-side count (DB-sync gap fix, migration 029).

The write half (``record_exprun_marker`` / ``ExpRun._write_db_marker``) is proven
against a REAL migrated Postgres in a rolled-back transaction — nothing durable is
written. A separate test proves the ExpRun call is fail-soft (a down/unreachable
Postgres is swallowed, never raised), which is the invariant that lets it run at
the tail of every live sweep's ``__exit__`` without risk.
"""

from __future__ import annotations

import os
import uuid
from pathlib import Path
from types import SimpleNamespace

import psycopg
import pytest

from lab.core.settings import get_settings
from lab.platform.exp_persistence import ExpRun, record_exprun_marker

# Minimal DDL mirroring packages/lab-core/src/lab/migrations/029_exprun_run_markers.sql.
# Created inside the test's own transaction so the test passes whether or not 029
# has been applied to the live DB (CREATE IF NOT EXISTS is a no-op once it is), and
# so it is torn down by the rollback either way.
_DDL_029 = """
CREATE TABLE IF NOT EXISTS exprun_runs (
  run_id text PRIMARY KEY,
  exp_slug text NOT NULL,
  out_dir text,
  n_cells integer,
  n_verified integer,
  status text NOT NULL DEFAULT 'running',
  mlflow_run_id text,
  git_sha text,
  started_at timestamptz,
  completed_at timestamptz,
  created_at timestamptz NOT NULL DEFAULT now(),
  CONSTRAINT exprun_runs_status_check
    CHECK (status = ANY (ARRAY['done'::text, 'error'::text, 'running'::text]))
);
"""

# The exact tolerant-match predicate the read side uses (list_experiments), kept
# here as a scoped COUNT so the test proves n_runs picks up the marker in-tx
# (list_experiments opens its own connection and can't see the rolled-back tx).
_MARKER_COUNT_SQL = """
SELECT count(*) AS n_markers,
       count(*) FILTER (WHERE er.status = 'done') AS n_done
FROM experiments e
JOIN exprun_runs er
  ON er.exp_slug = e.slug
  OR (left(er.exp_slug, length(e.slug) + 1) = e.slug || '-'
      AND NOT EXISTS (SELECT 1 FROM experiments e2 WHERE e2.slug = er.exp_slug))
WHERE e.slug = %s
"""


def _pg_dsn() -> str | None:
    try:
        return get_settings().pg_dsn
    except Exception:
        return None


@pytest.mark.skipif(os.environ.get("LAB_SKIP_DB_TESTS") == "1", reason="DB tests disabled")
def test_marker_write_counts_and_flips_status_real_db() -> None:
    """A done marker UPSERTs into exprun_runs, the read-side count picks it up,
    and a still-`planned` experiment's status flips to `done`. Rolled back."""
    dsn = _pg_dsn()
    if not dsn:
        pytest.skip("no pg_dsn configured")
    tag = uuid.uuid4().hex[:12]
    exact_slug = f"EXP-TESTMK-{tag}"
    parent_slug = f"EXP-TESTVAR-{tag}"
    variant_slug = f"{parent_slug}-DIFFUSION"  # label variant, no exact row of its own
    try:
        conn = psycopg.connect(dsn)
    except psycopg.OperationalError as exc:
        pytest.skip(f"Postgres unreachable: {exc}")
    try:
        with conn.cursor() as cur:
            cur.execute(_DDL_029)
            for slug in (exact_slug, parent_slug):
                cur.execute(
                    "INSERT INTO experiments (slug, title, plan_path, plan_git_sha, status) "
                    "VALUES (%s,%s,'docs/exp/none.md','deadbeef','planned')",
                    (slug, "marker test"),
                )

        # (1) exact-slug marker
        record_exprun_marker(
            conn,
            run_id=f"run-{tag}-a",
            exp_slug=exact_slug,
            out_dir="analysis/exp-testmk",
            n_cells=1600,
            n_verified=1587,
            status="done",
            mlflow_run_id=None,
            git_sha="cafef00d",
            started_at="2026-07-20T00:00:00Z",
            completed_at="2026-07-20T06:00:00Z",
        )
        # (2) label-variant marker -> must flip the PARENT (EXP-082 shape)
        record_exprun_marker(
            conn,
            run_id=f"run-{tag}-b",
            exp_slug=variant_slug,
            out_dir="analysis/exp-testvar",
            n_cells=800,
            n_verified=790,
            status="done",
            mlflow_run_id=None,
            git_sha="deadbeef",
            started_at="2026-07-19T00:00:00Z",
            completed_at="2026-07-19T03:00:00Z",
        )

        with conn.cursor() as cur:
            # marker row exists with the right payload
            cur.execute(
                "SELECT exp_slug, n_cells, n_verified, status, git_sha "
                "FROM exprun_runs WHERE run_id = %s",
                (f"run-{tag}-a",),
            )
            assert cur.fetchone() == (exact_slug, 1600, 1587, "done", "cafef00d")

            # read-side count picks up the exact marker (n_runs would be +1)
            cur.execute(_MARKER_COUNT_SQL, (exact_slug,))
            assert cur.fetchone() == (1, 1)

            # exact-slug experiment flipped planned -> done
            cur.execute("SELECT status FROM experiments WHERE slug = %s", (exact_slug,))
            assert cur.fetchone()[0] == "done"

            # variant marker counted under the PARENT and flipped it (the EXP-082
            # -> EXP-082-METRIC-RELIABILITY case that per-cell backfill refused)
            cur.execute(_MARKER_COUNT_SQL, (parent_slug,))
            assert cur.fetchone() == (1, 1)
            cur.execute("SELECT status FROM experiments WHERE slug = %s", (parent_slug,))
            assert cur.fetchone()[0] == "done"

        # UPSERT idempotency: re-writing the same run_id updates, never duplicates
        record_exprun_marker(
            conn,
            run_id=f"run-{tag}-a",
            exp_slug=exact_slug,
            out_dir="analysis/exp-testmk",
            n_cells=1600,
            n_verified=1600,
            status="done",
            mlflow_run_id="mlf-123",
            git_sha=None,  # COALESCE keeps the prior sha
            started_at=None,
            completed_at="2026-07-20T07:00:00Z",
        )
        with conn.cursor() as cur:
            cur.execute(
                "SELECT count(*), max(n_verified), max(git_sha), max(mlflow_run_id) "
                "FROM exprun_runs WHERE run_id = %s",
                (f"run-{tag}-a",),
            )
            assert cur.fetchone() == (1, 1600, "cafef00d", "mlf-123")
    finally:
        conn.rollback()  # discard the table's rows + the two experiments + the flips
        conn.close()


def test_write_db_marker_is_failsoft_when_pg_unreachable(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """ExpRun._write_db_marker must swallow any Postgres error and NEVER raise —
    the contract that lets it run at the tail of a live sweep's __exit__."""
    # Opt out of the offline guard so the method attempts the (doomed) connect
    # rather than returning at the LAB_OFFLINE_TESTS early-exit.
    monkeypatch.delenv("LAB_OFFLINE_TESTS", raising=False)
    # Point settings at a definitely-dead TCP endpoint (refused, or blocked by
    # pytest-socket — both are Exceptions the method must swallow).
    monkeypatch.setattr(
        "lab.core.settings.get_settings",
        lambda: SimpleNamespace(pg_dsn="postgresql://nobody@127.0.0.1:1/nope"),
    )
    run = ExpRun(exp_slug="EXP-FAILSOFT", out_dir=tmp_path, run_label="x")
    # Must return None without raising for both the success and error branches.
    assert run._write_db_marker(None) is None
    assert run._write_db_marker(RuntimeError) is None
