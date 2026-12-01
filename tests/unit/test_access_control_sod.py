"""G-C6 access control — segregation of duties: refuse, override, detect."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from lab.platform.access_control import (
    AccessAuditLog,
    Permission,
    Principal,
    Role,
    SoDConflict,
    SoDPolicy,
    SoDViolationError,
    assign_role,
    check_sod,
)

_NOW = datetime(2026, 7, 12, tzinfo=UTC)

# prepare vs approve is the canonical SOX incompatible-duties pair.
_PREPARER = Role(name="preparer", permissions=(Permission(name="prepare"),))
_APPROVER = Role(name="approver", permissions=(Permission(name="approve"),))

_PERM_POLICY = SoDPolicy(
    conflicts=(SoDConflict(a="prepare", b="approve", kind="permission", reason="SOX 4-eyes"),)
)
_ROLE_POLICY = SoDPolicy(
    conflicts=(SoDConflict(a="preparer", b="approver", kind="role", reason="SOX 4-eyes"),)
)


def test_assign_conflicting_role_is_refused() -> None:
    p = Principal(id="u1", roles=[_PREPARER])
    with pytest.raises(SoDViolationError) as exc:
        assign_role(p, _APPROVER, sod_policy=_PERM_POLICY, now=_NOW)
    # fail-closed: the conflicting role was NOT added.
    assert _APPROVER not in p.roles
    assert exc.value.violations[0].a == "prepare"
    assert exc.value.violations[0].b == "approve"


def test_override_assigns_and_is_logged() -> None:
    audit = AccessAuditLog()
    p = Principal(id="u1", roles=[_PREPARER])
    assign_role(
        p,
        _APPROVER,
        sod_policy=_PERM_POLICY,
        audit=audit,
        now=_NOW,
        override=True,
        reason="break-glass: sole officer on call",
    )
    assert _APPROVER in p.roles
    events = audit.events()
    assert len(events) == 1
    ev = events[0]
    assert ev.action == "sod_override"
    assert ev.decision == "grant"
    assert ev.principal_id == "u1"
    assert "break-glass" in ev.reason
    assert "prepare<->approve" in ev.reason


def test_override_requires_reason() -> None:
    p = Principal(id="u1", roles=[_PREPARER])
    with pytest.raises(ValueError, match="non-empty reason"):
        assign_role(p, _APPROVER, sod_policy=_PERM_POLICY, now=_NOW, override=True, reason="  ")
    assert _APPROVER not in p.roles


def test_non_conflicting_assignment_succeeds() -> None:
    audit = AccessAuditLog()
    p = Principal(id="u1", roles=[_PREPARER])
    reader = Role(name="reader", permissions=(Permission(name="read"),))
    assign_role(p, reader, sod_policy=_PERM_POLICY, audit=audit, now=_NOW)
    assert reader in p.roles
    assert audit.events()[0].action == "role_assignment"
    assert audit.events()[0].decision == "grant"


def test_check_sod_finds_preexisting_permission_violation() -> None:
    # a principal built directly holding both sides (e.g. legacy grant).
    p = Principal(id="u1", roles=[_PREPARER, _APPROVER])
    result = check_sod(p, _PERM_POLICY)
    assert result.ok is False
    assert len(result.violations) == 1
    assert result.violations[0].kind == "permission"
    assert result.violations[0].reason == "SOX 4-eyes"


def test_check_sod_role_level_violation() -> None:
    p = Principal(id="u1", roles=[_PREPARER, _APPROVER])
    result = check_sod(p, _ROLE_POLICY)
    assert result.ok is False
    assert result.violations[0].kind == "role"


def test_check_sod_clean_principal() -> None:
    p = Principal(id="u1", roles=[_PREPARER])
    result = check_sod(p, _PERM_POLICY)
    assert result.ok is True
    assert result.violations == []


def test_refused_assignment_is_logged_as_deny() -> None:
    audit = AccessAuditLog()
    p = Principal(id="u1", roles=[_PREPARER])
    with pytest.raises(SoDViolationError):
        assign_role(p, _APPROVER, sod_policy=_PERM_POLICY, audit=audit, now=_NOW)
    events = audit.events()
    assert len(events) == 1
    assert events[0].action == "role_assignment"
    assert events[0].decision == "deny"
    assert "SoD conflict" in events[0].reason
