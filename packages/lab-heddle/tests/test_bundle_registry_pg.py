"""Postgres-backed Bundle lifecycle registry (ADR-079 §2).

Runs the same state-machine matrix as ``test_agent_system_bundle_registry.py`` against
the ``PgBundleStore`` backend, plus a PG-only concurrency test proving the CAS advance
catches a stale ``from_state``. Skips cleanly when the ``lab`` Postgres is unreachable —
the same posture as ``test_labjobs_store.py``.

Every bundle uses a unique name (distinct digest); the fixture deletes ONLY the digests a
test registered (transitions cascade) — never a blanket wipe. The teardown connect uses the
owner DSN (the scoped runtime role has no DELETE).
"""

from __future__ import annotations

import contextlib
import uuid
from collections.abc import Iterator
from datetime import UTC, datetime
from typing import Any

import psycopg
import pytest
from lab.heddle.bundle import (
    AgentSystemBundle,
    BodyRef,
    Certificate,
    ContainerRef,
    ModelPolicy,
    RegistryError,
)
from lab.heddle.bundle._pg_store import PgBundleStore, ensure_schema
from lab.heddle.bundle.registry import BundleRegistry, pg_bundle_registry

_AT = datetime(2026, 7, 21, 12, 0, 0, tzinfo=UTC)


def _reachable(dsn: str) -> bool:
    try:
        with psycopg.connect(dsn, connect_timeout=2):
            return True
    except Exception:
        return False


def _resolve_dsn() -> str | None:
    from lab.core.settings import get_settings

    for dsn in (get_settings().pg_dsn, "postgresql:///lab", "host=127.0.0.1 dbname=lab user=m"):
        if dsn and _reachable(dsn):
            return dsn
    return None


def _uname() -> str:
    return f"pgtest-{uuid.uuid4().hex[:12]}"


def _bundle(name: str, **overrides: Any) -> AgentSystemBundle:
    fields: dict[str, Any] = {
        "name": name,
        "version": 1,
        "created_at": _AT,
        "body": BodyRef(name="coder"),
        "model": ModelPolicy(default="m"),
    }
    fields.update(overrides)
    return AgentSystemBundle.declare(**fields)


def _deployable_bundle(name: str, **overrides: Any) -> AgentSystemBundle:
    """A Bundle whose manifest clears every deployability blocker."""
    base: dict[str, Any] = {
        "certificate": Certificate(
            scoreboard_row="row-1",
            trust_level="verified",
            eval_suite="swe-bench-verified",
            verdict="deployable",
            real_drive="F-101",
        ),
        "container": ContainerRef(spec="conf/agents/coder.yaml", image_digest="sha256:" + "c" * 64),
    }
    base.update(overrides)
    return _bundle(name, **base)


class _Harness:
    """A PG-backed registry plus the set of digests to clean up in teardown."""

    def __init__(self, registry: BundleRegistry, tracked: set[str]) -> None:
        self.registry = registry
        self.tracked = tracked

    def track(self, bundle: AgentSystemBundle) -> AgentSystemBundle:
        self.tracked.add(bundle.address)
        return bundle


@pytest.fixture
def pg() -> Iterator[_Harness]:
    dsn = _resolve_dsn()
    if dsn is None:
        pytest.skip("lab Postgres not reachable; skipping PG bundle registry tests")
    ensure_schema()
    tracked: set[str] = set()
    yield _Harness(pg_bundle_registry(), tracked)
    if tracked:
        with contextlib.suppress(Exception), psycopg.connect(dsn, connect_timeout=5) as conn:
            conn.execute("DELETE FROM bundle_records WHERE digest = ANY(%s)", (list(tracked),))
            conn.commit()


# ── the state-machine matrix, against the PG backend ──────────────────────────
def test_register_is_idempotent(pg: _Harness) -> None:
    b = pg.track(_bundle(_uname()))
    first = pg.registry.register(b, at=_AT)
    second = pg.registry.register(b, at=_AT)
    assert first.state == "declared"
    assert first == second
    assert pg.registry.get(b.address) == first


def test_promote_unknown_digest_raises(pg: _Harness) -> None:
    with pytest.raises(RegistryError, match="not registered"):
        pg.registry.promote("sha256:" + "0" * 64, "certified")


def test_certify_requires_a_certificate(pg: _Harness) -> None:
    b = pg.track(_bundle(_uname()))  # uncertified
    pg.registry.register(b, at=_AT)
    with pytest.raises(RegistryError, match="no evaluation certificate"):
        pg.registry.promote(b.address, "certified", at=_AT)


def test_illegal_transition_is_refused(pg: _Harness) -> None:
    b = pg.track(_deployable_bundle(_uname()))
    pg.registry.register(b, at=_AT)
    with pytest.raises(RegistryError, match="illegal transition"):
        pg.registry.promote(b.address, "deployed", at=_AT)


def test_deploy_guard_enforces_deployability(pg: _Harness) -> None:
    b = pg.track(
        _bundle(
            _uname(),
            certificate=Certificate(
                scoreboard_row="r",
                trust_level="reliable",
                eval_suite="s",
                verdict="capable-but-not-deployable",
            ),
        )
    )
    pg.registry.register(b, at=_AT)
    pg.registry.promote(b.address, "certified", at=_AT)
    with pytest.raises(RegistryError, match="deployable-evidence bar not cleared"):
        pg.registry.promote(b.address, "deployed", at=_AT)


def test_full_lifecycle_declared_to_deployed(pg: _Harness) -> None:
    b = pg.track(_deployable_bundle(_uname()))
    pg.registry.register(b, at=_AT)
    pg.registry.promote(b.address, "certified", at=_AT, evidence="mlflow:abc")
    final = pg.registry.promote(b.address, "deployed", at=_AT, note="prod")

    assert final.state == "deployed"
    assert [t.to_state for t in final.history] == ["declared", "certified", "deployed"]
    # The deployed record's digest is exactly the certified/declared digest — gap #3 closed.
    assert final.digest == b.address
    # The recorded transition metadata round-trips through Postgres.
    assert final.history[1].evidence == "mlflow:abc"
    assert final.history[2].note == "prod"


def test_records_persist_across_registry_instances(pg: _Harness) -> None:
    b = pg.track(_deployable_bundle(_uname()))
    pg.registry.register(b, at=_AT)
    # A fresh registry over a fresh PgBundleStore sees the durable record.
    reloaded = BundleRegistry(store=PgBundleStore()).get(b.address)
    assert reloaded is not None
    assert reloaded.manifest == b
    assert reloaded.state == "declared"


def test_retire_is_always_reachable(pg: _Harness) -> None:
    b = pg.track(_bundle(_uname()))
    pg.registry.register(b, at=_AT)
    retired = pg.registry.promote(b.address, "retired", at=_AT)
    assert retired.state == "retired"
    with pytest.raises(RegistryError, match="illegal transition"):
        pg.registry.promote(b.address, "certified", at=_AT)


# ── PG-only: the CAS advance catches a stale from_state ────────────────────────
def test_cas_advance_catches_stale_from_state(pg: _Harness) -> None:
    """Two racing advances from the same read: the loser's stale from_state fails.

    ``promote`` reads the record, guards, then CAS-advances from the state it read.
    A concurrent advance moves the row first; the second UPDATE matches zero rows
    (state is no longer ``from_state``) → RegistryError, not a lost/duplicate write.
    """
    b = pg.track(_bundle(_uname()))
    store = PgBundleStore()
    store.insert_declared(pg.registry.register(b, at=_AT))
    from lab.heddle.bundle.registry import Transition

    t = Transition(to_state="certified", at=_AT)
    # First advance wins.
    store.advance(b.address, from_state="declared", to_state="certified", transition=t)
    # Second advance replays the *stale* from_state="declared" → CAS finds "certified".
    with pytest.raises(RegistryError, match="expected state 'declared'"):
        store.advance(b.address, from_state="declared", to_state="certified", transition=t)


# ── the generic deploy hook (file-backed; no PG required) ──────────────────────
def test_deploy_evaluator_hook_injects_blocker(tmp_path: Any) -> None:
    reg = BundleRegistry(root=tmp_path, deploy_evaluator=lambda _m: ["nope"])
    b = _deployable_bundle(_uname())  # would clear the manifest's own blockers
    reg.register(b, at=_AT)
    reg.promote(b.address, "certified", at=_AT)
    with pytest.raises(RegistryError, match="nope"):
        reg.promote(b.address, "deployed", at=_AT)


def test_deploy_evaluator_none_is_unchanged(tmp_path: Any) -> None:
    reg = BundleRegistry(root=tmp_path, deploy_evaluator=None)
    b = _deployable_bundle(_uname())
    reg.register(b, at=_AT)
    reg.promote(b.address, "certified", at=_AT)
    final = reg.promote(b.address, "deployed", at=_AT)
    assert final.state == "deployed"
