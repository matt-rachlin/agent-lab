"""Headless smoke tests for the council TUI.

`--help` must always work (no services). The pilot test drives the app with
a fake ledger so it mounts + renders without a live Postgres/Valkey, and the
event-model tests cover the schema shim + tree reconstruction.
"""

from __future__ import annotations

import pytest
from council_tui import data
from council_tui.app import CouncilApp
from council_tui.events import Event, style_for


def test_help_exits_zero(capsys: pytest.CaptureFixture[str]) -> None:
    from council_tui.app import main

    assert main(["--help"]) == 0
    out = capsys.readouterr().out
    assert "council" in out


def test_event_from_json_round_trip() -> None:
    raw = (
        '{"schema_version":1,"event_id":"e1","ts":1.5,"type":"agent.spawn",'
        '"session_id":"cc-1","parent_id":null,'
        '"payload":{"agent_type":"reviewer","description":"look","tool":"Agent"},'
        '"future_field":"ignored"}'
    )
    ev = Event.from_json(raw)
    assert ev is not None
    assert ev.type == "agent.spawn"
    assert ev.session_id == "cc-1"
    assert ev.payload["agent_type"] == "reviewer"
    assert ev.summary().startswith("reviewer")
    assert style_for("agent.spawn") == "blue"


def test_event_from_json_rejects_garbage() -> None:
    assert Event.from_json("not json") is None
    assert Event.from_json("[1,2,3]") is None
    assert Event.from_json('{"no":"type"}') is None


def test_error_event_flagged() -> None:
    ev = Event.from_json('{"type":"agent.stop","payload":{"ok":false}}')
    assert ev is not None
    assert ev.is_error is True


def test_tree_model_nests_by_parent() -> None:
    tm = data.TreeModel()
    spawn = Event(
        type="agent.spawn",
        event_id="a1",
        session_id="cc-1",
        parent_id=None,
        payload={"agent_type": "planner"},
    )
    consult = Event(
        type="consult.end",
        event_id="c1",
        session_id="cc-1",
        parent_id="a1",
        payload={"mode": "advise", "model_ids": ["kimi-k2.6"]},
    )
    tm.add(spawn)
    tm.add(consult)
    assert "cc-1" in tm.sessions
    assert tm.sessions["cc-1"].children == ["a1"]
    assert tm.nodes["a1"].children == ["c1"]


def test_tree_model_nests_executor_subagents() -> None:
    """An executor.start carries the CC child's session id; that child's own
    agent.spawn events nest beneath the executor node (design §10, R42)."""
    tm = data.TreeModel()
    start = Event(
        type="executor.start",
        event_id="exec1",
        session_id="cc-caller",
        parent_id=None,
        payload={"adapter": "claude-code", "cc_session_id": "cc-child", "run_id": "r1"},
    )
    # the executor's own subagent — arrives under the CC child's session id
    subagent = Event(
        type="agent.spawn",
        event_id="sub1",
        session_id="cc-child",
        parent_id=None,
        payload={"agent_type": "reviewer"},
    )
    tm.add(start)
    tm.add(subagent)
    # executor node roots under the caller session
    assert tm.sessions["cc-caller"].children == ["exec1"]
    # the subagent nests beneath the executor node, NOT under a new session root
    assert tm.nodes["exec1"].children == ["sub1"]
    assert "cc-child" not in tm.sessions or "sub1" not in tm.sessions["cc-child"].children


def test_tree_model_orphan_falls_back_to_session() -> None:
    tm = data.TreeModel()
    # parent never seen → attaches under the session root.
    ev = Event(type="consult.start", event_id="c9", session_id="cc-2", parent_id="missing")
    tm.add(ev)
    assert tm.sessions["cc-2"].children == ["c9"]


class _FakeLedger(data.Ledger):
    def __init__(self) -> None:  # bypass DSN
        self._dsn = "postgresql://fake"

    def recent_events(self, hours: int = 24, limit: int = 5000) -> list[data.HistoryEvent]:
        return [
            data.HistoryEvent(
                type="agent.spawn",
                event_id="h1",
                ts=1.0,
                session_id="cc-hist",
                parent_id=None,
                payload={"agent_type": "seeded"},
            )
        ]

    def per_model_aggregates(self) -> list[data.ModelAgg]:
        return [data.ModelAgg("kimi-k2.6", "today", 3, 100, 200, 0.01, 1200)]

    def hit_rates(self) -> list[data.HitRate]:
        return [data.HitRate("kimi-k2.6", "general", 0.66, 3)]


@pytest.mark.asyncio
async def test_app_mounts_and_renders() -> None:
    app = CouncilApp(ledger=_FakeLedger())
    async with app.run_test() as pilot:
        await pilot.pause()
        # aggregates + hit-rate seeded from the fake ledger
        assert app.agg_table.row_count >= 1
        assert app.hits_table.row_count >= 1
        # a live event flows into the stream + tree
        app._handle_event(
            Event(
                type="consult.end",
                event_id="live1",
                session_id="cc-live",
                parent_id=None,
                payload={"mode": "advise", "model_ids": ["glm-5.2"], "cost_usd": 0.02},
            )
        )
        await pilot.pause()
        assert "cc-live" in app.tree_model.sessions
        # history seeded the tree too
        assert "cc-hist" in app.tree_model.sessions
        app.action_quit_app()
