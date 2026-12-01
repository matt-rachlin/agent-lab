"""Executor ledger against real local Postgres (R41-R43, amendments 2 & 3).

Exercises migration 0002 + the executor_runs lifecycle (pending→running→
completed), dead-letters, reap of orphans, and a full ``invoke`` persisting to
a throwaway schema. Marked ``integration`` (needs db ``m``).
"""

from __future__ import annotations

import json
import uuid
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from psycopg import sql
from psycopg_pool import ConnectionPool

from lab.council.bus import Bus
from lab.council.executor.claude_code import ClaudeCodeExecutor
from lab.council.executor.contract import Constraints
from lab.council.ledger import migrate, queries
from lab.council.registry import load_registry
from lab.council.schema import Event

pytestmark = pytest.mark.integration

REGISTRY_PATH = Path(__file__).resolve().parents[3] / "conf" / "council" / "registry.yaml"


class _SilentBus(Bus):
    def __init__(self) -> None:
        self.events: list[Event] = []

    def emit(self, event: Event) -> None:
        self.events.append(event)


class _ScriptedProc:
    """A minimal scripted SpawnedProcess (mirrors tests.test_executor)."""

    def __init__(self, lines: list[str]) -> None:
        self.returncode: int | None = 0
        self.pid = 2**31 - 1
        self._lines = lines

    @property
    def stdout(self) -> Iterator[str]:
        return iter(ln if ln.endswith("\n") else ln + "\n" for ln in self._lines)

    def poll(self) -> int | None:
        return self.returncode

    def wait(self, timeout: float | None = None) -> int:
        return 0

    def kill(self) -> None:
        return None


def test_migration_0002_creates_tables(pg_schema: tuple[str, ConnectionPool[Any]]) -> None:
    schema, pool = pg_schema
    applied = migrate(schema=schema, pool=pool)
    assert 2 in applied
    with pool.connection() as conn:
        rows = conn.execute(
            "select table_name from information_schema.tables where table_schema = %s",
            (schema,),
        ).fetchall()
    names = {r[0] for r in rows}
    assert {"executor_runs", "executor_dead_letters"} <= names


def test_run_lifecycle_idempotent(pg_schema: tuple[str, ConnectionPool[Any]]) -> None:
    schema, pool = pg_schema
    migrate(schema=schema, pool=pool)
    run_id = uuid.uuid4()
    queries.insert_executor_run(
        run_id=run_id,
        adapter="claude-code",
        task="do a thing",
        workspace="/work/ws",
        model_card="kimi-k2.6",
        schema=schema,
        pool=pool,
    )
    # insert is idempotent on id
    queries.insert_executor_run(
        run_id=run_id,
        adapter="claude-code",
        task="do a thing",
        workspace="/work/ws",
        model_card="kimi-k2.6",
        schema=schema,
        pool=pool,
    )
    row = queries.get_executor_run(run_id, schema=schema, pool=pool)
    assert row is not None
    assert row.status == "pending"

    queries.update_executor_run(
        run_id=run_id, status="running", cc_session_id="cc-1", schema=schema, pool=pool
    )
    queries.update_executor_run(
        run_id=run_id,
        status="completed",
        artifacts=[{"path": "out.txt", "sha256": "abc", "bytes": 3}],
        usage={"input_tokens": 10, "output_tokens": 2},
        set_ended=True,
        schema=schema,
        pool=pool,
    )
    # finalize again — idempotent (same terminal state)
    queries.update_executor_run(
        run_id=run_id, status="completed", set_ended=True, schema=schema, pool=pool
    )
    row = queries.get_executor_run(run_id, schema=schema, pool=pool)
    assert row is not None
    assert row.status == "completed"
    assert row.cc_session_id == "cc-1"
    assert row.ended_at is not None
    assert row.artifacts == [{"path": "out.txt", "sha256": "abc", "bytes": 3}]
    assert row.usage == {"input_tokens": 10, "output_tokens": 2}


def test_dead_letter_row(pg_schema: tuple[str, ConnectionPool[Any]]) -> None:
    schema, pool = pg_schema
    migrate(schema=schema, pool=pool)
    run_id = uuid.uuid4()
    queries.insert_executor_run(
        run_id=run_id,
        adapter="claude-code",
        task="t",
        workspace="/work/ws",
        model_card="kimi-k2.6",
        schema=schema,
        pool=pool,
    )
    queries.insert_dead_letter(
        dead_letter_id=uuid.uuid4(),
        executor_run_id=run_id,
        raw="not json {{{",
        reason="unparseable json",
        schema=schema,
        pool=pool,
    )
    with pool.connection() as conn:
        count = conn.execute(
            sql.SQL(
                "select count(*) from {}.executor_dead_letters where executor_run_id = %s"
            ).format(sql.Identifier(schema)),
            (run_id,),
        ).fetchone()
    assert count is not None
    assert count[0] == 1


def test_reap_orphans(pg_schema: tuple[str, ConnectionPool[Any]]) -> None:
    schema, pool = pg_schema
    migrate(schema=schema, pool=pool)
    orphan = uuid.uuid4()
    done = uuid.uuid4()
    queries.insert_executor_run(
        run_id=orphan,
        adapter="claude-code",
        task="stuck",
        workspace="/work/ws",
        model_card="kimi-k2.6",
        status="running",
        schema=schema,
        pool=pool,
    )
    queries.insert_executor_run(
        run_id=done,
        adapter="claude-code",
        task="ok",
        workspace="/work/ws",
        model_card="kimi-k2.6",
        status="completed",
        schema=schema,
        pool=pool,
    )
    # older_than negative → cutoff in the future → the running row qualifies
    reaped = queries.reap_orphan_executor_runs(older_than_s=-5, schema=schema, pool=pool)
    assert orphan in reaped
    assert done not in reaped
    row = queries.get_executor_run(orphan, schema=schema, pool=pool)
    assert row is not None
    assert row.status == "timeout"
    # the completed row is untouched
    done_row = queries.get_executor_run(done, schema=schema, pool=pool)
    assert done_row is not None
    assert done_row.status == "completed"


def test_invoke_persists_full_lifecycle(
    pg_schema: tuple[str, ConnectionPool[Any]], tmp_path: Path
) -> None:
    schema, pool = pg_schema
    migrate(schema=schema, pool=pool)
    registry = load_registry(REGISTRY_PATH)
    bus = _SilentBus()

    lines = [
        json.dumps({"type": "system", "subtype": "init", "session_id": "cc-run-1"}),
        json.dumps(
            {
                "type": "assistant",
                "message": {"content": [{"type": "tool_use", "name": "Write", "input": {}}]},
            }
        ),
        "GARBAGE LINE not json",
        json.dumps(
            {
                "type": "result",
                "subtype": "success",
                "is_error": False,
                "usage": {"input_tokens": 5},
            }
        ),
    ]

    def spawn(argv: list[str], cwd: Path, env: dict[str, str]) -> Any:
        (cwd / "artifact.txt").write_text("hello world")
        return _ScriptedProc(lines)

    ex = ClaudeCodeExecutor(
        registry=registry,
        bus=bus,
        schema=schema,
        persist=True,
        spawn=spawn,
        version_fn=lambda: "2.1.204 (Claude Code)",
        os_confine=False,  # deterministic: skip the real bwrap probe in tests
    )
    c = Constraints(workspace=tmp_path, model_card="kimi-k2.6", timeout_s=30)
    result = ex.invoke("write a file", c)

    assert result.status == "completed"
    row = queries.get_executor_run(uuid.UUID(result.run_id), schema=schema, pool=pool)
    assert row is not None
    assert row.status == "completed"
    assert row.hardening_level == "permission-only"
    assert row.cc_session_id == "cc-run-1"
    assert row.claude_version is not None
    assert row.claude_version.startswith("2.1.204")
    assert row.usage is not None
    assert row.usage.get("input_tokens") == 5
    assert row.artifacts is not None
    assert any(a["path"] == "artifact.txt" for a in row.artifacts)
    # the garbage line landed in the dead-letter table
    with pool.connection() as conn:
        dl = conn.execute(
            sql.SQL(
                "select count(*) from {}.executor_dead_letters where executor_run_id = %s"
            ).format(sql.Identifier(schema)),
            (uuid.UUID(result.run_id),),
        ).fetchone()
    assert dl is not None
    assert dl[0] == 1


def test_reap_leaves_recent_running(pg_schema: tuple[str, ConnectionPool[Any]]) -> None:
    schema, pool = pg_schema
    migrate(schema=schema, pool=pool)
    recent = uuid.uuid4()
    queries.insert_executor_run(
        run_id=recent,
        adapter="claude-code",
        task="fresh",
        workspace="/work/ws",
        model_card="kimi-k2.6",
        status="running",
        schema=schema,
        pool=pool,
    )
    # a large positive cutoff → a just-started row is NOT reaped
    reaped = queries.reap_orphan_executor_runs(older_than_s=3600, schema=schema, pool=pool)
    assert recent not in reaped
