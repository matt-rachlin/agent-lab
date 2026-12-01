"""G-C6 access control — attributable, append-only access-audit log."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest
from pydantic import ValidationError

from lab.platform.access_control import (
    AccessAuditLog,
    AccessAuditSink,
    AccessEvent,
    Permission,
    Principal,
    Role,
    has_permission,
)

_NOW = datetime(2026, 7, 12, 9, 30, tzinfo=UTC)


def _principal() -> Principal:
    role = Role(
        name="clinician",
        permissions=(Permission(name="read_phi", resource_classes=frozenset({"patient_record"})),),
    )
    return Principal(id="dr_who", roles=[role])


def test_grant_and_deny_are_recorded_attributably() -> None:
    audit = AccessAuditLog()
    p = _principal()

    assert has_permission(p, "read_phi", resources={"patient_record"}, audit=audit, now=_NOW)
    assert not has_permission(p, "read_phi", resources={"billing"}, audit=audit, now=_NOW)
    assert not has_permission(p, "sign_nav", audit=audit, now=_NOW)

    events = audit.events()
    assert len(events) == 3
    # who / what / when / decision are all captured (Part 11 shape).
    grant = events[0]
    assert grant.principal_id == "dr_who"
    assert grant.permission == "read_phi"
    assert grant.resources == ("patient_record",)
    assert grant.decision == "grant"
    assert grant.ts == _NOW.isoformat()

    assert events[1].decision == "deny"
    assert events[1].resources == ("billing",)
    assert events[2].decision == "deny"
    assert events[2].permission == "sign_nav"


def test_audit_requires_now() -> None:
    audit = AccessAuditLog()
    p = _principal()
    with pytest.raises(ValueError, match="now is required"):
        has_permission(p, "read_phi", audit=audit)


def test_no_audit_no_now_is_pure() -> None:
    # library logic uses no wall-clock: a check without an audit log needs no now.
    p = _principal()
    assert has_permission(p, "read_phi") is True


def test_log_is_append_only() -> None:
    audit = AccessAuditLog()
    p = _principal()
    has_permission(p, "read_phi", audit=audit, now=_NOW)
    first = audit.events()
    assert len(first) == 1
    # events() returns an immutable snapshot; there is no delete/update API.
    assert isinstance(first, tuple)
    assert not hasattr(audit, "delete")
    assert not hasattr(audit, "clear")
    assert not hasattr(audit, "update")
    has_permission(p, "read_phi", audit=audit, now=_NOW)
    # the log only grows; the earlier snapshot is unchanged.
    assert len(first) == 1
    assert len(audit.events()) == 2


def test_external_worm_sink_plugs_in_via_protocol() -> None:
    # the Protocol seam a WORM / records-retention sink implements.
    class WormLike:
        def __init__(self) -> None:
            self.written: list[AccessEvent] = []

        def write(self, event: AccessEvent) -> None:
            self.written.append(event)

    sink = WormLike()
    assert isinstance(sink, AccessAuditSink)  # runtime_checkable structural match
    audit = AccessAuditLog(sink=sink)
    p = _principal()
    has_permission(p, "read_phi", audit=audit, now=_NOW)
    assert len(sink.written) == 1
    assert sink.written[0].principal_id == "dr_who"
    # an external sink owns its storage; the in-memory read-back is not available.
    with pytest.raises(TypeError, match="in-memory sink"):
        audit.events()


def test_access_event_is_immutable() -> None:
    ev = AccessEvent(ts=_NOW.isoformat(), principal_id="u", action="access_check", decision="grant")
    with pytest.raises(ValidationError):
        ev.decision = "deny"  # type: ignore[misc]
