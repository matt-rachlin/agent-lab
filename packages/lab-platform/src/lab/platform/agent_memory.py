"""Agent memory primitive — ADR-043.

Three-layer scratchpad/memory for multi-turn agent bodies:

1. **Working** — append-only in-memory event stream. Hot reads, zero
   latency. Lost on process restart.
2. **Session-scoped** — Redis-backed todos + transient state at
   ``agent_mem:{body}:{session_id}`` with a TTL (default 24h). Survives
   container restart within the session window. Soft-degrades to an
   in-process dict when Redis is unreachable.
3. **Persistent** — filesystem at
   ``~/db/agent-memory/<body>/<session_id>/{events.jsonl, todos.json,
   summary.md}``. Written on explicit ``save_persistent()`` (no
   auto-flush). Rehydrated on ``load_persistent()``.

The split is intentional: the working layer is hot, the session layer
is crash-safe, the persistent layer is durable + grep-able. None of
these are the *cross-session episodic store* (ADR-030,
``lab.platform.memory_store``) — promotion from this scratchpad to the
queryable pgvector tier is an explicit ``remember()`` call by the body.

Recitation cadence (ADR-043 §"Recitation cadence rule"):
:func:`AgentMemory.render_context` always includes the active todos and
the most recent event and enforces a hard token budget. The cadence is
**mechanically enforced**, not merely requested: a caller that funnels
every model turn through :meth:`AgentMemory.assemble_turn_context` can
never go more than ``N_RECITE = 5`` turns without a recitation — the
method counts turns and returns the recitation block whenever one is due.
Any manual :meth:`render_context` call also counts as a recitation and
resets the counter. The bounded packing primitive additionally converts
to the canonical :class:`lab.platform.context_pack.ContextPack` via
:meth:`AgentMemory.to_context_pack`, preserving per-item provenance.

Soft-degradation discipline matches :mod:`lab.platform.memory_store` and
:mod:`lab.platform.gpu_probe`: Redis unreachable → warn + in-memory
fallback; filesystem unwritable on ``save_persistent`` → raise typed
error (caller decides).

No model calls happen here. The module is import-side-effect free; no
Redis connection or filesystem write is attempted at import time.
"""

from __future__ import annotations

import json
import logging
import os
import time
from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal, Protocol, cast

if TYPE_CHECKING:
    from lab.platform.context_pack import ContextPack, EvidenceItem

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

#: Recitation cadence floor — a recitation happens at least once every
#: ``N_RECITE`` model turns. Enforced mechanically by
#: :meth:`AgentMemory.assemble_turn_context`. ADR-043 §"Recitation cadence rule".
N_RECITE: int = 5

#: Default TTL on the session-scoped Redis tier, in seconds (24 hours).
SESSION_TTL_SECONDS: int = 24 * 60 * 60

#: Default token budget for ``render_context`` if none supplied. Sized
#: for a 32k-context model with ~half the window reserved for tool I/O.
DEFAULT_CONTEXT_BUDGET_TOKENS: int = 12_000

#: Rough chars-per-token used by the budget approximator. Real tokenizers
#: vary by model; this is the BPE-ish default cited in OpenAI's docs and
#: is good enough for budget enforcement (we err on the side of slack,
#: not overflow). Override via ``render_context(chars_per_token=...)``.
DEFAULT_CHARS_PER_TOKEN: float = 4.0

#: Root for the persistent (filesystem) tier. Honoured via
#: ``AGENT_MEMORY_ROOT`` env var for tests / non-default boxes.
DEFAULT_PERSIST_ROOT: Path = Path.home() / "db" / "agent-memory"


def persist_root() -> Path:
    """Return the filesystem root for persistent agent memory.

    Honours the ``AGENT_MEMORY_ROOT`` env var so tests can redirect to
    ``tmp_path`` without monkey-patching the module.
    """
    override = os.environ.get("AGENT_MEMORY_ROOT")
    if override:
        return Path(override)
    return DEFAULT_PERSIST_ROOT


# ---------------------------------------------------------------------------
# Types
# ---------------------------------------------------------------------------

#: Canonical event types. The set is open (callers may pass any string)
#: but these are the ones bodies should prefer.
EventType = Literal[
    "user_msg",
    "model_msg",
    "tool_call",
    "tool_result",
    "reflection",
    "plan_update",
    "error",
    "note",
]

#: A todo item's status. ``done`` and ``skipped`` are both terminal but
#: ``skipped`` carries an "intentionally abandoned" semantic that the
#: model can read.
TodoStatus = Literal["open", "in_progress", "done", "skipped", "blocked"]


@dataclass
class Event:
    """A single typed event in the working stream.

    ``payload`` is a free-form dict; bodies decide the shape per
    ``event_type``. ``timestamp`` is monotonic-ish wall time
    (``time.time()``) — used for ordering and for the
    ``render_context`` recency heuristic.
    """

    event_type: str
    payload: dict[str, Any]
    timestamp: float = field(default_factory=time.time)

    def to_dict(self) -> dict[str, Any]:
        return {
            "event_type": self.event_type,
            "payload": self.payload,
            "timestamp": self.timestamp,
        }

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> Event:
        return cls(
            event_type=d["event_type"],
            payload=d["payload"],
            timestamp=d.get("timestamp", time.time()),
        )


@dataclass
class Todo:
    """A single active goal / sub-goal in the agent's plan.

    The Manus pattern: at the end of every turn, all non-``done`` todos
    get re-cited into context (``render_context``). Completed todos are
    dropped first when the budget is tight.
    """

    item: str
    status: TodoStatus = "open"
    created_at: float = field(default_factory=time.time)
    updated_at: float = field(default_factory=time.time)

    def to_dict(self) -> dict[str, Any]:
        return {
            "item": self.item,
            "status": self.status,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
        }

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> Todo:
        return cls(
            item=d["item"],
            status=d.get("status", "open"),
            created_at=d.get("created_at", time.time()),
            updated_at=d.get("updated_at", time.time()),
        )


# ---------------------------------------------------------------------------
# Redis client protocol — minimal surface used here
# ---------------------------------------------------------------------------


class _RedisLike(Protocol):
    """Subset of redis.Redis we touch. Lets tests pass a fake."""

    def set(self, key: str, value: str, ex: int | None = ...) -> Any: ...
    def get(self, key: str) -> bytes | str | None: ...
    def delete(self, *keys: str) -> int: ...


def _try_redis_client() -> _RedisLike | None:
    """Best-effort Redis client. Returns ``None`` if redis-py is missing
    or the local Valkey/Redis instance is unreachable. Never raises."""
    try:
        import redis
    except ImportError:
        logger.debug("redis-py not installed; agent_memory session tier degrades to in-memory")
        return None
    try:
        client = redis.Redis(host="localhost", port=6379, db=0, socket_timeout=0.5)
        client.ping()
        return cast(_RedisLike, client)
    except Exception as exc:
        logger.warning(
            "Redis unreachable (%s); agent_memory session tier degrades to in-memory", exc
        )
        return None


# ---------------------------------------------------------------------------
# AgentMemory dataclass — the public surface
# ---------------------------------------------------------------------------


@dataclass
class AgentMemory:
    """Three-layer agent memory per ADR-043.

    Construct one per agent session. ``body`` is the body name (e.g.
    ``"research_assistant"``); ``session_id`` is a stable UUID per agent
    session, generated at body entry.

    Layers exposed:

    * :attr:`events` — the working in-memory event stream.
    * :attr:`todos` — session-scoped todo list (mirrored to Redis on
      each :meth:`update_todo` call).
    * :attr:`episodes` — list of session-summary entries promoted from
      previous sessions of the same body (populated by
      :meth:`load_persistent` from sibling sessions if requested; left
      empty otherwise).

    Methods:

    * :meth:`record_event` — append to the working stream.
    * :meth:`update_todo` — add or modify a todo; mirrors to Redis.
    * :meth:`load_persistent` — rehydrate events + todos from the
      filesystem tier.
    * :meth:`save_persistent` — write events + todos + (optional)
      summary to the filesystem tier.
    * :meth:`render_context` — produce the recitation block for the
      next LLM call, within a hard token budget.
    """

    body: str
    session_id: str
    events: list[Event] = field(default_factory=list)
    todos: list[Todo] = field(default_factory=list)
    episodes: list[dict[str, Any]] = field(default_factory=list)
    _redis: _RedisLike | None = field(default=None, repr=False)
    _redis_attempted: bool = field(default=False, repr=False)
    _session_fallback: dict[str, str] = field(default_factory=dict, repr=False)
    #: Model-turn counter (advanced by :meth:`assemble_turn_context`).
    _turn: int = field(default=0, repr=False)
    #: The turn number of the most recent recitation. The cadence invariant is
    #: ``_turn - _last_recite_turn < N_RECITE`` after every enforced turn.
    _last_recite_turn: int = field(default=0, repr=False)

    # -------- internal -------- #

    def _redis_key(self) -> str:
        return f"agent_mem:{self.body}:{self.session_id}"

    def _ensure_redis(self) -> _RedisLike | None:
        if not self._redis_attempted:
            self._redis = _try_redis_client()
            self._redis_attempted = True
        return self._redis

    def _persist_dir(self) -> Path:
        return persist_root() / self.body / self.session_id

    def _mirror_todos(self) -> None:
        """Write current todos to Redis (or the in-memory fallback)."""
        payload = json.dumps([t.to_dict() for t in self.todos])
        client = self._ensure_redis()
        key = self._redis_key()
        if client is not None:
            try:
                client.set(key, payload, ex=SESSION_TTL_SECONDS)
                return
            except Exception as exc:
                logger.warning("Redis set failed (%s); using in-memory session fallback", exc)
        self._session_fallback[key] = payload

    def _load_session_todos(self) -> list[Todo] | None:
        """Read todos from Redis (or fallback). Returns ``None`` if
        nothing is stored under this session key."""
        client = self._ensure_redis()
        key = self._redis_key()
        raw: str | bytes | None = None
        if client is not None:
            try:
                raw = client.get(key)
            except Exception as exc:
                logger.warning("Redis get failed (%s); using in-memory session fallback", exc)
        if raw is None:
            raw = self._session_fallback.get(key)
        if raw is None:
            return None
        if isinstance(raw, bytes):
            raw = raw.decode("utf-8")
        try:
            data = json.loads(raw)
        except json.JSONDecodeError:
            logger.warning("Corrupt session payload for %s; ignoring", key)
            return None
        return [Todo.from_dict(d) for d in data]

    # -------- public API -------- #

    def record_event(self, event_type: str, payload: dict[str, Any]) -> Event:
        """Append a typed event to the working stream. Returns the
        :class:`Event` so callers can stash its timestamp."""
        event = Event(event_type=event_type, payload=payload)
        self.events.append(event)
        return event

    def update_todo(self, item: str, status: TodoStatus = "open") -> Todo:
        """Add a new todo or update the status of an existing one
        (matched by exact ``item`` text). Mirrors to Redis on every
        call so a crashed-and-restarted body can recover the list."""
        for t in self.todos:
            if t.item == item:
                t.status = status
                t.updated_at = time.time()
                self._mirror_todos()
                return t
        todo = Todo(item=item, status=status)
        self.todos.append(todo)
        self._mirror_todos()
        return todo

    def active_todos(self) -> list[Todo]:
        """Todos whose status is not terminal (``done`` or ``skipped``)."""
        return [t for t in self.todos if t.status not in ("done", "skipped")]

    def load_persistent(self, body: str | None = None, session_id: str | None = None) -> None:
        """Rehydrate ``events`` and ``todos`` from the filesystem tier.

        Defaults to this instance's ``(body, session_id)`` — pass
        explicit values to load a *sibling* session (e.g. for resume).
        Missing files = empty load (no error); the layer is best-effort.
        After a sibling load, Redis is also re-checked for any unflushed
        session-scoped todo state.
        """
        target_body = body or self.body
        target_session = session_id or self.session_id
        # Compute target dir without mutating self.body / self.session_id
        target_dir = persist_root() / target_body / target_session

        events_path = target_dir / "events.jsonl"
        if events_path.exists():
            loaded: list[Event] = []
            for line in events_path.read_text(encoding="utf-8").splitlines():
                line = line.strip()
                if not line:
                    continue
                try:
                    loaded.append(Event.from_dict(json.loads(line)))
                except (json.JSONDecodeError, KeyError) as exc:
                    logger.warning("Skipping corrupt event line in %s: %s", events_path, exc)
            self.events = loaded

        todos_path = target_dir / "todos.json"
        if todos_path.exists():
            try:
                data = json.loads(todos_path.read_text(encoding="utf-8"))
                self.todos = [Todo.from_dict(d) for d in data]
            except (json.JSONDecodeError, KeyError) as exc:
                logger.warning("Skipping corrupt todos file %s: %s", todos_path, exc)

        # If loading from a sibling session, switch our identity to
        # match; callers expect subsequent saves to go to the loaded
        # session's directory.
        if body is not None:
            self.body = target_body
        if session_id is not None:
            self.session_id = target_session

        # After persistent load, see if Redis has a fresher todo list
        # (the on-disk one may be stale from a prior save_persistent).
        session_todos = self._load_session_todos()
        if session_todos is not None:
            self.todos = session_todos

    def save_persistent(self, summary: str | None = None) -> Path:
        """Write events + todos + (optional) summary to the filesystem
        tier. Returns the session directory.

        Raises :class:`PermissionError` or :class:`OSError` if the path
        is unwritable — the caller decides whether to proceed.
        """
        d = self._persist_dir()
        d.mkdir(parents=True, exist_ok=True)
        events_path = d / "events.jsonl"
        with events_path.open("w", encoding="utf-8") as fh:
            for e in self.events:
                fh.write(json.dumps(e.to_dict()) + "\n")
        todos_path = d / "todos.json"
        todos_path.write_text(
            json.dumps([t.to_dict() for t in self.todos], indent=2),
            encoding="utf-8",
        )
        if summary is not None:
            (d / "summary.md").write_text(summary, encoding="utf-8")
        return d

    def render_context(
        self,
        budget_tokens: int = DEFAULT_CONTEXT_BUDGET_TOKENS,
        chars_per_token: float = DEFAULT_CHARS_PER_TOKEN,
    ) -> str:
        """Produce the recitation block for the next LLM call.

        Always includes:

        * The active todos (Manus recitation, ADR-043 §"Recitation
          cadence rule").
        * The most recent event (the one the model is reacting to).

        Then fills the remaining budget with reverse-chronological
        events from the working stream. If the active todos + most
        recent event alone exceed the budget, completed todos are
        dropped first; if still over, raises :class:`ValueError` rather
        than silently truncating the goal list — that failure mode bit
        ``plan_with_memory`` in EXP-038.
        """
        if budget_tokens <= 0:
            raise ValueError(f"budget_tokens must be positive, got {budget_tokens}")
        # Producing the recitation block IS a recitation — reset the cadence
        # counter so the enforced turn API doesn't force a redundant one.
        self._last_recite_turn = self._turn
        budget_chars = int(budget_tokens * chars_per_token)

        active = [t for t in self.todos if t.status not in ("done", "skipped")]
        most_recent = self.events[-1] if self.events else None

        def _render_todos(todos: Iterable[Todo]) -> str:
            if not todos:
                return "## Active todos\n(none)\n"
            lines = ["## Active todos"]
            for t in todos:
                marker = {"open": "[ ]", "in_progress": "[~]", "blocked": "[!]"}.get(
                    t.status, "[ ]"
                )
                lines.append(f"- {marker} {t.item}")
            return "\n".join(lines) + "\n"

        def _render_event(ev: Event) -> str:
            try:
                payload_str = json.dumps(ev.payload, indent=None, default=str)
            except (TypeError, ValueError):
                payload_str = repr(ev.payload)
            return f"### [{ev.event_type}]\n{payload_str}\n"

        # Floor: todos + most recent event MUST fit.
        todos_block = _render_todos(active)
        recent_block = _render_event(most_recent) if most_recent is not None else ""
        floor = todos_block + recent_block
        if len(floor) > budget_chars:
            # Drop completed/skipped todos (already excluded), then warn
            # the caller — refuse rather than silently truncate goals.
            raise ValueError(
                f"render_context floor ({len(floor)} chars) exceeds budget "
                f"({budget_chars} chars from {budget_tokens} tokens x "
                f"{chars_per_token} chars/token). Increase budget or "
                f"compress todos."
            )

        # Fill the rest with reverse-chronological events, skipping the
        # most recent (already included).
        remaining_chars = budget_chars - len(floor)
        history_blocks: list[str] = []
        for ev in reversed(self.events[:-1] if most_recent is not None else self.events):
            block = _render_event(ev)
            if len(block) > remaining_chars:
                break
            history_blocks.append(block)
            remaining_chars -= len(block)

        # Assemble: todos first (Manus recitation puts goals where the
        # model attends, but the active goal block at the END of context
        # is the variant that beats lost-in-middle. We put it at the top
        # AND duplicate at the bottom for the strict Manus pattern via a
        # short closing reminder).
        history_section = "## Recent events (newest first)\n" + "".join(history_blocks)
        closing_reminder = "\n## Goals (recite)\n" + todos_block

        rendered = (
            todos_block
            + "\n## Current event\n"
            + recent_block
            + "\n"
            + history_section
            + closing_reminder
        )
        # Final safety: clip if our assembly overshot (shouldn't, but
        # the closing duplication could push us a few chars over for a
        # huge todo list).
        if len(rendered) > budget_chars:
            rendered = rendered[:budget_chars]
        return rendered

    # -------- cadence enforcement (ADR-043) -------- #

    def turns_since_recitation(self) -> int:
        """Model turns elapsed since the last recitation."""
        return self._turn - self._last_recite_turn

    def recitation_due(self) -> bool:
        """True if the *next* enforced turn would owe a recitation.

        The invariant :meth:`assemble_turn_context` maintains is that this can
        never require more than :data:`N_RECITE` turns.
        """
        return (self._turn + 1 - self._last_recite_turn) >= N_RECITE

    def assemble_turn_context(
        self,
        budget_tokens: int = DEFAULT_CONTEXT_BUDGET_TOKENS,
        chars_per_token: float = DEFAULT_CHARS_PER_TOKEN,
    ) -> str | None:
        """Enforced-cadence entry point — call **once per model turn**.

        Advances the turn counter and returns the recitation block whenever a
        recitation is due (mechanically at most every :data:`N_RECITE` turns),
        otherwise ``None``. Because the counter resets whenever the block is
        rendered, a caller that routes every model turn through this method can
        never exceed :data:`N_RECITE` turns without reciting — the cadence is
        enforced by construction rather than requested in prose.
        """
        self._turn += 1
        if (self._turn - self._last_recite_turn) >= N_RECITE:
            # render_context resets _last_recite_turn to self._turn.
            return self.render_context(budget_tokens, chars_per_token)
        return None

    # -------- canonical ContextPack conversion (CF-05) -------- #

    def to_context_pack(
        self,
        pack_id: str | None = None,
        budget_tokens: int = DEFAULT_CONTEXT_BUDGET_TOKENS,
        chars_per_token: float = DEFAULT_CHARS_PER_TOKEN,
        model_context: str | None = None,
    ) -> ContextPack:
        """Convert working memory into a typed ``ContextPack``.

        Active todos become one high-priority ``working_memory`` evidence item;
        each event becomes a ``working_memory`` item (newest first). Provenance
        is preserved on every item (``producer="agent_memory"``, the body's
        ``session_id`` as ``run_id``, the event timestamp as ``retrieved_at``).
        The pack's token budget is enforced by
        :meth:`lab.platform.context_pack.ContextPack.assemble`, which records an
        explicit truncation for any item that does not fit.

        Returns a :class:`lab.platform.context_pack.ContextPack` (imported
        lazily to keep this module import-side-effect-free).
        """
        from lab.platform.context_pack import ContextPack, EvidenceItem

        pid = pack_id or f"agentmem:{self.body}:{self.session_id}"
        candidates: list[EvidenceItem] = []
        order = 0

        active = self.active_todos()
        if active:
            todos_text = "\n".join(f"- [{t.status}] {t.item}" for t in active)
            candidates.append(
                EvidenceItem.create(
                    item_id=f"{pid}:todos",
                    kind="working_memory",
                    content=todos_text,
                    producer="agent_memory",
                    tool="agent_memory",
                    run_id=self.session_id,
                    order=order,
                    chars_per_token=chars_per_token,
                )
            )
            order += 1

        for ev in reversed(self.events):
            try:
                payload_str = json.dumps(ev.payload, default=str)
            except (TypeError, ValueError):
                payload_str = repr(ev.payload)
            content = f"[{ev.event_type}] {payload_str}"
            candidates.append(
                EvidenceItem.create(
                    item_id=f"{pid}:ev:{order}",
                    kind="working_memory",
                    content=content,
                    producer="agent_memory",
                    tool="agent_memory",
                    run_id=self.session_id,
                    order=order,
                    retrieved_at=_iso_from_epoch(ev.timestamp),
                    chars_per_token=chars_per_token,
                )
            )
            order += 1

        return ContextPack.assemble(
            pack_id=pid,
            candidates=candidates,
            limit=budget_tokens,
            tokenizer=f"chars/{chars_per_token:g}-estimate",
            reserved=0,
            model_context=model_context,
        )


# ---------------------------------------------------------------------------
# Module-level convenience
# ---------------------------------------------------------------------------


def _iso_from_epoch(ts: float) -> str:
    """Format a ``time.time()`` epoch as an ISO-8601 UTC string."""
    from datetime import UTC, datetime

    return datetime.fromtimestamp(ts, tz=UTC).isoformat()


def new_memory(body: str, session_id: str) -> AgentMemory:
    """Construct an empty :class:`AgentMemory` for ``(body, session_id)``.

    Convenience for the common case; equivalent to
    ``AgentMemory(body=body, session_id=session_id)``.
    """
    return AgentMemory(body=body, session_id=session_id)


__all__ = [
    "DEFAULT_CHARS_PER_TOKEN",
    "DEFAULT_CONTEXT_BUDGET_TOKENS",
    "DEFAULT_PERSIST_ROOT",
    "N_RECITE",
    "SESSION_TTL_SECONDS",
    "AgentMemory",
    "Event",
    "EventType",
    "Todo",
    "TodoStatus",
    "new_memory",
    "persist_root",
]
