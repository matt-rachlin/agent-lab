"""labjobs v2 protocol: constants, ULID minting, status machine, URL resolution.

Pure-logic — no Postgres, no Valkey.
"""

from __future__ import annotations

import pytest

from lab.platform.labjobs import _protocol as P


def test_ulid_format() -> None:
    jid = P.new_job_id()
    assert len(jid) == 26
    assert all(c in P._CROCKFORD for c in jid)


def test_ulid_monotonic() -> None:
    # Successive ids must be strictly increasing (lexicographically time-ordered),
    # including same-millisecond mints via the monotonic-random rule.
    ids = [P.new_job_id() for _ in range(2000)]
    assert ids == sorted(ids)
    assert len(set(ids)) == len(ids)


def test_status_machine_legal() -> None:
    assert P.can_transition(P.STATUS_QUEUED, P.STATUS_RUNNING)
    assert P.can_transition(P.STATUS_STARTING, P.STATUS_RUNNING)
    assert P.can_transition(P.STATUS_RUNNING, P.STATUS_PAUSED)
    assert P.can_transition(P.STATUS_PAUSED, P.STATUS_RUNNING)
    assert P.can_transition(P.STATUS_RUNNING, P.STATUS_DONE)
    assert P.can_transition(P.STATUS_RUNNING, P.STATUS_FAILED)
    assert P.can_transition(P.STATUS_RUNNING, P.STATUS_TERMINATED)
    # Idempotent self-transition is always allowed.
    assert P.can_transition(P.STATUS_RUNNING, P.STATUS_RUNNING)


def test_status_machine_illegal() -> None:
    # No resurrection from a terminal state.
    for term in (P.STATUS_DONE, P.STATUS_FAILED, P.STATUS_TERMINATED):
        assert not P.can_transition(term, P.STATUS_RUNNING)
        assert not P.can_transition(term, P.STATUS_QUEUED)
    # `stale` is derived, never a stored status → never a legal target.
    assert not P.can_transition(P.STATUS_RUNNING, P.STATUS_STALE)
    # Can't skip straight back to queued.
    assert not P.can_transition(P.STATUS_RUNNING, P.STATUS_QUEUED)
    assert not P.can_transition(P.STATUS_DONE, P.STATUS_FAILED)


def test_terminal_set() -> None:
    assert frozenset({P.STATUS_DONE, P.STATUS_FAILED, P.STATUS_TERMINATED}) == P.TERMINAL_STATUSES
    for term in P.TERMINAL_STATUSES:
        assert P.LEGAL_TRANSITIONS[term] == frozenset()


def test_wire_keys_v1_compatible() -> None:
    # Heddle's LabjobsAdapter reads these unchanged — guard against drift.
    assert P.CHANNEL_EVENTS == "labjobs:events"
    assert P.KEY_JOBS_SET == "labjobs:jobs"
    assert P.KEY_JOB_HASH == "labjobs:job:{job_id}"
    assert P.KEY_BAR_HASH == "labjobs:bar:{job_id}:{bar_id}"
    assert P.CHANNEL_CONTROL == "labjobs:control:{job_id}"
    assert P.EVT_JOB_START == "job.start"
    # v2 additions are additive.
    assert P.EVT_JOB_UPDATE == "job.update"
    assert (P.CTRL_PAUSE, P.CTRL_RESUME, P.CTRL_TERMINATE) == ("pause", "resume", "terminate")


def test_redis_url_chain(monkeypatch: pytest.MonkeyPatch) -> None:
    for var in ("LABJOBS_REDIS_URL", "LAB_VALKEY_PASSWORD", "LAB_VALKEY_PASSWORD_FILE"):
        monkeypatch.delenv(var, raising=False)
    assert P.redis_url() == "redis://127.0.0.1:6379/0"
    monkeypatch.setenv("LABJOBS_REDIS_URL", "redis://x:1/0")
    assert P.redis_url() == "redis://x:1/0"


def test_redis_url_password_splice_when_credential_less(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LAB_VALKEY_PASSWORD", "s3cret")
    # Local host IS spliced too — host :6379 requires AUTH since the
    # 2026-07-11 lockdown (verifier Finding A killed the old exemption).
    monkeypatch.setenv("LABJOBS_REDIS_URL", "redis://127.0.0.1:6379/0")
    assert P.redis_url() == "redis://:s3cret@127.0.0.1:6379/0"
    # Non-local (lab-valkey bridge) gets the password.
    monkeypatch.setenv("LABJOBS_REDIS_URL", "redis://lab-valkey:6379/0")
    assert P.redis_url() == "redis://:s3cret@lab-valkey:6379/0"
    # An URL already carrying credentials is untouched.
    monkeypatch.setenv("LABJOBS_REDIS_URL", "redis://:other@127.0.0.1:6379/0")
    assert P.redis_url() == "redis://:other@127.0.0.1:6379/0"


def test_pg_dsn_chain(monkeypatch: pytest.MonkeyPatch) -> None:
    for var in ("LABJOBS_PG_DSN", "LAB_PG_DSN"):
        monkeypatch.delenv(var, raising=False)
    assert P.pg_dsn() == P._DEFAULT_PG_DSN
    monkeypatch.setenv("LAB_PG_DSN", "postgresql://z@/lab")
    assert P.pg_dsn() == "postgresql://z@/lab"
    monkeypatch.setenv("LABJOBS_PG_DSN", "postgresql://a@/lab")
    assert P.pg_dsn() == "postgresql://a@/lab"  # LABJOBS_ wins
