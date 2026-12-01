"""Sanity check on migration 013_message_trace.sql (ADR-033, Phase 1 B).

We don't spin up Postgres in unit tests; this just verifies the
migration file exists at the canonical path and declares the columns
the persistence helper in ``lab.platform.messaging`` writes against.
A drifted schema would silently break the opt-in replay-debug sink.
"""

from __future__ import annotations

from pathlib import Path

MIGRATION = (
    Path(__file__).resolve().parents[2]
    / "packages"
    / "lab-core"
    / "src"
    / "lab"
    / "migrations"
    / "013_message_trace.sql"
)


def test_migration_file_exists() -> None:
    assert MIGRATION.is_file(), f"missing migration: {MIGRATION}"


def test_migration_declares_message_trace_table() -> None:
    sql = MIGRATION.read_text()
    # Table + every column the persistence helper writes.
    assert "CREATE TABLE IF NOT EXISTS message_trace" in sql
    for col in (
        "trace_id",
        "parent_id",
        "sender",
        "recipient",
        "stage",
        "payload",
        "envelope_version",
        "created_at",
    ):
        assert col in sql, f"column missing in migration: {col}"
    # Indexes that load_trace + lineage walks rely on.
    assert "message_trace_trace_idx" in sql
    assert "message_trace_parent_idx" in sql
    # Migration registers itself.
    assert "013_message_trace" in sql
