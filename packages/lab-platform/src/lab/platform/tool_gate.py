"""The shared "is this tool call allowed" gate — ADR-013 tier + approval.

Two enforcement sites used to answer the same question independently:

* :func:`lab.platform.agent_runtime._execute_tool` — the load-bearing runtime
  loop's inline gate (near-frozen), and
* :func:`lab.heddle.toolsdk.invoke.invoke_tool` — the (previously unwired) Tool
  SDK's Gate 3/4.

Both ran the exact same decision tree: resolve the ADR-013 tier via
:class:`~lab.platform.authz.Authorizer`, consult the human-in-the-loop approver
on ``require_approval``, and treat the ADR-039 container marker as the mutation
fence. Two copies of that tree can drift. This module is the **single source of
truth** for the tier+approval verdict; the toolsdk invoker now calls
:func:`resolve_tier` instead of re-deriving it, and
``tests/unit/platform/test_tool_gate_parity.py`` is a drift-guard that asserts
this helper's verdict matches ``agent_runtime._execute_tool``'s outcome on the
same inputs, so the runtime's inline copy cannot silently diverge from it.

The helper is deliberately **fail-closed and side-effect free**: it neither
audits nor executes. It only computes the verdict (mirroring the runtime's
posture: an authorizer error or an approver error both resolve to "do not run").
Auditing, error messages, execution, and the raise-vs-return contract stay with
each caller, which is why the runtime's byte-for-byte behavior is untouched.
"""

from __future__ import annotations

import os
from collections.abc import Mapping
from enum import Enum
from typing import Any

from lab.platform.authz import ApprovalCallback, Authorizer

#: ADR-039 runtime-enforcement marker (mirrors
#: ``agent_runtime._CONTAINER_MARKER_ENV``). ``container_runner`` injects
#: ``LAB_AGENT_CONTAINERIZED=1`` into every ``podman run``; a side-effecting tool
#: invoked without it is refused.
CONTAINER_MARKER_ENV = "LAB_AGENT_CONTAINERIZED"


class GateVerdict(Enum):
    """The resolved tier+approval verdict for one tool call.

    The members distinguish every branch the runtime's inline gate distinguishes,
    so a caller can map them onto its own contract:

    * ``ALLOW`` — proceed (either ``allow`` outright or ``require_approval`` that
      the approver granted).
    * ``DRY_RUN`` — the authorizer chose shadow execution; never touch the real
      target (no container required).
    * ``DENY`` — the authorizer resolved ``deny`` (fail-closed).
    * ``APPROVAL_DENIED`` — a ``require_approval`` call the approver refused (or
      whose approver raised — fail-closed).
    * ``AUTHZ_UNAVAILABLE`` — ``authorizer.decide`` itself raised; authority
      state could not be read, so the call is refused (fail-closed).
    * ``INVALID`` — the authorizer returned an out-of-contract value; refused
      rather than assumed-allow (fail-closed).
    """

    ALLOW = "allow"
    DRY_RUN = "dry_run"
    DENY = "deny"
    APPROVAL_DENIED = "approval_denied"
    AUTHZ_UNAVAILABLE = "authz_unavailable"
    INVALID = "invalid"


#: Verdicts on which the call must NOT execute (every non-ALLOW/DRY_RUN member).
BLOCKING_VERDICTS: frozenset[GateVerdict] = frozenset(
    {
        GateVerdict.DENY,
        GateVerdict.APPROVAL_DENIED,
        GateVerdict.AUTHZ_UNAVAILABLE,
        GateVerdict.INVALID,
    }
)


def is_containerized() -> bool:
    """True iff the ADR-039 container marker is present in the environment.

    The single reader of ``LAB_AGENT_CONTAINERIZED`` for the SDK gate; the
    runtime's own ``_enforce_containerization`` reads the same marker for its
    once-per-surface check.
    """
    return os.environ.get(CONTAINER_MARKER_ENV) == "1"


def resolve_tier(
    *,
    authorizer: Authorizer,
    actor: str,
    tool_name: str,
    side_effect: str,
    capability: str,
    approver: ApprovalCallback,
    approval_request: Mapping[str, Any],
) -> GateVerdict:
    """Resolve the ADR-013 tier for one tool call to a :class:`GateVerdict`.

    This is the exact decision tree ``agent_runtime._execute_tool`` runs on its
    ``authorizer``-driven path, extracted verbatim (fail-closed on every error):

    1. ``authorizer.decide(...)`` — an exception is authority-unavailable and
       resolves to ``AUTHZ_UNAVAILABLE`` (never a silent allow).
    2. ``require_approval`` → consult ``approver(approval_request)``; a ``True``
       verdict is ``ALLOW``, a ``False`` verdict *or an approver exception* is
       ``APPROVAL_DENIED``.
    3. ``deny`` → ``DENY``; ``dry_run`` → ``DRY_RUN``; ``allow`` → ``ALLOW``.
    4. anything else the authorizer returns → ``INVALID``.

    The caller owns auditing, error text, and whether a blocking verdict raises
    (toolsdk) or becomes a ``tool_err`` (agent_runtime).
    """
    try:
        decision = authorizer.decide(actor, tool_name, side_effect, capability)
    except Exception:
        # Authority state unreadable → fail-closed deny (never a silent allow).
        return GateVerdict.AUTHZ_UNAVAILABLE
    if decision == "require_approval":
        try:
            approved = approver(dict(approval_request))
        except Exception:
            # An approver that errors denies, by design (fail-closed).
            approved = False
        return GateVerdict.ALLOW if approved else GateVerdict.APPROVAL_DENIED
    if decision == "deny":
        return GateVerdict.DENY
    if decision == "dry_run":
        return GateVerdict.DRY_RUN
    if decision == "allow":
        return GateVerdict.ALLOW
    return GateVerdict.INVALID
