"""The eval-gate: may this capability pack be installed?

This is the **pure, structural** half of the marketplace's differentiator — an install is
gated on the pack's evaluation certificate exactly as the ASB deploy gate
(:mod:`lab.heddle.bundle.gate`) gates a deploy. It answers one question — *is this pack's
declared surface backed by a passing, high-trust evaluation that actually covered it?* —
and returns the human-readable blockers (empty ⇒ installable).

Policy (fail-closed):

* **certified** — a pack with no certificate is refused (an unevaluated capability pack is
  exactly what OpenClaw ships; we do not).
* **verified trust** — the certificate's evidence must sit at ``verified`` on the ADR-008
  ladder; ``raw`` / ``valid`` / ``reliable`` is refused (ADR-009 admits verified evidence
  only, the same bar the deploy gate applies).
* **passing verdict** — the eval must have *passed its tier*. Unlike the ASB deploy gate,
  the marketplace has no scoreboard resolver at install time, so the certificate's minted
  :attr:`~lab.heddle.bundle.manifest.Certificate.verdict` is the pass/fail signal: a
  ``not-deployable`` (tier failed) or ``inconclusive`` (tier incomplete) verdict is refused.
  A ``capable-but-not-deployable`` verdict *passes* — a pack is a capability, not a deployed
  agent, so the charter §5 real-drive bar (which separates the two deployable verdicts) is
  not required of a tool pack.
* **surface coverage** — the pack's declared manifest must not exceed what the certificate
  covers (:meth:`PackManifest.covers`). A pack that ships a tool the eval never exercised,
  or a scope/danger beyond the certified one, is refused as over-scope. This is the mirror
  of deploy-gap #3 at pack granularity: the installed surface is provably the evaluated
  surface.
"""

from __future__ import annotations

from lab.heddle.marketplace.pack import CapabilityPack

#: The one trust level the eval-gate admits (ADR-008/009 verified-only).
REQUIRED_TRUST = "verified"

#: Certificate verdicts that mean the eval did NOT clear its tier (refused). The two passing
#: verdicts (``deployable`` / ``capable-but-not-deployable``) both imply ``tier_status ==
#: 'pass'`` in :func:`lab.heddle.bundle.report_card.derive_verdict`.
FAILING_VERDICTS: frozenset[str] = frozenset({"not-deployable", "inconclusive"})


def install_blockers(pack: CapabilityPack) -> list[str]:
    """Every reason ``pack`` may not be installed — empty ⇒ the eval-gate is cleared.

    Fail-closed and order-stable; each blocker names the failing thing. Never raises — the
    caller (:func:`lab.heddle.marketplace.install.install`) turns a non-empty list into an
    :class:`~lab.heddle.marketplace.errors.InstallRefused` before touching the target.
    """
    blockers: list[str] = []
    cert = pack.certificate
    if cert is None:
        # Nothing else can be checked without a certificate — this is the whole point.
        return ["uncertified: the pack carries no evaluation certificate"]

    if cert.trust_level != REQUIRED_TRUST:
        blockers.append(
            f"trust_level is {cert.trust_level!r}, need {REQUIRED_TRUST!r} "
            "(ADR-008/009 verified-only)"
        )
    if cert.verdict in FAILING_VERDICTS:
        blockers.append(f"certificate verdict is {cert.verdict!r} — the eval did not pass its tier")

    surface = pack.certified_surface
    if surface is None:
        blockers.append(
            "the certificate covers no declared surface (certified_surface is None) — "
            "it attests to nothing this pack ships"
        )
    else:
        blockers.extend(surface.covers(pack.manifest))

    return blockers


def can_install(pack: CapabilityPack) -> bool:
    """``True`` iff ``pack`` clears the eval-gate (no blockers)."""
    return not install_blockers(pack)


__all__ = [
    "FAILING_VERDICTS",
    "REQUIRED_TRUST",
    "can_install",
    "install_blockers",
]
