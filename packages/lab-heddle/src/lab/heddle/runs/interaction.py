"""Per-interaction trace — a full-fidelity, replayable record of ONE deployed
interaction (Wave-4 assurance, roadmap §44).

A *run* (:mod:`lab.heddle.runs.store`) is the event-sourced life of an agent; an
**interaction** is one deployed request→response cycle within it — the thing a
Bundle-backed serving path (:mod:`lab.heddle.bundle.serve`) executes when a real
user asks the agent to do something. This module gives that cycle its own durable
identity and captures every LM call, tool call + result, decision, cost and
timing at full fidelity, so the whole interaction is exportable and replayable as
a bundle and queryable after the fact.

It is built ENTIRELY on the existing event store — it adds no second source of
truth. An interaction is bracketed on the run's append-only log by an
``InteractionStarted`` / ``InteractionFinished`` pair (both carry the
``interaction_id``); every LM/tool/decision fact between them belongs to it. This
inherits the log's guarantees for free: gap-free ``seq``, append-only durability,
the HEDDLE-01 write gate, and verbatim round-trip through export/import. Because
each fact is appended durably the instant it happens, a crash mid-interaction
loses nothing but the closing bracket — the projection reports such a span
``running`` (the ExpRun incremental-persistence invariant, applied to the
interaction case).

Three surfaces:

* :class:`InteractionTrace` — the write side. ``begin`` opens the span;
  ``record_llm`` / ``record_tool`` / ``record_decision`` append full-fidelity
  facts (exact provider ``usage`` / ``latency_ms`` / ``cost_usd`` when the caller
  has them); ``finish`` closes with the roll-up. This is the general primitive the
  later assurance items (anomaly-alert, calibration, interp-suite) build on.
* :class:`InteractionSink` — a drop-in :class:`~lab.heddle.runs.worker.RunSink`
  wrapper that brackets an *existing* worker/bridge run as one interaction with no
  changes to the frozen worker loop. Timing is derived from the real event
  timestamps the loop already stamps; cost/usage from the provider fields when
  present, else the :mod:`lab.heddle.runs.stats` estimate. This is how a served
  Bundle run produces a complete trace automatically.
* the read side — :class:`InteractionRecord` + :func:`interactions_for_run`
  (projection), :func:`list_interactions` / :func:`get_interaction` /
  :func:`interaction_aggregates` (query over the store), and
  :func:`export_interaction` (an interaction-scoped ``heddle-bundle/1`` that
  re-lands + replays through the unchanged :func:`lab.heddle.runs.bundle.import_bundle`).

DAG: this is ``lab.heddle`` (top of the ADR-017 package DAG); it imports only
sideways within ``lab.heddle`` and downward — never up.
"""

from __future__ import annotations

import hashlib
import json
import logging
import tarfile
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

import typer
from lab.heddle.runs.bundle import (
    BLOBS_SUBDIR,
    BUNDLE_FORMAT,
    EVENTS_FILENAME,
    MANIFEST_FILENAME,
    AgentInfo,
    BundleError,
    BundleManifest,
)
from lab.heddle.runs.events import Event, EventType
from lab.heddle.runs.stats import (
    estimate_completion_tokens,
    estimate_cost_usd,
    estimate_prompt_tokens,
)
from ulid import ULID

if TYPE_CHECKING:
    from lab.heddle.runs.commands import FactStore
    from lab.heddle.runs.worker import RunSink

logger = logging.getLogger(__name__)

#: Payload key every span-scoped fact carries so it can be filtered to its
#: interaction directly (belt-and-braces with the seq-range bracket). It is an
#: *extra* payload key on the existing typed events (LLMResponded/ToolResponded/
#: …), which parse with ``extra="ignore"`` — so it is preserved verbatim in the
#: stored/exported raw payload while the typed view simply drops it. It NEVER
#: touches an ``LLMRequested`` payload (that would change the content address).
INTERACTION_ID_KEY = "interaction_id"


# --------------------------------------------------------------------------- #
# Fidelity value objects
# --------------------------------------------------------------------------- #


@dataclass(frozen=True)
class Usage:
    """Provider-reported token usage for one LM call (exact, not estimated)."""

    prompt_tokens: int = 0
    completion_tokens: int = 0

    @property
    def total_tokens(self) -> int:
        return self.prompt_tokens + self.completion_tokens

    def as_dict(self) -> dict[str, int]:
        return {
            "prompt_tokens": self.prompt_tokens,
            "completion_tokens": self.completion_tokens,
            "total_tokens": self.total_tokens,
        }


@dataclass(frozen=True)
class LLMCall:
    """One LM call in the trace — request, response, and its cost/timing.

    ``exact`` is ``True`` when ``usage``/``cost_usd`` came from the provider and
    ``False`` when they were estimated from text length (the ≈4-chars/token
    heuristic); ``latency_ms`` is always real wall-clock (provider-reported when
    given, else the request→response event-timestamp delta)."""

    seq: int
    model: str
    messages: list[dict[str, Any]]
    response: str
    tool_calls: list[dict[str, Any]]
    prompt_tokens: int
    completion_tokens: int
    cost_usd: float
    latency_ms: float
    cached: bool
    exact: bool
    request_hash: str | None

    @property
    def total_tokens(self) -> int:
        return self.prompt_tokens + self.completion_tokens


@dataclass(frozen=True)
class ToolCall:
    """One tool call + its result in the trace, with its wall-clock latency."""

    seq: int
    tool: str
    args: dict[str, Any]
    result: str
    ok: bool
    latency_ms: float


@dataclass(frozen=True)
class Decision:
    """A decision point in the interaction — a tool-selection turn, a model swap,
    a confirmation resolution — surfaced from the existing fact vocabulary so the
    trace never invents a parallel decision channel."""

    seq: int
    kind: str
    detail: str


@dataclass
class InteractionRecord:
    """The projected, replay-derived view of one interaction (the read side).

    A pure fold of the interaction's facts — the same span always yields the same
    record. ``status`` is ``running`` for a span whose closing bracket is missing
    (a crash), ``errored`` if a ``RunErrored`` fell in the span, else the closing
    bracket's status (``finished``)."""

    interaction_id: str
    run_id: str
    status: str = "running"
    request: str = ""
    response: str = ""
    agent: str = ""
    asb_digest: str | None = None
    started_at: datetime | None = None
    finished_at: datetime | None = None
    seq_first: int = 0
    seq_last: int = 0
    llm_calls: list[LLMCall] = field(default_factory=list)
    tool_calls: list[ToolCall] = field(default_factory=list)
    decisions: list[Decision] = field(default_factory=list)

    @property
    def duration_ms(self) -> float:
        if self.started_at is None or self.finished_at is None:
            return 0.0
        return (self.finished_at - self.started_at).total_seconds() * 1000.0

    @property
    def tokens_in(self) -> int:
        return sum(c.prompt_tokens for c in self.llm_calls)

    @property
    def tokens_out(self) -> int:
        return sum(c.completion_tokens for c in self.llm_calls)

    @property
    def total_tokens(self) -> int:
        return self.tokens_in + self.tokens_out

    @property
    def cost_usd(self) -> float:
        return sum(c.cost_usd for c in self.llm_calls)

    @property
    def exact_cost(self) -> bool:
        """True iff EVERY LM call's cost/usage was provider-exact (no estimate)."""
        return all(c.exact for c in self.llm_calls) and bool(self.llm_calls)

    def rollup(self) -> dict[str, Any]:
        """The finish-bracket roll-up (also the JSON-serializable query view)."""
        return {
            "interaction_id": self.interaction_id,
            "run_id": self.run_id,
            "status": self.status,
            "request": self.request,
            "response": self.response,
            "agent": self.agent,
            "asb_digest": self.asb_digest,
            "llm_calls": len(self.llm_calls),
            "tool_calls": len(self.tool_calls),
            "decisions": len(self.decisions),
            "tokens_in": self.tokens_in,
            "tokens_out": self.tokens_out,
            "total_tokens": self.total_tokens,
            "cost_usd": self.cost_usd,
            "exact_cost": self.exact_cost,
            "duration_ms": self.duration_ms,
            "started_at": self.started_at.isoformat() if self.started_at else None,
            "finished_at": self.finished_at.isoformat() if self.finished_at else None,
            "seq_first": self.seq_first,
            "seq_last": self.seq_last,
        }


# --------------------------------------------------------------------------- #
# Write side — the trace recorder
# --------------------------------------------------------------------------- #


def new_interaction_id() -> str:
    """A fresh, sortable interaction id (``itx-<ULID>``)."""
    return f"itx-{ULID()}"


@dataclass
class InteractionTrace:
    """Records one interaction's facts onto a run's event log at full fidelity.

    Open with :meth:`begin` (emits ``InteractionStarted``), record LM/tool/decision
    facts as they happen, then :meth:`finish` (emits ``InteractionFinished`` with
    the roll-up). Every ``record_*`` appends durably the instant it is called, so
    the trace is incremental and crash-survivable — the ExpRun invariant applied
    to a deployed interaction.

    ``source`` attributes the span's own bracket/decision facts (``worker:<agent>``
    for a deployed body). ``caused_by`` chains each fact to the previous, so the
    trace is a walkable causal chain, matching the worker's own emit discipline."""

    store: RunSink
    run_id: str
    interaction_id: str
    source: str
    asb_digest: str | None = None
    agent: str = ""
    _last_id: str | None = None
    _started: bool = False
    _finished: bool = False

    @classmethod
    def begin(
        cls,
        store: RunSink,
        run_id: str,
        *,
        request: str,
        source: str,
        interaction_id: str | None = None,
        asb_digest: str | None = None,
        agent: str = "",
        caused_by: str | None = None,
    ) -> InteractionTrace:
        """Open a span: append ``InteractionStarted`` and return the recorder."""
        trace = cls(
            store=store,
            run_id=run_id,
            interaction_id=interaction_id or new_interaction_id(),
            source=source,
            asb_digest=asb_digest,
            agent=agent,
            _last_id=caused_by,
        )
        payload: dict[str, Any] = {
            "interaction_id": trace.interaction_id,
            "request": request,
            "agent": agent,
        }
        if asb_digest is not None:
            payload["asb_digest"] = asb_digest
        trace._emit(EventType.INTERACTION_STARTED, payload)
        trace._started = True
        return trace

    def _emit(
        self,
        etype: EventType,
        payload: dict[str, Any],
        *,
        request_hash: str | None = None,
    ) -> Event:
        ev = Event.new(
            self.run_id,
            etype,
            self.source,
            payload,
            caused_by=self._last_id,
            request_hash=request_hash,
        )
        stored = self.store.append_event(ev)
        self._last_id = stored.id
        return stored

    def _stamp(self, payload: dict[str, Any]) -> dict[str, Any]:
        """Tag a payload with this span's interaction id (extra key, preserved raw)."""
        return {**payload, INTERACTION_ID_KEY: self.interaction_id}

    def record_llm(
        self,
        model: str,
        messages: list[dict[str, Any]],
        response: str,
        *,
        tool_calls: list[dict[str, Any]] | None = None,
        usage: Usage | None = None,
        latency_ms: float | None = None,
        cost_usd: float | None = None,
        cached: bool = False,
        source: str | None = None,
    ) -> tuple[Event, Event]:
        """Record one LM call as an ``LLMRequested`` → ``LLMResponded`` pair.

        The request payload is left CANONICAL (``{model, messages}``) so its
        content-address (``request_hash``) matches a plain worker turn — a trace
        recorded here is a valid cache source for a later replay. The response
        payload additionally carries the full fidelity (``usage`` / ``latency_ms``
        / ``cost_usd`` / ``interaction_id``) as extra keys, preserved verbatim on
        the log and through export. Provide ``usage``/``cost_usd`` for provider-exact
        accounting; omit them and the projection estimates from text length.

        ``source`` overrides the fact source for this call (e.g. ``worker:<body>``);
        it defaults to the span's :attr:`source`."""
        src = source or self.source
        req_payload = {"model": model, "messages": [dict(m) for m in messages]}
        req = Event.new(
            self.run_id, EventType.LLM_REQUESTED, src, req_payload, caused_by=self._last_id
        )
        req = self.store.append_event(req)
        self._last_id = req.id

        resp_payload: dict[str, Any] = self._stamp(
            {
                "model": model,
                "text": response,
                "tool_calls": list(tool_calls or []),
                "cached": cached,
            }
        )
        if usage is not None:
            resp_payload["usage"] = usage.as_dict()
        if latency_ms is not None:
            resp_payload["latency_ms"] = float(latency_ms)
        if cost_usd is not None:
            resp_payload["cost_usd"] = float(cost_usd)
        resp = Event.new(
            self.run_id,
            EventType.LLM_RESPONDED,
            src,
            resp_payload,
            caused_by=req.id,
            request_hash=req.request_hash,
        )
        resp = self.store.append_event(resp)
        self._last_id = resp.id
        return req, resp

    def record_tool(
        self,
        tool: str,
        args: dict[str, Any],
        result: str,
        *,
        ok: bool = True,
        latency_ms: float | None = None,
        source: str | None = None,
    ) -> tuple[Event, Event]:
        """Record one tool call as a ``ToolRequested`` → ``ToolResponded`` pair.

        The response payload carries ``ok`` + ``latency_ms`` + ``interaction_id``
        as extra keys (preserved raw). Tool results are never cache-served, so the
        request hash is informational here — kept for alignment with the worker."""
        src = source or self.source
        req = Event.new(
            self.run_id,
            EventType.TOOL_REQUESTED,
            src,
            {"tool": tool, "args": dict(args)},
            caused_by=self._last_id,
        )
        req = self.store.append_event(req)
        self._last_id = req.id

        resp_payload: dict[str, Any] = self._stamp({"tool": tool, "result": result, "ok": ok})
        if latency_ms is not None:
            resp_payload["latency_ms"] = float(latency_ms)
        resp = Event.new(
            self.run_id,
            EventType.TOOL_RESPONDED,
            src,
            resp_payload,
            caused_by=req.id,
            request_hash=req.request_hash,
        )
        resp = self.store.append_event(resp)
        self._last_id = resp.id
        return req, resp

    def record_decision(self, action: str, args: dict[str, Any] | None = None) -> Event:
        """Record an explicit agent decision as an ``ActionProposed`` fact.

        Reuses the canonical "the agent decided to do X" event so a decision the
        trace records is indistinguishable from one the worker loop emits (the
        projection surfaces both). ``args`` carry the decision detail."""
        return self._emit(
            EventType.ACTION_PROPOSED,
            self._stamp({"action": action, "args": dict(args or {})}),
        )

    def finish(self, response: str = "", *, status: str = "finished") -> Event:
        """Close the span: append ``InteractionFinished`` with the roll-up.

        The roll-up is re-derived from the span's own facts (via
        :func:`project_interaction`), so it always agrees with a fresh
        re-projection. Idempotent-safe: a second call is a no-op returning a
        synthetic closing event is avoided — call once per span."""
        if self._finished:
            raise RuntimeError(f"interaction {self.interaction_id!r} already finished")
        record = project_interaction(self._span_events(), self.interaction_id)
        payload = {
            "interaction_id": self.interaction_id,
            "status": status,
            "response": response or record.response,
            "llm_calls": len(record.llm_calls),
            "tool_calls": len(record.tool_calls),
            "decisions": len(record.decisions),
            "tokens_in": record.tokens_in,
            "tokens_out": record.tokens_out,
            "cost_usd": record.cost_usd,
            "duration_ms": record.duration_ms,
            "exact_cost": record.exact_cost,
        }
        ev = self._emit(EventType.INTERACTION_FINISHED, payload)
        self._finished = True
        return ev

    def _span_events(self) -> list[Event]:
        """The span's events so far (needs a store with ``replay``)."""
        from lab.heddle.runs.commands import FactStore

        if not isinstance(self.store, FactStore):
            return []
        events = self.store.replay(self.run_id)
        return _slice_open_span(events, self.interaction_id)


# --------------------------------------------------------------------------- #
# Integration wrapper — bracket an existing worker/bridge run as one interaction
# --------------------------------------------------------------------------- #


@dataclass
class InteractionSink:
    """A :class:`~lab.heddle.runs.worker.RunSink` that brackets the run it wraps
    as one interaction — the zero-touch way a served Bundle run gets a trace.

    Every ``append_event`` is delegated to the inner store verbatim; the wrapper
    only *adds* the ``InteractionStarted`` bracket (lazily, right before the run's
    own first event) and the ``InteractionFinished`` bracket (on the terminal
    ``RunFinished``/``RunErrored``), plus it stamps the span's ``interaction_id``
    onto each LM/tool RESPONSE payload it passes through. It never mutates a
    request payload, so content addresses (and thus cache-serve/replay) are
    unchanged. Fidelity that the frozen worker doesn't record (per-call latency,
    provider usage/cost) is derived by the projection from the real event
    timestamps + text — so a plain worker run still yields a faithful trace.

    Implements ``replay``/``find_cached_response`` by delegation when the inner
    store does, so it is a transparent drop-in for ``run_worker(store=...)``,
    ``serve_bundle(store=...)``, and the steering :class:`FactStore`."""

    inner: RunSink
    request: str = ""
    asb_digest: str | None = None
    interaction_id: str = field(default_factory=new_interaction_id)
    source: str | None = None
    _run_id: str | None = None
    _opened: bool = False
    _closed: bool = False
    _last_id: str | None = None
    #: request seq → its timestamp, so a RESPONSE can be stamped with real latency.
    _pending: dict[str, datetime] = field(default_factory=dict)

    _TERMINAL = frozenset({EventType.RUN_FINISHED, EventType.RUN_ERRORED})

    def append_event(self, event: Event) -> Event:
        # FAILURE ISOLATION (the load-bearing promise of this wrapper): tracing
        # must NEVER take down a run that would otherwise succeed. Every append the
        # wrapper ADDS (the opener + the closer) is best-effort — a failure is
        # logged and swallowed, never propagated. The run's OWN append (below) is
        # delegated verbatim and its exceptions propagate exactly as they would
        # without the wrapper, so behaviour on the run's own facts is unchanged.
        if not self._opened:
            # Mark opened BEFORE attempting the append: a failed opener must not
            # be retried on the next event (which would double-open on recovery)
            # and must not block the run's own first fact from being appended.
            self._opened = True
            self._run_id = event.run_id
            try:
                src = self.source or event.source
                opener = Event.new(
                    event.run_id,
                    EventType.INTERACTION_STARTED,
                    src,
                    {
                        "interaction_id": self.interaction_id,
                        "request": self.request,
                        **({"asb_digest": self.asb_digest} if self.asb_digest is not None else {}),
                    },
                )
                self._last_id = self.inner.append_event(opener).id
            except Exception:
                logger.warning(
                    "interaction-trace: failed to open span %s on run %s — the run "
                    "continues untraced-at-the-bracket (degraded, not fatal)",
                    self.interaction_id,
                    event.run_id,
                    exc_info=True,
                )

        # The run's OWN fact — delegated verbatim; its exceptions propagate.
        stamped = self._stamp_response(event)
        stored = self.inner.append_event(stamped)
        self._last_id = stored.id

        if stored.type in self._TERMINAL and not self._closed:
            self._close(stored)
        return stored

    def _stamp_response(self, event: Event) -> Event:
        """Tag an LM/tool RESPONSE with the span id (extra key). Requests untouched."""
        if event.type not in (EventType.LLM_RESPONDED, EventType.TOOL_RESPONDED):
            return event
        if event.payload.get(INTERACTION_ID_KEY) == self.interaction_id:
            return event
        return event.model_copy(
            update={"payload": {**event.payload, INTERACTION_ID_KEY: self.interaction_id}}
        )

    def _close(self, terminal: Event) -> None:
        # Best-effort, like the opener: the terminal RunFinished/RunErrored is
        # ALREADY durably committed by the delegated append above, so a failure to
        # write the closing bracket must degrade (log + leave the span open, which
        # projects as `running`), NEVER raise back into a run that has succeeded.
        self._closed = True
        try:
            run_id = self._run_id or terminal.run_id
            events = _slice_open_span(self._all_events(run_id), self.interaction_id)
            record = project_interaction(events, self.interaction_id)
            status = "errored" if terminal.type is EventType.RUN_ERRORED else "finished"
            payload = {
                "interaction_id": self.interaction_id,
                "status": status,
                "response": record.response,
                "llm_calls": len(record.llm_calls),
                "tool_calls": len(record.tool_calls),
                "decisions": len(record.decisions),
                "tokens_in": record.tokens_in,
                "tokens_out": record.tokens_out,
                "cost_usd": record.cost_usd,
                "duration_ms": record.duration_ms,
                "exact_cost": record.exact_cost,
            }
            closer = Event.new(
                run_id,
                EventType.INTERACTION_FINISHED,
                self.source or terminal.source,
                payload,
                caused_by=terminal.id,
            )
            self.inner.append_event(closer)
        except Exception:
            logger.warning(
                "interaction-trace: failed to close span %s on run %s after a "
                "committed terminal fact — the span projects as `running` "
                "(degraded, not fatal); the run itself succeeded",
                self.interaction_id,
                self._run_id or terminal.run_id,
                exc_info=True,
            )

    def _all_events(self, run_id: str) -> list[Event]:
        from lab.heddle.runs.commands import FactStore

        if isinstance(self.inner, FactStore):
            return self.inner.replay(run_id)
        return []

    # --- transparent delegation of the optional sink capabilities ------------- #

    def replay(self, run_id: str) -> list[Event]:
        from lab.heddle.runs.commands import FactStore

        if isinstance(self.inner, FactStore):
            return self.inner.replay(run_id)
        raise TypeError("wrapped sink has no replay()")

    def find_cached_response(self, request_hash: str) -> Event | None:
        from lab.heddle.runs.worker import ResponseCache

        if isinstance(self.inner, ResponseCache):
            return self.inner.find_cached_response(request_hash)
        return None


# --------------------------------------------------------------------------- #
# Read side — projection
# --------------------------------------------------------------------------- #


def _slice_open_span(events: list[Event], interaction_id: str) -> list[Event]:
    """Events from an interaction's ``InteractionStarted`` to its close/end-of-log.

    Used for an in-flight span (the recorder/sink close path): returns the bracket
    start plus everything after it up to (and including) its matching
    ``InteractionFinished``, or the log tail when the span is still open."""
    start_idx: int | None = None
    for i, ev in enumerate(events):
        if ev.type is EventType.INTERACTION_STARTED and _payload_iid(ev) == interaction_id:
            start_idx = i
            break
    if start_idx is None:
        return []
    for j in range(start_idx + 1, len(events)):
        ev = events[j]
        if ev.type is EventType.INTERACTION_FINISHED and _payload_iid(ev) == interaction_id:
            return events[start_idx : j + 1]
    return events[start_idx:]


def _bounded_span(events: list[Event], interaction_id: str) -> list[Event]:
    """An interaction's events, bounded ABOVE by its matching ``InteractionFinished``
    OR the next ``InteractionStarted`` (whichever comes first) — the boundary
    :func:`interactions_for_run` uses.

    Distinct from :func:`_slice_open_span` (which runs to end-of-log for an open
    span): a *crashed* span with no closing bracket must NOT swallow the following
    interaction's events. This is the boundary any read that materializes a single
    span from a completed log (notably :func:`export_interaction`) must use, so a
    dangling span never leaks the next interaction's content."""
    start_positions = [i for i, ev in enumerate(events) if ev.type is EventType.INTERACTION_STARTED]
    start_idx: int | None = next(
        (i for i in start_positions if _payload_iid(events[i]) == interaction_id), None
    )
    if start_idx is None:
        return []
    next_start = next((i for i in start_positions if i > start_idx), len(events))
    end = next_start
    for j in range(start_idx + 1, next_start):
        if events[j].type is EventType.INTERACTION_FINISHED and _payload_iid(events[j]) == (
            interaction_id
        ):
            end = j + 1
            break
    return events[start_idx:end]


def _payload_iid(ev: Event) -> str:
    return str(ev.payload.get("interaction_id", ""))


def _latency_ms(request_ts: datetime | None, response_ts: datetime) -> float:
    if request_ts is None:
        return 0.0
    return max((response_ts - request_ts).total_seconds() * 1000.0, 0.0)


def _build_llm_call(req: Event | None, resp: Event) -> LLMCall:
    """Fold a request/response pair into an :class:`LLMCall`, exact-or-estimated.

    Provider ``usage``/``cost_usd``/``latency_ms`` in the response payload win;
    otherwise usage is the ≈4-chars/token estimate, cost the prefix-priced
    estimate, and latency the request→response timestamp delta."""
    p = resp.payload
    model = str(p.get("model", ""))
    raw_usage = p.get("usage")
    usage: dict[str, Any] | None = raw_usage if isinstance(raw_usage, dict) else None
    has_cost = "cost_usd" in p
    exact = usage is not None and has_cost
    if usage is not None:
        prompt_tokens = int(usage.get("prompt_tokens", 0))
        completion_tokens = int(usage.get("completion_tokens", 0))
    else:
        prompt_tokens = estimate_prompt_tokens(req) if req is not None else 0
        completion_tokens = estimate_completion_tokens(resp)
    cached = bool(p.get("cached", False))
    if has_cost:
        cost = float(p.get("cost_usd", 0.0))
    elif cached:
        cost = 0.0  # a cache-served turn spent nothing (mirrors stats.TokenTally)
    else:
        cost = estimate_cost_usd(model, prompt_tokens, completion_tokens)
    if "latency_ms" in p:
        latency = float(p.get("latency_ms", 0.0))
    else:
        latency = _latency_ms(req.timestamp if req is not None else None, resp.timestamp)
    raw_tool_calls = p.get("tool_calls")
    tool_calls: list[dict[str, Any]] = (
        list(raw_tool_calls) if isinstance(raw_tool_calls, list) else []
    )
    raw_messages = req.payload.get("messages", []) if req is not None else []
    messages: list[dict[str, Any]] = list(raw_messages) if isinstance(raw_messages, list) else []
    return LLMCall(
        seq=resp.seq,
        model=model,
        messages=messages,
        response=str(p.get("text", "")),
        tool_calls=tool_calls,
        prompt_tokens=prompt_tokens,
        completion_tokens=completion_tokens,
        cost_usd=cost,
        latency_ms=latency,
        cached=cached,
        exact=exact,
        request_hash=resp.request_hash,
    )


def project_interaction(events: list[Event], interaction_id: str) -> InteractionRecord:
    """Fold one interaction's span of events into an :class:`InteractionRecord`.

    ``events`` is the span (bracket-inclusive) as returned by
    :func:`_slice_open_span` or :func:`interactions_for_run`. Pure + deterministic.
    Timing is real (event timestamps); cost/usage is provider-exact where the LM
    facts carry it, else estimated. LM/tool requests are paired to their responses
    by ``caused_by`` (falling back to the nearest preceding open request)."""
    record = InteractionRecord(
        interaction_id=interaction_id, run_id=events[0].run_id if events else ""
    )
    open_llm_req: Event | None = None
    open_tool_req: Event | None = None
    # index request events by id so a response can find its request via caused_by
    by_id: dict[str, Event] = {e.id: e for e in events}
    for ev in events:
        p = ev.payload
        match ev.type:
            case EventType.INTERACTION_STARTED:
                record.request = str(p.get("request", ""))
                record.agent = str(p.get("agent", "") or record.agent)
                record.asb_digest = p.get("asb_digest")
                record.started_at = ev.timestamp
                record.seq_first = ev.seq
            case EventType.INTERACTION_FINISHED:
                record.status = str(p.get("status", "finished"))
                if p.get("response"):
                    record.response = str(p.get("response"))
                record.finished_at = ev.timestamp
                record.seq_last = ev.seq
            case EventType.RUN_STARTED:
                record.agent = str(p.get("agent", "") or record.agent)
                if p.get("asb_digest") and record.asb_digest is None:
                    record.asb_digest = p.get("asb_digest")
                if record.started_at is None:
                    record.started_at = ev.timestamp
            case EventType.LLM_REQUESTED:
                open_llm_req = ev
            case EventType.LLM_RESPONDED:
                req = by_id.get(ev.caused_by or "") or open_llm_req
                record.llm_calls.append(_build_llm_call(req, ev))
                open_llm_req = None
            case EventType.TOOL_REQUESTED:
                open_tool_req = ev
            case EventType.TOOL_RESPONDED:
                req = by_id.get(ev.caused_by or "") or open_tool_req
                latency = (
                    float(p["latency_ms"])
                    if "latency_ms" in p
                    else _latency_ms(req.timestamp if req is not None else None, ev.timestamp)
                )
                record.tool_calls.append(
                    ToolCall(
                        seq=ev.seq,
                        tool=str(p.get("tool", "")),
                        args=dict(req.payload.get("args", {})) if req is not None else {},
                        result=str(p.get("result", "")),
                        ok=bool(p.get("ok", True)),
                        latency_ms=latency,
                    )
                )
                open_tool_req = None
            case EventType.ACTION_PROPOSED:
                record.decisions.append(
                    Decision(seq=ev.seq, kind="tool_selection", detail=str(p.get("action", "")))
                )
            case EventType.MODEL_CHANGED:
                record.decisions.append(
                    Decision(
                        seq=ev.seq,
                        kind="model_change",
                        detail=f"{p.get('old_model', '')}→{p.get('new_model', '')}",
                    )
                )
            case EventType.CONFIRMATION_RESOLVED:
                record.decisions.append(
                    Decision(
                        seq=ev.seq,
                        kind="confirmation",
                        detail="approved" if p.get("approved") else "denied",
                    )
                )
            case EventType.MESSAGE_EMITTED:
                if p.get("role") == "assistant" and not record.response:
                    record.response = str(p.get("text", ""))
            case EventType.RUN_ERRORED:
                if record.status in ("running", "finished"):
                    record.status = "errored"
                if not record.response:
                    record.response = str(p.get("error", ""))
            case _:
                pass
    if not record.seq_last:
        record.seq_last = events[-1].seq if events else 0
    return record


def interactions_for_run(events: list[Event]) -> list[InteractionRecord]:
    """All interactions in a run's log, in start order.

    Each ``InteractionStarted`` opens a span that runs to its matching
    ``InteractionFinished`` (by ``interaction_id``) or, for a crashed span, to the
    start of the NEXT interaction / end of log. A run with NO interaction brackets
    (a plain, un-traced worker run) yields ONE synthetic interaction over the whole
    run, so every run is uniformly queryable as at least one interaction."""
    starts = [ev for ev in events if ev.type is EventType.INTERACTION_STARTED]
    if not starts:
        if not events:
            return []
        return [_synthetic_interaction(events)]
    # One shared span-finder (`_bounded_span`) bounds every span at its matching
    # finish OR the next start — so export and query can never disagree on where an
    # interaction ends (the cross-interaction-leak class of bug).
    return [
        project_interaction(_bounded_span(events, iid), iid)
        for iid in (_payload_iid(ev) for ev in starts)
    ]


def _synthetic_interaction(events: list[Event]) -> InteractionRecord:
    """One implicit interaction over a whole un-bracketed run (query uniformity)."""
    run_id = events[0].run_id
    record = project_interaction(events, f"run:{run_id}")
    record.seq_first = events[0].seq
    record.seq_last = events[-1].seq
    if record.started_at is None:
        record.started_at = events[0].timestamp
    if record.finished_at is None:
        record.finished_at = events[-1].timestamp
    # a synthetic span's status follows the run's terminal fact
    terminal = next(
        (e for e in reversed(events) if e.type in (EventType.RUN_FINISHED, EventType.RUN_ERRORED)),
        None,
    )
    if terminal is not None:
        record.status = "errored" if terminal.type is EventType.RUN_ERRORED else "finished"
    return record


# --------------------------------------------------------------------------- #
# Read side — query over the store
# --------------------------------------------------------------------------- #


def list_interactions(
    store: FactStore,
    run_id: str,
) -> list[InteractionRecord]:
    """Every interaction in ``run_id``'s log (projection over ``store.replay``)."""
    return interactions_for_run(store.replay(run_id))


def get_interaction(
    store: FactStore,
    run_id: str,
    interaction_id: str,
) -> InteractionRecord | None:
    """One interaction by id, or ``None`` if the run has no such span."""
    for rec in list_interactions(store, run_id):
        if rec.interaction_id == interaction_id:
            return rec
    return None


def interaction_aggregates(
    store: FactStore,
    run_id: str,
) -> dict[str, Any]:
    """Roll-up over ALL interactions in a run — counts, tokens, cost, timing.

    The interaction-scoped sibling of :func:`lab.heddle.runs.query.run_aggregates`
    (which rolls up a whole run): this reports per-interaction records plus the
    summed totals, the view an anomaly/calibration pass consumes."""
    records = list_interactions(store, run_id)
    return {
        "run_id": run_id,
        "interaction_count": len(records),
        "interactions": [r.rollup() for r in records],
        "total_llm_calls": sum(len(r.llm_calls) for r in records),
        "total_tool_calls": sum(len(r.tool_calls) for r in records),
        "total_tokens_in": sum(r.tokens_in for r in records),
        "total_tokens_out": sum(r.tokens_out for r in records),
        "total_cost_usd": sum(r.cost_usd for r in records),
        "exact_cost": all(r.exact_cost for r in records) and bool(records),
    }


# --------------------------------------------------------------------------- #
# Export — an interaction-scoped, replayable heddle-bundle/1
# --------------------------------------------------------------------------- #


def _rebase_span(events: list[Event], export_run_id: str) -> list[Event]:
    """Re-land a span as a self-contained log: fresh run id, gap-free seq 0..N-1,
    fresh event ids with ``caused_by`` remapped, everything else (type, source,
    request_hash, payload incl. fidelity) VERBATIM — so the exported bundle is a
    valid content-addressed cache, exactly like :func:`lab.heddle.runs.bundle`."""
    id_map: dict[str, str] = {}
    out: list[Event] = []
    for seq, ev in enumerate(events):
        new_id = str(ULID())
        id_map[ev.id] = new_id
        out.append(
            Event(
                id=new_id,
                run_id=export_run_id,
                seq=seq,
                type=ev.type,
                source=ev.source,
                caused_by=id_map.get(ev.caused_by) if ev.caused_by else None,
                request_hash=ev.request_hash,
                timestamp=ev.timestamp,
                payload=dict(ev.payload),
            )
        )
    return out


def export_interaction(
    store: FactStore,
    run_id: str,
    interaction_id: str,
    dest_dir: Path | str,
    *,
    tar: bool = False,
    exported_at: datetime | None = None,
) -> Path:
    """Write a self-contained, replayable bundle for ONE interaction.

    Produces a ``heddle-bundle/1`` directory ``<dest_dir>/<export_run_id>/`` whose
    ``events.jsonl`` is the interaction's span re-based to a fresh standalone run
    (:func:`_rebase_span`) and whose ``manifest.json`` records the interaction's
    provenance (agent, asb_digest). Because it IS a heddle bundle, it re-lands +
    replays through the UNCHANGED :func:`lab.heddle.runs.bundle.import_bundle` — the
    round-trip that proves fidelity survives export. ``tar=True`` packs it into
    ``<export_run_id>.tar.gz``.

    Raises :class:`BundleError` for an unknown run/interaction. Deterministic given
    a fixed ``exported_at`` (the events' own ids are freshly minted, so byte
    determinism is over the re-based ids only — the FIDELITY is identical)."""
    # `_bounded_span`, NOT `_slice_open_span`: a CRASHED span (no InteractionFinished)
    # must stop at the next InteractionStarted, or the export would swallow the
    # following interaction's events into this bundle (cross-interaction leak).
    span = _bounded_span(store.replay(run_id), interaction_id)
    if not span:
        raise BundleError(
            f"no interaction {interaction_id!r} in run {run_id!r} — nothing to export"
        )
    record = project_interaction(span, interaction_id)
    stamp = exported_at if exported_at is not None else datetime.now(UTC)
    export_run_id = interaction_id
    rebased = _rebase_span(span, export_run_id)

    dest = Path(dest_dir).expanduser()
    bundle_dir = dest / export_run_id
    bundle_dir.mkdir(parents=True, exist_ok=True)
    (bundle_dir / BLOBS_SUBDIR).mkdir(parents=True, exist_ok=True)

    lines = "".join(ev.model_dump_json() + "\n" for ev in rebased)
    events_bytes = lines.encode("utf-8")
    (bundle_dir / EVENTS_FILENAME).write_bytes(events_bytes)

    manifest = BundleManifest(
        format=BUNDLE_FORMAT,
        run_id=export_run_id,
        event_count=len(rebased),
        seq_first=rebased[0].seq,
        seq_last=rebased[-1].seq,
        events_sha256=hashlib.sha256(events_bytes).hexdigest(),
        agent=AgentInfo(name=record.agent) if record.agent else None,
        pipeline=None,
        asb_digest=record.asb_digest,
        fork=None,
        artifacts=[],
        exported_at=stamp,
    )
    manifest_json = json.dumps(manifest.model_dump(mode="json"), indent=2, sort_keys=True)
    (bundle_dir / MANIFEST_FILENAME).write_text(manifest_json + "\n", encoding="utf-8")

    if not tar:
        return bundle_dir
    tar_path = dest / f"{export_run_id}.tar.gz"
    with tarfile.open(tar_path, "w:gz") as tf:
        tf.add(bundle_dir, arcname=export_run_id)
    return tar_path


# --------------------------------------------------------------------------- #
# CLI — mounted onto the heddle app via register() (the fork.py seam)
# --------------------------------------------------------------------------- #


def register(app: typer.Typer) -> None:
    """Mount ``heddle interactions`` / ``heddle interaction-export`` on ``app``."""

    @app.command()
    def interactions(
        run_id: str = typer.Argument(..., help="Run whose interactions to list."),
        interaction_id: str = typer.Option(
            "", "--id", help="Show one interaction's full trace (LM/tool/decision detail)."
        ),
    ) -> None:
        """List a run's per-interaction traces (or one interaction in full)."""
        from lab.heddle.runs.store import EventStore

        store = EventStore()
        if interaction_id:
            rec = get_interaction(store, run_id, interaction_id)
            if rec is None:
                typer.echo(f"no interaction {interaction_id!r} in run {run_id!r}", err=True)
                raise typer.Exit(code=1)
            typer.echo(json.dumps(rec.rollup(), indent=2, default=str))
            typer.echo(f"\nLM calls ({len(rec.llm_calls)}):")
            for c in rec.llm_calls:
                kind = "exact" if c.exact else "est"
                typer.echo(
                    f"  seq={c.seq:<4} {c.model:24} in={c.prompt_tokens:>6} out={c.completion_tokens:>6} "
                    f"${c.cost_usd:.6f} {c.latency_ms:.0f}ms [{kind}]"
                    f"{' (cached)' if c.cached else ''}"
                )
            typer.echo(f"\ntool calls ({len(rec.tool_calls)}):")
            for t in rec.tool_calls:
                typer.echo(f"  seq={t.seq:<4} {t.tool:24} ok={t.ok!s:5} {t.latency_ms:.0f}ms")
            typer.echo(f"\ndecisions ({len(rec.decisions)}):")
            for d in rec.decisions:
                typer.echo(f"  seq={d.seq:<4} {d.kind:16} {d.detail}")
            return
        records = list_interactions(store, run_id)
        if not records:
            typer.echo("(no interactions)")
            return
        typer.echo(
            f"{'INTERACTION_ID':40} {'STATUS':9} {'LM':>3} {'TOOL':>4} "
            f"{'TOKENS':>8} {'COST$':>10} {'ms':>8}  REQUEST"
        )
        for r in records:
            typer.echo(
                f"{r.interaction_id:40} {r.status:9} {len(r.llm_calls):>3} "
                f"{len(r.tool_calls):>4} {r.total_tokens:>8} {r.cost_usd:>10.6f} "
                f"{r.duration_ms:>8.0f}  {r.request[:40]}"
            )

    @app.command("interaction-export")
    def interaction_export(
        run_id: str = typer.Argument(..., help="Run holding the interaction."),
        interaction_id: str = typer.Argument(..., help="Interaction to export as a replay bundle."),
        dest: str = typer.Option(".", "--dest", help="Directory to write the bundle under."),
        tar: bool = typer.Option(False, "--tar", help="Also pack into <interaction_id>.tar.gz."),
    ) -> None:
        """Export one interaction as a self-contained, replayable heddle bundle.

        Re-lands + replays through ``heddle import`` — request hashes are preserved,
        so a cache-served replay of the exported interaction spends zero tokens."""
        from lab.heddle.runs.store import EventStore

        store = EventStore()
        try:
            out = export_interaction(store, run_id, interaction_id, dest, tar=tar)
        except BundleError as exc:
            typer.echo(str(exc), err=True)
            raise typer.Exit(code=1) from exc
        typer.echo(f"exported interaction {interaction_id} → {out}")
        typer.echo(f"import with : heddle import {out}")
