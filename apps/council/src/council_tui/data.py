"""Data layer for the council TUI: Valkey subscribe + Postgres reads.

Two sources (design §11, R36):

- **Valkey ``council:events``** — the live firehose. :func:`subscribe` runs a
  blocking pubsub loop (driven from a background thread in ``app.py``) with a
  reconnect/backoff, mirroring the sibling labjobs TUI listener.
- **Postgres schema ``council``** — history + aggregates read on startup and
  polled. Uses short-lived ``psycopg.connect`` per query (no pool extra in the
  TUI venv), which is plenty for a poll-based TUI.

The TUI also **embeds the collector** (Part B semantics): :class:`Persister`
holds one long-lived connection, takes a best-effort advisory lock so a
standalone ``council collector`` and the TUI don't both persist, and writes
``agent.*`` (and any) live events into ``council.events`` idempotently. The
``on conflict (event_id) do nothing`` write makes double-persist harmless, so
the lock is best-effort: if not acquired, we simply skip persisting here.
"""

from __future__ import annotations

import contextlib
import os
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime

import psycopg

from council_tui.events import CHANNEL_EVENTS, Event

DEFAULT_DSN = "postgresql://m@/m"
SCHEMA = "council"
# Stable advisory-lock key shared with the standalone collector.
_LOCK_SQL = "select pg_try_advisory_lock(hashtext('council-collector'))"
_RECONNECT_BACKOFF_MAX_S = 30.0


def dsn() -> str:
    """Resolve the Postgres DSN (``COUNCIL_PG_DSN`` env override, matching
    ``lab.council.ledger.pool``)."""
    return os.environ.get("COUNCIL_PG_DSN", DEFAULT_DSN)


def redis_url() -> str:
    """Resolve the Valkey URL — same chain as the hook / ``bus.py``."""
    return (
        os.environ.get("COUNCIL_REDIS_URL")
        or os.environ.get("LABJOBS_REDIS_URL")
        or "redis://127.0.0.1:6379/0"
    )


# --------------------------------------------------------------------------
# Postgres reads
# --------------------------------------------------------------------------


@dataclass
class ModelAgg:
    model_id: str
    window: str  # "today" | "week"
    calls: int
    tokens_in: int
    tokens_out: int
    cost_usd: float
    p50_latency_ms: int | None


@dataclass
class HitRate:
    model_id: str
    tag: str | None
    hit_rate: float | None
    n_marked: int


@dataclass
class HistoryEvent:
    type: str
    event_id: str
    ts: float
    session_id: str | None
    parent_id: str | None
    payload: dict


class Ledger:
    """Read-side accessor over schema ``council`` (short-lived connections)."""

    def __init__(self, dsn_override: str | None = None) -> None:
        self._dsn = dsn_override or dsn()

    def _connect(self) -> psycopg.Connection:
        return psycopg.connect(self._dsn, connect_timeout=3)

    def available(self) -> bool:
        try:
            with self._connect() as conn:
                conn.execute("select 1")
            return True
        except Exception:
            return False

    def recent_events(self, hours: int = 24, limit: int = 5000) -> list[HistoryEvent]:
        """Seed the orchestration tree from ``council.events`` history (R36)."""
        q = (
            f"select type, event_id, extract(epoch from ts), session_id, parent_id, payload "
            f"from {SCHEMA}.events "
            f"where ts >= now() - interval '{int(hours)} hours' "
            f"order by ts asc limit %s"
        )
        try:
            with self._connect() as conn:
                rows = conn.execute(q, (limit,)).fetchall()
        except Exception:
            return []
        out: list[HistoryEvent] = []
        for r in rows:
            payload = r[5] if isinstance(r[5], dict) else {}
            out.append(
                HistoryEvent(
                    type=r[0],
                    event_id=str(r[1]),
                    ts=float(r[2]) if r[2] is not None else 0.0,
                    session_id=r[3],
                    parent_id=r[4],
                    payload=payload,
                )
            )
        return out

    def per_model_aggregates(self) -> list[ModelAgg]:
        """Calls / tokens / cost / p50 latency per model, today & this week
        (design §11 pane 3). ``today`` = since local midnight; ``week`` =
        last 7 days."""
        base = (
            "select m as model_id, count(*) as calls, "
            "coalesce(sum(tokens_in),0), coalesce(sum(tokens_out),0), "
            "coalesce(sum(cost_usd),0)::float, "
            "percentile_disc(0.5) within group (order by latency_ms) as p50 "
            f"from {SCHEMA}.consultations c "
            "cross join lateral unnest(c.model_ids) as m "
            "where c.created_at >= {since} "
            "group by m order by calls desc"
        )
        out: list[ModelAgg] = []
        try:
            with self._connect() as conn:
                for window, since in (
                    ("today", "date_trunc('day', now())"),
                    ("week", "now() - interval '7 days'"),
                ):
                    rows = conn.execute(base.format(since=since)).fetchall()
                    for r in rows:
                        out.append(
                            ModelAgg(
                                model_id=r[0],
                                window=window,
                                calls=int(r[1]),
                                tokens_in=int(r[2]),
                                tokens_out=int(r[3]),
                                cost_usd=float(r[4]),
                                p50_latency_ms=int(r[5]) if r[5] is not None else None,
                            )
                        )
        except Exception:
            return []
        return out

    def hit_rates(self) -> list[HitRate]:
        """Outcome hit-rate per (model, tag) — the §5 corrected lateral join
        (design's comma-join is invalid; copied from Phase 1 queries.py)."""
        q = (
            "select m as model_id, c.tag, "
            "count(*) filter (where o.changed)::float / nullif(count(o.*),0) as hit_rate, "
            "count(o.*) as n_marked "
            f"from {SCHEMA}.consultations c "
            "cross join lateral unnest(c.model_ids) as m "
            f"left join {SCHEMA}.outcomes o on o.consultation_id = c.id "
            "group by m, c.tag order by n_marked desc, m"
        )
        try:
            with self._connect() as conn:
                rows = conn.execute(q).fetchall()
        except Exception:
            return []
        return [
            HitRate(
                model_id=r[0],
                tag=r[1],
                hit_rate=float(r[2]) if r[2] is not None else None,
                n_marked=int(r[3]),
            )
            for r in rows
        ]


# --------------------------------------------------------------------------
# Embedded collector (persist live bus events into council.events)
# --------------------------------------------------------------------------


class Persister:
    """Holds one connection + a best-effort advisory lock; persists events.

    Acquire the lock once (``pg_try_advisory_lock``): if another collector
    (standalone ``council collector`` or another TUI) already holds it we
    ``skip`` persisting — ``on conflict do nothing`` keeps this harmless.
    """

    def __init__(self, dsn_override: str | None = None) -> None:
        self._dsn = dsn_override or dsn()
        self._conn: psycopg.Connection | None = None
        self.holds_lock = False

    def start(self) -> bool:
        """Open the connection + try the advisory lock. Returns lock status."""
        try:
            self._conn = psycopg.connect(self._dsn, connect_timeout=3, autocommit=True)
            row = self._conn.execute(_LOCK_SQL).fetchone()
            self.holds_lock = bool(row and row[0])
        except Exception:
            self._conn = None
            self.holds_lock = False
        return self.holds_lock

    def persist(self, ev: Event) -> None:
        """Insert one event idempotently (R26). No-op without the lock/conn."""
        if not self.holds_lock or self._conn is None or not ev.event_id:
            return
        q = (
            f"insert into {SCHEMA}.events "
            "(event_id, ts, type, session_id, parent_id, payload) "
            "values (%s, to_timestamp(%s), %s, %s, %s, %s) "
            "on conflict (event_id) do nothing"
        )
        try:
            self._conn.execute(
                q,
                (
                    ev.event_id,
                    ev.ts,
                    ev.type,
                    ev.session_id,
                    ev.parent_id,
                    psycopg.types.json.Jsonb(ev.payload),
                ),
            )
        except Exception:
            # Drop the connection so the next start() re-establishes it.
            self.holds_lock = False
            self._conn = None

    def close(self) -> None:
        if self._conn is not None:
            with contextlib.suppress(Exception):
                self._conn.close()
        self._conn = None
        self.holds_lock = False


# --------------------------------------------------------------------------
# Valkey subscribe loop
# --------------------------------------------------------------------------


def subscribe(
    on_event: Callable[[Event], None],
    stop: threading.Event,
    on_status: Callable[[str], None] | None = None,
) -> None:
    """Blocking subscribe loop to ``council:events`` (run in a thread).

    Reconnects with capped backoff; exits when ``stop`` is set. Each decoded
    :class:`Event` is handed to ``on_event`` (the app marshals it onto the UI
    thread via ``call_from_thread``).
    """
    import redis

    def _log(msg: str) -> None:
        if on_status is not None:
            on_status(msg)

    backoff = 1.0
    while not stop.is_set():
        try:
            client = redis.Redis.from_url(redis_url(), decode_responses=True)
            ps = client.pubsub(ignore_subscribe_messages=True)
            ps.subscribe(CHANNEL_EVENTS)
            backoff = 1.0
            _log("listening")
            # Poll (not blocking ``listen()``) so setting ``stop`` on quit
            # interrupts within ~1s instead of hanging on a socket read.
            while not stop.is_set():
                msg = ps.get_message(timeout=1.0)
                if msg is None:
                    continue
                if msg.get("type") != "message":
                    continue
                raw = msg.get("data", "")
                if isinstance(raw, bytes):
                    raw = raw.decode("utf-8", "replace")
                ev = Event.from_json(raw)
                if ev is not None:
                    on_event(ev)
            try:
                ps.close()
                client.close()
            except Exception:
                pass
        except Exception as exc:
            if stop.is_set():
                break
            _log(f"reconnect in {backoff:.0f}s")
            stop.wait(timeout=min(backoff, _RECONNECT_BACKOFF_MAX_S))
            backoff = min(backoff * 2.0, _RECONNECT_BACKOFF_MAX_S)
    _log("stopped")


# --------------------------------------------------------------------------
# Orchestration tree model (session → agents → consults)
# --------------------------------------------------------------------------


@dataclass
class Node:
    """A node in the orchestration tree (design §11 pane 2)."""

    node_id: str
    kind: str  # session | agent | consult | executor | event
    label: str
    parent_id: str | None = None
    children: list[str] = field(default_factory=list)
    ts: float = 0.0


class TreeModel:
    """Reconstructs session → agent → consult nesting from the correlation
    spine (R22). Session ids root the tree; ``parent_id`` nests everything
    else, falling back to the session when a parent hasn't been seen."""

    def __init__(self) -> None:
        self.sessions: dict[str, Node] = {}
        self.nodes: dict[str, Node] = {}
        # cc_session_id -> executor run node id. An ``executor.start`` carries
        # the Claude Code child's session id; its own agent.spawn/stop events
        # arrive under *that* session id, so we nest them beneath the executor
        # node rather than rooting a separate session (design §10, R42).
        self.exec_by_cc_session: dict[str, str] = {}

    def _session_node(self, session_id: str) -> Node:
        node = self.sessions.get(session_id)
        if node is None:
            node = Node(node_id=f"session:{session_id}", kind="session", label=session_id)
            self.sessions[session_id] = node
        return node

    def add(self, ev: Event) -> None:
        sid = ev.session_id or "(no session)"
        # Record the executor.start → cc_session mapping so this run's own
        # subagents (which arrive under the CC child's session id) nest here.
        if ev.type == "executor.start":
            cc = ev.payload.get("cc_session_id")
            anchor = ev.event_id or f"{ev.type}:{ev.ts}"
            if cc:
                self.exec_by_cc_session[str(cc)] = anchor
        session = self._session_node(sid)
        kind = _kind_for(ev.type)
        node_id = ev.event_id or f"{ev.type}:{ev.ts}"
        label = _tree_label(ev)
        node = self.nodes.get(node_id)
        if node is None:
            node = Node(node_id=node_id, kind=kind, label=label, parent_id=ev.parent_id, ts=ev.ts)
            self.nodes[node_id] = node
            parent = self.nodes.get(ev.parent_id) if ev.parent_id else None
            # Executor stitching: an event whose session is a CC executor child
            # nests under that executor's run node (when no explicit parent).
            if parent is None and sid in self.exec_by_cc_session:
                parent = self.nodes.get(self.exec_by_cc_session[sid])
            if parent is not None:
                parent.children.append(node_id)
            else:
                session.children.append(node_id)
        else:
            # A later event for the same id (e.g. stop after spawn) refines it.
            node.label = label

    def add_history(self, events: list[HistoryEvent]) -> None:
        for h in events:
            self.add(
                Event(
                    type=h.type,
                    event_id=h.event_id,
                    ts=h.ts,
                    session_id=h.session_id,
                    parent_id=h.parent_id,
                    payload=h.payload,
                )
            )


def _kind_for(event_type: str) -> str:
    if event_type == "lab.agent.consult" or event_type.startswith("consult"):
        return "consult"
    if event_type.startswith(("agent", "lab.agent")):
        return "agent"
    if event_type.startswith("executor"):
        return "executor"
    return "event"


def _tree_label(ev: Event) -> str:
    kind = _kind_for(ev.type)
    p = ev.payload
    if kind == "agent":
        at = p.get("agent_type") or "?"
        state = "spawned" if ev.type.endswith("spawn") or ev.type.endswith("start") else "stopped"
        ok = "" if p.get("ok", True) else " [FAILED]"
        return f"agent {at} · {state}{ok}"
    if kind == "consult":
        models = ",".join(p.get("model_ids") or []) or "?"
        return f"consult {p.get('mode', '')} [{models}]".strip()
    if kind == "executor":
        return f"executor {p.get('adapter', '')}".strip()
    return ev.type


def now_ts() -> float:
    return time.time()


def fmt_ts(ts: float) -> str:
    if not ts:
        return "--:--:--"
    return datetime.fromtimestamp(ts).strftime("%H:%M:%S")
