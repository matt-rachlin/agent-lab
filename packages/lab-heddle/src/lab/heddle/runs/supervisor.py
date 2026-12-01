"""Run supervisor — the shared spawn core behind every steerable-run surface.

The web dashboard (:mod:`lab.heddle.runs.web`) and the MCP control surface
(:mod:`lab.heddle.runs.control_server`) both need to *spawn* an agent run and hand back a
receipt without blocking on it, while the run stays fully steerable from any
surface (pause / interrupt / approve / kill_subtree reach it over the same
command channel). This module is that one shared component: a bounded
:class:`~concurrent.futures.ThreadPoolExecutor` fronted by a small in-memory
handle map, wiring each spawned run EXACTLY the way ``heddle run`` (``cli.py``)
does — same ``Bus`` + ``EventStore`` backbone, same steering (``active_policy``
+ ``TrustStore.default``), so a spawned run's confirmation gate and command
drain behave identically to a CLI run.

Design mirrors :class:`lab.heddle.runs.serve.PipelineServer`:

- **Bounded concurrency, loud shed.** ``max_concurrent`` is the pool width;
  ``max_queue`` is the *extra* depth beyond the running slots. A ``spawn`` that
  would push queued+running past ``max_concurrent + max_queue`` raises
  :class:`QueueFull` (surfaces map it to HTTP 429) rather than silently growing
  an unbounded queue.
- **The handle map is a routing cache, not the record.** The durable truth is
  the event log every run emits; finished handles are FIFO-capped
  (:data:`_RETAIN_FINISHED`) so a long-lived process does not retain a handle
  per run forever.
- **Gate-not-bypass.** ``source`` ("human" / "controller") is recorded on the
  handle for audit but grants *nothing*: a spawned run with a ``Steering`` bound
  blocks at its confirmation gate awaiting an explicit ``approve``. Spawning
  confers zero approval authority on what the run later proposes — the supervisor
  never touches ``unattended_confirm`` (it stays the worker default: fail-closed).

The public API (``SpawnReceipt``, ``ActiveRun``, ``RunSupervisor``) is a contract
other packages build against — signatures are stable.
"""

from __future__ import annotations

import threading
import time
from collections import OrderedDict, deque
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from lab.heddle.runs import registry
from lab.heddle.runs.bus import Bus
from lab.heddle.runs.commands import Steering
from lab.heddle.runs.policy import active_policy, assert_secure_command_bus
from lab.heddle.runs.signing import TrustStore
from lab.heddle.runs.store import EventStore, RunStatus
from lab.heddle.runs.worker import (
    DEFAULT_MAX_TURNS,
    STUB_MODEL,
    AgentSpec,
    StubLLM,
    default_stub_script,
    run_worker,
)
from ulid import ULID

if TYPE_CHECKING:
    from lab.heddle.runs.commands import FactStore

#: How many *terminal* (finished/errored) handles to retain before FIFO
#: eviction — the event log is the durable record, this map is a routing cache.
_RETAIN_FINISHED = 256

#: A factory turning a run's :class:`~heddle.bus.Bus` into the sink the worker (and
#: its steering handler) append to. The default builds a schema-ensured
#: :class:`~heddle.store.EventStore`; tests inject a ``ListSink`` factory.
StoreFactory = Callable[[Bus], "FactStore"]
#: A factory for the per-run :class:`~heddle.bus.Bus` (default: a fresh ``Bus()``).
BusFactory = Callable[[], Bus]


class SpawnError(Exception):
    """A spawn could not be admitted — unknown spec/version or bad input.

    Fail-closed: nothing is submitted to the pool and no handle is created, so a
    rejected spawn leaks no state. Surfaces map it to a 4xx.
    """


class QueueFull(SpawnError):
    """The pool + bounded queue are saturated. Surfaces map this to HTTP 429."""

    def __init__(self, inflight: int, capacity: int) -> None:
        super().__init__(f"queue full: {inflight} in flight, capacity {capacity}")
        self.inflight = inflight
        self.capacity = capacity


@dataclass(frozen=True)
class SpawnReceipt:
    """The immediate handle returned by :meth:`RunSupervisor.spawn`.

    Never blocks on the run: ``run_id`` is the durable key every surface uses to
    watch / steer the run over the shared bus + log.
    """

    run_id: str
    spec_name: str
    version: str
    model_id: str


@dataclass(frozen=True)
class ActiveRun:
    """A point-in-time view of one spawned run's supervisor-side state."""

    run_id: str
    spec_name: str
    state: str  # "queued" | "running" | "finished" | "errored"
    started_at: float  # time.time() at submit


@dataclass
class _Handle:
    """The supervisor's in-memory routing handle over one spawned run."""

    run_id: str
    spec_name: str
    source: str
    started_at: float
    state: str = "queued"
    error: str | None = None
    done: threading.Event = field(default_factory=threading.Event)


def _default_store_factory(bus: Bus) -> FactStore:
    """Default sink: a schema-ensured Postgres-backed :class:`EventStore`."""
    store = EventStore(bus=bus)
    store.ensure_schema()
    return store


class RunSupervisor:
    """Spawn steerable agent runs on a bounded pool; hand back receipts at once.

    ``store_factory`` / ``bus_factory`` are injection seams (the offline test path
    passes a ``ListSink`` factory + a fakeredis-backed ``Bus`` factory); the
    defaults build the real Postgres+Valkey backbone. ``max_concurrent`` caps the
    pool width; ``max_queue`` is the extra queue depth beyond the running slots —
    a spawn past ``max_concurrent + max_queue`` raises :class:`QueueFull`.
    """

    def __init__(
        self,
        *,
        store_factory: StoreFactory | None = None,
        bus_factory: BusFactory | None = None,
        max_concurrent: int = 4,
        max_queue: int = 16,
    ) -> None:
        if max_concurrent < 1:
            raise ValueError("max_concurrent must be >= 1")
        if max_queue < 0:
            raise ValueError("max_queue must be >= 0")
        self._store_factory: StoreFactory = store_factory or _default_store_factory
        self._bus_factory: BusFactory = bus_factory or Bus
        self.max_concurrent = max_concurrent
        self.max_queue = max_queue
        #: queued + running would exceed this → QueueFull (pool width + queue depth).
        self._capacity = max_concurrent + max_queue

        self._executor = ThreadPoolExecutor(
            max_workers=max_concurrent, thread_name_prefix="heddle-spawn"
        )
        self._lock = threading.Lock()
        self._handles: OrderedDict[str, _Handle] = OrderedDict()
        self._finished: deque[str] = deque()
        #: queued + running — the count a spawn checks against ``_capacity``.
        self._inflight = 0

    # -- spawn -------------------------------------------------------------- #

    def spawn(
        self,
        spec_name: str,
        input: str,
        *,
        version: str | None = None,
        stub: bool = False,
        max_turns: int | None = None,
        source: str = "human",
    ) -> SpawnReceipt:
        """Resolve ``spec_name`` and submit a steerable run; return at once.

        Fail-closed: an unknown spec/version raises :class:`SpawnError` (nothing
        submitted, no handle). A saturated pool raises :class:`QueueFull`. On
        success the run is submitted to the pool and a :class:`SpawnReceipt` is
        returned immediately — the call never blocks on the run.
        """
        try:
            resolved = registry.resolve(spec_name, version)
        except KeyError as exc:
            message = str(exc.args[0]) if exc.args else str(exc)
            raise SpawnError(message) from exc

        spec = resolved.spec
        run_id = f"run-{ULID()}"

        # max_turns: explicit arg wins; else the spec's own cap if it has one
        # (getattr — the field is being added to AgentSpec concurrently); else the
        # worker's default.
        turns = max_turns
        if turns is None:
            turns = getattr(spec, "max_turns", None)
        if turns is None:
            turns = DEFAULT_MAX_TURNS

        # Build the run's backbone + steering EXACTLY like cli.py's `run`:
        #   bus → store(bus) → Steering.for_run(bus, store, run_id,
        #                        policy=active_policy(), trust_store=TrustStore.default())
        # so the confirmation gate + command drain (interrupt / kill_subtree /
        # approve published by ANY surface) reach the spawned run identically.
        bus = self._bus_factory()
        store = self._store_factory(bus)
        # HEDDLE-02: a production command drain must not run against a non-loopback,
        # password-less Valkey (ADR-064 F1). Fail closed here — before any turn —
        # unless HEDDLE_ALLOW_INSECURE_CONTROL is set (logged). In-process buses
        # (fakeredis / injected clients in tests) are trusted transport and pass.
        assert_secure_command_bus(bus, context=f"spawn {spec.name} ({run_id})")
        run_policy, _policy_src = active_policy()
        steering = Steering.for_run(
            bus, store, run_id, policy=run_policy, trust_store=TrustStore.default()
        )
        # `--stub` path, mirrored from cli.py: a scripted StubLLM offline, else
        # None (the worker picks the live client via make_llm).
        llm = StubLLM(default_stub_script(spec)) if stub else None
        model_id = STUB_MODEL if stub else spec.model_id

        handle = _Handle(
            run_id=run_id,
            spec_name=spec.name,
            source=source,
            started_at=time.time(),
        )
        with self._lock:
            if self._inflight >= self._capacity:
                raise QueueFull(self._inflight, self._capacity)
            self._inflight += 1
            self._handles[run_id] = handle

        self._executor.submit(self._drive, handle, spec, input, store, steering, llm, turns)
        return SpawnReceipt(
            run_id=run_id,
            spec_name=spec.name,
            version=resolved.version,
            model_id=model_id,
        )

    # -- pool-thread body --------------------------------------------------- #

    def _drive(
        self,
        handle: _Handle,
        spec: AgentSpec,
        input: str,
        store: FactStore,
        steering: Steering,
        llm: StubLLM | None,
        max_turns: int,
    ) -> None:
        """Worker-thread body: run the spawned agent, record the terminal state.

        Skills are OFF for spawned runs (a surface can add them later); hooks and
        MCP are none. ``unattended_confirm`` is left at the worker default
        (fail-closed) — spawning grants no approval authority. Any exception is
        caught so it can never kill the pool thread silently: the ``repr`` is
        stored on the handle and the state becomes ``"errored"``.
        """
        with self._lock:
            handle.state = "running"
        try:
            state = run_worker(
                spec,
                input,
                store,  # FactStore is structurally a RunSink (append_event)
                llm=llm,
                run_id=handle.run_id,
                steering=steering,
                max_turns=max_turns,
                skills=None,
                hooks=None,
                mcp_host=None,
            )
        except Exception as exc:  # never let a run error kill the pool thread
            self._finish(handle, "errored", error=repr(exc))
        else:
            new_state = "errored" if state.status is RunStatus.ERRORED else "finished"
            self._finish(handle, new_state)

    def _finish(self, handle: _Handle, state: str, *, error: str | None = None) -> None:
        """Move a handle to a terminal state, decrement inflight, FIFO-evict."""
        with self._lock:
            handle.state = state
            if error is not None:
                handle.error = error
            self._inflight -= 1
            self._finished.append(handle.run_id)
            while len(self._finished) > _RETAIN_FINISHED:
                evicted = self._finished.popleft()
                self._handles.pop(evicted, None)
        handle.done.set()

    # -- introspection ------------------------------------------------------ #

    def active(self) -> list[ActiveRun]:
        """Every retained run, newest first (includes finished/errored)."""
        with self._lock:
            handles = list(self._handles.values())
        return [
            ActiveRun(
                run_id=h.run_id,
                spec_name=h.spec_name,
                state=h.state,
                started_at=h.started_at,
            )
            for h in reversed(handles)
        ]

    def owns(self, run_id: str) -> bool:
        """Whether ``run_id`` was spawned here and is still retained."""
        with self._lock:
            return run_id in self._handles

    def wait(self, run_id: str, timeout: float | None = None) -> bool:
        """Block until the run reaches a terminal state (for tests / e2e).

        Returns ``True`` if the run terminated (finished or errored) before the
        timeout, ``False`` on timeout or an unknown ``run_id``.
        """
        with self._lock:
            handle = self._handles.get(run_id)
        if handle is None:
            return False
        return handle.done.wait(timeout)

    # -- lifecycle ---------------------------------------------------------- #

    def shutdown(self, wait: bool = False) -> None:
        """Shut the pool down. ``wait=True`` blocks until running runs drain."""
        self._executor.shutdown(wait=wait)


# --------------------------------------------------------------------------- #
# Process-wide singleton — one pool shared by web.py + control_server.py
# --------------------------------------------------------------------------- #

_default_lock = threading.Lock()
#: Single-slot holder for the process-wide supervisor (a list avoids the
#: ``global`` statement while staying lock-guarded).
_default: list[RunSupervisor] = []


def default_supervisor() -> RunSupervisor:
    """The lazily-built process-wide :class:`RunSupervisor` (one pool per process).

    Both control surfaces share it so a run spawned from the web dashboard is
    steerable from the MCP surface and vice versa — one bounded pool, one handle
    map, one shed policy.
    """
    with _default_lock:
        if not _default:
            _default.append(RunSupervisor())
        return _default[0]
