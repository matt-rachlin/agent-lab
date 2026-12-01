"""Fleet kill switch — one action stops every live deployed-agent run for real.

Heddle already has *scoped* stops: a human presses ``x`` (interrupt), the sentinel
kills one over-budget run, the janitor reaps one orphan. This module is the
**fleet-wide emergency stop** — "something is wrong, stop everything NOW" — and,
crucially, a stop that actually *reaches the work*.

Why a dedicated module and not "loop the sentinel over every run": the lab has
learned the hard way (memory: *pueue kill doesn't kill the container*) that a
cooperative in-band signal is **not** a kill. A wedged worker never drains its
command stream; an orphaned podman container keeps burning GPU for hours after
its parent job is marked ``Failed``. So this kill switch escalates, per target,
through three layers and does not trust any one of them:

1. **Cooperative in-band** — publish an ``interrupt`` command on the run's Heddle
   command stream (a healthy worker stops cleanly and writes its own terminal
   fact) and a ``terminate`` control on the labjobs job. Fast, clean, best-effort.
2. **Forceful** — ``podman kill --signal KILL <container>`` for any run whose
   container handle we know, and ``SIGKILL`` to the recorded pid when the process
   is on this host. This is the layer that reaches a wedged/orphaned container the
   cooperative signal can't. A container that is *already gone* counts as killed
   (idempotent) — the point is that it is not running when we return.
3. **Reconcile the log** — append a terminal ``RunErrored`` fact (source
   ``controller``) so the run's projection flips to ``errored`` even if the worker
   died without writing its own terminal fact. This is the liveness/reap pattern
   (:mod:`lab.heddle.runs.liveness`), except it is *forced*, not staleness-derived.

**Enumeration** draws from both registries that know what is live:

- the Heddle event store (runs whose projection is running/paused), and
- **labjobs v2** (:mod:`lab.platform.labjobs`), the durable job registry that
  carries each run's ``pid`` / ``host`` and — by convention — its container handle
  in ``links`` / ``meta``.

A labjobs job linked to a Heddle run (``links["run"]``) is *merged* onto that run's
target, so one run with a container gets the forceful container-kill even though
the Heddle log alone never records a container name.

**Auditability** — every trigger records who/when/why in three durable places:
the appended ``RunErrored`` payload (the append-only, tamper-evident Heddle log),
the labjobs ``job.terminate`` event, and the returned :class:`KillReport`.

**Idempotency** — re-triggering is safe: the log append is skipped for a run
already terminal, an ``interrupt`` on a dead run is a harmless no-op, and a
``podman kill`` of a gone container is treated as success.

Every real-world effect (podman, ``os.kill``, labjobs, the bus) is an **injected
seam**, so the whole enumerate→escalate→audit orchestration is exercised offline
in tests against a :class:`~lab.heddle.runs.worker.ListSink` and recording fakes —
what is *not* exercised in-test is a live ``podman``/kernel signal (noted in the
kill-switch test module), because the argv/signal construction is unit-tested and
the runner is a thin, injected ``subprocess`` wrapper.

CLI (mounted by ``cli.py`` calling :func:`register`):

- ``heddle kill-switch list`` — enumerate live kill targets (fleet or deployed-only).
- ``heddle kill-switch fire --reason ... [--actor ...] [--deployed-only] [--yes]``
  — the real emergency stop; ``--dry-run`` shows the plan without acting.
"""

from __future__ import annotations

import logging
import os
import signal
import socket
import subprocess
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any, Protocol

import typer
from lab.heddle.runs.bus import Bus
from lab.heddle.runs.commands import Command, CommandKind, publish_command
from lab.heddle.runs.events import SOURCE_CONTROLLER, Event, EventType
from lab.heddle.runs.store import RunStatus

if TYPE_CHECKING:
    from lab.heddle.runs.store import RunSummary

logger = logging.getLogger("lab.heddle.runs.killswitch")

#: Statuses that mean a worker is (supposedly) still attached to a Heddle run.
ACTIVE_STATUSES: frozenset[RunStatus] = frozenset({RunStatus.RUNNING, RunStatus.PAUSED})

#: How many recent runs to scan when enumerating the fleet. A scan window (the
#: index is newest-first), not a correctness limit — the fleet is normally tiny.
DEFAULT_SCAN_LIMIT = 500

#: ``links`` / ``meta`` keys a deployed run may record its container handle under.
#: First non-empty wins. This is the convention that lets the forceful layer reach
#: a container the Heddle log alone never names.
CONTAINER_KEYS: tuple[str, ...] = ("container", "container_name", "container_id", "cid")

#: ``links`` keys that point a labjobs job at its Heddle run (for the merge).
RUN_LINK_KEYS: tuple[str, ...] = ("run", "run_id", "heddle_run")

#: Source stamped on the kill-switch's reconciling ``RunErrored`` fact. It is a
#: legitimate operator source (``controller``) so the fact passes the HEDDLE-01
#: append grammar and surfaces in ``heddle audit`` as a controller steering action;
#: the kill-switch provenance rides in the payload (``kill_switch``/``actor``/``reason``).
KILL_SOURCE = SOURCE_CONTROLLER

#: Hostnames that mean "this box" — the only hosts whose pid we will signal.
LOCAL_HOSTS: frozenset[str] = frozenset({"", "local", "localhost", socket.gethostname()})


def _now() -> datetime:
    return datetime.now(UTC)


# --------------------------------------------------------------------------- #
# Store protocol — the Heddle enumeration seam (satisfied by EventStore + ListSink)
# --------------------------------------------------------------------------- #


class RunSource(Protocol):
    """The minimal read surface the kill switch needs from a Heddle store.

    :class:`lab.heddle.runs.store.EventStore` satisfies it against Postgres;
    :class:`lab.heddle.runs.worker.ListSink` satisfies it in-memory — so the
    enumerate→escalate orchestration runs the identical code path offline.
    """

    def list_runs(self, limit: int = 20) -> list[RunSummary]: ...

    def replay(self, run_id: str) -> list[Event]: ...

    def append_event(self, event: Event) -> Event: ...


# --------------------------------------------------------------------------- #
# labjobs seam — the durable "what is live + how do I reach it" registry
# --------------------------------------------------------------------------- #


@dataclass(frozen=True, slots=True)
class LabjobRun:
    """A live labjobs job normalized to what the kill switch acts on.

    ``container`` is resolved from the job's ``links``/``meta`` (see
    :data:`CONTAINER_KEYS`); ``run_id`` links the job back to a Heddle run (see
    :data:`RUN_LINK_KEYS`) so the merge can attach the container/pid to that run.
    """

    job_id: str
    kind: str
    title: str
    pid: int | None = None
    host: str | None = None
    container: str | None = None
    run_id: str | None = None


class LabjobsGateway(Protocol):
    """Enumerate live jobs + terminate one durably. The labjobs integration seam."""

    def running(self) -> list[LabjobRun]: ...

    def terminate(self, job_id: str, *, reason: str, actor: str) -> tuple[bool, str]: ...


def _first_str(d: dict[str, Any], keys: tuple[str, ...]) -> str | None:
    for k in keys:
        v = d.get(k)
        if v:
            return str(v)
    return None


class DefaultLabjobs:
    """Production :class:`LabjobsGateway` over :mod:`lab.platform.labjobs`.

    Fail-soft in both directions: an unreachable Postgres yields an empty fleet
    (``running`` → ``[]``) rather than crashing the switch, and a terminate that
    can't reach PG/Valkey returns ``(False, reason)`` so the switch records the
    miss and still proceeds to the forceful container/pid layer.
    """

    def running(self) -> list[LabjobRun]:
        try:
            from lab.platform.labjobs import _store
        except Exception:  # pragma: no cover - import guard
            return []
        try:
            jobs = _store.running_jobs()
        except Exception:
            logger.warning("labjobs: running_jobs() failed (PG down?) — fleet scan degraded")
            return []
        out: list[LabjobRun] = []
        for j in jobs:
            handle = dict(j.links or {})
            meta = dict(j.meta or {})
            container = _first_str(handle, CONTAINER_KEYS) or _first_str(meta, CONTAINER_KEYS)
            run_id = _first_str(handle, RUN_LINK_KEYS)
            out.append(
                LabjobRun(
                    job_id=j.job_id,
                    kind=j.kind,
                    title=j.title,
                    pid=j.pid,
                    host=j.host or None,
                    container=container,
                    run_id=run_id,
                )
            )
        return out

    def terminate(self, job_id: str, *, reason: str, actor: str) -> tuple[bool, str]:
        try:
            from lab.platform.labjobs import _protocol as P
            from lab.platform.labjobs import _store
            from lab.platform.labjobs._live import Live
        except Exception as exc:  # pragma: no cover - import guard
            return False, f"labjobs import failed: {exc}"
        try:
            job = _store.get_job(job_id)
            if job is None:
                return False, "no such job"
            if job.status not in P.TERMINAL_STATUSES:
                _store.set_status(job_id, P.STATUS_TERMINATED, error=f"kill-switch: {reason}")
            _store.append_event(
                job_id,
                P.EVT_JOB_TERMINATE,
                {"source": "kill-switch", "actor": actor, "reason": reason},
            )
        except Exception as exc:
            return False, f"labjobs terminate failed: {exc}"
        # Cooperative live signals are best-effort (Live never raises).
        live = Live()
        live.publish(P.CHANNEL_CONTROL.format(job_id=job_id), {"action": P.CTRL_TERMINATE})
        live.publish(P.CHANNEL_EVENTS, {"type": P.EVT_JOB_TERMINATE, "job_id": job_id})
        return True, "terminated"


# --------------------------------------------------------------------------- #
# Container-kill seam — the layer that actually reaches an orphan container
# --------------------------------------------------------------------------- #


def podman_kill_command(container: str, *, signal_name: str = "KILL") -> list[str]:
    """The ``podman kill`` argv that stops a container for real (pure — testable).

    ``--signal KILL`` (SIGKILL, the default) is uncatchable, so a wedged process
    inside the container cannot ignore it the way it can ignore the cooperative
    in-band ``interrupt``. This is the argv the *pueue-kill-doesn't-kill-the-
    container* gotcha demands.
    """
    return ["podman", "kill", "--signal", signal_name, container]


class ContainerKiller(Protocol):
    """Stop a container by name/id. Returns ``(ok, detail)``."""

    def kill(self, container: str, *, signal_name: str = "KILL") -> tuple[bool, str]: ...


class SubprocessContainerKiller:
    """Real :class:`ContainerKiller` — runs ``podman kill`` in a subprocess.

    A container that podman reports as *already gone* counts as success: the kill
    switch's contract is "not running when we return", and a vanished container
    satisfies it (idempotent re-fire, or a container that exited on its own).
    """

    def __init__(self, *, timeout: float = 15.0) -> None:
        self.timeout = timeout

    def kill(self, container: str, *, signal_name: str = "KILL") -> tuple[bool, str]:
        cmd = podman_kill_command(container, signal_name=signal_name)
        try:
            proc = subprocess.run(
                cmd, capture_output=True, text=True, timeout=self.timeout, check=False
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            return False, f"{type(exc).__name__}: {exc}"
        if proc.returncode == 0:
            return True, "podman kill ok"
        err = (proc.stderr or "").strip()
        low = err.lower()
        if "no such container" in low or "no container with name" in low or "not found" in low:
            return True, f"already gone ({err})"
        return False, err or f"podman kill exit {proc.returncode}"


# --------------------------------------------------------------------------- #
# Targets + outcomes
# --------------------------------------------------------------------------- #


@dataclass(frozen=True, slots=True)
class KillTarget:
    """One live thing to stop, with every handle we could resolve for it.

    A target is normally a Heddle run (``run_id`` set); a labjobs job with no
    linked Heddle run stands alone (``run_id`` empty, ``labjobs_job_id`` set).
    ``container`` / ``pid`` are the forceful handles; ``registry`` records which
    enumerator (or both) surfaced it.
    """

    run_id: str = ""
    labjobs_job_id: str | None = None
    container: str | None = None
    pid: int | None = None
    host: str | None = None
    agent: str | None = None
    kind: str | None = None
    deployed: bool = False
    registry: str = "heddle"

    @property
    def key(self) -> str:
        """Dedupe/merge key — the Heddle run id, else the labjobs job id."""
        return self.run_id or f"labjob:{self.labjobs_job_id}"

    def describe(self) -> str:
        bits = [self.key]
        if self.agent:
            bits.append(f"agent={self.agent}")
        if self.container:
            bits.append(f"container={self.container}")
        if self.pid:
            bits.append(f"pid={self.pid}@{self.host or '?'}")
        if self.labjobs_job_id and self.labjobs_job_id != self.run_id:
            bits.append(f"job={self.labjobs_job_id[-8:]}")
        return "  ".join(bits)


@dataclass(frozen=True, slots=True)
class KillOutcome:
    """What the switch did to one target, and whether it is stopped now.

    ``actions`` is the ordered escalation ledger (e.g. ``["interrupt: published",
    "podman-kill: ok", "log: RunErrored@42"]``). ``stopped`` is the switch's
    verdict that this target is no longer running; ``errors`` collects any layer
    that failed so a partial stop is never silent.
    """

    target: KillTarget
    actions: tuple[str, ...] = ()
    errors: tuple[str, ...] = ()
    stopped: bool = False

    def as_dict(self) -> dict[str, Any]:
        return {
            "key": self.target.key,
            "run_id": self.target.run_id,
            "labjobs_job_id": self.target.labjobs_job_id,
            "container": self.target.container,
            "pid": self.target.pid,
            "actions": list(self.actions),
            "errors": list(self.errors),
            "stopped": self.stopped,
        }


@dataclass(frozen=True, slots=True)
class KillReport:
    """The auditable result of one trigger: who/when/why + per-target outcomes."""

    reason: str
    actor: str
    at: datetime
    dry_run: bool
    outcomes: tuple[KillOutcome, ...]

    @property
    def target_count(self) -> int:
        return len(self.outcomes)

    @property
    def stopped_count(self) -> int:
        return sum(1 for o in self.outcomes if o.stopped)

    @property
    def error_count(self) -> int:
        return sum(1 for o in self.outcomes if o.errors)

    def as_dict(self) -> dict[str, Any]:
        return {
            "reason": self.reason,
            "actor": self.actor,
            "at": self.at.isoformat(),
            "dry_run": self.dry_run,
            "target_count": self.target_count,
            "stopped_count": self.stopped_count,
            "error_count": self.error_count,
            "outcomes": [o.as_dict() for o in self.outcomes],
        }


# --------------------------------------------------------------------------- #
# Envelope-only status/handle folding (validation-proof — the liveness lesson)
# --------------------------------------------------------------------------- #


def _fold_run(events: list[Event]) -> tuple[RunStatus, dict[str, Any]]:
    """Fold a run's log into (coarse status, first RunStarted payload dict).

    Reads the event **envelope only** (``type`` + raw payload dict) so a single
    historical event with an extra payload field can never crash the fleet scan —
    the same total-over-history discipline as :mod:`lab.heddle.runs.liveness`. The
    RunStarted payload is where a deployed run records its ``container``/``pid``/
    ``host``/``agent``/``asb_digest`` (additive, replay-safe keys).
    """
    status = RunStatus.IDLE
    started: dict[str, Any] = {}
    for ev in events:
        match ev.type:
            case EventType.RUN_STARTED:
                status = RunStatus.RUNNING
                if not started:
                    started = dict(ev.payload)
            case EventType.RUN_PAUSED:
                status = RunStatus.PAUSED
            case EventType.RUN_RESUMED:
                status = RunStatus.RUNNING
            case EventType.RUN_FINISHED:
                status = RunStatus.FINISHED
            case EventType.RUN_ERRORED:
                status = RunStatus.ERRORED
            case _:
                pass
    return status, started


def _pid_from(payload: dict[str, Any]) -> int | None:
    raw = payload.get("pid")
    if raw is None or raw == "":
        return None
    try:
        return int(raw)
    except (TypeError, ValueError):
        return None


# --------------------------------------------------------------------------- #
# The kill switch
# --------------------------------------------------------------------------- #


class KillSwitch:
    """Fleet emergency stop: enumerate live runs, then escalate to a real kill.

    Every side effect is an injected seam so the orchestration is fully testable
    offline:

    - ``store`` — the Heddle run source (Postgres :class:`EventStore` in prod, a
      :class:`ListSink` in tests).
    - ``bus`` — the command bus for the cooperative ``interrupt`` (optional; a
      ``None`` bus skips the in-band layer and relies on the forceful one).
    - ``labjobs`` — the :class:`LabjobsGateway` (durable registry + terminate).
    - ``container_killer`` — the :class:`ContainerKiller` (``podman kill``).
    - ``pid_killer`` — ``os.kill``-shaped callable, used only for local-host pids.
    """

    def __init__(
        self,
        store: RunSource,
        *,
        bus: Bus | None = None,
        labjobs: LabjobsGateway | None = None,
        container_killer: ContainerKiller | None = None,
        pid_killer: Callable[[int, int], None] = os.kill,
        local_hosts: frozenset[str] = LOCAL_HOSTS,
        scan_limit: int = DEFAULT_SCAN_LIMIT,
    ) -> None:
        self.store = store
        self.bus = bus
        self.labjobs: LabjobsGateway = labjobs if labjobs is not None else DefaultLabjobs()
        self.container_killer: ContainerKiller = (
            container_killer if container_killer is not None else SubprocessContainerKiller()
        )
        self.pid_killer = pid_killer
        self.local_hosts = local_hosts
        self.scan_limit = scan_limit

    # -- enumeration -------------------------------------------------------- #

    def enumerate(self, *, deployed_only: bool = False) -> list[KillTarget]:
        """Every live kill target across both registries, merged by run.

        A Heddle run is *deployed* when its RunStarted carries an ``asb_digest``
        (the ADR-079 deployed==certified==run chain). ``deployed_only`` narrows the
        Heddle side to those runs; the default is a **true fleet stop** — the
        safest reading of an emergency "stop everything".
        """
        targets: dict[str, KillTarget] = {}

        # Heddle runs (running/paused), status + handles folded envelope-only.
        for summary in self._active_summaries():
            events = self.store.replay(summary.run_id)
            status, started = _fold_run(events)
            if status not in ACTIVE_STATUSES:
                continue
            deployed = bool(started.get("asb_digest"))
            if deployed_only and not deployed:
                continue
            targets[summary.run_id] = KillTarget(
                run_id=summary.run_id,
                container=_first_str(started, CONTAINER_KEYS),
                pid=_pid_from(started),
                host=(str(started["host"]) if started.get("host") else None),
                agent=(str(started["agent"]) if started.get("agent") else summary.agent),
                deployed=deployed,
                registry="heddle",
            )

        # labjobs — merge onto the linked Heddle run, or stand alone.
        for job in self.labjobs.running():
            linked = job.run_id or ""
            if linked and linked in targets:
                base = targets[linked]
                targets[linked] = KillTarget(
                    run_id=base.run_id,
                    labjobs_job_id=job.job_id,
                    container=base.container or job.container,
                    pid=base.pid or job.pid,
                    host=base.host or job.host,
                    agent=base.agent,
                    kind=job.kind,
                    deployed=base.deployed,
                    registry="heddle+labjobs",
                )
                continue
            if deployed_only and linked and linked not in targets:
                # A job linked to a run we filtered out (non-deployed) — skip.
                continue
            key = linked or f"labjob:{job.job_id}"
            targets.setdefault(
                key,
                KillTarget(
                    run_id=linked,
                    labjobs_job_id=job.job_id,
                    container=job.container,
                    pid=job.pid,
                    host=job.host,
                    kind=job.kind,
                    registry="labjobs",
                ),
            )

        return list(targets.values())

    def _active_summaries(self) -> list[RunSummary]:
        """Running/paused Heddle runs in the scan window (best-effort)."""
        try:
            summaries = self.store.list_runs(self.scan_limit)
        except Exception:
            logger.warning("kill-switch: store.list_runs failed — Heddle scan degraded")
            return []
        return [s for s in summaries if s.status in ACTIVE_STATUSES]

    # -- triggering --------------------------------------------------------- #

    def trigger(
        self,
        *,
        reason: str,
        actor: str,
        deployed_only: bool = False,
        dry_run: bool = False,
    ) -> KillReport:
        """Stop every live target for real. Auditable, idempotent.

        ``reason``/``actor`` are recorded (with the timestamp) in the Heddle
        ``RunErrored`` payload, the labjobs ``job.terminate`` event, and the
        returned :class:`KillReport`. ``dry_run`` enumerates + plans without
        touching anything.
        """
        at = _now()
        targets = self.enumerate(deployed_only=deployed_only)
        outcomes = tuple(
            self._kill_one(t, reason=reason, actor=actor, dry_run=dry_run, at=at) for t in targets
        )
        report = KillReport(reason=reason, actor=actor, at=at, dry_run=dry_run, outcomes=outcomes)
        logger.info(
            "kill-switch %s by %s: %d targets, %d stopped, %d with errors (%s)",
            "DRY-RUN" if dry_run else "FIRED",
            actor,
            report.target_count,
            report.stopped_count,
            report.error_count,
            reason,
        )
        return report

    def _kill_one(
        self,
        target: KillTarget,
        *,
        reason: str,
        actor: str,
        dry_run: bool,
        at: datetime,
    ) -> KillOutcome:
        actions: list[str] = []
        errors: list[str] = []

        if dry_run:
            actions.append("PLAN: cooperative interrupt/terminate")
            if target.container:
                actions.append(f"PLAN: podman kill --signal KILL {target.container}")
            if target.pid and self._is_local(target.host):
                actions.append(f"PLAN: SIGKILL pid {target.pid}")
            if target.run_id:
                actions.append("PLAN: append terminal RunErrored (reconcile)")
            return KillOutcome(target=target, actions=tuple(actions), stopped=False)

        # 1. Cooperative in-band — Heddle interrupt + labjobs terminate.
        if target.run_id and self.bus is not None:
            self._cooperative_interrupt(
                target.run_id, reason=reason, actions=actions, errors=errors
            )
        if target.labjobs_job_id:
            ok, detail = self.labjobs.terminate(target.labjobs_job_id, reason=reason, actor=actor)
            actions.append(f"labjobs-terminate: {detail}")
            if not ok:
                errors.append(f"labjobs-terminate: {detail}")

        # 2. Forceful — the layer that reaches an orphan container / wedged pid.
        container_ok = self._force_container(target, actions=actions, errors=errors)
        pid_ok = self._force_pid(target, actions=actions, errors=errors)

        # 3. Reconcile the Heddle log (idempotent — skip if already terminal).
        log_ok = self._reconcile_log(
            target, reason=reason, actor=actor, at=at, actions=actions, errors=errors
        )

        # "Stopped" = we forcefully reached it, OR (no forceful handle existed and)
        # we recorded a terminal fact / labjobs terminate. A target with a container
        # handle we failed to kill is NOT considered stopped — a partial stop is loud.
        had_force = bool(target.container) or bool(target.pid and self._is_local(target.host))
        forceful_ok = (target.container is None or container_ok) and (
            not (target.pid and self._is_local(target.host)) or pid_ok
        )
        stopped = (
            forceful_ok if had_force else (log_ok or bool(target.labjobs_job_id and not errors))
        )
        return KillOutcome(
            target=target, actions=tuple(actions), errors=tuple(errors), stopped=stopped
        )

    # -- escalation layers -------------------------------------------------- #

    def _cooperative_interrupt(
        self, run_id: str, *, reason: str, actions: list[str], errors: list[str]
    ) -> None:
        assert self.bus is not None
        cmd = Command.new(
            run_id,
            CommandKind.INTERRUPT,
            source="controller",  # == KILL_SOURCE; literal for the Command source type
            payload={"reason": f"kill-switch: {reason}"},
        )
        stream_id = publish_command(self.bus, cmd)
        if stream_id is None:
            actions.append("interrupt: bus down (skipped)")
        else:
            actions.append(f"interrupt: published {cmd.id[-8:]}")

    def _force_container(
        self, target: KillTarget, *, actions: list[str], errors: list[str]
    ) -> bool:
        if not target.container:
            return True  # nothing to force; not a failure
        ok, detail = self.container_killer.kill(target.container)
        actions.append(f"podman-kill[{target.container}]: {detail}")
        if not ok:
            errors.append(f"podman-kill[{target.container}]: {detail}")
        return ok

    def _force_pid(self, target: KillTarget, *, actions: list[str], errors: list[str]) -> bool:
        if not target.pid:
            return True
        if not self._is_local(target.host):
            actions.append(f"pid {target.pid}@{target.host}: remote, not signalled")
            return True  # can't reach a remote pid; the container layer covers it
        try:
            self.pid_killer(target.pid, signal.SIGKILL)
            actions.append(f"SIGKILL: pid {target.pid}")
            return True
        except ProcessLookupError:
            actions.append(f"SIGKILL: pid {target.pid} already gone")
            return True
        except OSError as exc:
            actions.append(f"SIGKILL: pid {target.pid} failed: {exc}")
            errors.append(f"SIGKILL pid {target.pid}: {exc}")
            return False

    def _reconcile_log(
        self,
        target: KillTarget,
        *,
        reason: str,
        actor: str,
        at: datetime,
        actions: list[str],
        errors: list[str],
    ) -> bool:
        if not target.run_id:
            return False
        try:
            events = self.store.replay(target.run_id)
        except Exception as exc:
            errors.append(f"log-replay: {exc}")
            return False
        status, _ = _fold_run(events)
        if status not in ACTIVE_STATUSES:
            actions.append(f"log: already {status.value} (no append)")
            return False
        ev = Event.new(
            target.run_id,
            EventType.RUN_ERRORED,
            KILL_SOURCE,
            {
                "error": f"kill-switch: {reason}",
                "kill_switch": True,
                "actor": actor,
                "reason": reason,
                "at": at.isoformat(),
            },
            caused_by=events[-1].id if events else None,
        )
        try:
            stored = self.store.append_event(ev)
        except Exception as exc:
            errors.append(f"log-append: {exc}")
            return False
        actions.append(f"log: RunErrored@{stored.seq}")
        return True

    def _is_local(self, host: str | None) -> bool:
        return (host or "") in self.local_hosts


# --------------------------------------------------------------------------- #
# CLI — `heddle kill-switch list` / `heddle kill-switch fire` (wired via register)
# --------------------------------------------------------------------------- #


def _open_store() -> RunSource:
    """Build the production store (seam — tests construct KillSwitch directly)."""
    from lab.heddle.runs.store import EventStore

    store = EventStore(bus=Bus())
    store.ensure_schema()
    return store


def register(app: typer.Typer) -> None:
    """Attach the ``heddle kill-switch`` sub-commands to ``app`` (call from cli.py)."""
    ks_app = typer.Typer(
        no_args_is_help=True,
        help="Fleet emergency stop: kill every live deployed-agent run for real.",
    )

    @ks_app.command("list")
    def list_targets(
        deployed_only: bool = typer.Option(
            False, "--deployed-only", help="Only runs started from a certified Bundle (asb_digest)."
        ),
        json_out: bool = typer.Option(False, "--json", help="Emit JSON instead of a table."),
    ) -> None:
        """Enumerate live kill targets across the Heddle + labjobs registries."""
        import json as _json

        ks = KillSwitch(_open_store(), bus=Bus())
        targets = ks.enumerate(deployed_only=deployed_only)
        if json_out:
            typer.echo(
                _json.dumps(
                    [
                        {
                            "key": t.key,
                            "run_id": t.run_id,
                            "labjobs_job_id": t.labjobs_job_id,
                            "container": t.container,
                            "pid": t.pid,
                            "host": t.host,
                            "agent": t.agent,
                            "deployed": t.deployed,
                            "registry": t.registry,
                        }
                        for t in targets
                    ],
                    indent=2,
                )
            )
            return
        if not targets:
            typer.echo("(no live targets)")
            return
        for t in targets:
            reach = "FORCE" if (t.container or t.pid) else "coop-only"
            typer.echo(f"{reach:9} {t.registry:14} {t.describe()}")
        typer.echo(f"\n{len(targets)} live target(s)")

    @ks_app.command("fire")
    def fire(
        reason: str = typer.Option(..., "--reason", "-r", help="Why (recorded in the audit)."),
        actor: str = typer.Option("human", "--actor", help="Who is firing (audit)."),
        deployed_only: bool = typer.Option(
            False, "--deployed-only", help="Only certified-Bundle runs."
        ),
        dry_run: bool = typer.Option(False, "--dry-run", help="Show the plan; touch nothing."),
        yes: bool = typer.Option(False, "--yes", "-y", help="Skip the confirmation prompt."),
        json_out: bool = typer.Option(False, "--json", help="Emit the report as JSON."),
    ) -> None:
        """Stop every live deployed-agent run for real (podman kill + reconcile)."""
        import json as _json

        ks = KillSwitch(_open_store(), bus=Bus())
        if not dry_run and not yes:
            targets = ks.enumerate(deployed_only=deployed_only)
            typer.echo(f"About to KILL {len(targets)} live target(s):")
            for t in targets:
                typer.echo(f"  - {t.describe()}")
            if not typer.confirm("Fire the fleet kill switch?"):
                typer.echo("aborted")
                raise typer.Exit(code=1)
        report = ks.trigger(
            reason=reason, actor=actor, deployed_only=deployed_only, dry_run=dry_run
        )
        if json_out:
            typer.echo(_json.dumps(report.as_dict(), indent=2))
            return
        verb = "DRY-RUN" if report.dry_run else "FIRED"
        typer.echo(
            f"kill-switch {verb}: {report.target_count} target(s), "
            f"{report.stopped_count} stopped, {report.error_count} with errors"
        )
        for o in report.outcomes:
            mark = "ok" if o.stopped else ("PLAN" if report.dry_run else "PARTIAL")
            typer.echo(f"[{mark:7}] {o.target.key}")
            for a in o.actions:
                typer.echo(f"    {a}")
            for e in o.errors:
                typer.echo(f"    ERROR {e}")
        if report.error_count and not report.dry_run:
            raise typer.Exit(code=1)

    app.add_typer(ks_app, name="kill-switch")
