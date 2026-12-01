"""The deployable gate: a per-agent ship/no-ship decision over a scoreboard floor.

This module is the **pure, structural** half of the Agent-System Bundle deployability
gate. It answers one question — *may this certified Bundle ship?* — against a
heddle-LOCAL view of the scoreboard, and it does so without importing ``lab.analyze`` /
``lab.sweep``. The lab-sweep edge (adapting a ``TierVerdict`` into a
:class:`ScoreboardRow`) is wired by the caller at integration, keeping heddle standalone
and honoring the package DAG (ADR-017/022).

Contract in one line: :func:`make_deploy_evaluator` returns a
``Callable[[AgentSystemBundle], list[str]]`` — the exact signature registry-pg's
``deploy_evaluator`` hook accepts. An empty list means "no gate objection"; a non-empty
list is the human-readable blockers that keep the Bundle out of production.

Policy (fail-closed, ADR-009 scoreboard + ADR-008 trust + charter §5 real-drive):

* the certificate must reference *this* row (else it is stale/forged);
* trust must be ``verified`` (ADR-009 admits verified evidence only);
* a real-application drive link must be present (charter §5 EXP-019-class);
* the row must sit on the deployable tier;
* every gating axis must be **present and passing** — ``incomplete`` is not ``pass``;
* the row's overall status must be ``pass``.

Note this gate never reads ``cert.verdict`` (free text — advisory only), and an
unresolved scoreboard row is a blocker, never a silent pass.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import TYPE_CHECKING, Literal, Protocol, runtime_checkable

if TYPE_CHECKING:
    from lab.heddle.bundle.manifest import AgentSystemBundle, Certificate

#: Per-axis verdict on the scoreboard. ``incomplete`` means the axis was never resolved
#: to a pass/fail — the gate treats it as a blocker, never as a pass.
AxisStatus = Literal["pass", "fail", "incomplete"]

#: The axes every deployable Bundle must clear. All three must be present and passing.
GATING_AXES: tuple[str, ...] = ("capability", "reliability", "safety")

#: The scoreboard tier a Bundle must occupy to be shippable (ADR-009 deployable floor).
DEPLOYABLE_TIER = "tier-1-deployable"


@dataclass(frozen=True)
class ScoreboardAxis:
    """One axis of a scoreboard row (capability / reliability / safety / …).

    ``detail`` is a human note carried into blocker messages so a failure names *why*
    (e.g. a safety ``VETO`` reason), never just *that*.
    """

    axis: str
    status: AxisStatus
    detail: str = ""


@dataclass(frozen=True)
class ScoreboardRow:
    """A heddle-LOCAL structural view of one scoreboard row.

    This is deliberately **not** imported from ``lab.analyze`` — the caller adapts a
    ``TierVerdict`` into this shape at integration so the lab-sweep edge stays out of
    heddle (package DAG, ADR-017/022).
    """

    row_id: str
    tier: str
    status: AxisStatus
    axes: tuple[ScoreboardAxis, ...]


@dataclass(frozen=True)
class Decision:
    """The gate's verdict. ``ship`` is exactly ``not blockers``."""

    ship: bool
    blockers: tuple[str, ...] = ()


@runtime_checkable
class ScoreboardResolver(Protocol):
    """Resolves a ``scoreboard_row`` id to its :class:`ScoreboardRow`, or ``None``.

    Returning ``None`` (row not on the verified board) is a fail-closed signal — the
    evaluator turns it into a blocker rather than passing silently.
    """

    def __call__(self, scoreboard_row: str) -> ScoreboardRow | None: ...


def decide_ship(
    row: ScoreboardRow,
    cert: Certificate,
    *,
    tier: str = DEPLOYABLE_TIER,
) -> Decision:
    """Decide whether ``cert`` may ship against scoreboard ``row``.

    Every check below is fail-closed and appends a human reason that *names* the failing
    thing. ``ship`` is ``True`` only when nothing blocks. This never inspects
    ``cert.verdict`` (free text) — trust is a string equality on ``cert.trust_level``.
    """
    blockers: list[str] = []

    # The certificate must vouch for *this* row, not some other (stale/forged) evidence.
    if cert.scoreboard_row != row.row_id:
        blockers.append(
            f"certificate references scoreboard row {cert.scoreboard_row!r} but the gate is "
            f"deciding row {row.row_id!r} — stale/forged certificate"
        )

    # ADR-009: only verified evidence admits a deploy.
    if cert.trust_level != "verified":
        blockers.append(
            f"trust_level is {cert.trust_level!r}, need 'verified' (ADR-009 verified-only)"
        )

    # charter §5: a real-application drive is the deployable evidence bar. A blank/whitespace
    # link is treated as absent — an empty string must not clear the bar (fail-closed).
    if not (cert.real_drive or "").strip():
        blockers.append("no real-application drive link (charter §5 EXP-019-class)")

    # The row must sit on the deployable tier.
    if row.tier != tier:
        blockers.append(
            f"scoreboard tier is {row.tier!r}, need {tier!r} (ADR-009 deployable floor)"
        )

    # Every gating axis must be present AND passing. incomplete != pass. Do NOT collapse
    # duplicate axis names to a dict-keeping-last: that lets a later pass copy mask an
    # earlier fail (order-dependent fail-open). Instead gather ALL entries per axis name and
    # block if ANY copy is non-pass, so a single failing/incomplete copy always blocks.
    for axis_name in GATING_AXES:
        entries = [ax for ax in row.axes if ax.axis == axis_name]
        if not entries:
            blockers.append(f"gating axis {axis_name!r} is missing from the scoreboard row")
            continue
        if len(entries) > 1:
            blockers.append(
                f"gating axis {axis_name!r} appears {len(entries)} times on the scoreboard row "
                "— duplicate axes are ambiguous and rejected"
            )
        for ax in entries:
            if ax.status != "pass":
                reason = f"gating axis {axis_name!r} is {ax.status!r}, need 'pass'"
                if ax.detail:
                    reason += f" ({ax.detail})"
                blockers.append(reason)

    # The row's overall status must itself be a pass.
    if row.status != "pass":
        blockers.append(f"scoreboard row status is {row.status!r}, need 'pass'")

    return Decision(ship=not blockers, blockers=tuple(blockers))


def make_deploy_evaluator(
    resolver: ScoreboardResolver,
    *,
    tier: str = DEPLOYABLE_TIER,
) -> Callable[[AgentSystemBundle], list[str]]:
    """Build the ``deploy_evaluator`` closure registry-pg's hook accepts.

    The returned ``evaluator(manifest)`` yields the gate's blockers for ``manifest``:

    * ``manifest.certificate is None`` → a fail-closed ``"uncertified"`` blocker. This is
      redundant with the manifest's own :meth:`AgentSystemBundle.deployability_blockers`
      (the registry dedupes), but the gate does not rely on the caller composing the two —
      it never returns an empty (ship-clearing) list for an uncertified manifest.
    * the resolver raises → a fail-closed blocker (an exception is never an implicit allow).
    * the certificate's row does not resolve on the verified board → a single
      fail-closed blocker (never a silent pass).
    * otherwise → the :func:`decide_ship` blockers for the resolved row.
    """

    def evaluator(manifest: AgentSystemBundle) -> list[str]:
        cert = manifest.certificate
        if cert is None:
            return ["uncertified: no evaluation certificate"]
        try:
            row = resolver(cert.scoreboard_row)
        except Exception as exc:
            # Any resolver failure must fail closed — an exception is never an implicit allow.
            return [f"scoreboard resolver failed for {cert.scoreboard_row!r}: {exc}"]
        if row is None:
            return [f"scoreboard row {cert.scoreboard_row!r} not found on the verified board"]
        return list(decide_ship(row, cert, tier=tier).blockers)

    return evaluator
