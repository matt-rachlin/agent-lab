"""G-C7 post-deployment monitoring — append-only incident log."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from lab.observability.vertical_monitor import (
    IncidentKind,
    IncidentLog,
    IncidentStatus,
    ListIncidentSink,
    Severity,
)


def _t(hour: int) -> datetime:
    return datetime(2026, 7, 10, tzinfo=UTC) + timedelta(hours=hour)


def test_open_update_close_records_state_transitions() -> None:
    log = IncidentLog()
    inc = log.open_incident(
        "INC-1",
        kind=IncidentKind.DRIFT_ALERT,
        title="accuracy drift on credit-v1",
        severity=Severity.HIGH,
        actor="monitor-bot",
        now=_t(0),
        vertical_id="credit-v1",
        detail="sustained 3-obs drop below CI",
    )
    assert inc.status is IncidentStatus.OPEN
    assert inc.opened_by == "monitor-bot"
    assert inc.kind is IncidentKind.DRIFT_ALERT
    assert inc.is_open

    inc = log.update(
        "INC-1",
        actor="analyst-jane",
        now=_t(1),
        note="reproduced on shadow eval",
        status=IncidentStatus.INVESTIGATING,
    )
    assert inc.status is IncidentStatus.INVESTIGATING

    inc = log.close(
        "INC-1",
        actor="analyst-jane",
        now=_t(4),
        resolution="retrain scheduled; envelope re-cert pending",
    )
    assert inc.status is IncidentStatus.CLOSED
    assert not inc.is_open
    assert inc.closed_at == _t(4)
    assert inc.resolution is not None
    assert "retrain" in inc.resolution


def test_event_stream_is_append_only() -> None:
    log = IncidentLog()
    log.open_incident(
        "INC-1",
        kind=IncidentKind.OPERATOR_REPORTED,
        title="operator flagged bad output",
        severity=Severity.MEDIUM,
        actor="op",
        now=_t(0),
        vertical_id="legal-v1",
    )
    log.update("INC-1", actor="op", now=_t(1), note="triaging")
    log.close("INC-1", actor="op", now=_t(2), resolution="false alarm")

    events = log.events()
    assert [e.action for e in events] == ["open", "update", "close"]
    assert [e.seq for e in events] == [0, 1, 2]
    # Folding the stream never mutates prior events: every event is attributable.
    assert all(e.actor and e.ts for e in events)


def test_cannot_update_or_close_a_closed_incident() -> None:
    log = IncidentLog()
    log.open_incident(
        "INC-1",
        kind=IncidentKind.LEAKAGE_PROBE_FAILURE,
        title="re-run leakage probe crossed a canary",
        severity=Severity.CRITICAL,
        actor="monitor-bot",
        now=_t(0),
        vertical_id="aml-v2",
    )
    log.close("INC-1", actor="ciso", now=_t(1), resolution="rotated boundary schema")
    with pytest.raises(ValueError, match="closed"):
        log.update("INC-1", actor="ciso", now=_t(2), note="late note")
    with pytest.raises(ValueError, match="closed"):
        log.close("INC-1", actor="ciso", now=_t(2), resolution="again")


def test_duplicate_open_rejected() -> None:
    log = IncidentLog()
    log.open_incident(
        "INC-1",
        kind=IncidentKind.ESCALATION_RATE_SPIKE,
        title="escalation rate 2x baseline",
        severity=Severity.LOW,
        actor="monitor-bot",
        now=_t(0),
        vertical_id="insurance-v1",
    )
    with pytest.raises(ValueError, match="already open"):
        log.open_incident(
            "INC-1",
            kind=IncidentKind.ESCALATION_RATE_SPIKE,
            title="dup",
            severity=Severity.LOW,
            actor="monitor-bot",
            now=_t(1),
            vertical_id="insurance-v1",
        )


def test_open_incidents_filter() -> None:
    log = IncidentLog()
    for i in range(3):
        log.open_incident(
            f"INC-{i}",
            kind=IncidentKind.DRIFT_ALERT,
            title=f"drift {i}",
            severity=Severity.MEDIUM,
            actor="bot",
            now=_t(i),
            vertical_id="v1",
        )
    log.close("INC-1", actor="bot", now=_t(5), resolution="ok")
    open_ids = {inc.incident_id for inc in log.open_incidents()}
    assert open_ids == {"INC-0", "INC-2"}
    # Ordered by opened_at.
    assert [inc.incident_id for inc in log.incidents()] == ["INC-0", "INC-1", "INC-2"]


def test_custom_sink_backs_the_log_and_rebuilds_state() -> None:
    sink = ListIncidentSink()
    log = IncidentLog(sink)
    log.open_incident(
        "INC-1",
        kind=IncidentKind.DRIFT_ALERT,
        title="drift",
        severity=Severity.HIGH,
        actor="bot",
        now=_t(0),
        vertical_id="v1",
    )
    log.update("INC-1", actor="bot", now=_t(1), note="looking")

    # The Protocol seam: the same sink reconstructs full state in a fresh log
    # (this is exactly how a WORM-backed sink would survive a process restart).
    reloaded = IncidentLog(sink)
    inc = reloaded.get("INC-1")
    assert inc.status is IncidentStatus.OPEN  # update kept the prior status
    assert inc.severity is Severity.HIGH
    assert len(inc.events) == 2
    assert inc.title == "drift"
