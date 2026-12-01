"""Tool capability manifest — the ground truth a Bundle's tool grants are checked against.

A Bundle's :class:`~lab.heddle.bundle.manifest.ToolGrant` *declares* a tool's reversibility,
scopes, and cost. Nothing stops it from **under-claiming** danger — marking ``email_send``
``reversible`` when sending mail is irreversible. This module holds the authoritative
capability of each known tool and :func:`reconcile`\\ s a Bundle against it, so an
under-claim is caught before the Bundle is trusted. OpenClaw has no equivalent — a tool is
just a function it is handed.

The built-in registry is a baseline for the lab's own tool surface (``lab.agent.tools`` +
common reach tools). It is intentionally conservative: an unknown tool is a *warning* (the
registry is incomplete, not the Bundle wrong), but a reversibility under-claim is a
**DANGER** (the Bundle asserts something safer than reality).
"""

from __future__ import annotations

from lab.heddle.bundle.manifest import AgentSystemBundle, Reversibility
from pydantic import BaseModel, ConfigDict

#: Severity prefix that marks a reconcile issue as blocking (declared safer than reality).
DANGER = "DANGER"


class ToolCapability(BaseModel):
    """The authoritative capability of one tool."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    name: str
    reversibility: Reversibility
    scopes: tuple[str, ...] = ()
    cost_class: str = "free"
    description: str = ""


def _cap(
    name: str, reversibility: Reversibility, description: str, cost: str = "free"
) -> ToolCapability:
    return ToolCapability(
        name=name, reversibility=reversibility, description=description, cost_class=cost
    )


#: Baseline registry. Reversibility is the load-bearing field — err toward the more
#: dangerous classification when a tool has both reversible and irreversible modes.
BUILTIN_CAPABILITIES: dict[str, ToolCapability] = {
    # lab.agent.tools surface (ADR-039 containerized)
    "shell_exec": _cap("shell_exec", "irreversible", "run an arbitrary shell command"),
    "python_eval": _cap("python_eval", "irreversible", "execute arbitrary Python"),
    "fs_write": _cap("fs_write", "irreversible", "write/overwrite a file"),
    "fs_read": _cap("fs_read", "reversible", "read a file"),
    # common reach tools (roadmap §1b) — declared here so a Bundle can't soften them
    "web_fetch": _cap("web_fetch", "reversible", "fetch a URL (read-only)"),
    "web_search": _cap("web_search", "reversible", "search the web"),
    "calendar": _cap("calendar", "compensable", "read/schedule calendar events", cost="cheap"),
    "email_send": _cap("email_send", "irreversible", "send an email", cost="cheap"),
    "email_read": _cap("email_read", "reversible", "read mailbox"),
    "browser": _cap("browser", "irreversible", "drive a real browser (may submit forms)"),
    "github": _cap("github", "compensable", "open/close issues + PRs", cost="cheap"),
    "payment": _cap("payment", "irreversible", "move money / place an order", cost="real"),
}

#: Reversibility ordered from safest to most dangerous, so we can detect an under-claim.
_SEVERITY: dict[Reversibility, int] = {"reversible": 0, "compensable": 1, "irreversible": 2}


def reconcile(
    bundle: AgentSystemBundle,
    registry: dict[str, ToolCapability] | None = None,
) -> list[str]:
    """Check a Bundle's tool grants against ground-truth capabilities.

    Returns human-readable issues (empty ⇒ consistent). Two kinds:

    * ``unknown tool 'x' …`` — a **warning**: the grant is not in the registry, so its
      real capability is unverified (extend the registry, or it is a typo).
    * ``DANGER: …`` — a **blocking** finding: the Bundle declares a tool *less* dangerous
      than its registered reversibility (an under-claim the policy engine would trust).

    A Bundle may over-claim danger (declare ``email_read`` irreversible) without a DANGER —
    that only makes the control plane more cautious, never less.
    """
    reg = registry if registry is not None else BUILTIN_CAPABILITIES
    issues: list[str] = []
    for grant in bundle.tools:
        cap = reg.get(grant.name)
        if cap is None:
            issues.append(
                f"unknown tool {grant.name!r}: not in the capability registry — "
                "its real reversibility is unverified"
            )
            continue
        if _SEVERITY[grant.reversibility] < _SEVERITY[cap.reversibility]:
            issues.append(
                f"{DANGER}: tool {grant.name!r} is declared {grant.reversibility!r} but its "
                f"registered capability is {cap.reversibility!r} — the Bundle under-claims "
                "how dangerous this tool is"
            )
    return issues


def has_danger(issues: list[str]) -> bool:
    """True if any reconcile issue is a blocking under-claim."""
    return any(issue.startswith(DANGER) for issue in issues)
