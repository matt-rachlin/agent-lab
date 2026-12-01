"""REST surface — carries the loom-web JSON contract forward (design §4.5).

Reads come straight off the substrate (Postgres truth) + the fleet indexer;
the two write endpoints are exactly the substrate's gated paths: spawn via the
shared ``RunSupervisor`` (source="human", zero approval authority) and steer
via ``publish_command`` (policy runs downstream in the worker's CommandHandler
— gate, not bypass). Steer responses are RECEIPTS: ``published`` only means
on-stream; the observed fact arrives on the event feed (spec §3.9).
"""

from __future__ import annotations

import contextlib
import dataclasses
import sys
import threading
from typing import Any

import psycopg
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse
from lab.heddle.runs import registry, spec_store
from lab.heddle.runs.bus import Bus
from lab.heddle.runs.commands import Command, CommandKind, publish_command
from lab.heddle.runs.policy import InsecureControlPlane, assert_secure_command_bus
from lab.heddle.runs.query import find_runs, run_aggregates
from lab.heddle.runs.store import EventStore, project
from lab.heddle.runs.supervisor import (
    QueueFull,
    RunSupervisor,
    SpawnError,
    default_supervisor,
)
from lab.heddle.server.hub import Hub
from lab.heddle.server.indexer import FleetIndexer
from pydantic import BaseModel, Field

_RUNS_LIMIT = 200


class Substrate:
    """Slim facade over the run substrate (no socket — unlike DashboardServer)."""

    def __init__(self, store: EventStore | None = None, bus: Bus | None = None) -> None:
        self.bus = bus if bus is not None else Bus()
        if store is not None:
            self.store = store
        else:
            self.store = EventStore(bus=self.bus)
            with contextlib.suppress(Exception):
                self.store.ensure_schema()
        self._supervisor: RunSupervisor | None = None
        self._lock = threading.Lock()
        self._specs_loaded = False

    def ensure_specs_loaded(self) -> None:
        with self._lock:
            if self._specs_loaded:
                return
            self._specs_loaded = True
            try:
                spec_store.load_into_registry()
            except Exception as exc:
                print(f"heddle serve: agent-spec load failed: {exc}", file=sys.stderr)

    def supervisor(self) -> RunSupervisor:
        with self._lock:
            if self._supervisor is None:
                self._supervisor = default_supervisor()
            return self._supervisor


class SpawnBody(BaseModel):
    spec: str
    input: str
    version: str | None = None
    stub: bool = False
    max_turns: int | None = None


class SteerBody(BaseModel):
    kind: CommandKind
    message: str | None = None
    source: str = "human"
    payload: dict[str, Any] = Field(default_factory=dict)


class ResolveBody(BaseModel):
    approved: bool
    resolved_by: str = "human"
    note: str | None = None


class DispatchPreviewBody(BaseModel):
    script: str
    spec: str | None = None


class DiffusionJobBody(BaseModel):
    """A generation-job submission (§5 GenQueue POST /api/diffusion/jobs)."""

    prompt: str
    backend: str = "diffusers_local"
    model_id: str | None = None
    seed: int | None = None
    modality: str = "image"
    request: dict[str, Any] = Field(default_factory=dict)
    #: Optional client token making a retried submit idempotent (F3 spawn→visible).
    idempotency_key: str | None = None


class KillSwitchBody(BaseModel):
    """A fleet-emergency-stop request (§ Wave-4 kill-switch).

    ``confirm`` is the extra affirmative gate a real (non-dry-run) fire REQUIRES —
    on top of the loopback control-role guard and the secure-command-bus check —
    because this stops the *whole live fleet*, not one run. ``deployed_only``
    narrows to ADR-079 deployed runs; ``dry_run`` plans without touching anything.
    """

    reason: str
    actor: str = "human"
    deployed_only: bool = False
    dry_run: bool = False
    confirm: bool = False


#: The loopback hosts a control action is allowed from. NOTE the server MUST be
#: started with uvicorn `proxy_headers=False` (see cli.py) so `request.client.host`
#: is the real socket peer and cannot be spoofed via an `X-Forwarded-For` header.
_LOOPBACK_HOSTS = frozenset({"127.0.0.1", "::1", "localhost"})


def _require_control(request: Request, action: str) -> None:
    """Gate a mutating endpoint to loopback callers (the control role).

    Every mutating endpoint routes through this — spawn, steer, resolve-approval,
    container-stop, fork. A non-loopback caller gets 403. This is the single
    chokepoint for the control-role invariant (spec §6); adding a mutating
    endpoint without calling it is the bug this centralization prevents.
    """
    client = request.client
    if client is not None and client.host not in _LOOPBACK_HOSTS:
        raise HTTPException(403, f"{action} requires the control role (loopback only)")


def build_router(substrate: Substrate, hub: Hub, indexer: FleetIndexer) -> APIRouter:
    router = APIRouter()

    @router.get("/api/fleet")
    async def fleet() -> dict[str, Any]:
        return indexer.snapshot()

    @router.get("/api/runs")
    async def runs_index() -> list[dict[str, Any]]:
        return [s.summarize() for s in find_runs(limit=_RUNS_LIMIT, dsn=substrate.store.dsn)]

    @router.get("/api/runs/{run_id}")
    async def run_detail(run_id: str) -> dict[str, Any]:
        events = substrate.store.replay(run_id)
        if not events:
            # No events yet — but the run may be accepted and queued (or just
            # starting) in the in-process supervisor. Distinguish that from a
            # bogus id so a caller polling right after spawn gets an honest
            # "pending" instead of a 404 that looks identical to "never existed".
            handle = next((h for h in substrate.supervisor().active() if h.run_id == run_id), None)
            if handle is not None:
                pending_state = dataclasses.asdict(project(events))
                pending_state["run_id"] = run_id
                return {
                    "run_id": run_id,
                    "pending": True,
                    "supervisor_state": handle.state,
                    "state": pending_state,
                    "aggregates": {},
                    "events": [],
                }
            raise HTTPException(404, "unknown run")
        return {
            "run_id": run_id,
            "state": dataclasses.asdict(project(events)),
            "aggregates": run_aggregates(run_id, dsn=substrate.store.dsn),
            "events": [ev.model_dump(mode="json") for ev in events],
        }

    @router.get("/api/runs/{run_id}/events")
    async def run_events(run_id: str, since_seq: int = 0) -> list[dict[str, Any]]:
        events = substrate.store.replay(run_id)
        return [ev.model_dump(mode="json") for ev in events if ev.seq > since_seq]

    @router.get("/api/agents")
    async def agents() -> list[dict[str, Any]]:
        substrate.ensure_specs_loaded()
        return [
            {
                "name": row.spec.name,
                "version": row.version,
                "is_default": row.is_default,
                "model_id": row.spec.model_id,
                "tools": list(row.spec.tools),
                "confirm_tools": list(row.spec.confirm_tools),
                "max_turns": row.spec.max_turns,
            }
            for row in registry.list_specs()
        ]

    @router.post("/api/runs", status_code=201)
    async def spawn(body: SpawnBody, request: Request) -> dict[str, Any]:
        _require_control(request, "spawn")
        substrate.ensure_specs_loaded()
        try:
            receipt = substrate.supervisor().spawn(
                body.spec,
                body.input,
                version=body.version,
                stub=body.stub,
                max_turns=body.max_turns,
                source="human",
            )
        except QueueFull as exc:
            raise HTTPException(429, str(exc)) from exc
        except SpawnError as exc:
            raise HTTPException(400, str(exc)) from exc
        return {
            "run_id": receipt.run_id,
            "spec_name": receipt.spec_name,
            "version": receipt.version,
            "model_id": receipt.model_id,
        }

    @router.post("/api/runs/{run_id}/steer", status_code=202)
    async def steer(run_id: str, body: SteerBody, request: Request) -> dict[str, Any]:
        # CONTROL ACTION. steer publishes a Command; kind=approve/deny resolves a
        # confirmation gate, so this needs the same loopback guard as spawn/fork.
        _require_control(request, "steering")
        # HEDDLE-02: refuse to publish steering onto a non-loopback, password-less
        # command bus (ADR-064 F1) unless the insecure override is explicitly set.
        try:
            assert_secure_command_bus(substrate.bus, context="REST steer")
        except InsecureControlPlane as exc:
            raise HTTPException(503, str(exc)) from exc
        payload = dict(body.payload)
        if body.message is not None:
            payload.setdefault("text", body.message)
        cmd = Command.new(run_id, body.kind, source="human", payload=payload)
        stream_id = publish_command(substrate.bus, cmd)
        if stream_id is None:
            raise HTTPException(503, "command bus unavailable — steer not accepted")
        return {
            "ok": True,
            "receipt": "published",  # observed fact (or CommandRejected) arrives on the event feed
            "command_id": str(cmd.id),
            "kind": str(body.kind),
            "stream_id": stream_id,
        }

    @router.get("/api/approvals")
    async def approvals() -> dict[str, Any]:
        """Both approval lanes (spec §5 A2): lab-body broker + Loom confirmations."""
        from lab.platform.approvals import list_pending

        lab_lane: list[dict[str, Any]] = []
        with contextlib.suppress(Exception):
            lab_lane = list_pending(limit=200)
        # Loom lane: runs awaiting confirmation (the substrate already blocks
        # them; expose the pending prompt for the inbox).
        loom_lane: list[dict[str, Any]] = []
        for summary in find_runs(limit=_RUNS_LIMIT, dsn=substrate.store.dsn):
            row = summary.summarize()
            if row.get("awaiting_confirmation") or row.get("status") == "paused":
                events = substrate.store.replay(summary.run_id)
                proj = project(events)
                if getattr(proj, "awaiting_confirmation", False):
                    loom_lane.append(
                        {
                            "run_id": summary.run_id,
                            "agent": row.get("agent"),
                            "prompt": getattr(proj, "confirmation_prompt", None),
                        }
                    )
        return {"lab": lab_lane, "loom": loom_lane}

    @router.post("/api/approvals/{request_id}/resolve")
    async def resolve_approval(
        request_id: int, body: ResolveBody, request: Request
    ) -> dict[str, Any]:
        # Control action: loopback (or an authenticated control client) only.
        _require_control(request, "resolving approvals")
        from lab.platform.approvals import resolve_request

        changed = resolve_request(
            request_id, approved=body.approved, resolved_by=body.resolved_by, note=body.note
        )
        if not changed:
            raise HTTPException(409, "request already resolved or absent")
        return {"ok": True, "request_id": request_id, "approved": body.approved}

    # -- Phase 2: research + ops read surfaces -------------------------------
    @router.get("/api/experiments")
    async def experiments() -> list[dict[str, Any]]:
        from lab.heddle.server import labdata

        return labdata.list_experiments()

    @router.get("/api/exp/{slug}/cells")
    async def exp_cells(slug: str) -> dict[str, Any]:
        from lab.heddle.server import labdata

        return labdata.experiment_cells(slug)

    @router.get("/api/trajectory/{run_id}")
    async def trajectory(run_id: str) -> dict[str, Any]:
        # Substrate runs replay from the event log; sweep cells read trace files.
        events = substrate.store.replay(run_id)
        if events:
            return {
                "run_id": run_id,
                "source": "substrate",
                "steps": [ev.model_dump(mode="json") for ev in events],
            }
        from lab.heddle.server import labdata

        return labdata.read_trajectory(run_id)

    @router.get("/api/queue")
    async def queue() -> dict[str, Any]:
        from lab.heddle.server import labdata

        # The pueue snapshot is on the fleet index (pueue-task entities); spend +
        # kill switch come from PG.
        fleet = indexer.snapshot()
        tasks = [e for e in fleet["entities"] if e["kind"] == "pueue-task"]
        return {
            "tasks": tasks,
            "spend": labdata.spend_today(),
            "kill_switch": labdata.kill_switch_state(),
        }

    @router.get("/api/container-specs")
    async def container_specs() -> list[str]:
        from lab.heddle.server import labdata

        return labdata.list_container_specs()

    @router.post("/api/dispatch/dry-run")
    async def dispatch_dry_run(body: DispatchPreviewBody) -> dict[str, Any]:
        from lab.heddle.server import labdata

        return labdata.dispatch_preview(body.script, body.spec)

    # -- Phase 3: fleet infra read surfaces ----------------------------------
    @router.get("/api/gpu")
    async def gpu() -> dict[str, Any]:
        import asyncio

        from lab.heddle.server import labops

        def _read() -> dict[str, Any]:
            return {"gpu": labops.gpu_console(), "models": labops.model_catalog()}

        return await asyncio.to_thread(_read)

    @router.get("/api/containers/{name}")
    async def container(name: str) -> dict[str, Any]:
        from lab.heddle.server import labops

        return labops.container_detail(name)

    @router.get("/api/containers/{name}/logs")
    async def container_logs(name: str, tail: int = 200) -> dict[str, Any]:
        from lab.heddle.server import labops

        return labops.container_logs(name, tail=tail)

    @router.post("/api/containers/{name}/stop")
    async def container_stop(name: str, request: Request) -> dict[str, Any]:
        _require_control(request, "stopping a container")
        # Verified stop: podman stop, then confirm it's gone (spec §5 D1).
        import asyncio

        from lab.heddle.server import labops

        return await asyncio.to_thread(labops.stop_container, name)

    @router.get("/api/services")
    async def services() -> list[dict[str, Any]]:
        import asyncio

        from lab.heddle.server import labops

        return await asyncio.to_thread(labops.service_health)

    @router.get("/api/network")
    async def network() -> dict[str, Any]:
        import asyncio

        from lab.heddle.server import labops

        return await asyncio.to_thread(labops.network_topology)

    # -- Phase 4: knowledge + trust read surfaces ---------------------------
    @router.get("/api/findings")
    async def findings() -> list[dict[str, Any]]:
        from lab.heddle.server import labknow

        return labknow.list_findings()

    @router.get("/api/trust")
    async def trust(run_id: str | None = None, actor: str | None = None) -> dict[str, Any]:
        from lab.heddle.server import labknow

        return labknow.trust_ledger(run_id=run_id, actor=actor)

    @router.get("/api/actions")
    async def actions(actor: str | None = None, outcome: str | None = None) -> list[dict[str, Any]]:
        from lab.heddle.server import labknow

        return labknow.action_log(actor=actor, outcome=outcome)

    @router.get("/api/scoreboard")
    async def scoreboard() -> dict[str, Any]:
        from lab.heddle.server import labknow

        return labknow.scoreboard()

    @router.get("/api/attention")
    async def attention() -> list[dict[str, Any]]:
        from lab.heddle.server import labknow

        return labknow.attention(indexer.snapshot())

    # -- Phase 5: studio read surfaces --------------------------------------
    @router.get("/api/bodies")
    async def bodies() -> list[dict[str, Any]]:
        from lab.heddle.server import labstudio

        return labstudio.list_bodies()

    @router.get("/api/tools")
    async def tools() -> list[dict[str, Any]]:
        from lab.heddle.server import labstudio

        return labstudio.list_tools()

    @router.get("/api/prompts")
    async def prompts() -> list[dict[str, Any]]:
        from lab.heddle.server import labstudio

        return labstudio.list_prompts()

    @router.get("/api/pipelines")
    async def pipelines() -> list[dict[str, Any]]:
        from lab.heddle.server import labstudio

        return labstudio.list_pipelines()

    # -- Phase 6: research instruments --------------------------------------
    @router.get("/api/diff")
    async def diff(a: str, b: str) -> dict[str, Any]:
        from lab.heddle.runs.diff import diff_runs

        try:
            result = diff_runs(substrate.store, a, b)
        except ValueError as exc:
            raise HTTPException(404, str(exc)) from exc
        return result.model_dump(mode="json")

    @router.post("/api/runs/{run_id}/fork")
    async def fork(run_id: str, at_seq: int, request: Request) -> dict[str, Any]:
        _require_control(request, "forking")
        from lab.heddle.runs.fork import fork_run

        try:
            new_id = fork_run(substrate.store, run_id, at_seq)
        except ValueError as exc:
            raise HTTPException(404, str(exc)) from exc
        return {"ok": True, "forked_run_id": new_id, "parent": run_id, "at_seq": at_seq}

    @router.get("/api/failures")
    async def failures() -> dict[str, Any]:
        from lab.heddle.server import labinstr

        return labinstr.failure_clusters()

    @router.get("/api/corpus")
    async def corpus(q: str = "") -> dict[str, Any]:
        from lab.heddle.server import labinstr

        return labinstr.corpus_search(q)

    @router.get("/api/behavior")
    async def behavior(actors: str = "") -> dict[str, Any]:
        from lab.heddle.server import labinstr

        actor_list = [a for a in actors.split(",") if a] or None
        return labinstr.behavior(actor_list)

    @router.get("/api/actors")
    async def actors_list() -> list[str]:
        from lab.heddle.server import labinstr

        return labinstr.top_actors()

    # -- Phase 8: diffusion domain read + enqueue surfaces --------------------
    @router.get("/api/diffusion/gallery")
    async def diffusion_gallery(
        limit: int = 60, offset: int = 0, modality: str | None = None
    ) -> dict[str, Any]:
        import asyncio

        from lab.heddle.server import labdiffusion

        return await asyncio.to_thread(
            labdiffusion.list_artifacts, limit=limit, offset=offset, modality=modality
        )

    @router.get("/api/diffusion/models")
    async def diffusion_models(modality: str | None = None) -> list[dict[str, Any]]:
        import asyncio

        from lab.heddle.server import labdiffusion

        return await asyncio.to_thread(labdiffusion.list_models, modality=modality)

    @router.get("/api/diffusion/jobs")
    async def diffusion_jobs(
        status: str | None = None, limit: int = 100, offset: int = 0
    ) -> dict[str, Any]:
        import asyncio

        from lab.heddle.server import labdiffusion

        return await asyncio.to_thread(
            labdiffusion.list_jobs, status=status, limit=limit, offset=offset
        )

    @router.get("/api/diffusion/jobs/{job_id}")
    async def diffusion_job_detail(job_id: int) -> dict[str, Any]:
        import asyncio

        from lab.heddle.server import labdiffusion

        detail = await asyncio.to_thread(labdiffusion.job_detail, job_id)
        if not detail.get("exists"):
            raise HTTPException(404, "unknown generation job")
        return detail

    @router.post("/api/diffusion/jobs", status_code=202)
    async def diffusion_submit_job(body: DiffusionJobBody, request: Request) -> dict[str, Any]:
        # CONTROL ACTION: enqueue routes through the labdiffusion action wrapper
        # (a durable INSERT), never a raw write in the route. Returns 202-queued;
        # the durable row makes the job visible on the next poll (F3 designed out),
        # and idempotency_key makes a retried submit a no-op replay.
        _require_control(request, "submitting a generation job")
        import asyncio

        from lab.heddle.server import labdiffusion

        result = await asyncio.to_thread(
            labdiffusion.submit_job,
            prompt=body.prompt,
            backend=body.backend,
            model_id=body.model_id,
            seed=body.seed,
            modality=body.modality,
            request=body.request,
            idempotency_key=body.idempotency_key,
        )
        if not result.get("ok"):
            raise HTTPException(503, f"enqueue failed: {result.get('error', 'unknown')}")
        return result

    @router.get("/api/diffusion/artifacts/{artifact_id}/lineage")
    async def diffusion_lineage(artifact_id: int) -> dict[str, Any]:
        import asyncio

        from lab.heddle.server import labdiffusion

        lineage = await asyncio.to_thread(labdiffusion.artifact_lineage, artifact_id)
        if not lineage.get("exists"):
            raise HTTPException(404, "unknown artifact")
        return lineage

    @router.get("/api/diffusion/artifacts/{artifact_id}/thumbnail")
    async def diffusion_thumbnail(artifact_id: int) -> FileResponse:
        import asyncio

        from lab.heddle.server import labdiffusion

        path = await asyncio.to_thread(labdiffusion.artifact_file_path, artifact_id, thumb=True)
        if path is None:
            raise HTTPException(404, "no such artifact image")
        return FileResponse(path)

    @router.get("/api/diffusion/artifacts/{artifact_id}/image")
    async def diffusion_image(artifact_id: int) -> FileResponse:
        import asyncio

        from lab.heddle.server import labdiffusion

        path = await asyncio.to_thread(labdiffusion.artifact_file_path, artifact_id, thumb=False)
        if path is None:
            raise HTTPException(404, "no such artifact image")
        return FileResponse(path)

    # -- Wave-4: deployed-agent fleet ops (trace / cost / audit / quality /
    #    dead-man / kill-switch) — surfaces the runs.* moat off the substrate ----
    @router.get("/api/agent-fleet")
    async def agent_fleet(deployed_only: bool = False) -> dict[str, Any]:
        import asyncio

        from lab.heddle.server import labagents

        return await asyncio.to_thread(
            labagents.deployed_fleet, substrate.store, deployed_only=deployed_only
        )

    @router.get("/api/runs/{run_id}/interactions")
    async def run_interactions(run_id: str) -> dict[str, Any]:
        import asyncio

        from lab.heddle.server import labagents

        return await asyncio.to_thread(labagents.interactions, substrate.store, run_id)

    @router.get("/api/cost")
    async def cost(
        group_by: str | None = "agent",
        agent: str | None = None,
        window_hours: float = 24.0,
        since_hours: float | None = None,
    ) -> dict[str, Any]:
        import asyncio

        from lab.heddle.server import labagents

        def _read() -> dict[str, Any]:
            return labagents.cost(
                substrate.store,
                group_by=group_by,
                agent=agent,
                window_hours=window_hours,
                since_hours=since_hours,
            )

        return await asyncio.to_thread(_read)

    @router.get("/api/audit")
    async def audit(
        target: str | None = None,
        since_hours: float | None = None,
        limit: int = 200,
        side_effecting_only: bool = False,
        errors_only: bool = False,
    ) -> dict[str, Any]:
        import asyncio

        from lab.heddle.server import labagents

        def _read() -> dict[str, Any]:
            return labagents.audit(
                substrate.store,
                target=target,
                since_hours=since_hours,
                limit=limit,
                side_effecting_only=side_effecting_only,
                errors_only=errors_only,
            )

        return await asyncio.to_thread(_read)

    @router.get("/api/quality")
    async def quality() -> dict[str, Any]:
        import asyncio

        from lab.heddle.server import labagents

        return await asyncio.to_thread(labagents.quality)

    @router.get("/api/deadman")
    async def deadman() -> dict[str, Any]:
        import asyncio

        from lab.heddle.server import labagents

        return await asyncio.to_thread(labagents.deadman_status)

    @router.post("/api/fleet/killswitch")
    async def fleet_killswitch(body: KillSwitchBody, request: Request) -> dict[str, Any]:
        # CONTROL ACTION — the fleet emergency stop. Gated EXACTLY like the other
        # destructive paths, plus one more affirmative gate because it stops the
        # whole live fleet:
        #   1. loopback control-role guard (same chokepoint as steer/stop/fork),
        #   2. an explicit `confirm` in the body for a real (non-dry-run) fire,
        #   3. the secure-command-bus assertion (the cooperative interrupt layer
        #      publishes onto the same bus steer does — gate, not bypass).
        _require_control(request, "firing the fleet kill switch")
        if not body.dry_run and not body.confirm:
            raise HTTPException(400, "fleet kill switch requires confirm=true (or dry_run=true)")
        if not body.dry_run:
            # A live fire publishes cooperative `interrupt` commands — refuse to do
            # so onto a non-loopback, password-less bus (same guard as steer).
            try:
                assert_secure_command_bus(substrate.bus, context="REST killswitch")
            except InsecureControlPlane as exc:
                raise HTTPException(503, str(exc)) from exc
        import asyncio

        from lab.heddle.server import labagents

        def _fire() -> dict[str, Any]:
            return labagents.trigger_killswitch(
                substrate.store,
                reason=body.reason,
                actor=body.actor,
                deployed_only=body.deployed_only,
                dry_run=body.dry_run,
                bus=substrate.bus,
            )

        return await asyncio.to_thread(_fire)

    @router.get("/healthz")
    async def healthz() -> dict[str, Any]:
        pg_ok = True
        try:
            with psycopg.connect(substrate.store.dsn, connect_timeout=2) as conn:
                conn.execute("SELECT 1")
        except Exception:
            pg_ok = False
        return {
            "ok": pg_ok and hub.started,
            "postgres": pg_ok,
            "bus": substrate.bus.enabled,
            "hub": hub.started,
            "sources": {r.source: r.model_dump(mode="json") for r in hub.freshness()},
        }

    return router
