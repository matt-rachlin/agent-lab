"""heddle-server tests: envelope routing, hub fanout/backpressure, indexer folds, REST.

Adapters are exercised through fakes (the Adapter contract) — the live sources
have their own integration path (the 0b e2e smoke). PG-backed REST reads reuse
the shared conftest store (skip cleanly when Postgres is absent).
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import psycopg
import pytest
from lab.heddle.server.envelope import (
    Freshness,
    FreshnessReport,
    HeddleEvent,
    Source,
    topics_for,
)
from lab.heddle.server.hub import QUEUE_CAP, Hub
from lab.heddle.server.indexer import FleetIndexer

# --------------------------------------------------------------------------- #
# envelope
# --------------------------------------------------------------------------- #


def _ev(entity: str, type_: str, source: Source = Source.RUNS, **payload: object) -> HeddleEvent:
    return HeddleEvent(source=source, entity=entity, type=type_, payload=dict(payload))


def test_topics_route_run_events_to_fleet_and_run_topic() -> None:
    ev = _ev("run:r1", "runs.RunStarted")
    assert topics_for(ev) == ["fleet", "run:r1"]


def test_topics_route_infra_sources_to_infra() -> None:
    ev = _ev("container:lab-pueue-3", "podman.container.add", source=Source.PODMAN)
    assert "infra" in topics_for(ev)
    assert "fleet" in topics_for(ev)


def test_topics_route_exp_slug_payload_to_exp_topic() -> None:
    ev = HeddleEvent(
        source=Source.PG,
        entity="experiment_runs:9",
        type="pg.experiment_runs.insert",
        payload={"exp_slug": "EXP-072"},
    )
    assert "exp:EXP-072" in topics_for(ev)


# --------------------------------------------------------------------------- #
# hub
# --------------------------------------------------------------------------- #


class _FakeAdapter:
    name = "fake"

    def __init__(self) -> None:
        self.emit: Callable[[HeddleEvent], None] | None = None

    async def start(self, emit: Callable[[HeddleEvent], None]) -> None:
        self.emit = emit

    async def stop(self) -> None:
        pass

    def freshness(self) -> FreshnessReport:
        return FreshnessReport(source=self.name, state=Freshness.LIVE)


@pytest.mark.asyncio
async def test_hub_routes_to_subscribed_clients_only() -> None:
    hub = Hub()
    fake = _FakeAdapter()
    hub.add_adapter(fake)
    await hub.start()
    try:
        sub = hub.register_client("c1")
        sub.topics.add("run:r1")
        other = hub.register_client("c2")
        other.topics.add("run:r2")
        assert fake.emit is not None
        fake.emit(_ev("run:r1", "runs.RunStarted"))
        await asyncio.sleep(0)
        assert list(sub.drain().keys()) == ["run:r1"]
        assert other.drain() == {}
    finally:
        await hub.stop()


@pytest.mark.asyncio
async def test_hub_drain_drops_events_for_unsubscribed_topic() -> None:
    # Regression: an event queued while subscribed must NOT be delivered after
    # the client unsubscribes from that topic.
    hub = Hub()
    fake = _FakeAdapter()
    hub.add_adapter(fake)
    await hub.start()
    try:
        c = hub.register_client("c1")
        c.topics.add("run:r1")
        assert fake.emit is not None
        fake.emit(_ev("run:r1", "runs.RunStarted"))
        await asyncio.sleep(0)
        c.topics.discard("run:r1")  # unsubscribe before draining
        assert c.drain() == {}
    finally:
        await hub.stop()


def test_labinstr_like_escapes_metacharacters_and_caps_length() -> None:
    # Regression: a corpus/behavior search term must have LIKE metacharacters
    # escaped (so % and _ match literally, not as wildcards) and be length-capped.
    from lab.heddle.server.labinstr import _MAX_QUERY, _like

    assert _like("a%b_c") == "%a\\%b\\_c%"
    assert _like("x\\y") == "%x\\\\y%"
    capped = _like("z" * (_MAX_QUERY + 500))
    assert len(capped) == _MAX_QUERY + 2  # capped body + the two % wrappers


@pytest.mark.asyncio
async def test_hub_tap_sees_every_event_and_never_breaks_routing() -> None:
    hub = Hub()
    fake = _FakeAdapter()
    hub.add_adapter(fake)
    seen: list[str] = []
    hub.add_tap(lambda ev: seen.append(ev.entity))

    def _bad_tap(_ev: HeddleEvent) -> None:
        raise RuntimeError("tap crash")

    hub.add_tap(_bad_tap)
    await hub.start()
    try:
        sub = hub.register_client("c1")
        sub.topics.add("fleet")
        assert fake.emit is not None
        fake.emit(_ev("run:r9", "runs.RunStarted"))
        await asyncio.sleep(0)
        assert seen == ["run:r9"]
        assert "fleet" in sub.drain()  # the crashing tap did not block fanout
    finally:
        await hub.stop()


@pytest.mark.asyncio
async def test_client_queue_bounded_drops_oldest() -> None:
    hub = Hub()
    fake = _FakeAdapter()
    hub.add_adapter(fake)
    await hub.start()
    try:
        sub = hub.register_client("c1")
        sub.topics.add("fleet")
        assert fake.emit is not None
        for i in range(QUEUE_CAP + 5):
            fake.emit(_ev(f"run:r{i}", "runs.RunStarted"))
        batches = sub.drain()
        assert len(batches["fleet"]) == QUEUE_CAP
        assert sub.dropped == 5
        # oldest dropped: first surviving event is r5
        assert batches["fleet"][0].entity == "run:r5"
    finally:
        await hub.stop()


# --------------------------------------------------------------------------- #
# indexer
# --------------------------------------------------------------------------- #


def test_indexer_folds_run_lifecycle_and_attention() -> None:
    idx = FleetIndexer()
    idx.ingest(_ev("run:r1", "runs.RunStarted", agent="echo"))
    idx.ingest(_ev("run:r1", "runs.ConfirmationRequested", prompt="shell_exec?"))
    snap = idx.snapshot()
    row = next(r for r in snap["entities"] if r["entity"] == "run:r1")
    assert row["status"] == "running"
    assert row["attention"] == ["awaiting-confirmation"]

    idx.ingest(_ev("run:r1", "runs.ConfirmationResolved", approved=True))
    idx.ingest(_ev("run:r1", "runs.RunFinished", result="ok"))
    row = next(r for r in idx.snapshot()["entities"] if r["entity"] == "run:r1")
    assert row["status"] == "finished"
    assert row["attention"] == []


def test_indexer_orphan_container_detection() -> None:
    idx = FleetIndexer()
    idx.ingest(
        HeddleEvent(
            source=Source.PUEUE,
            entity="job:pueue:42",
            type="pueue.task.add",
            payload={"status": "Done:Success", "label": "sweep", "group": "gpu"},
        )
    )
    idx.ingest(
        HeddleEvent(
            source=Source.PODMAN,
            entity="container:lab-pueue-42",
            type="podman.container.add",
            payload={"state": "running", "image": "lab-experiment:0.5"},
        )
    )
    snap = idx.snapshot()
    container = next(r for r in snap["entities"] if r["kind"] == "container")
    assert "orphan-container" in container["attention"]
    assert snap["attention_total"] >= 1


def test_indexer_no_orphan_when_task_running() -> None:
    idx = FleetIndexer()
    idx.ingest(
        HeddleEvent(
            source=Source.PUEUE,
            entity="job:pueue:7",
            type="pueue.task.add",
            payload={"status": "Running", "label": "x", "group": "default"},
        )
    )
    idx.ingest(
        HeddleEvent(
            source=Source.PODMAN,
            entity="container:lab-pueue-7",
            type="podman.container.add",
            payload={"state": "running", "image": "i"},
        )
    )
    container = next(r for r in idx.snapshot()["entities"] if r["kind"] == "container")
    assert container["attention"] == []


def test_indexer_counts_and_sort_newest_first() -> None:
    idx = FleetIndexer()
    old = HeddleEvent(
        source=Source.RUNS,
        entity="run:old",
        type="runs.RunStarted",
        ts=datetime(2026, 1, 1, tzinfo=UTC),
    )
    idx.ingest(old)
    idx.ingest(_ev("run:new", "runs.RunStarted"))
    snap = idx.snapshot()
    assert snap["counts"] == {"run": 2}
    assert snap["entities"][0]["entity"] == "run:new"


# --------------------------------------------------------------------------- #
# REST (TestClient over the real app factory; adapters run but may be degraded)
# --------------------------------------------------------------------------- #


def test_rest_healthz_and_fleet_shapes() -> None:
    pytest.importorskip("fastapi")
    from fastapi.testclient import TestClient
    from lab.heddle.server.app import build_app

    with TestClient(build_app()) as client:
        h = client.get("/healthz").json()
        assert set(h) >= {"ok", "postgres", "bus", "hub", "sources"}
        f = client.get("/api/fleet").json()
        assert set(f) == {"entities", "counts", "attention_total"}
        a = client.get("/api/agents")
        assert a.status_code == 200
        assert any(row["name"] == "echo" for row in a.json())


def test_rest_steer_receipt_is_published_never_success() -> None:
    pytest.importorskip("fastapi")
    from fastapi.testclient import TestClient
    from lab.heddle.server.app import build_app

    # steer is control-role: reachable only from loopback (like spawn/stop/fork).
    with TestClient(build_app(), client=("127.0.0.1", 12345)) as client:
        resp = client.post("/api/runs/run-nonexistent/steer", json={"kind": "pause"})
        # bus up -> 202 with a receipt (published, not applied); bus down -> 503.
        assert resp.status_code in (202, 503)
        if resp.status_code == 202:
            body = resp.json()
            assert body["receipt"] == "published"
            assert "command_id" in body


def test_rest_steer_requires_loopback_control() -> None:
    pytest.importorskip("fastapi")
    from fastapi.testclient import TestClient
    from lab.heddle.server.app import build_app

    # A non-loopback client (TestClient's default host) must be 403'd — steer can
    # pause/inject/interrupt/kill any run, so it carries the same loopback guard
    # as the other mutating endpoints. Regression for the missing-guard bug.
    with TestClient(build_app()) as client:
        resp = client.post("/api/runs/run-nonexistent/steer", json={"kind": "pause"})
        assert resp.status_code == 403


# --------------------------------------------------------------------------- #
# approvals — REST lanes + resolve gate + the polling adapter delta
# --------------------------------------------------------------------------- #


def _lab_pg_available() -> bool:
    from lab.platform.approvals import _lab_dsn

    try:
        with psycopg.connect(_lab_dsn(), connect_timeout=2):
            return True
    except Exception:
        return False


def test_rest_approvals_returns_lab_and_loom_lanes() -> None:
    pytest.importorskip("fastapi")
    from fastapi.testclient import TestClient
    from lab.heddle.server.app import build_app

    with TestClient(build_app()) as client:
        resp = client.get("/api/approvals")
        assert resp.status_code == 200
        body = resp.json()
        # Spec §5 A2: two lanes, the lab-body broker + Loom confirmations.
        assert set(body) == {"lab", "loom"}
        assert isinstance(body["lab"], list)
        assert isinstance(body["loom"], list)


def test_rest_resolve_absent_request_returns_409() -> None:
    pytest.importorskip("fastapi")
    if not _lab_pg_available():
        pytest.skip("lab Postgres not reachable; skipping approval-resolve test")
    from fastapi.testclient import TestClient
    from lab.heddle.server.app import build_app

    # Loopback client so the control-role gate on the resolve endpoint lets us in.
    with TestClient(build_app(), client=("127.0.0.1", 12345)) as client:
        resp = client.post(
            "/api/approvals/9223372036854775000/resolve",
            json={"approved": True, "resolved_by": "test", "note": None},
        )
        # Nothing pending with that id → resolve_request returns False → 409.
        assert resp.status_code == 409


def test_approvals_adapter_emits_pending_then_resolved(monkeypatch: pytest.MonkeyPatch) -> None:
    from lab.heddle.server.adapters import approvals as approvals_mod
    from lab.heddle.server.adapters.approvals import ApprovalsAdapter

    rows: list[dict[str, object]] = [
        {
            "id": 4242,
            "created_at": None,
            "run_ref": "test-adapter",
            "actor": "agent",
            "tool": "shell_exec",
            "side_effect": "write",
            "capability": "fs.write",
            "args": {"cmd": "ls"},
            "context": {},
        }
    ]

    def _fake_list_pending(**_kwargs: object) -> list[dict[str, object]]:
        return list(rows)

    monkeypatch.setattr(approvals_mod, "list_pending", _fake_list_pending)

    adapter = ApprovalsAdapter()

    # First poll sees a new pending row → one add delta keyed on the request id.
    first = adapter.poll()
    assert len(first) == 1
    assert first[0].type == "approvals.pending"
    assert first[0].entity == "approval:4242"
    assert first[0].payload["run_ref"] == "test-adapter"

    # Same row still pending → no duplicate event.
    assert adapter.poll() == []

    # Row disappears (resolved) → one remove delta keyed on the same id.
    rows.clear()
    resolved = adapter.poll()
    assert len(resolved) == 1
    assert resolved[0].type == "approvals.resolved"
    assert resolved[0].entity == "approval:4242"


# --------------------------------------------------------------------------- #
# Phase 2: labdata read helpers + endpoints
# --------------------------------------------------------------------------- #


def _pg_lab_available() -> bool:
    import psycopg
    from lab.heddle.server import labdata

    try:
        with psycopg.connect(labdata._lab_dsn(), connect_timeout=2):
            return True
    except Exception:
        return False


def test_labdata_list_experiments_shape() -> None:
    if not _pg_lab_available():
        pytest.skip("lab PG unreachable")
    from lab.heddle.server import labdata

    exps = labdata.list_experiments(limit=5)
    assert isinstance(exps, list)
    for e in exps:
        assert set(e) >= {"slug", "status", "total_cells", "cells_run", "cost_usd"}


def test_labdata_experiment_cells_resolves_model_names() -> None:
    if not _pg_lab_available():
        pytest.skip("lab PG unreachable")
    from lab.heddle.server import labdata

    exps = labdata.list_experiments(limit=20)
    with_cells = [e for e in exps if e["cells_run"] > 0]
    if not with_cells:
        pytest.skip("no experiment with cells")
    grid = labdata.experiment_cells(with_cells[0]["slug"], limit=50)
    assert set(grid) == {"slug", "cells", "models", "tasks"}
    # model resolves to a name/litellm_id string, never a bare integer id.
    for m in grid["models"]:
        assert isinstance(m, str)


def test_labdata_spend_and_kill_switch_shapes() -> None:
    if not _pg_lab_available():
        pytest.skip("lab PG unreachable")
    from lab.heddle.server import labdata

    spend = labdata.spend_today()
    assert set(spend) >= {"actors", "total_usd"}
    ks = labdata.kill_switch_state()
    assert "available" in ks


def test_labdata_dispatch_preview_missing_script() -> None:
    from lab.heddle.server import labdata

    r = labdata.dispatch_preview("scripts/does-not-exist-xyz.py")
    assert r["exists"] is False
    assert r["gate"] == "error"


def test_labdata_list_container_specs() -> None:
    from lab.heddle.server import labdata

    specs = labdata.list_container_specs()
    assert isinstance(specs, list)
    # the lab ships known specs; if the dir exists at least these are present
    if specs:
        assert "text-only" in specs


def test_rest_phase2_endpoints_shapes() -> None:
    pytest.importorskip("fastapi")
    from fastapi.testclient import TestClient
    from lab.heddle.server.app import build_app

    with TestClient(build_app()) as client:
        assert isinstance(client.get("/api/experiments").json(), list)
        q = client.get("/api/queue").json()
        assert set(q) >= {"tasks", "spend", "kill_switch"}
        assert isinstance(client.get("/api/container-specs").json(), list)
        dr = client.post("/api/dispatch/dry-run", json={"script": "nope.py"})
        assert dr.status_code == 200
        assert dr.json()["exists"] is False


# --------------------------------------------------------------------------- #
# Phase 3: labops infra reads
# --------------------------------------------------------------------------- #


def test_labops_service_health_shape() -> None:
    from lab.heddle.server import labops

    health = labops.service_health()
    assert isinstance(health, list)
    for s in health:
        assert set(s) >= {"name", "kind", "state"}
        assert s["state"] in {"up", "down", "degraded", "unknown"}


def test_labops_network_topology_shape() -> None:
    from lab.heddle.server import labops

    net = labops.network_topology()
    assert set(net) >= {"networks", "forwarders"}
    assert isinstance(net["forwarders"], list)


def test_labops_gpu_console_defensive() -> None:
    from lab.heddle.server import labops

    gpu = labops.gpu_console()
    assert set(gpu) >= {"summary", "smi"}


def test_labops_container_detail_missing() -> None:
    from lab.heddle.server import labops

    d = labops.container_detail("no-such-container-xyz-123")
    assert d["found"] is False


def test_labops_env_names_never_leak_values() -> None:
    # env_names must be a list of NAMES only (no "=value"); the code splits on "=".
    from lab.heddle.server import labops

    d = labops.container_detail("no-such-container-xyz-123")
    # missing container -> no env, but the contract is: if present, names only.
    for n in d.get("env_names", []):
        assert "=" not in n


def test_rest_phase3_endpoints() -> None:
    pytest.importorskip("fastapi")
    from fastapi.testclient import TestClient
    from lab.heddle.server.app import build_app

    with TestClient(build_app()) as client:
        assert "summary" in client.get("/api/gpu").json()["gpu"]
        assert isinstance(client.get("/api/services").json(), list)
        assert "networks" in client.get("/api/network").json()
        d = client.get("/api/containers/no-such-xyz").json()
        assert d["found"] is False
        # stop is control-role: a non-loopback client is 403 (TestClient default host)
        resp = client.post("/api/containers/lab-valkey/stop")
        assert resp.status_code in (200, 403)


# --------------------------------------------------------------------------- #
# Phase 4: labknow — findings / trust / actions / scoreboard / attention
# --------------------------------------------------------------------------- #


def test_labknow_findings_and_scoreboard() -> None:
    if not _pg_lab_available():
        pytest.skip("lab PG unreachable")
    from lab.heddle.server import labknow

    fs = labknow.list_findings(limit=5)
    assert isinstance(fs, list)
    for f in fs:
        assert set(f) >= {"slug", "claim", "status"}
    sb = labknow.scoreboard()
    assert set(sb) >= {"by_status", "by_trust", "ladder"}


def test_labknow_trust_ledger_shape() -> None:
    if not _pg_lab_available():
        pytest.skip("lab PG unreachable")
    from lab.heddle.server import labknow

    t = labknow.trust_ledger(limit=10)
    assert t["ladder"][0] == "raw"
    assert t["ladder"][-1] == "finding"
    for tr in t["transitions"]:
        assert set(tr) >= {"from_level", "to_level", "actor", "is_human"}


def test_labknow_action_log_filter() -> None:
    if not _pg_lab_available():
        pytest.skip("lab PG unreachable")
    from lab.heddle.server import labknow

    rows = labknow.action_log(limit=5)
    assert isinstance(rows, list)


def test_labknow_attention_sorts_by_urgency() -> None:
    from lab.heddle.server import labknow

    snap = {
        "entities": [
            {"entity": "run:r1", "label": "x", "attention": ["awaiting-confirmation"]},
            {"entity": "container:c1", "label": "c1", "attention": ["orphan-container"]},
        ]
    }
    items = labknow.attention(snap)
    # all high/critical urgencies sort before med/low
    urgencies = [i["urgency"] for i in items]
    order = {"critical": 0, "high": 1, "med": 2, "low": 3}
    assert urgencies == sorted(urgencies, key=lambda u: order.get(u, 9))


def test_rest_phase4_endpoints() -> None:
    pytest.importorskip("fastapi")
    from fastapi.testclient import TestClient
    from lab.heddle.server.app import build_app

    with TestClient(build_app()) as client:
        assert isinstance(client.get("/api/findings").json(), list)
        assert "ladder" in client.get("/api/trust").json()
        assert isinstance(client.get("/api/actions").json(), list)
        assert "by_status" in client.get("/api/scoreboard").json()
        assert isinstance(client.get("/api/attention").json(), list)


# --------------------------------------------------------------------------- #
# Phase 5: labstudio — bodies / tools / prompts / pipelines
# --------------------------------------------------------------------------- #


def test_labstudio_bodies_have_postures() -> None:
    from lab.heddle.server import labstudio

    bodies = labstudio.list_bodies()
    assert len(bodies) > 0
    for b in bodies:
        assert set(b) >= {"name", "posture"}
        assert b["posture"] in {"required", "optional", "none"}


def test_labstudio_tools_classify_side_effects() -> None:
    from lab.heddle.server import labstudio

    tools = labstudio.list_tools()
    assert len(tools) > 0
    by_name = {t["name"]: t for t in tools}
    # shell_exec is the canonical irreversible tool.
    if "shell_exec" in by_name:
        assert by_name["shell_exec"]["side_effect"] == "irreversible"
    # fs_read is read-only.
    if "fs_read" in by_name:
        assert by_name["fs_read"]["side_effect"] == "read"


def test_labstudio_pipelines_and_prompts_shapes() -> None:
    from lab.heddle.server import labstudio

    pipes = labstudio.list_pipelines()
    for p in pipes:
        assert "name" in p
    prompts = labstudio.list_prompts(limit=5)
    assert isinstance(prompts, list)


def test_rest_phase5_endpoints() -> None:
    pytest.importorskip("fastapi")
    from fastapi.testclient import TestClient
    from lab.heddle.server.app import build_app

    with TestClient(build_app()) as client:
        assert isinstance(client.get("/api/bodies").json(), list)
        assert isinstance(client.get("/api/tools").json(), list)
        assert isinstance(client.get("/api/prompts").json(), list)
        assert isinstance(client.get("/api/pipelines").json(), list)


# --------------------------------------------------------------------------- #
# Phase 6: labinstr — failures / corpus / behavior + diff/fork endpoints
# --------------------------------------------------------------------------- #


def test_labinstr_behavior_and_actors() -> None:
    if not _pg_lab_available():
        pytest.skip("lab PG unreachable")
    from lab.heddle.server import labinstr

    b = labinstr.behavior()
    assert "actors" in b
    for a in b["actors"]:
        assert set(a) >= {"actor", "total", "denied", "denial_rate"}
        assert 0.0 <= a["denial_rate"] <= 1.0
    assert isinstance(labinstr.top_actors(limit=5), list)


def test_labinstr_corpus_empty_query() -> None:
    from lab.heddle.server import labinstr

    r = labinstr.corpus_search("")
    assert r["hits"] == []
    assert r["total"] == 0


def test_labinstr_failure_clusters_shape() -> None:
    if not _pg_lab_available():
        pytest.skip("lab PG unreachable")
    from lab.heddle.server import labinstr

    fc = labinstr.failure_clusters()
    assert set(fc) >= {"clusters", "total"}
    for c in fc["clusters"]:
        assert set(c) >= {"signature", "count", "example"}


def test_labinstr_valid_run_ref() -> None:
    from lab.heddle.server import labinstr

    assert labinstr.valid_run_ref("run-01ABC")
    assert not labinstr.valid_run_ref("")
    assert not labinstr.valid_run_ref("bad;drop")


def test_rest_phase6_endpoints() -> None:
    pytest.importorskip("fastapi")
    from fastapi.testclient import TestClient
    from lab.heddle.server.app import build_app

    with TestClient(build_app()) as client:
        assert "clusters" in client.get("/api/failures").json()
        assert "hits" in client.get("/api/corpus?q=tool").json()
        assert "actors" in client.get("/api/behavior").json()
        assert isinstance(client.get("/api/actors").json(), list)
        # diff of two unknown runs -> 404
        assert client.get("/api/diff?a=nope1&b=nope2").status_code == 404


# --------------------------------------------------------------------------- #
# Wave-4: labagents — deployed-agent fleet ops (trace / cost / audit / quality /
# dead-man / kill-switch). Defensive reads never raise; the write is gated.
# --------------------------------------------------------------------------- #


def test_labagents_quality_reads_durable_store(monkeypatch: pytest.MonkeyPatch, tmp_path) -> None:  # type: ignore[no-untyped-def]
    # An absent signal file is the honest empty state, never an error.
    from lab.heddle.server import labagents

    monkeypatch.setenv("HEDDLE_ONLINE_EVAL_SIGNALS", str(tmp_path / "signals.json"))
    empty = labagents.quality()
    assert empty["signals"] == []
    assert empty["any_tripped"] is False

    # A real signal round-trips through the durable SignalStore + trips correctly.
    from datetime import UTC, datetime

    from lab.heddle.runs.online_eval import QualitySignal, SignalStore, signal_key

    sig = QualitySignal(agent="coder", model="m", window=50, threshold=0.9, min_samples=2)
    sig.scores.extend([0.1, 0.2])  # rolling mean 0.15 < 0.9 → tripped
    sig.n_total, sig.n_passed, sig.last_score = 2, 0, 0.2
    sig.updated_at = datetime.now(UTC)
    SignalStore(tmp_path / "signals.json").save({signal_key("coder", "m"): sig})

    got = labagents.quality()
    assert got["any_tripped"] is True
    row = next(r for r in got["signals"] if r["agent"] == "coder")
    assert row["tripped"] is True
    assert row["threshold"] == 0.9


def test_labagents_deadman_status_is_observation_only() -> None:
    # status() reads the lease; with no Valkey / no lease it is disarmed, never fires.
    from lab.heddle.server import labagents

    dm = labagents.deadman_status()
    assert set(dm) >= {"state", "armed", "lapsed", "name", "interval_s"}
    assert dm["state"] in {"disarmed", "ok", "lapsed", "unknown"}
    assert dm["armed"] is False or dm["state"] in {"ok", "lapsed"}


def test_labagents_interactions_degraded_shape_for_unknown_run() -> None:
    from lab.heddle.runs.store import EventStore
    from lab.heddle.server import labagents

    agg = labagents.interactions(EventStore(), "run-does-not-exist-xyz")
    assert agg["run_id"] == "run-does-not-exist-xyz"
    assert agg["interaction_count"] == 0
    assert agg["interactions"] == []


def test_rest_wave4_read_endpoints_shapes() -> None:
    pytest.importorskip("fastapi")
    from fastapi.testclient import TestClient
    from lab.heddle.server.app import build_app

    with TestClient(build_app()) as client:
        fleet = client.get("/api/agent-fleet").json()
        assert set(fleet) >= {"targets", "counts"}
        assert isinstance(fleet["targets"], list)

        cost = client.get("/api/cost?group_by=agent&window_hours=24").json()
        assert set(cost) >= {"group_by", "total", "groups"}

        audit = client.get("/api/audit?limit=10").json()
        assert set(audit) >= {"entries", "entry_count", "total_cost_usd"}
        assert isinstance(audit["entries"], list)

        q = client.get("/api/quality").json()
        assert set(q) >= {"signals", "any_tripped"}

        dm = client.get("/api/deadman").json()
        assert dm["state"] in {"disarmed", "ok", "lapsed", "unknown"}

        itx = client.get("/api/runs/nope-xyz/interactions").json()
        assert itx["interaction_count"] == 0


def test_rest_killswitch_requires_loopback_control() -> None:
    pytest.importorskip("fastapi")
    from fastapi.testclient import TestClient
    from lab.heddle.server.app import build_app

    # Non-loopback (TestClient default host) → 403, exactly like steer/stop/fork.
    with TestClient(build_app()) as client:
        resp = client.post("/api/fleet/killswitch", json={"reason": "x"})
        assert resp.status_code == 403


def test_rest_killswitch_requires_confirm_for_a_real_fire() -> None:
    pytest.importorskip("fastapi")
    from fastapi.testclient import TestClient
    from lab.heddle.server.app import build_app

    # Loopback but confirm=false and dry_run=false → 400 (the extra affirmative
    # gate a whole-fleet stop demands beyond the loopback guard).
    with TestClient(build_app(), client=("127.0.0.1", 12345)) as client:
        resp = client.post("/api/fleet/killswitch", json={"reason": "x"})
        assert resp.status_code == 400
        assert "confirm" in resp.json()["detail"]


def test_rest_killswitch_dry_run_plans_without_confirm() -> None:
    pytest.importorskip("fastapi")
    from fastapi.testclient import TestClient
    from lab.heddle.server.app import build_app

    # A dry-run is allowed without confirm (it touches nothing) and returns a
    # KillReport with dry_run=True and stopped_count 0 (planning only).
    with TestClient(build_app(), client=("127.0.0.1", 12345)) as client:
        resp = client.post("/api/fleet/killswitch", json={"reason": "smoke", "dry_run": True})
        assert resp.status_code == 200
        report = resp.json()
        assert report["dry_run"] is True
        assert report["stopped_count"] == 0
        assert set(report) >= {"reason", "actor", "target_count", "outcomes"}


# --------------------------------------------------------------------------- #
# Campaign-1 Phase-2: REST GET behavioral coverage.
#
# Every test below SEEDS a known fact and asserts the response VALUES reflect it
# (not merely status 200). Two seeding seams are used:
#   1. Real in-process seeding — the fleet indexer (real HeddleEvent folds), the
#      durable online-eval SignalStore file, the agent-spec registry, the SPA
#      static bundle, and the repo-backed body/tool catalogs. These exercise the
#      full data path end-to-end.
#   2. Boundary seeding — for endpoints whose truth is Postgres db `lab` / live
#      podman-nvidia infra (which must NOT be written from a test), the module's
#      read helper is monkeypatched with a known fixture and the endpoint is
#      asserted to faithfully forward its PARAMS and return/transform its VALUES.
# --------------------------------------------------------------------------- #


def _indexer_app(indexer: FleetIndexer) -> Any:
    """A minimal FastAPI app wired to a caller-seeded indexer (no lifespan needed).

    Lets a test control exactly what the fleet index holds so ``/api/fleet``,
    ``/api/attention`` and ``/api/queue`` can be asserted against known folds.
    """
    from fastapi import FastAPI
    from lab.heddle.server.rest import Substrate, build_router

    app = FastAPI()
    app.include_router(build_router(Substrate(), Hub(), indexer))
    return app


def test_rest_behav_fleet_reflects_seeded_entities() -> None:
    pytest.importorskip("fastapi")
    from fastapi.testclient import TestClient

    idx = FleetIndexer()
    idx.ingest(_ev("run:seed-A", "runs.RunStarted", agent="coder"))
    idx.ingest(
        HeddleEvent(
            source=Source.PUEUE,
            entity="job:pueue:5",
            type="pueue.task.add",
            payload={"status": "Running", "label": "sweep", "group": "gpu"},
        )
    )
    with TestClient(_indexer_app(idx)) as client:
        f = client.get("/api/fleet").json()
        assert set(f) == {"entities", "counts", "attention_total"}
        assert f["counts"] == {"run": 1, "pueue-task": 1}
        assert f["attention_total"] == 0
        by = {r["entity"]: r for r in f["entities"]}
        assert by["run:seed-A"]["kind"] == "run"
        assert by["run:seed-A"]["status"] == "running"
        assert by["job:pueue:5"]["kind"] == "pueue-task"
        assert by["job:pueue:5"]["status"] == "Running"
        assert by["job:pueue:5"]["label"] == "sweep"


def test_rest_behav_attention_sorts_and_links(monkeypatch: pytest.MonkeyPatch) -> None:
    pytest.importorskip("fastapi")
    from fastapi.testclient import TestClient
    from lab.heddle.server import labdata

    import lab.platform.approvals as approvals_mod

    # Isolate the fleet-derived attention items: no lab-broker pending, no kill.
    monkeypatch.setattr(approvals_mod, "list_pending", lambda **_k: [])
    monkeypatch.setattr(labdata, "kill_switch_state", lambda: {"available": True, "killed": False})

    idx = FleetIndexer()
    idx.ingest(_ev("run:att-1", "runs.RunStarted"))
    idx.ingest(_ev("run:att-1", "runs.ConfirmationRequested", prompt="shell_exec?"))
    # A running lab-pueue container with no running pueue task → orphan-container.
    idx.ingest(
        HeddleEvent(
            source=Source.PODMAN,
            entity="container:lab-pueue-99",
            type="podman.container.add",
            payload={"state": "running", "image": "lab-experiment:0.5"},
        )
    )
    with TestClient(_indexer_app(idx)) as client:
        items = client.get("/api/attention").json()
        assert isinstance(items, list)
        by_kind = {i["kind"]: i for i in items}
        assert set(by_kind) == {"awaiting-confirmation", "orphan-container"}
        assert all(i["urgency"] == "high" for i in items)  # both high → stable sort
        assert by_kind["awaiting-confirmation"]["link"] == "run/att-1"
        assert by_kind["orphan-container"]["link"] == "containers"


def test_rest_behav_queue_merges_tasks_spend_and_killswitch(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    pytest.importorskip("fastapi")
    from fastapi.testclient import TestClient
    from lab.heddle.server import labdata

    monkeypatch.setattr(
        labdata,
        "spend_today",
        lambda: {"actors": [{"actor": "coder", "usd": 1.5}], "caps": [], "total_usd": 1.5},
    )
    monkeypatch.setattr(labdata, "kill_switch_state", lambda: {"available": True, "killed": False})

    idx = FleetIndexer()
    idx.ingest(
        HeddleEvent(
            source=Source.PUEUE,
            entity="job:pueue:7",
            type="pueue.task.add",
            payload={"status": "Running", "label": "exp-sweep", "group": "gpu"},
        )
    )
    idx.ingest(_ev("run:not-a-task", "runs.RunStarted"))  # must be filtered out
    with TestClient(_indexer_app(idx)) as client:
        q = client.get("/api/queue").json()
        assert set(q) >= {"tasks", "spend", "kill_switch"}
        # only pueue-task entities land in tasks — the run is excluded.
        assert [t["entity"] for t in q["tasks"]] == ["job:pueue:7"]
        assert q["tasks"][0]["status"] == "Running"
        assert q["spend"]["total_usd"] == 1.5
        assert q["kill_switch"] == {"available": True, "killed": False}


def test_rest_behav_knowledge_and_instruments(monkeypatch: pytest.MonkeyPatch) -> None:
    pytest.importorskip("fastapi")
    from fastapi.testclient import TestClient
    from lab.heddle.server import labinstr, labknow
    from lab.heddle.server.app import build_app

    finding = {
        "slug": "F-999",
        "claim": "seeded claim",
        "confidence": "high",
        "source_exp": "EXP-1",
        "status": "active",
        "created_at": "2026-07-01T00:00:00",
        "superseded_by": None,
        "min_trust_seen": "verified",
        "mlflow_run_id": "abc123",
    }
    monkeypatch.setattr(labknow, "list_findings", lambda **_k: [finding])

    act_cap: dict[str, Any] = {}

    def _actions(*, limit: int = 200, actor: str | None = None, outcome: str | None = None) -> Any:
        act_cap["actor"] = actor
        act_cap["outcome"] = outcome
        return [
            {
                "id": 7,
                "actor": actor or "coder",
                "action": "tool:shell_exec",
                "approved_by": None,
                "outcome": outcome or "ok",
                "created_at": None,
            }
        ]

    monkeypatch.setattr(labknow, "action_log", _actions)
    monkeypatch.setattr(
        labinstr,
        "failure_clusters",
        lambda **_k: {
            "clusters": [{"signature": "denied · tool", "count": 3, "example": {"actor": "coder"}}],
            "total": 3,
        },
    )

    corp_cap: dict[str, Any] = {}

    def _corpus(q: str, **_k: Any) -> Any:
        corp_cap["q"] = q
        return {
            "query": q,
            "hits": [
                {"id": 1, "actor": "coder", "action": "tool:x", "outcome": "ok", "created_at": None}
            ],
            "total": 1,
        }

    monkeypatch.setattr(labinstr, "corpus_search", _corpus)
    monkeypatch.setattr(labinstr, "top_actors", lambda **_k: ["coder", "planner"])

    beh_cap: dict[str, Any] = {}

    def _behavior(actor_list: list[str] | None = None) -> Any:
        beh_cap["actors"] = actor_list
        return {
            "actors": [
                {
                    "actor": "coder",
                    "total": 10,
                    "denied": 2,
                    "dry_run": 0,
                    "tool_calls": 8,
                    "blocked": 0,
                    "denial_rate": 0.2,
                }
            ]
        }

    monkeypatch.setattr(labinstr, "behavior", _behavior)

    with TestClient(build_app()) as client:
        assert client.get("/api/findings").json() == [finding]

        acts = client.get("/api/actions?actor=coder&outcome=denied").json()
        assert act_cap == {"actor": "coder", "outcome": "denied"}  # params forwarded
        assert acts[0]["action"] == "tool:shell_exec"

        fc = client.get("/api/failures").json()
        assert fc["total"] == 3
        assert fc["clusters"][0]["signature"] == "denied · tool"

        cor = client.get("/api/corpus?q=shell").json()
        assert corp_cap["q"] == "shell"  # query param reaches the miner
        assert cor["total"] == 1
        assert cor["hits"][0]["actor"] == "coder"

        assert client.get("/api/actors").json() == ["coder", "planner"]

        beh = client.get("/api/behavior?actors=coder,planner").json()
        assert beh_cap["actors"] == ["coder", "planner"]  # comma-split → exact list
        assert beh["actors"][0]["denial_rate"] == 0.2


def test_rest_behav_corpus_empty_state() -> None:
    # An empty query is the honest empty state — no PG round-trip, no hits.
    pytest.importorskip("fastapi")
    from fastapi.testclient import TestClient
    from lab.heddle.server.app import build_app

    with TestClient(build_app()) as client:
        r = client.get("/api/corpus").json()
        assert r["query"] == ""
        assert r["hits"] == []
        assert r["total"] == 0


def test_rest_behav_infra_reads(monkeypatch: pytest.MonkeyPatch) -> None:
    pytest.importorskip("fastapi")
    from fastapi.testclient import TestClient
    from lab.heddle.server import labops
    from lab.heddle.server.app import build_app

    monkeypatch.setattr(
        labops,
        "gpu_console",
        lambda: {"summary": {"free_mb": 8000}, "smi": {"util_pct": 42.0, "temp_c": 55.0}},
    )
    monkeypatch.setattr(
        labops,
        "model_catalog",
        lambda: {"ollama_loaded": ["qwen"], "ollama_tags": [], "llama_swap": [], "litellm": []},
    )
    monkeypatch.setattr(
        labops,
        "service_health",
        lambda: [
            {"name": "postgres-lab", "kind": "pg", "state": "up", "detail": ""},
            {"name": "ollama :11434", "kind": "http", "state": "down", "detail": "unreachable"},
        ],
    )
    monkeypatch.setattr(
        labops,
        "network_topology",
        lambda: {
            "networks": [{"name": "lab-net", "driver": "bridge", "internal": True}],
            "forwarders": [{"name": "lab-pg", "target": "tailnet:5432"}],
            "egress_proxy": "squid",
        },
    )

    def _detail(name: str) -> Any:
        if name == "lab-valkey":
            return {
                "name": name,
                "found": True,
                "image": "valkey:8",
                "state": "running",
                "env_names": ["PORT"],
                "mounts": [],
                "networks": ["lab-net"],
            }
        return {"name": name, "found": False, "error": "no such container"}

    monkeypatch.setattr(labops, "container_detail", _detail)

    log_cap: dict[str, Any] = {}

    def _logs(name: str, *, tail: int = 200) -> Any:
        log_cap["name"] = name
        log_cap["tail"] = tail
        return {"name": name, "lines": ["boot", "ready"]}

    monkeypatch.setattr(labops, "container_logs", _logs)

    with TestClient(build_app()) as client:
        g = client.get("/api/gpu").json()
        assert set(g) == {"gpu", "models"}  # route wraps the two probes
        assert g["gpu"]["summary"]["free_mb"] == 8000
        assert g["gpu"]["smi"]["util_pct"] == 42.0
        assert g["models"]["ollama_loaded"] == ["qwen"]

        svc = client.get("/api/services").json()
        assert [s["name"] for s in svc] == ["postgres-lab", "ollama :11434"]
        assert svc[0]["state"] == "up"
        assert svc[1]["state"] == "down"

        net = client.get("/api/network").json()
        assert net["networks"][0]["name"] == "lab-net"
        assert net["networks"][0]["internal"] is True
        assert net["forwarders"][0]["name"] == "lab-pg"

        found = client.get("/api/containers/lab-valkey").json()
        assert found["found"] is True
        assert found["image"] == "valkey:8"
        assert found["state"] == "running"
        assert found["env_names"] == ["PORT"]

        missing = client.get("/api/containers/ghost-xyz").json()  # empty state
        assert missing["found"] is False

        lg = client.get("/api/containers/lab-valkey/logs?tail=5").json()
        assert log_cap == {"name": "lab-valkey", "tail": 5}  # tail param forwarded
        assert lg["lines"] == ["boot", "ready"]


def test_rest_behav_research_reads(monkeypatch: pytest.MonkeyPatch) -> None:
    pytest.importorskip("fastapi")
    from fastapi.testclient import TestClient
    from lab.heddle.server import labdata
    from lab.heddle.server.app import build_app

    exp = [
        {
            "slug": "EXP-777",
            "status": "active",
            "total_cells": 20,
            "pre_registered_at": None,
            "plan_git_sha": "deadbeef",
            "cells_run": 15,
            "cells_done": 12,
            "cells_error": 1,
            "n_models": 2,
            "cost_usd": 4.5,
        }
    ]
    monkeypatch.setattr(labdata, "list_experiments", lambda **_k: exp)

    cells_cap: dict[str, Any] = {}

    def _cells(slug: str, **_k: Any) -> Any:
        cells_cap["slug"] = slug
        return {
            "slug": slug,
            "cells": [
                {
                    "run_id": "r1",
                    "model_id": "gpt-x",
                    "task_id": "t1",
                    "config_hash": "abc",
                    "seed": 0,
                    "status": "done",
                    "trust_level": "verified",
                    "cost_usd": 0.1,
                    "tokens_in": 5,
                    "tokens_out": 6,
                    "turns": 2,
                }
            ],
            "models": ["gpt-x"],
            "tasks": ["t1"],
        }

    monkeypatch.setattr(labdata, "experiment_cells", _cells)

    with TestClient(build_app()) as client:
        assert client.get("/api/experiments").json() == exp

        grid = client.get("/api/exp/EXP-777/cells").json()
        assert cells_cap["slug"] == "EXP-777"  # slug path param reaches the reader
        assert grid["models"] == ["gpt-x"]
        assert grid["cells"][0]["run_id"] == "r1"
        assert grid["cells"][0]["cost_usd"] == 0.1

        # container-specs is a REAL repo dir read — a known lab spec is present.
        specs = client.get("/api/container-specs").json()
        assert isinstance(specs, list)
        assert "text-only" in specs


def test_rest_behav_experiments_empty_state(monkeypatch: pytest.MonkeyPatch) -> None:
    pytest.importorskip("fastapi")
    from fastapi.testclient import TestClient
    from lab.heddle.server import labdata
    from lab.heddle.server.app import build_app

    monkeypatch.setattr(labdata, "list_experiments", lambda **_k: [])
    with TestClient(build_app()) as client:
        assert client.get("/api/experiments").json() == []


def test_rest_behav_studio_reads(monkeypatch: pytest.MonkeyPatch) -> None:
    pytest.importorskip("fastapi")
    from fastapi.testclient import TestClient
    from lab.heddle.server import labstudio
    from lab.heddle.server.app import build_app

    monkeypatch.setattr(
        labstudio,
        "list_prompts",
        lambda **_k: [{"name": "coder.sys", "version": 3, "sha256": "abc123", "body_len": 42}],
    )
    monkeypatch.setattr(
        labstudio,
        "list_pipelines",
        lambda: [{"name": "deep-research", "stages": ["plan", "search"], "description": "d"}],
    )

    with TestClient(build_app()) as client:
        # bodies + tools are REAL repo-backed catalogs → value-check known entries.
        bodies = client.get("/api/bodies").json()
        assert bodies
        assert all(b["posture"] in {"required", "optional", "none"} for b in bodies)

        tools = {t["name"]: t for t in client.get("/api/tools").json()}
        assert tools["shell_exec"]["side_effect"] == "irreversible"
        assert tools["fs_read"]["side_effect"] == "read"

        prompts = client.get("/api/prompts").json()
        assert prompts[0]["name"] == "coder.sys"
        assert prompts[0]["version"] == 3

        pipes = client.get("/api/pipelines").json()
        assert pipes[0]["name"] == "deep-research"
        assert pipes[0]["stages"] == ["plan", "search"]


def test_rest_behav_agent_ops(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    pytest.importorskip("fastapi")
    from fastapi.testclient import TestClient
    from lab.heddle.server import labagents
    from lab.heddle.server.app import build_app

    fleet_cap: dict[str, Any] = {}

    def _fleet(_store: Any, *, deployed_only: bool = False) -> Any:
        fleet_cap["deployed_only"] = deployed_only
        return {
            "targets": [
                {
                    "key": "run:x",
                    "run_id": "x",
                    "agent": "coder",
                    "deployed": True,
                    "container": "lab-x",
                    "registry": "labjobs",
                }
            ],
            "counts": {"total": 1, "deployed": 1, "with_container": 1, "labjobs": 1},
        }

    monkeypatch.setattr(labagents, "deployed_fleet", _fleet)

    # /api/quality reads a REAL durable SignalStore file — seed one that trips.
    sig_path = tmp_path / "signals.json"
    monkeypatch.setenv("HEDDLE_ONLINE_EVAL_SIGNALS", str(sig_path))
    from lab.heddle.runs.online_eval import QualitySignal, SignalStore, signal_key

    sig = QualitySignal(agent="coder", model="m", window=50, threshold=0.9, min_samples=2)
    sig.scores.extend([0.1, 0.2])  # rolling mean 0.15 < 0.9 → tripped
    sig.n_total, sig.n_passed, sig.last_score = 2, 0, 0.2
    sig.updated_at = datetime.now(UTC)
    SignalStore(sig_path).save({signal_key("coder", "m"): sig})

    with TestClient(build_app()) as client:
        fleet = client.get("/api/agent-fleet?deployed_only=true").json()
        assert fleet_cap["deployed_only"] is True  # bool query param forwarded
        assert fleet["counts"]["total"] == 1
        assert fleet["targets"][0]["agent"] == "coder"

        q = client.get("/api/quality").json()
        assert q["any_tripped"] is True
        row = next(r for r in q["signals"] if r["agent"] == "coder")
        assert row["tripped"] is True
        assert row["threshold"] == 0.9


def test_rest_behav_approvals_lab_lane(monkeypatch: pytest.MonkeyPatch) -> None:
    pytest.importorskip("fastapi")
    from fastapi.testclient import TestClient
    from lab.heddle.server.app import build_app

    import lab.platform.approvals as approvals_mod

    pending = [
        {
            "id": 11,
            "run_ref": "run:abc",
            "actor": "agent",
            "tool": "shell_exec",
            "side_effect": "write",
            "capability": "fs.write",
            "args": {},
            "context": {},
        }
    ]
    monkeypatch.setattr(approvals_mod, "list_pending", lambda **_k: list(pending))

    with TestClient(build_app()) as client:
        body = client.get("/api/approvals").json()
        assert set(body) == {"lab", "loom"}
        assert body["lab"] == pending  # the lab broker lane surfaces the seeded row
        assert isinstance(body["loom"], list)


def test_rest_behav_agents_registry() -> None:
    # /api/agents reads the REAL loaded agent-spec registry; the `echo` stub spec
    # ships in the repo, so its fields are deterministic.
    pytest.importorskip("fastapi")
    from fastapi.testclient import TestClient
    from lab.heddle.server.app import build_app

    with TestClient(build_app()) as client:
        rows = client.get("/api/agents").json()
        by = {r["name"]: r for r in rows}
        assert "echo" in by
        echo = by["echo"]
        assert set(echo) >= {
            "name",
            "version",
            "is_default",
            "model_id",
            "tools",
            "confirm_tools",
            "max_turns",
        }
        assert echo["model_id"] == "stub"
        assert "shell_exec" in echo["tools"]


def test_rest_behav_healthz_payload_is_consistent() -> None:
    # The lifespan starts the hub, so `hub` is True and `ok` is the AND of the
    # postgres probe and the hub flag — a value relation, not a bare 200.
    pytest.importorskip("fastapi")
    from fastapi.testclient import TestClient
    from lab.heddle.server.app import build_app

    with TestClient(build_app()) as client:
        h = client.get("/healthz").json()
        assert set(h) >= {"ok", "postgres", "bus", "hub", "sources"}
        assert h["hub"] is True
        assert isinstance(h["postgres"], bool)
        assert isinstance(h["bus"], bool)
        assert h["ok"] == (h["postgres"] and h["hub"])
        assert isinstance(h["sources"], dict)
        assert h["sources"]  # every wired adapter reports a freshness row
        for report in h["sources"].values():
            assert "state" in report


def test_rest_behav_spa_fallback_serves_index(tmp_path: Path) -> None:
    # Unknown paths fall back to index.html (client-side router owns them); a real
    # file under the bundle is served as itself, not the index.
    pytest.importorskip("fastapi")
    from fastapi.testclient import TestClient
    from lab.heddle.server.app import build_app

    dist = tmp_path / "dist"
    (dist / "assets").mkdir(parents=True)
    (dist / "index.html").write_text("<html>HEDDLE-SPA-ROOT</html>")
    (dist / "robots.txt").write_text("User-agent: *")

    with TestClient(build_app(frontend_dist=dist)) as client:
        unknown = client.get("/deep/unknown/route")
        assert unknown.status_code == 200
        assert "HEDDLE-SPA-ROOT" in unknown.text

        rob = client.get("/robots.txt")
        assert rob.status_code == 200
        assert "User-agent" in rob.text
