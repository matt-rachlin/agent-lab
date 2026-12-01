"""G-C6: regulated-grade access control — RBAC + segregation-of-duties + access audit.

This is the access-control closer for the Privileged Core compliance layer
(``docs/research/regulatory-compliance-readiness-2026-07-12.md`` §3, row **G-C6**).
It supplies the *role-based access control*, *segregation-of-duties (SoD)*, and
*access-audit* controls that the stable intersection of regimes requires:

* **HIPAA Security Rule / HITECH** — role-based access to PHI, minimum-necessary,
  and an audit trail of every access decision (§164.312(a)(1), (b)).
* **GLBA Safeguards Rule** — access controls limiting who can reach customer data.
* **SOX / PCAOB** — segregation of incompatible duties (prepare vs approve, code
  vs audit) so no single principal both performs and blesses an action.
* **21 CFR Part 11** — attributable e-records: every access decision and every
  role change is an *attributable* audit event (who / what / when / decision /
  reason), appended to a tamper-evident, append-only log.

Relationship to :mod:`lab.platform.authz` (ADR-013)
---------------------------------------------------
:mod:`~lab.platform.authz` gates **agent tool calls** — it resolves a *side-effect
class* (read / write_local / irreversible) to a *tier* (allow / require_approval /
dry_run / deny) for a running agent, and owns the earned-autonomy ratchet. That is
the *machine* authorization gate.

This module is the complementary **human/role access** gate: it answers "may this
*principal* (a user or agent, in their assigned *roles*) touch this *resource
class* or take this *privileged action*?" under least-privilege default-deny, and
enforces that the principal does not hold two *incompatible* duties. The two layers
compose — a deployment runs the authz tool gate *and* this RBAC/SoD gate; neither
subsumes the other. This module does not import or modify :mod:`~lab.platform.authz`.

Design
------
* **Least-privilege default-deny.** :func:`has_permission` grants only when an
  assigned role explicitly carries the permission (and, when resource-scoped,
  covers the requested resource classes). No role, no grant.
* **SoD is fail-closed.** :func:`assign_role` refuses an assignment that would make
  the principal hold both sides of a declared conflict, unless an explicit
  ``override`` with a non-empty ``reason`` is supplied — and the override is logged.
* **Attributable, append-only audit.** Every access decision and every role
  assignment / SoD override is an :class:`AccessEvent` written to an
  :class:`AccessAuditLog`. The log exposes no update/delete API. Its sink is a
  :class:`AccessAuditSink` Protocol so the WORM / records-retention sink
  (:mod:`lab.platform.records_retention`) can plug in later for tamper-evidence
  and retention; the in-memory default is fine for tests and dry-runs.
* **No wall-clock in library logic.** Timestamps are always taken from the ``now``
  parameter the caller passes, mirroring :mod:`~lab.platform.records_retention`.
"""

from __future__ import annotations

from collections.abc import Iterable
from datetime import datetime
from typing import Literal, Protocol, runtime_checkable

from pydantic import BaseModel, ConfigDict, Field

#: A resolved access decision. RBAC and SoD both narrow to grant / deny.
Decision = Literal["grant", "deny"]


# --------------------------------------------------------------------------- #
# RBAC model — Permission / Role / RoleRegistry / Principal
# --------------------------------------------------------------------------- #


class Permission(BaseModel):
    """A named privilege, optionally scoped to a set of resource classes.

    ``name`` is the privileged action (e.g. ``"read_phi"``, ``"approve_credit"``,
    ``"sign_nav"``, ``"file_sar"``). ``resource_classes`` narrows the permission to
    specific resource kinds (e.g. ``{"patient_record"}``); an **empty** set means
    the permission is *unrestricted* — it covers any resource of its kind. Frozen so
    a :class:`Role` can hold a hashable ``frozenset`` of permissions.
    """

    model_config = ConfigDict(frozen=True)

    name: str
    resource_classes: frozenset[str] = frozenset()


class Role(BaseModel):
    """A named role granting a set of permissions. Frozen (an immutable value
    object) so two equal role definitions compare equal for membership tests."""

    model_config = ConfigDict(frozen=True)

    name: str
    permissions: tuple[Permission, ...] = ()


class Principal(BaseModel):
    """A user or agent with a mutable list of assigned :class:`Role` objects.

    ``id`` is the attributable subject recorded on every :class:`AccessEvent`
    (Part 11 "who"). Roles are held as resolved :class:`Role` objects so
    :func:`has_permission` needs no registry lookup at check time.
    """

    id: str
    roles: list[Role] = Field(default_factory=list)


class RoleRegistry:
    """A catalog of named roles — the authoritative role definitions for a
    deployment. Roles are resolved from names into :class:`Principal.roles`."""

    def __init__(self) -> None:
        self._roles: dict[str, Role] = {}

    def register(self, role: Role) -> None:
        """Register (or replace) a role definition by name."""
        self._roles[role.name] = role

    def get(self, name: str) -> Role:
        """Return the registered role. Raises ``KeyError`` if unknown."""
        return self._roles[name]

    def __contains__(self, name: object) -> bool:
        return name in self._roles

    def names(self) -> tuple[str, ...]:
        return tuple(self._roles)

    def resolve(self, names: Iterable[str]) -> list[Role]:
        """Resolve role names to :class:`Role` objects, de-duplicated in order
        (``KeyError`` if a name is unknown)."""
        seen: list[Role] = []
        for n in names:
            role = self._roles[n]
            if role not in seen:
                seen.append(role)
        return seen

    def build_principal(self, principal_id: str, role_names: Iterable[str]) -> Principal:
        """Construct a :class:`Principal` with the named roles resolved from this
        registry. Convenience for the common "assign at creation" path."""
        return Principal(id=principal_id, roles=self.resolve(role_names))


def _uncovered(matching: list[Permission], requested: set[str]) -> set[str]:
    """Resource classes in ``requested`` that no matching permission covers.

    An unrestricted matching permission (empty ``resource_classes``) covers
    everything, so the uncovered set is empty. Otherwise it is the requested
    classes minus the union of every matching permission's resource classes.
    """
    for perm in matching:
        if not perm.resource_classes:  # unrestricted → covers any resource
            return set()
    covered: set[str] = set()
    for perm in matching:
        covered |= set(perm.resource_classes)
    return requested - covered


def has_permission(
    principal: Principal,
    permission: str,
    *,
    resources: Iterable[str] | None = None,
    audit: AccessAuditLog | None = None,
    now: datetime | None = None,
) -> bool:
    """RBAC check — least-privilege default-deny.

    Grants iff one of the principal's assigned roles carries a permission named
    ``permission`` and, when ``resources`` (a set of resource-class names) is
    given, the matching permission(s) cover *every* requested class. A principal
    with no such permission is denied.

    When an ``audit`` log is supplied the decision is recorded as an
    :class:`AccessEvent` (attributable to ``principal.id``); ``now`` is then
    required (no wall-clock in library logic).
    """
    if audit is not None and now is None:
        raise ValueError("now is required when an audit log is provided")

    matching = [
        perm for role in principal.roles for perm in role.permissions if perm.name == permission
    ]
    requested = set(resources) if resources is not None else None

    decision: Decision
    reason: str
    if not matching:
        decision, reason = "deny", f"no assigned role grants '{permission}'"
    elif requested is None:
        decision, reason = "grant", ""
    else:
        uncovered = _uncovered(matching, requested)
        if uncovered:
            decision = "deny"
            reason = f"'{permission}' does not cover resource classes {sorted(uncovered)}"
        else:
            decision, reason = "grant", ""

    if audit is not None:
        assert now is not None  # guarded above; narrows for the type checker
        audit.record(
            AccessEvent(
                ts=now.isoformat(),
                principal_id=principal.id,
                action="access_check",
                decision=decision,
                permission=permission,
                resources=tuple(sorted(requested)) if requested is not None else (),
                reason=reason,
            )
        )
    return decision == "grant"


# --------------------------------------------------------------------------- #
# Segregation of duties — SoDPolicy / check_sod / assign_role
# --------------------------------------------------------------------------- #


class SoDConflict(BaseModel):
    """A declared incompatible pair. ``kind`` selects whether the conflict is over
    two *permission* names (a principal must not hold both privileges) or two
    *role* names (a principal must not hold both roles). Examples: ``prepare`` vs
    ``approve``, ``code`` vs ``audit``, ``trade`` vs ``settle``."""

    model_config = ConfigDict(frozen=True)

    a: str
    b: str
    kind: Literal["permission", "role"] = "permission"
    reason: str = ""


class SoDPolicy(BaseModel):
    """A set of declared segregation-of-duties conflicts."""

    model_config = ConfigDict(frozen=True)

    conflicts: tuple[SoDConflict, ...] = ()


class SoDViolation(BaseModel):
    """A concrete conflict a principal holds both sides of."""

    model_config = ConfigDict(frozen=True)

    a: str
    b: str
    kind: Literal["permission", "role"]
    reason: str = ""


class SoDResult(BaseModel):
    """Outcome of :func:`check_sod` — ``ok`` is True iff no violations."""

    model_config = ConfigDict(frozen=True)

    ok: bool
    violations: list[SoDViolation] = Field(default_factory=list)


class SoDViolationError(Exception):
    """Raised by :func:`assign_role` when an assignment would breach SoD and no
    override is supplied (fail-closed)."""

    def __init__(self, violations: list[SoDViolation]) -> None:
        self.violations = violations
        super().__init__("; ".join(f"{v.a}<->{v.b} ({v.kind})" for v in violations))


def check_sod(principal: Principal, policy: SoDPolicy) -> SoDResult:
    """Report every declared conflict the principal currently holds both sides of.

    Permission conflicts are evaluated over the principal's *effective* permission
    names (the union across all assigned roles); role conflicts over the assigned
    role names. A principal holding both sides of any conflict is a violation.
    """
    held_perms = {perm.name for role in principal.roles for perm in role.permissions}
    held_roles = {role.name for role in principal.roles}

    violations: list[SoDViolation] = []
    for conflict in policy.conflicts:
        held = held_perms if conflict.kind == "permission" else held_roles
        if conflict.a in held and conflict.b in held:
            violations.append(
                SoDViolation(a=conflict.a, b=conflict.b, kind=conflict.kind, reason=conflict.reason)
            )
    return SoDResult(ok=not violations, violations=violations)


def assign_role(
    principal: Principal,
    role: Role,
    *,
    sod_policy: SoDPolicy,
    audit: AccessAuditLog | None = None,
    now: datetime | None = None,
    override: bool = False,
    reason: str = "",
) -> Principal:
    """Assign ``role`` to ``principal``, refusing SoD-breaching assignments.

    Evaluates SoD against the *prospective* role set. If the assignment would make
    the principal hold both sides of a declared conflict it is **refused** (raises
    :class:`SoDViolationError`, the principal is left unchanged) unless
    ``override=True`` with a non-empty ``reason`` — in which case the assignment
    proceeds and the override is logged as an attributable :class:`AccessEvent`.

    Mutates and returns ``principal``. When ``audit`` is supplied, ``now`` is
    required (no wall-clock in library logic).
    """
    if audit is not None and now is None:
        raise ValueError("now is required when an audit log is provided")

    already_assigned = role in principal.roles
    prospective = principal.roles if already_assigned else [*principal.roles, role]
    candidate = Principal(id=principal.id, roles=prospective)
    result = check_sod(candidate, sod_policy)
    ts = now.isoformat() if now is not None else ""

    if not result.ok:
        summary = "; ".join(f"{v.a}<->{v.b} ({v.kind})" for v in result.violations)
        if not override:
            if audit is not None:
                audit.record(
                    AccessEvent(
                        ts=ts,
                        principal_id=principal.id,
                        action="role_assignment",
                        decision="deny",
                        role=role.name,
                        reason=f"refused: SoD conflict: {summary}",
                    )
                )
            raise SoDViolationError(result.violations)
        if not reason.strip():
            raise ValueError("an SoD override requires a non-empty reason")
        if not already_assigned:
            principal.roles.append(role)
        if audit is not None:
            audit.record(
                AccessEvent(
                    ts=ts,
                    principal_id=principal.id,
                    action="sod_override",
                    decision="grant",
                    role=role.name,
                    reason=f"override: {reason} | SoD conflict: {summary}",
                )
            )
        return principal

    if not already_assigned:
        principal.roles.append(role)
    if audit is not None:
        audit.record(
            AccessEvent(
                ts=ts,
                principal_id=principal.id,
                action="role_assignment",
                decision="grant",
                role=role.name,
                reason=reason,
            )
        )
    return principal


# --------------------------------------------------------------------------- #
# Access audit — AccessEvent / AccessAuditSink / AccessAuditLog
# --------------------------------------------------------------------------- #


class AccessEvent(BaseModel):
    """An attributable, Part-11-shaped access-audit entry.

    Captures *who* (``principal_id``), *what* (``permission`` + ``resources`` for a
    check; ``role`` for an assignment), *when* (``ts``), the *decision*, and the
    *reason*. Frozen — an emitted event is immutable.
    """

    model_config = ConfigDict(frozen=True)

    ts: str
    principal_id: str
    action: Literal["access_check", "role_assignment", "sod_override"]
    decision: Decision
    permission: str | None = None
    resources: tuple[str, ...] = ()
    role: str | None = None
    reason: str = ""


@runtime_checkable
class AccessAuditSink(Protocol):
    """The seam a durable audit sink plugs into. The default is
    :class:`InMemoryAuditSink`; the WORM / records-retention sink
    (:mod:`lab.platform.records_retention`) can implement this for tamper-evidence
    and retention. Write-only by contract — no update/delete."""

    def write(self, event: AccessEvent) -> None: ...


class InMemoryAuditSink:
    """Append-only in-memory sink (per-process). Fine for tests and dry-runs; a
    production deployment plugs a WORM sink into :class:`AccessAuditLog` instead."""

    def __init__(self) -> None:
        self._events: list[AccessEvent] = []

    def write(self, event: AccessEvent) -> None:
        self._events.append(event)

    def events(self) -> tuple[AccessEvent, ...]:
        return tuple(self._events)


class AccessAuditLog:
    """Append-only access-audit log. Records every access decision and role change.

    Exposes only :meth:`record` (append) and :meth:`events` (read-back for the
    in-memory sink) — there is deliberately no update or delete API. Pass a custom
    :class:`AccessAuditSink` (e.g. a WORM sink) to make the trail tamper-evident
    and retained; with no sink it uses an in-memory append-only buffer.
    """

    def __init__(self, sink: AccessAuditSink | None = None) -> None:
        self._sink: AccessAuditSink = sink if sink is not None else InMemoryAuditSink()

    def record(self, event: AccessEvent) -> None:
        """Append one event to the sink. Append-only — never mutates prior events."""
        self._sink.write(event)

    def events(self) -> tuple[AccessEvent, ...]:
        """Return all recorded events, oldest first.

        Only available for the in-memory sink; an external sink (WORM / retention)
        owns its own storage and retrieval, so this raises for such a sink.
        """
        sink = self._sink
        if isinstance(sink, InMemoryAuditSink):
            return sink.events()
        raise TypeError(
            "events() is only available for the in-memory sink; "
            "external sinks own their storage and retrieval"
        )
