from __future__ import annotations

import threading
import time
import uuid
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import psycopg
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from psycopg import sql
from psycopg.conninfo import make_conninfo

from lab.platform import agent_runtime, control
from lab.platform.agent_runtime import Tool, run_agent
from lab.platform.approvals import _lab_dsn, resolve_request
from lab.platform.authz import (
    AuthzPolicy,
    PostgresRatchetStore,
    Ratchet,
    RatchetState,
    _canonical_promotion,
)

_ROOT = Path(__file__).parents[3]


def _reachable(dsn: str) -> bool:
    try:
        with psycopg.connect(dsn, connect_timeout=2):
            return True
    except Exception:
        return False


@pytest.fixture
def ratchet_dsn() -> Iterator[str]:
    dsn = next(
        (candidate for candidate in (_lab_dsn(), "postgresql:///lab") if _reachable(candidate)),
        None,
    )
    if dsn is None:
        pytest.skip("Postgres not reachable; skipping durable authz test")
    schema = f"test_authz_{uuid.uuid4().hex}"
    with psycopg.connect(dsn) as conn:
        conn.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema)))
    scoped = make_conninfo(dsn, options=f"-csearch_path={schema}")
    try:
        with psycopg.connect(scoped) as conn:
            conn.execute("CREATE TABLE schema_migrations (version text PRIMARY KEY)")
            conn.execute(
                """CREATE FUNCTION _append_only_row() RETURNS trigger AS $$
                BEGIN RAISE EXCEPTION 'append-only violation'; END
                $$ LANGUAGE plpgsql"""
            )
            conn.execute(
                """CREATE FUNCTION _append_only_truncate() RETURNS trigger AS $$
                BEGIN RAISE EXCEPTION 'append-only violation'; END
                $$ LANGUAGE plpgsql"""
            )
            conn.execute(
                """CREATE TABLE agent_control (
                id boolean PRIMARY KEY DEFAULT true CHECK (id),
                killed boolean NOT NULL DEFAULT false,
                killed_reason text,
                killed_at timestamptz,
                updated_at timestamptz NOT NULL DEFAULT now()
                )"""
            )
            conn.execute("INSERT INTO agent_control (id) VALUES (true)")
            conn.commit()
            for migration in ("021_approval_requests.sql", "027_authz_ratchet.sql"):
                text = (_ROOT / "packages/lab-core/src/lab/migrations" / migration).read_text()
                conn.execute(text, prepare=False)  # pyright: ignore[reportArgumentType, reportCallIssue]
                conn.commit()
        yield scoped
    finally:
        with psycopg.connect(dsn) as conn:
            conn.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(schema)))


def _record_in_thread(ratchet: Ratchet) -> tuple[threading.Thread, dict[str, Any]]:
    result: dict[str, Any] = {}

    def record() -> None:
        try:
            result["state"] = ratchet.record_clean("test-agent", "write_local", "wf-restart")
        except Exception as exc:  # captured for assertions in the main test thread
            result["error"] = exc

    thread = threading.Thread(target=record)
    thread.start()
    return thread, result


def _resolve_next(dsn: str, signer: Ed25519PrivateKey | None) -> None:
    deadline = time.monotonic() + 5
    row: tuple[Any, ...] | None = None
    while time.monotonic() < deadline:
        with psycopg.connect(dsn) as conn:
            row = conn.execute(
                "SELECT id, args FROM approval_requests "
                "WHERE status = 'pending' ORDER BY id DESC LIMIT 1"
            ).fetchone()
        if row is not None:
            break
        time.sleep(0.05)
    assert row is not None, "ratchet promotion request never reached BrokerApprover"
    payload = row[1]
    signature = "00" * 64 if signer is None else signer.sign(_canonical_promotion(payload)).hex()
    assert resolve_request(
        int(row[0]), approved=True, resolved_by="test-human", note=signature, dsn=dsn
    )


def test_ratchet_survives_restart_and_incident_reset(
    ratchet_dsn: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    signer = Ed25519PrivateKey.generate()
    public_raw = signer.public_key().public_bytes(
        serialization.Encoding.Raw, serialization.PublicFormat.Raw
    )
    keyring = tmp_path / "authz-signing-keys"
    keyring.write_text(public_raw.hex())
    monkeypatch.setenv("LAB_TRUST_SIGNING_KEYS", str(keyring))

    ratchet = Ratchet(threshold=2, store=PostgresRatchetStore(ratchet_dsn))
    assert ratchet.record_clean("test-agent", "write_local", "wf-restart") == RatchetState(1)

    thread, rejected = _record_in_thread(ratchet)
    _resolve_next(ratchet_dsn, None)
    thread.join(timeout=10)
    assert not thread.is_alive()
    assert isinstance(rejected.get("error"), ValueError)
    assert PostgresRatchetStore(ratchet_dsn).get(
        "test-agent", "write_local", "wf-restart"
    ) == RatchetState(2)

    thread, accepted = _record_in_thread(
        Ratchet(threshold=2, store=PostgresRatchetStore(ratchet_dsn))
    )
    _resolve_next(ratchet_dsn, signer)
    thread.join(timeout=10)
    assert not thread.is_alive()
    assert accepted == {"state": RatchetState(3, ratcheted=True)}
    restarted = PostgresRatchetStore(ratchet_dsn)
    assert restarted.get("test-agent", "write_local", "wf-restart") == RatchetState(
        3, ratcheted=True
    )
    assert (
        AuthzPolicy(ratchet=Ratchet(store=restarted), workflow="wf-restart").decide(
            "test-agent", "fs_write", "write_local", "fs"
        )
        == "allow"
    )

    Ratchet(store=restarted).record_incident("test-agent", "write_local", "wf-restart")
    after_incident = PostgresRatchetStore(ratchet_dsn)
    assert after_incident.get("test-agent", "write_local", "wf-restart") == RatchetState()
    with psycopg.connect(ratchet_dsn) as conn:
        events = conn.execute("SELECT event_type FROM authz_ratchet_events ORDER BY id").fetchall()
        assert [row[0] for row in events] == ["clean", "clean", "clean", "promotion", "incident"]
        with pytest.raises(psycopg.errors.RaiseException, match="append-only"):
            conn.execute("UPDATE authz_ratchet_events SET clean_streak = 99")


def test_run_agent_clean_survives_restart_and_global_kill_resets(
    ratchet_dsn: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """RTB-02/03: exercise the real runtime lifecycle over real Postgres."""
    turns = iter(
        [
            {
                "choices": [
                    {
                        "message": {
                            "role": "assistant",
                            "tool_calls": [
                                {
                                    "id": "pg-call",
                                    "type": "function",
                                    "function": {"name": "write", "arguments": "{}"},
                                }
                            ],
                        }
                    }
                ]
            },
            {"choices": [{"message": {"role": "assistant", "content": "done"}}]},
        ]
    )
    executed: list[bool] = []
    monkeypatch.setattr(agent_runtime, "call_litellm_chat", lambda **_kwargs: (next(turns), 1))
    monkeypatch.setattr(agent_runtime, "is_killed", lambda: (False, None))
    monkeypatch.setattr(agent_runtime, "budget_exceeded", lambda: False)
    monkeypatch.setattr(agent_runtime, "record_action", lambda **_kwargs: "audit-hash")

    def write() -> str:
        executed.append(True)
        return "ok"

    policy = AuthzPolicy(
        ratchet=Ratchet(threshold=100, store=PostgresRatchetStore(ratchet_dsn)),
        workflow="wf-runtime",
    )
    result = run_agent(
        settings=object(),  # type: ignore[arg-type]
        litellm_key="k",
        model="unit-model",
        system="s",
        user="u",
        tools=[
            Tool(
                name="write",
                description="write",
                parameters={"type": "object", "properties": {}},
                impl=write,
                side_effect="write_local",
            )
        ],
        actor="pg-runtime-agent",
        authorizer=policy,
        approver=lambda _request: True,
        allow_uncontainerized=True,
    )
    assert executed == [True]
    assert result.receipts[0].outcome == "success"
    restarted = PostgresRatchetStore(ratchet_dsn)
    assert restarted.get("pg-runtime-agent", "write_local", "wf-runtime") == RatchetState(1)

    monkeypatch.setattr(control, "pg_connection", lambda: psycopg.connect(ratchet_dsn))
    control.kill("security incident")
    after_kill = PostgresRatchetStore(ratchet_dsn)
    assert after_kill.get("pg-runtime-agent", "write_local", "wf-runtime") == RatchetState()
    with psycopg.connect(ratchet_dsn) as conn:
        killed = conn.execute("SELECT killed, killed_reason FROM agent_control WHERE id").fetchone()
        events = conn.execute(
            "SELECT event_type FROM authz_ratchet_events "
            "WHERE actor = 'pg-runtime-agent' ORDER BY id"
        ).fetchall()
    assert killed == (True, "security incident")
    assert [row[0] for row in events] == ["clean", "incident"]
