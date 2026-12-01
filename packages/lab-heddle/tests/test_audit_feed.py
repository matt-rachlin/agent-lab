"""Audit feed — the chronological "what did my agent do while I slept" timeline
(Wave-4 fusion, roadmap §46).

The headline guarantees, proven end-to-end against a faithful multi-interaction
history in the event store:

* **Chronological order** — every entry is dated by its real event timestamp and
  the feed is globally time-ordered, across interactions and runs.
* **Fidelity** — each LM call carries its exact cost/tokens, each tool call its
  verbatim args + result + *reversibility* (a "send email" reads as irreversible,
  side-effecting), each decision + error surfaced.
* **Filtering** — ``side_effecting_only`` keeps only world-changing tool calls,
  ``errors_only`` only failures, and the ``since``/``until`` window bounds by time.
* **Scope isolation** — a feed for agent A never contains agent B's activity,
  both across runs and within a shared run.

Offline: a per-run gap-free in-memory store (the interaction module's own test
fixture pattern) with hand-stamped timestamps, so the timeline is exactly
controllable. Every read runs the identical projection code path Postgres runs.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

from lab.heddle.runs.audit_feed import (
    ActionLogRow,
    AuditFeed,
    FeedEntryKind,
    FeedScope,
    audit_feed,
    correlate_action_log,
    resolve_reversibility,
)
from lab.heddle.runs.events import Event, EventType
from ulid import ULID


@dataclass
class _MemStore:
    """Per-run gap-free in-memory store (EventStore's seq semantics, offline).

    Preserves each event's timestamp verbatim (only ``seq`` is reassigned), so a
    hand-built log has a fully controllable timeline."""

    logs: dict[str, list[Event]] = field(default_factory=dict)

    def append_event(self, event: Event) -> Event:
        log = self.logs.setdefault(event.run_id, [])
        stored = event.with_seq(len(log))
        log.append(stored)
        return stored

    def replay(self, run_id: str) -> list[Event]:
        return list(self.logs.get(run_id, []))


T0 = datetime(2026, 7, 22, 3, 0, 0, tzinfo=UTC)


def _at(minute: int, second: int = 0) -> datetime:
    return datetime(2026, 7, 22, 3, minute, second, tzinfo=UTC)


def _add(
    store: _MemStore,
    run_id: str,
    etype: EventType,
    source: str,
    payload: dict[str, Any],
    ts: datetime,
) -> Event:
    ev = Event(
        id=str(ULID()),
        run_id=run_id,
        seq=0,
        type=etype,
        source=source,
        timestamp=ts,
        payload=payload,
    )
    return store.append_event(ev)


def _llm(
    store: _MemStore,
    run_id: str,
    iid: str,
    *,
    model: str,
    text: str,
    prompt: int,
    completion: int,
    cost: float,
    req_ts: datetime,
    resp_ts: datetime,
    tool_calls: list[dict[str, Any]] | None = None,
) -> None:
    _add(
        store,
        run_id,
        EventType.LLM_REQUESTED,
        "worker:x",
        {"model": model, "messages": [{"role": "user", "content": text}]},
        req_ts,
    )
    _add(
        store,
        run_id,
        EventType.LLM_RESPONDED,
        "worker:x",
        {
            "interaction_id": iid,
            "model": model,
            "text": text,
            "tool_calls": tool_calls or [],
            "usage": {"prompt_tokens": prompt, "completion_tokens": completion},
            "cost_usd": cost,
            "latency_ms": (resp_ts - req_ts).total_seconds() * 1000.0,
        },
        resp_ts,
    )


def _tool(
    store: _MemStore,
    run_id: str,
    iid: str,
    *,
    tool: str,
    args: dict[str, Any],
    result: str,
    ok: bool,
    req_ts: datetime,
    resp_ts: datetime,
) -> None:
    _add(store, run_id, EventType.TOOL_REQUESTED, "worker:x", {"tool": tool, "args": args}, req_ts)
    _add(
        store,
        run_id,
        EventType.TOOL_RESPONDED,
        "worker:x",
        {
            "interaction_id": iid,
            "tool": tool,
            "result": result,
            "ok": ok,
            "latency_ms": (resp_ts - req_ts).total_seconds() * 1000.0,
        },
        resp_ts,
    )


def _build_history() -> _MemStore:
    """A faithful overnight history: agent 'nyx' across two interactions in one
    run, agent 'zephyr' in a second run, and a shared run whose second
    interaction belongs to 'zephyr' (the intra-run isolation edge case)."""
    store = _MemStore()

    # --- run-nyx, interaction 1 (morning mail) --------------------------------
    _add(
        store,
        "run-nyx",
        EventType.RUN_STARTED,
        "orchestrator",
        {"agent": "nyx", "goal": "overnight assistant", "asb_digest": "sha256:aaa"},
        _at(0),
    )
    _add(
        store,
        "run-nyx",
        EventType.INTERACTION_STARTED,
        "worker:x",
        {
            "interaction_id": "itx-morning",
            "request": "triage overnight mail",
            "agent": "nyx",
            "asb_digest": "sha256:aaa",
        },
        _at(0),
    )
    _llm(
        store,
        "run-nyx",
        "itx-morning",
        model="claude-sonnet",
        text="reading mail",
        prompt=1000,
        completion=20,
        cost=0.0030,
        req_ts=_at(0, 1),
        resp_ts=_at(0, 2),
    )
    # a REVERSIBLE read (email_read) — must NOT be flagged side-effecting
    _tool(
        store,
        "run-nyx",
        "itx-morning",
        tool="email_read",
        args={"folder": "inbox"},
        result="2 unread",
        ok=True,
        req_ts=_at(5, 0),
        resp_ts=_at(5, 1),
    )
    _add(
        store,
        "run-nyx",
        EventType.ACTION_PROPOSED,
        "worker:x",
        {
            "interaction_id": "itx-morning",
            "action": "email_send",
            "args": {"to": "boss@example.com"},
        },
        _at(13, 59),
    )
    # the IRREVERSIBLE side effect — the headline "at 03:14 it sent an email"
    _tool(
        store,
        "run-nyx",
        "itx-morning",
        tool="email_send",
        args={"to": "boss@example.com", "subject": "overnight summary"},
        result="sent (id=msg-1)",
        ok=True,
        req_ts=_at(14, 0),
        resp_ts=_at(14, 2),
    )
    _llm(
        store,
        "run-nyx",
        "itx-morning",
        model="claude-sonnet",
        text="mail handled",
        prompt=1100,
        completion=8,
        cost=0.0018,
        req_ts=_at(15, 0),
        resp_ts=_at(15, 1),
    )
    _add(
        store,
        "run-nyx",
        EventType.INTERACTION_FINISHED,
        "worker:x",
        {"interaction_id": "itx-morning", "status": "finished", "response": "mail handled"},
        _at(15, 2),
    )

    # --- run-nyx, interaction 2 (a file op that fails) ------------------------
    _add(
        store,
        "run-nyx",
        EventType.INTERACTION_STARTED,
        "worker:x",
        {
            "interaction_id": "itx-file",
            "request": "update the report",
            "agent": "nyx",
            "asb_digest": "sha256:aaa",
        },
        _at(20, 0),
    )
    _tool(
        store,
        "run-nyx",
        "itx-file",
        tool="fs_read",
        args={"path": "report.md"},
        result="# Report",
        ok=True,
        req_ts=_at(20, 1),
        resp_ts=_at(20, 2),
    )
    # an IRREVERSIBLE side effect that FAILED (side_effecting AND is_error)
    _tool(
        store,
        "run-nyx",
        "itx-file",
        tool="fs_write",
        args={"path": "/etc/report.md"},
        result="permission denied",
        ok=False,
        req_ts=_at(21, 0),
        resp_ts=_at(21, 3),
    )
    _add(
        store,
        "run-nyx",
        EventType.INTERACTION_FINISHED,
        "worker:x",
        {"interaction_id": "itx-file", "status": "errored", "response": "write failed"},
        _at(21, 5),
    )

    # --- run-zephyr (a DIFFERENT deployed agent) ------------------------------
    _add(
        store,
        "run-zephyr",
        EventType.RUN_STARTED,
        "orchestrator",
        {"agent": "zephyr", "goal": "shopping bot", "asb_digest": "sha256:bbb"},
        _at(9),
    )
    _add(
        store,
        "run-zephyr",
        EventType.INTERACTION_STARTED,
        "worker:z",
        {
            "interaction_id": "itx-buy",
            "request": "buy milk",
            "agent": "zephyr",
            "asb_digest": "sha256:bbb",
        },
        _at(9),
    )
    # zephyr moves money at 03:10 — chronologically BETWEEN nyx's actions, so a
    # correct nyx feed must exclude it despite the interleaving in time.
    _tool(
        store,
        "run-zephyr",
        "itx-buy",
        tool="payment",
        args={"amount": 4.5},
        result="charged",
        ok=True,
        req_ts=_at(10, 0),
        resp_ts=_at(10, 1),
    )
    _add(
        store,
        "run-zephyr",
        EventType.INTERACTION_FINISHED,
        "worker:z",
        {"interaction_id": "itx-buy", "status": "finished", "response": "bought"},
        _at(10, 2),
    )

    # --- run-shared: RunStarted agent nyx, but a zephyr interaction inside it
    # (multi-tenant edge case — the interaction-level isolation gate must drop it)
    _add(
        store,
        "run-shared",
        EventType.RUN_STARTED,
        "orchestrator",
        {"agent": "nyx", "goal": "shared process", "asb_digest": "sha256:aaa"},
        _at(30),
    )
    _add(
        store,
        "run-shared",
        EventType.INTERACTION_STARTED,
        "worker:x",
        {
            "interaction_id": "itx-nyx-shared",
            "request": "nyx task",
            "agent": "nyx",
            "asb_digest": "sha256:aaa",
        },
        _at(30),
    )
    _tool(
        store,
        "run-shared",
        "itx-nyx-shared",
        tool="fs_read",
        args={"path": "a"},
        result="ok",
        ok=True,
        req_ts=_at(30, 1),
        resp_ts=_at(30, 2),
    )
    _add(
        store,
        "run-shared",
        EventType.INTERACTION_FINISHED,
        "worker:x",
        {"interaction_id": "itx-nyx-shared", "status": "finished", "response": "done"},
        _at(30, 3),
    )
    _add(
        store,
        "run-shared",
        EventType.INTERACTION_STARTED,
        "worker:z",
        {
            "interaction_id": "itx-zephyr-shared",
            "request": "zephyr task",
            "agent": "zephyr",
            "asb_digest": "sha256:bbb",
        },
        _at(31),
    )
    _tool(
        store,
        "run-shared",
        "itx-zephyr-shared",
        tool="email_send",
        args={"to": "x"},
        result="sent",
        ok=True,
        req_ts=_at(31, 1),
        resp_ts=_at(31, 2),
    )
    _add(
        store,
        "run-shared",
        EventType.INTERACTION_FINISHED,
        "worker:z",
        {"interaction_id": "itx-zephyr-shared", "status": "finished", "response": "done"},
        _at(31, 3),
    )
    return store


# --------------------------------------------------------------------------- #
# reversibility classification
# --------------------------------------------------------------------------- #


def test_reversibility_classification() -> None:
    assert resolve_reversibility("email_send") == ("irreversible", True)
    assert resolve_reversibility("email_read") == ("reversible", True)
    assert resolve_reversibility("fs_write") == ("irreversible", True)
    assert resolve_reversibility("payment") == ("irreversible", True)
    # unknown tool → conservatively dangerous, flagged as not-known
    rev, known = resolve_reversibility("mystery_tool")
    assert rev == "irreversible"
    assert known is False


# --------------------------------------------------------------------------- #
# 1. chronology + fidelity
# --------------------------------------------------------------------------- #


def test_feed_is_chronological_and_faithful() -> None:
    store = _build_history()
    feed = audit_feed(FeedScope.for_agent("nyx"), store=store)

    # globally time-ordered
    times = [e.timestamp for e in feed.entries]
    assert times == sorted(times)

    # covers exactly nyx's two interactions across run-nyx + run-shared
    assert set(feed.interaction_ids) == {"itx-morning", "itx-file", "itx-nyx-shared"}

    # the headline side effect is captured with full fidelity
    sends = [e for e in feed.entries if e.detail.get("tool") == "email_send"]
    assert len(sends) == 1
    send = sends[0]
    assert send.kind is FeedEntryKind.TOOL_CALL
    assert send.timestamp == _at(14, 2)
    assert send.detail["args"] == {"to": "boss@example.com", "subject": "overnight summary"}
    assert send.detail["result"] == "sent (id=msg-1)"
    assert send.detail["ok"] is True
    assert send.reversibility == "irreversible"
    assert send.side_effecting is True
    assert send.is_error is False

    # email_read is reversible → present but NOT side-effecting
    reads = [e for e in feed.entries if e.detail.get("tool") == "email_read"]
    assert len(reads) == 1
    assert reads[0].side_effecting is False
    assert reads[0].reversibility == "reversible"

    # LM call fidelity: exact cost + tokens preserved
    llms = [e for e in feed.entries if e.kind is FeedEntryKind.LLM_CALL]
    assert len(llms) == 2
    first_llm = llms[0]
    assert first_llm.detail["prompt_tokens"] == 1000
    assert first_llm.detail["completion_tokens"] == 20
    assert first_llm.cost_usd == 0.0030
    assert first_llm.detail["exact"] is True

    # decision surfaced
    decisions = [e for e in feed.entries if e.kind is FeedEntryKind.DECISION]
    assert any(d.detail["detail"] == "email_send" for d in decisions)

    # the failed file interaction produced an ERROR entry
    errors = [e for e in feed.entries if e.kind is FeedEntryKind.ERROR]
    assert len(errors) == 1
    assert errors[0].interaction_id == "itx-file"
    assert errors[0].is_error is True

    # brackets present for every interaction
    starts = [e for e in feed.entries if e.kind is FeedEntryKind.INTERACTION_START]
    finishes = [e for e in feed.entries if e.kind is FeedEntryKind.INTERACTION_FINISH]
    assert len(starts) == 3
    assert len(finishes) == 3

    # cost is attributed to LM calls only (not double-counted on the finish bracket)
    assert feed.total_cost_usd == 0.0030 + 0.0018

    # "at 03:14 the agent sent an email; at 03:20 it read a file"
    order = [(e.kind, e.detail.get("tool")) for e in feed.entries]
    idx_send = order.index((FeedEntryKind.TOOL_CALL, "email_send"))
    idx_fsread = order.index((FeedEntryKind.TOOL_CALL, "fs_read"))
    assert idx_send < idx_fsread


# --------------------------------------------------------------------------- #
# 2. filtering — side-effecting-only, error-only, time-window
# --------------------------------------------------------------------------- #


def test_side_effecting_only_filter() -> None:
    store = _build_history()
    feed = audit_feed(FeedScope.for_agent("nyx"), store=store, side_effecting_only=True)

    tools = sorted(e.detail["tool"] for e in feed.entries)
    # only the world-changing tools: email_send (ok) + fs_write (failed)
    assert tools == ["email_send", "fs_write"]
    assert all(e.side_effecting for e in feed.entries)
    # reversible reads (email_read, fs_read) and non-tool entries are excluded
    assert all(e.kind is FeedEntryKind.TOOL_CALL for e in feed.entries)


def test_errors_only_filter() -> None:
    store = _build_history()
    feed = audit_feed(FeedScope.for_agent("nyx"), store=store, errors_only=True)

    assert all(e.is_error for e in feed.entries)
    kinds = {e.kind for e in feed.entries}
    # the failed fs_write tool call AND the errored interaction's ERROR entry
    assert kinds == {FeedEntryKind.TOOL_CALL, FeedEntryKind.ERROR}
    failed_tool = [e for e in feed.entries if e.kind is FeedEntryKind.TOOL_CALL]
    assert len(failed_tool) == 1
    assert failed_tool[0].detail["tool"] == "fs_write"
    assert failed_tool[0].detail["ok"] is False


def test_time_window_filter() -> None:
    store = _build_history()
    feed = audit_feed(
        FeedScope.for_agent("nyx"),
        store=store,
        since=_at(14, 0),
        until=_at(20, 30),
    )
    # window [03:14:00, 03:20:30]: email_send(:14), 2nd llm(:15:01),
    # itx-morning finish(:15:02), itx-file start(:20:00), fs_read(:20:02)
    times = [e.timestamp for e in feed.entries]
    assert times == sorted(times)
    assert min(times) >= _at(14, 0)
    assert max(times) <= _at(20, 30)
    tools = {e.detail.get("tool") for e in feed.entries if e.kind is FeedEntryKind.TOOL_CALL}
    assert tools == {"email_send", "fs_read"}
    # the earlier email_read (:05) and the later fs_write (:21) are outside the window
    assert "email_read" not in tools
    assert "fs_write" not in tools


def test_kinds_filter() -> None:
    store = _build_history()
    feed = audit_feed(
        FeedScope.for_agent("nyx"),
        store=store,
        kinds=["tool_call"],
    )
    assert feed.entries
    assert all(e.kind is FeedEntryKind.TOOL_CALL for e in feed.entries)


# --------------------------------------------------------------------------- #
# 3. scope isolation — A must never see B
# --------------------------------------------------------------------------- #


def test_scope_isolation_across_and_within_runs() -> None:
    store = _build_history()

    nyx = audit_feed(FeedScope.for_agent("nyx"), store=store)
    # every entry is nyx's
    assert {e.agent for e in nyx.entries} == {"nyx"}
    # zephyr's payment (cross-run) is absent even though it happened at 03:10,
    # between nyx's 03:05 read and 03:14 send
    assert all(e.detail.get("tool") != "payment" for e in nyx.entries)
    # the zephyr interaction that lived INSIDE run-shared is dropped by the
    # interaction-level isolation gate
    assert "itx-zephyr-shared" not in nyx.interaction_ids
    assert all(e.interaction_id != "itx-zephyr-shared" for e in nyx.entries)

    zephyr = audit_feed(FeedScope.for_agent("zephyr"), store=store)
    assert {e.agent for e in zephyr.entries} == {"zephyr"}
    # zephyr DOES see its own payment + shared-run email_send
    zt = {e.detail.get("tool") for e in zephyr.entries if e.kind is FeedEntryKind.TOOL_CALL}
    assert zt == {"payment", "email_send"}
    assert "itx-morning" not in zephyr.interaction_ids


def test_scope_by_bundle_digest() -> None:
    store = _build_history()
    feed = audit_feed(FeedScope.for_bundle("sha256:bbb"), store=store)
    # only zephyr's Bundle activity (run-zephyr + the zephyr interaction in run-shared)
    assert {e.agent for e in feed.entries} == {"zephyr"}
    assert set(feed.interaction_ids) == {"itx-buy", "itx-zephyr-shared"}


def test_scope_by_run() -> None:
    store = _build_history()
    feed = audit_feed(FeedScope.for_run("run-zephyr"), store=store)
    assert set(feed.run_ids) == {"run-zephyr"}
    assert set(feed.interaction_ids) == {"itx-buy"}


def test_parse_autodetects_run_vs_agent_vs_bundle() -> None:
    store = _build_history()
    # existing run id → run scope
    assert audit_feed("run-nyx", store=store).run_ids == ("run-nyx",)
    # digest → bundle scope
    dg = audit_feed("sha256:bbb", store=store)
    assert {e.agent for e in dg.entries} == {"zephyr"}
    # bare name that is not a run → agent scope
    ag = audit_feed("nyx", store=store)
    assert {e.agent for e in ag.entries} == {"nyx"}


# --------------------------------------------------------------------------- #
# 4. rendering + limit
# --------------------------------------------------------------------------- #


def test_render_reads_like_a_timeline() -> None:
    store = _build_history()
    feed = audit_feed(FeedScope.for_agent("nyx"), store=store)
    text = feed.render()
    assert "# Audit feed — agent 'nyx'" in text
    assert "email_send" in text
    assert "[SIDE-EFFECT]" in text
    assert "[ERROR]" in text
    # chronological: the 03:14 send line precedes the 03:20 file read line
    assert text.index("email_send") < text.index("fs_read")


def test_limit_caps_entries() -> None:
    store = _build_history()
    feed = audit_feed(FeedScope.for_agent("nyx"), store=store, limit=3)
    assert len(feed.entries) == 3
    # still the EARLIEST three (time-ordered before the cap)
    assert feed.entries[0].timestamp == _at(0)


def test_empty_feed_renders_cleanly() -> None:
    store = _MemStore()
    feed = audit_feed(FeedScope.for_agent("ghost"), store=store)
    assert feed.entries == ()
    assert "(no activity)" in feed.render()


# --------------------------------------------------------------------------- #
# 5. ADR-013 agent_action_log provenance correlation (best-effort)
# --------------------------------------------------------------------------- #


def test_action_log_correlation_attaches_provenance() -> None:
    store = _build_history()
    rows = [
        ActionLogRow(
            actor="nyx",
            action="email_send",
            args={"to": "boss@example.com"},
            approved_by="human:matt",
            outcome="ok",
            row_hash="hash-abc",
            created_at=_at(14, 1),  # within the 5s window of the :14:02 tool call
        ),
        ActionLogRow(
            actor="nyx",
            action="payment",  # no matching nyx tool call → left unused
            args={},
            approved_by=None,
            outcome="ok",
            row_hash="hash-xyz",
            created_at=_at(40, 0),
        ),
    ]
    feed = audit_feed(FeedScope.for_agent("nyx"), store=store, action_log_rows=rows)
    send = next(e for e in feed.entries if e.detail.get("tool") == "email_send")
    assert send.detail["action_log"]["row_hash"] == "hash-abc"
    assert send.detail["action_log"]["approved_by"] == "human:matt"
    # a tool call with no ledger row nearby is left unenriched
    fsread = next(e for e in feed.entries if e.detail.get("tool") == "fs_read")
    assert "action_log" not in fsread.detail


def test_correlate_action_log_is_pure_and_windowed() -> None:
    base = datetime(2026, 7, 22, 3, 14, 2, tzinfo=UTC)
    entries = audit_feed(FeedScope.for_agent("nyx"), store=_build_history()).entries
    entries_list = list(entries)
    # a row far outside the window must NOT attach
    far = [
        ActionLogRow(
            actor="nyx",
            action="email_send",
            args={},
            approved_by=None,
            outcome="ok",
            row_hash="far",
            created_at=base + timedelta(minutes=10),
        )
    ]
    out = correlate_action_log(entries_list, far)
    send = next(e for e in out if e.detail.get("tool") == "email_send")
    assert "action_log" not in send.detail
    # original entries untouched (purity)
    orig_send = next(e for e in entries_list if e.detail.get("tool") == "email_send")
    assert "action_log" not in orig_send.detail


def test_feed_as_dict_is_json_shaped() -> None:
    store = _build_history()
    feed = audit_feed(FeedScope.for_agent("nyx"), store=store)
    d = feed.as_dict()
    assert d["scope"] == "agent 'nyx'"
    assert d["entry_count"] == len(feed.entries)
    assert isinstance(d["entries"], list)
    assert d["entries"][0]["kind"] in {k.value for k in FeedEntryKind}
    assert isinstance(feed, AuditFeed)
