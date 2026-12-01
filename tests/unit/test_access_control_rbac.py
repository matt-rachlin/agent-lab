"""G-C6 access control — RBAC least-privilege grant/deny + resource scoping."""

from __future__ import annotations

from lab.platform.access_control import (
    Permission,
    Principal,
    Role,
    RoleRegistry,
    has_permission,
)


def _clinician() -> Role:
    return Role(
        name="clinician",
        permissions=(Permission(name="read_phi", resource_classes=frozenset({"patient_record"})),),
    )


def test_default_deny_no_roles() -> None:
    # least-privilege: a principal with no roles is denied everything.
    p = Principal(id="u1")
    assert has_permission(p, "read_phi") is False
    assert has_permission(p, "approve_credit") is False


def test_role_grants_permission() -> None:
    p = Principal(id="u1", roles=[_clinician()])
    assert has_permission(p, "read_phi") is True
    # a permission the role does not carry is still denied.
    assert has_permission(p, "sign_nav") is False


def test_resource_scoped_grant_and_deny() -> None:
    p = Principal(id="u1", roles=[_clinician()])
    # covered resource class -> grant
    assert has_permission(p, "read_phi", resources={"patient_record"}) is True
    # uncovered resource class -> deny (least privilege on the resource axis)
    assert has_permission(p, "read_phi", resources={"billing_record"}) is False
    # partial coverage still denies (must cover EVERY requested class)
    assert has_permission(p, "read_phi", resources={"patient_record", "billing_record"}) is False


def test_unrestricted_permission_covers_any_resource() -> None:
    admin = Role(name="admin", permissions=(Permission(name="read_phi"),))
    p = Principal(id="root", roles=[admin])
    assert has_permission(p, "read_phi", resources={"patient_record"}) is True
    assert has_permission(p, "read_phi", resources={"anything", "else"}) is True


def test_coverage_unions_across_multiple_roles() -> None:
    r1 = Role(
        name="r1",
        permissions=(Permission(name="read_phi", resource_classes=frozenset({"patient_record"})),),
    )
    r2 = Role(
        name="r2",
        permissions=(Permission(name="read_phi", resource_classes=frozenset({"lab_result"})),),
    )
    p = Principal(id="u1", roles=[r1, r2])
    # the two roles' matching permissions together cover both classes.
    assert has_permission(p, "read_phi", resources={"patient_record", "lab_result"}) is True
    assert has_permission(p, "read_phi", resources={"imaging"}) is False


def test_registry_build_principal() -> None:
    reg = RoleRegistry()
    reg.register(_clinician())
    reg.register(Role(name="biller", permissions=(Permission(name="read_billing"),)))
    assert "clinician" in reg
    p = reg.build_principal("u2", ["clinician", "biller"])
    assert has_permission(p, "read_phi") is True
    assert has_permission(p, "read_billing") is True
    assert has_permission(p, "sign_nav") is False
