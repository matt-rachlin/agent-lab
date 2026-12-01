"""Lab-agent SDK shim: ``Consultation`` + ``agent_run`` (R30-R31, design §7).

A lab-built agent imports this to (a) issue consults programmatically and
(b) report its own ``lab.agent.*`` lifecycle onto the ``council:*`` bus with
the correlation spine. It mirrors the shape and silent-no-op semantics of
:class:`lab.platform.labjobs.Job`::

    from lab.council import Consultation, agent_run

    with agent_run("stats_consultant", role="delegate") as run:
        with Consultation(mode="advise", tag="math", session_id=run.session_id) as c:
            answer = c.ask("Is this estimator unbiased? …")
        c.outcome(changed=True, note="switched to the robust estimator")

**Indistinguishability (R31).** ``.ask`` calls the *same* :func:`engine.consult`
the CLI uses — it persists the ``consultations`` row and emits ``consult.start`` /
``consult.end`` exactly as a CLI consult would, so lab-agent and Claude-Code
consults are indistinguishable in the ledger and TUI aggregates. The SDK adds
one further ``lab.agent.consult`` event carrying the agent context on top.

**Nesting.** ``agent_run`` publishes ``lab.agent.start`` / ``lab.agent.end`` and,
while active, is recorded in a :class:`contextvars.ContextVar`. A
:class:`Consultation` constructed inside a run inherits the run's ``session_id``
and takes the run's own node id (``lab-agent-<uuid>``) as its ``parent_id`` — so
the TUI nests consults under the agent node exactly like Claude-Code agents
(design §4 correlation spine, R22).

**Silent-no-op.** All bus emission is best-effort via :func:`bus.emit_event`
(a dead Valkey never raises); ledger writes are the durable path (R26).
"""

from __future__ import annotations

import contextvars
import time
import uuid
from types import TracebackType
from typing import TYPE_CHECKING, Literal

from lab.council.bus import Bus, emit_event
from lab.council.ledger import queries

if TYPE_CHECKING:
    from lab.council.engine import ConsultResult
    from lab.council.registry import Mode, Registry

# The run active on the current context, if any. A ``Consultation`` created
# inside an ``agent_run`` reads this to inherit the run's session_id and to
# stitch itself beneath the run's node via ``parent_id`` (R22, design §4).
_current_run: contextvars.ContextVar[AgentRun | None] = contextvars.ContextVar(
    "council_current_run", default=None
)


class ConsultationError(RuntimeError):
    """Raised for SDK misuse (e.g. ``.outcome()`` before any ``.ask()``)."""


class AgentRun:
    """A lab-agent lifecycle span emitting ``lab.agent.start`` / ``.end`` (R30).

    Construct via :func:`agent_run`. Exposes ``.session_id`` (the correlation
    spine's run id — generated as ``lab-<name>-<8hex>`` when not given),
    ``.id`` (this agent node's id, ``lab-agent-<uuid>``, used as the
    ``parent_id`` of consults created inside the run), and ``.parent_id`` (the
    spawning run's node id when nested, else ``None``).
    """

    def __init__(self, name: str, *, role: str = "", session_id: str | None = None) -> None:
        self.name = name
        self.role = role
        self.session_id = session_id or f"lab-{name}-{uuid.uuid4().hex[:8]}"
        self.id = f"lab-agent-{uuid.uuid4().hex}"
        self.parent_id: str | None = None
        self._bus: Bus | None = None
        self._start_monotonic: float | None = None
        self._token: contextvars.Token[AgentRun | None] | None = None

    def __enter__(self) -> AgentRun:
        outer = _current_run.get()
        if outer is not None and self.parent_id is None:
            self.parent_id = outer.id
        self._bus = Bus()
        self._start_monotonic = time.monotonic()
        emit_event(
            "lab.agent.start",
            session_id=self.session_id,
            parent_id=self.parent_id,
            payload={"agent_name": self.name, "role": self.role, "agent_id": self.id},
            bus=self._bus,
        )
        self._token = _current_run.set(self)
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> Literal[False]:
        ok = exc_type is None
        started = self._start_monotonic if self._start_monotonic is not None else time.monotonic()
        duration_ms = int((time.monotonic() - started) * 1000)
        try:
            emit_event(
                "lab.agent.end",
                session_id=self.session_id,
                parent_id=self.parent_id,
                payload={
                    "agent_name": self.name,
                    "role": self.role,
                    "ok": ok,
                    "duration_ms": duration_ms,
                    "agent_id": self.id,
                },
                bus=self._bus,
            )
        finally:
            if self._token is not None:
                _current_run.reset(self._token)
                self._token = None
        # Never suppress: an exception in the agent body must propagate.
        return False


def agent_run(name: str, role: str = "", session_id: str | None = None) -> AgentRun:
    """Open a lab-agent lifecycle span (context manager, R30).

    Emits ``lab.agent.start`` on enter and ``lab.agent.end`` on exit
    (``ok=False`` when leaving on an exception). ``session_id`` defaults to
    ``lab-<name>-<8hex>``. Mirrors the ``labjobs.Job`` call shape.
    """
    return AgentRun(name, role=role, session_id=session_id)


class Consultation:
    """A consult helper/context that shares :func:`engine.consult` (R30-R31).

    Each :meth:`ask` runs one full consult (resolve → LiteLLM → persist ledger
    row → emit ``consult.*``) and additionally emits ``lab.agent.consult`` with
    the agent context. ``.id`` tracks the most recent consultation, ``.ids``
    the full list; :meth:`outcome` closes the loop on the ledger.
    """

    def __init__(
        self,
        mode: Mode,
        tag: str,
        session_id: str | None = None,
        parent_id: str | None = None,
        model: str | None = None,
        max_tokens: int = 4096,
        synthesizer: str | None = None,
        panel_n: int = 3,
    ) -> None:
        run = _current_run.get()
        self.mode: Mode = mode
        self.tag = tag
        # Inherit the enclosing run's spine when not explicitly given so the
        # TUI nests this consult under the agent node (design §4, R22).
        self.session_id = (
            session_id if session_id is not None else (run.session_id if run else None)
        )
        self.parent_id = parent_id if parent_id is not None else (run.id if run else None)
        self.model = model
        self.max_tokens = max_tokens
        self.synthesizer = synthesizer
        self.panel_n = panel_n
        # Agent context for the ``lab.agent.consult`` payload.
        self._agent_name = run.name if run else None
        self._agent_role = run.role if run else None
        self.id: uuid.UUID | None = None
        self.ids: list[uuid.UUID] = []
        self.results: list[ConsultResult] = []
        self._bus = Bus()
        self._registry = self._build_registry(synthesizer)

    @staticmethod
    def _build_registry(synthesizer: str | None) -> Registry | None:
        """When a per-consult synthesizer is requested, load the registry and
        override its ``panel_synthesizer`` so ``engine.consult`` uses it; else
        return ``None`` and let the engine load the default registry."""
        if synthesizer is None:
            return None
        from lab.council.registry import default_registry_path, load_registry

        reg = load_registry(default_registry_path())
        return reg.model_copy(update={"panel_synthesizer": synthesizer})

    def __enter__(self) -> Consultation:
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> Literal[False]:
        # ``.outcome`` is intentionally usable after the block, so nothing is
        # torn down here; never suppress an exception in the caller's body.
        return False

    def ask(self, task: str) -> str:
        """Run one consult and return its answer (R31).

        Delegates to :func:`engine.consult` — the same code path (and the same
        ledger writes) the CLI uses — then emits ``lab.agent.consult``.
        """
        from lab.council import engine

        result = engine.consult(
            mode=self.mode,
            task=task,
            tag=self.tag,
            model_override=self.model,
            max_tokens=self.max_tokens,
            panel_n=self.panel_n,
            session_id=self.session_id,
            parent_id=self.parent_id,
            registry=self._registry,
            bus=self._bus,
        )
        self.results.append(result)
        self.id = result.consultation_id
        self.ids.append(result.consultation_id)
        emit_event(
            "lab.agent.consult",
            session_id=self.session_id,
            parent_id=self.parent_id,
            payload={
                "consultation_id": str(result.consultation_id),
                "mode": result.mode,
                "tag": result.tag,
                "model_ids": result.model_ids,
                "tokens_in": result.tokens_in,
                "tokens_out": result.tokens_out,
                "cost_usd": result.cost_usd,
                "cost_is_estimate": result.cost_is_estimate,
                "latency_ms": result.latency_ms,
                "ok": result.ok,
                "failed_members": result.failed_members,
                "agent_name": self._agent_name,
                "agent_id": self.parent_id,
                "role": self._agent_role,
            },
            bus=self._bus,
        )
        return result.answer

    def outcome(
        self,
        changed: bool,
        note: str = "",
        *,
        consultation_id: uuid.UUID | None = None,
    ) -> None:
        """Record the outcome for a consultation (R13, R25, R31).

        Marks the latest ``.ask`` by default; pass ``consultation_id=`` to mark
        an earlier one. Usable inside or after the ``with`` block. Raises
        :class:`ConsultationError` if no consult has run.
        """
        target = consultation_id if consultation_id is not None else self.id
        if target is None:
            raise ConsultationError(
                "Consultation.outcome() called before any .ask() — nothing to mark"
            )
        queries.mark_outcome(
            consultation_id=target,
            changed=changed,
            note=note or None,
        )
