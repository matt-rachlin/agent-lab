"""The per-invocation context threaded through the SDK's gates into ``Tool.run``.

The context is the seam where a *deployed* agent's authority is expressed:

* ``granted_scopes`` — the scopes this run is authorized to use (typically the
  union of its Bundle's :class:`~lab.heddle.bundle.manifest.ToolGrant` scopes).
  A call may never exceed this set (enforced by the invoker).
* ``authorizer`` — the ADR-013 policy that resolves ``(actor, tool, side_effect)``
  to a tier. Defaults to a fresh, ratchet-less :class:`~lab.platform.authz.AuthzPolicy`
  (fail-closed: mutating classes require approval, unknown classes deny).
* ``approver`` — the human-in-the-loop hook a ``require_approval`` tier calls.
  Direct construction defaults to :func:`~lab.platform.authz.deny_approver`
  (fail-closed); a *deployed* run built through :meth:`InvocationContext.for_run`
  instead defaults to :func:`lab.platform.approvals.default_approver`, which
  routes the call to the durable Heddle approval broker when ``HEDDLE_APPROVALS=1``
  and otherwise stays fail-closed. That is the single seam that connects an
  irreversible Tool SDK invocation to the human inbox (migration 021 /
  ``/api/approvals``) — the same channel ``run_agent`` uses.
* ``containerized`` — whether the ADR-039 marker is present; defaults to reading
  ``LAB_AGENT_CONTAINERIZED`` exactly as
  :func:`lab.platform.agent_runtime._enforce_containerization` does.
* ``dry_run`` — set by the invoker when the authorizer resolves ``dry_run``;
  a side-effecting tool honors it by shadowing rather than mutating.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field, replace

from lab.platform.approvals import default_approver
from lab.platform.authz import ApprovalCallback, Authorizer, AuthzPolicy, deny_approver
from lab.platform.tool_gate import is_containerized


def _containerized_default() -> bool:
    # Single-source the ADR-039 marker read through the shared platform gate so
    # the SDK and the runtime read the same env var the same way.
    return is_containerized()


@dataclass
class InvocationContext:
    """Authority + environment for a single ``Tool`` invocation."""

    actor: str
    granted_scopes: frozenset[str]
    workflow: str = ""
    authorizer: Authorizer = field(default_factory=AuthzPolicy)
    approver: ApprovalCallback = deny_approver
    containerized: bool = field(default_factory=_containerized_default)
    audit: bool = False
    dry_run: bool = False

    @classmethod
    def for_run(
        cls,
        *,
        actor: str,
        granted_scopes: Iterable[str],
        workflow: str = "",
        authorizer: Authorizer | None = None,
        approver: ApprovalCallback | None = None,
        containerized: bool | None = None,
    ) -> InvocationContext:
        """Build a context, normalizing ``granted_scopes`` to a ``frozenset``."""
        return cls(
            actor=actor,
            granted_scopes=frozenset(granted_scopes),
            workflow=workflow,
            authorizer=authorizer if authorizer is not None else AuthzPolicy(),
            # A deployed run defaults to the broker-aware approver: HEDDLE_APPROVALS=1
            # routes require_approval → durable broker (021) → /api/approvals inbox →
            # human resolve; unset stays fail-closed deny. Explicit approver wins.
            approver=approver if approver is not None else default_approver(actor),
            containerized=containerized if containerized is not None else _containerized_default(),
        )

    def as_dry_run(self) -> InvocationContext:
        """A copy with ``dry_run`` set (the invoker uses this on a shadow tier)."""
        return replace(self, dry_run=True)
