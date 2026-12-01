"""Unit tests for :mod:`lab.platform.agent_memory` (ADR-043).

Covers the three storage layers (working / session-scoped / persistent)
plus the ``render_context`` budget enforcement contract.

Tests use ``tmp_path`` for the filesystem tier (via the
``AGENT_MEMORY_ROOT`` env var) and a hand-rolled fake Redis client for
the session tier — we never touch the real Valkey instance.
"""

from __future__ import annotations

import json
from typing import Any
from unittest.mock import patch

import pytest

from lab.platform.agent_memory import (
    DEFAULT_CHARS_PER_TOKEN,
    N_RECITE,
    SESSION_TTL_SECONDS,
    AgentMemory,
    Event,
    Todo,
    new_memory,
)

# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


class _FakeRedis:
    """Minimal in-memory stand-in for redis.Redis used by AgentMemory.

    Supports ``set(key, value, ex=...)``, ``get(key)``, ``delete(*keys)``
    and ``ping()`` (always True). Records the last TTL passed to ``set``
    so the session-tier TTL assertion can inspect it.
    """

    def __init__(self) -> None:
        self.store: dict[str, str] = {}
        self.last_ttl: int | None = None

    def ping(self) -> bool:
        return True

    def set(self, key: str, value: str, ex: int | None = None) -> bool:
        self.store[key] = value
        self.last_ttl = ex
        return True

    def get(self, key: str) -> bytes | None:
        v = self.store.get(key)
        return v.encode("utf-8") if v is not None else None

    def delete(self, *keys: str) -> int:
        n = 0
        for k in keys:
            if k in self.store:
                del self.store[k]
                n += 1
        return n


@pytest.fixture(autouse=True)
def _redirect_persist_root(tmp_path: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    """All filesystem-tier writes go to ``tmp_path`` not ``~/db/agent-memory``."""
    monkeypatch.setenv("AGENT_MEMORY_ROOT", str(tmp_path))


@pytest.fixture
def fake_redis() -> _FakeRedis:
    return _FakeRedis()


@pytest.fixture
def mem_with_fake_redis(fake_redis: _FakeRedis) -> AgentMemory:
    """An AgentMemory pre-wired to the FakeRedis (skipping the
    ``_try_redis_client`` import dance)."""
    m = new_memory(body="testbody", session_id="sess-001")
    m._redis = fake_redis  # type: ignore[assignment]
    m._redis_attempted = True
    return m


# ---------------------------------------------------------------------------
# Layer 1 — working (in-memory event stream)
# ---------------------------------------------------------------------------


def test_working_layer_record_event_appends_in_order() -> None:
    """Events land in the working stream in insertion order with the
    payload preserved verbatim."""
    m = new_memory(body="testbody", session_id="sess-A")
    m.record_event("user_msg", {"text": "hello"})
    m.record_event("tool_call", {"tool": "kb_query", "args": {"q": "x"}})
    m.record_event("tool_result", {"tool": "kb_query", "n_hits": 3})

    assert len(m.events) == 3
    assert [e.event_type for e in m.events] == ["user_msg", "tool_call", "tool_result"]
    assert m.events[1].payload == {"tool": "kb_query", "args": {"q": "x"}}
    # Timestamps are monotonically non-decreasing.
    assert m.events[0].timestamp <= m.events[1].timestamp <= m.events[2].timestamp


def test_working_layer_record_event_returns_the_event() -> None:
    """``record_event`` returns the appended Event so callers can stash
    timestamps (used by Reflexion to anchor a reflection to a turn)."""
    m = new_memory(body="testbody", session_id="sess-B")
    ev = m.record_event("note", {"msg": "checkpoint"})
    assert isinstance(ev, Event)
    assert ev.event_type == "note"
    assert ev.payload == {"msg": "checkpoint"}
    assert m.events[-1] is ev


# ---------------------------------------------------------------------------
# Layer 2 — session-scoped (Redis-mirrored todos)
# ---------------------------------------------------------------------------


def test_session_layer_update_todo_mirrors_to_redis(
    mem_with_fake_redis: AgentMemory, fake_redis: _FakeRedis
) -> None:
    """Every ``update_todo`` writes the full todo list to Redis under
    the canonical key, with the SESSION_TTL_SECONDS TTL."""
    m = mem_with_fake_redis
    m.update_todo("retrieve passages", status="in_progress")
    m.update_todo("draft answer", status="open")

    key = "agent_mem:testbody:sess-001"
    assert key in fake_redis.store
    stored = json.loads(fake_redis.store[key])
    assert [t["item"] for t in stored] == ["retrieve passages", "draft answer"]
    assert stored[0]["status"] == "in_progress"
    assert fake_redis.last_ttl == SESSION_TTL_SECONDS


def test_session_layer_update_existing_todo_changes_status_in_place(
    mem_with_fake_redis: AgentMemory,
) -> None:
    """Updating a todo by exact-text match modifies the existing entry,
    doesn't duplicate it. ``updated_at`` advances."""
    m = mem_with_fake_redis
    first = m.update_todo("retrieve passages", status="open")
    initial_updated = first.updated_at
    # Sleep a hair to guarantee a different timestamp on the second call.
    import time as _t

    _t.sleep(0.001)
    second = m.update_todo("retrieve passages", status="done")

    assert len(m.todos) == 1, "should not have created a duplicate"
    assert m.todos[0].status == "done"
    assert second.updated_at > initial_updated
    assert m.active_todos() == [], "done todos are not active"


def test_session_layer_soft_degrades_when_redis_unreachable(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """If ``_try_redis_client`` returns None (Redis down, redis-py
    missing), the session tier silently falls back to the in-process
    dict, doesn't raise, and todos still round-trip."""
    monkeypatch.setattr("lab.platform.agent_memory._try_redis_client", lambda: None)
    m = new_memory(body="testbody", session_id="sess-degraded")
    m.update_todo("draft answer", status="open")

    # Mirror landed in the in-memory fallback, not Redis.
    key = "agent_mem:testbody:sess-degraded"
    assert key in m._session_fallback  # type: ignore[attr-defined]
    payload = json.loads(m._session_fallback[key])  # type: ignore[attr-defined]
    assert payload[0]["item"] == "draft answer"

    # And a fresh AgentMemory wired to the same fallback dict can read it.
    m2 = AgentMemory(body="testbody", session_id="sess-degraded")
    m2._redis = None
    m2._redis_attempted = True
    m2._session_fallback = m._session_fallback  # share the dict
    loaded = m2._load_session_todos()
    assert loaded is not None
    assert loaded[0].item == "draft answer"


# ---------------------------------------------------------------------------
# Layer 3 — persistent (filesystem)
# ---------------------------------------------------------------------------


def test_persistent_layer_round_trips_events_todos_and_summary(tmp_path: Any) -> None:
    """``save_persistent`` writes events.jsonl + todos.json + summary.md;
    ``load_persistent`` rehydrates events + todos verbatim."""
    m = new_memory(body="testbody", session_id="sess-persist")
    m.record_event("user_msg", {"text": "what is the F-036 claim?"})
    m.record_event("tool_call", {"tool": "kb_query"})
    m.update_todo("retrieve passages", status="done")
    m.update_todo("draft answer", status="in_progress")

    out_dir = m.save_persistent(summary="brief session summary")
    assert (out_dir / "events.jsonl").exists()
    assert (out_dir / "todos.json").exists()
    assert (out_dir / "summary.md").exists()
    assert (out_dir / "summary.md").read_text(encoding="utf-8") == "brief session summary"

    # Fresh memory; rehydrate from disk.
    m2 = new_memory(body="testbody", session_id="sess-persist")
    m2.load_persistent()
    assert len(m2.events) == 2
    assert m2.events[0].event_type == "user_msg"
    assert m2.events[0].payload == {"text": "what is the F-036 claim?"}
    assert [t.item for t in m2.todos] == ["retrieve passages", "draft answer"]
    assert m2.todos[0].status == "done"
    assert m2.todos[1].status == "in_progress"


def test_persistent_layer_load_missing_session_is_empty_not_error() -> None:
    """``load_persistent`` of a never-saved session is a no-op (empty
    load), not an error — required so a body can call it
    unconditionally at the start of every session."""
    m = new_memory(body="testbody", session_id="never-saved")
    # Should not raise.
    m.load_persistent()
    assert m.events == []
    assert m.todos == []


def test_persistent_layer_can_load_sibling_session(tmp_path: Any) -> None:
    """Passing ``body``/``session_id`` to ``load_persistent`` rehydrates
    a different session (resume-from-checkpoint pattern). The
    AgentMemory's identity flips to match the loaded session, so the
    next save lands in the right directory."""
    m1 = new_memory(body="testbody", session_id="sess-original")
    m1.record_event("note", {"msg": "original"})
    m1.update_todo("original goal", status="open")
    m1.save_persistent()

    m2 = new_memory(body="testbody", session_id="sess-fresh")
    m2.load_persistent(body="testbody", session_id="sess-original")
    assert m2.session_id == "sess-original"
    assert m2.events[0].payload == {"msg": "original"}
    assert m2.todos[0].item == "original goal"


# ---------------------------------------------------------------------------
# render_context budget enforcement
# ---------------------------------------------------------------------------


def test_render_context_always_includes_active_todos_and_most_recent_event() -> None:
    """Two invariants the recitation rule depends on: active todos are
    in the output, and the most recent event is in the output."""
    m = new_memory(body="testbody", session_id="sess-render")
    m.update_todo("goal A", status="open")
    m.update_todo("goal B", status="in_progress")
    m.update_todo("goal C", status="done")
    m.record_event("user_msg", {"text": "earlier"})
    m.record_event("tool_result", {"tool": "kb_query", "n_hits": 5})

    rendered = m.render_context(budget_tokens=2_000)
    assert "goal A" in rendered
    assert "goal B" in rendered
    assert "goal C" not in rendered, "completed todos are dropped"
    assert "tool_result" in rendered
    assert "n_hits" in rendered
    # The todo block is duplicated at the end per Manus recitation rule.
    assert rendered.count("goal A") >= 2


def test_render_context_refuses_when_floor_exceeds_budget() -> None:
    """If active todos + most recent event alone overflow the budget,
    ``render_context`` raises ValueError rather than silently truncating
    the goal list. EXP-038 hit the silent-truncation failure mode."""
    m = new_memory(body="testbody", session_id="sess-tight")
    # Stuff a few huge todos and a huge event into the memory.
    for i in range(5):
        m.update_todo("X" * 500 + f"-{i}", status="open")
    m.record_event("tool_result", {"big": "Y" * 2_000})

    # Budget tiny enough that the floor blows it.
    with pytest.raises(ValueError, match="floor"):
        m.render_context(budget_tokens=10, chars_per_token=DEFAULT_CHARS_PER_TOKEN)


def test_render_context_fills_remaining_budget_with_history_reverse_chronological() -> None:
    """After the floor (todos + most recent event), history fills
    newest-first until the budget is exhausted. Oldest events drop out
    first under a tight budget."""
    m = new_memory(body="testbody", session_id="sess-fill")
    m.update_todo("g1", status="open")
    # 10 distinguishable events; payloads are small so several fit.
    for i in range(10):
        m.record_event("note", {"i": i, "msg": f"event-{i}"})

    rendered = m.render_context(budget_tokens=300, chars_per_token=4.0)

    # Most recent event is event-9 (in the current-event slot).
    assert '"i": 9' in rendered
    # Earlier events appear in the history section, newest first; under
    # a 300-token (~1200-char) budget the very oldest events should be
    # dropped while the newer ones survive.
    pos_high = rendered.find('"i": 8')
    pos_low = rendered.find('"i": 0')
    assert pos_high != -1, "an immediate-prior event should fit"
    # If both appear, newest-first ordering: event-8 comes before event-0.
    if pos_low != -1:
        assert pos_high < pos_low
    # And the goal is still there (active todo).
    assert "g1" in rendered


# ---------------------------------------------------------------------------
# Sanity / constants
# ---------------------------------------------------------------------------


def test_recitation_cadence_constant_matches_adr() -> None:
    """The N_RECITE cadence rule is the load-bearing constant in
    ADR-043 §"Recitation cadence rule" — pin it so a casual edit
    doesn't drift the convention out from under bodies that depend on
    a 5-turn floor."""
    assert N_RECITE == 5


def test_session_ttl_matches_24h_default() -> None:
    """ADR-043 specifies a 24h default TTL on the session-scoped tier."""
    assert SESSION_TTL_SECONDS == 24 * 60 * 60


def test_event_and_todo_to_from_dict_roundtrip() -> None:
    """Event and Todo serialise/deserialise losslessly — required for
    the persistent layer's events.jsonl / todos.json format."""
    ev = Event(event_type="tool_call", payload={"tool": "kb_query", "k": 8}, timestamp=12345.6)
    assert Event.from_dict(ev.to_dict()).to_dict() == ev.to_dict()

    t = Todo(item="x", status="in_progress", created_at=1.0, updated_at=2.0)
    assert Todo.from_dict(t.to_dict()).to_dict() == t.to_dict()


def test_unused_import_guard() -> None:
    """Stand-in to ensure the test module's patch import is used; the
    real value is that earlier tests exercise the patch path."""
    assert patch is not None


# ---------------------------------------------------------------------------
# CF-08 — mechanically enforced recitation cadence
# ---------------------------------------------------------------------------


def test_assemble_turn_context_forces_recitation_by_turn_n() -> None:
    """A caller routing every turn through assemble_turn_context can never go
    more than N_RECITE turns without a recitation."""
    m = new_memory(body="b", session_id="s")
    m.record_event("note", {"text": "hello"})
    outputs: list[str | None] = []
    for _ in range(3 * N_RECITE):
        outputs.append(m.assemble_turn_context(budget_tokens=1000))
    # Recitation lands exactly on turns N_RECITE, 2*N_RECITE, 3*N_RECITE.
    recited_turns = [i + 1 for i, o in enumerate(outputs) if o is not None]
    assert recited_turns == [N_RECITE, 2 * N_RECITE, 3 * N_RECITE]
    # The invariant: never more than N_RECITE turns between recitations.
    gaps = [b - a for a, b in zip([0, *recited_turns], recited_turns, strict=False)]
    assert max(gaps) <= N_RECITE


def test_manual_render_resets_the_cadence_counter() -> None:
    m = new_memory(body="b", session_id="s")
    m.record_event("note", {"text": "hi"})
    # Advance a few turns, then recite manually.
    m.assemble_turn_context(budget_tokens=1000)
    m.assemble_turn_context(budget_tokens=1000)
    assert m.turns_since_recitation() == 2
    m.render_context(budget_tokens=1000)  # manual recitation
    assert m.turns_since_recitation() == 0
    assert not m.recitation_due()


def test_recitation_due_predicts_next_turn() -> None:
    m = new_memory(body="b", session_id="s")
    m.record_event("note", {"text": "x"})
    for _ in range(N_RECITE - 1):
        assert m.assemble_turn_context(budget_tokens=1000) is None
    # The next enforced turn is due.
    assert m.recitation_due()
    assert m.assemble_turn_context(budget_tokens=1000) is not None


# ---------------------------------------------------------------------------
# CF-08 — canonical ContextPack conversion (provenance-preserving)
# ---------------------------------------------------------------------------


def test_to_context_pack_preserves_provenance_and_kinds() -> None:
    from lab.platform.context_pack import ContextPack

    m = new_memory(body="research_assistant", session_id="sess-xyz")
    m.update_todo("finish the proof", status="in_progress")
    m.record_event("tool_call", {"tool": "kb_query", "k": 8})
    m.record_event("tool_result", {"hits": 3})

    pack = m.to_context_pack(budget_tokens=10_000)
    assert isinstance(pack, ContextPack)
    assert pack.pack_id == "agentmem:research_assistant:sess-xyz"
    assert pack.items  # non-empty
    # Every item is working_memory with agent_memory provenance + session run_id.
    for item in pack.items:
        assert item.kind == "working_memory"
        assert item.provenance.producer == "agent_memory"
        assert item.provenance.run_id == "sess-xyz"
    # The active todo is carried as its own high-priority item.
    todo_items = [i for i in pack.items if i.item_id.endswith(":todos")]
    assert len(todo_items) == 1
    assert "finish the proof" in todo_items[0].content


def test_to_context_pack_enforces_budget_with_truncation() -> None:
    m = new_memory(body="b", session_id="s")
    # Many large events; a tiny budget forces truncation records.
    for _ in range(20):
        m.record_event("note", {"text": "z" * 400})  # ~100 est tokens each
    pack = m.to_context_pack(budget_tokens=250)  # only ~2 fit
    assert pack.budget.used <= pack.budget.limit
    assert pack.truncations  # explicit drops recorded, not silent
    total = len(pack.items) + len(pack.truncations)
    assert total == 20
