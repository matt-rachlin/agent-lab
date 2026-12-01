"""Pre-deployment report card: an eval outcome → an evaluation :class:`Certificate`.

This is the **pure** core of the report card (ADR-079 Bundle + ADR-009 scoreboard +
ADR-008 trust). Given a :class:`SuiteOutcome` (what an eval suite found about a Bundle),
it mints the ADR-009 :class:`Certificate` and attaches it to the Bundle — minting a new
content address, because the manifest is frozen + content-addressed (attaching evidence is
itself a new Bundle identity).

Two deliberate reconciliations live here:

* **6 run-trust rungs → 4 certificate trust levels** (:func:`map_trust_level`). ADR-008's
  run-trust ladder has six rungs; the :class:`Certificate` schema (frozen, part of
  ``BUNDLE_SCHEMA``) carries the four-value :data:`~lab.heddle.bundle.manifest.TrustLevel`.
  The map is **reimplemented here** — it is NOT imported from :mod:`lab.platform.trust` —
  so lab-heddle stays low in the package DAG (the same standalone posture
  :mod:`lab.heddle.runs.stats` takes with the lab's ``lab.analyze.stats``). Keep the rung
  vocabulary in sync with ``lab.platform.trust.TRUST_LEVELS`` by hand.
* **``verification_attempted`` maps to ``reliable``, not ``verified``** — an *attempt* to
  verify a claim is not a *held* verification (ADR-042 verify-or-abstain). Only the two
  top run rungs (``verified`` / ``finding``) mint a ``verified`` certificate.

Heavy work (running the suite, querying the scoreboard, promoting run trust in Postgres)
lives one layer up in :mod:`lab.cli.report_card` — this module imports nothing from
lab-eval / lab-analyze / a database.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from lab.heddle.bundle.manifest import AgentSystemBundle, Certificate, TrustLevel

#: The ADR-008 run-trust ladder (six rungs). Mirrors ``lab.platform.trust.TRUST_LEVELS``;
#: reimplemented here to keep lab-heddle off an upward import (see module docstring).
RunTrustRung = Literal[
    "raw",
    "validity_passed",
    "reliability_confirmed",
    "verification_attempted",
    "verified",
    "finding",
]

#: Tier gate outcome (ADR-009 scoreboard status vocabulary).
TierStatus = Literal["pass", "fail", "incomplete"]

#: The 6→4 reconciliation. A *total* map over every :data:`RunTrustRung` — a missing rung
#: would ``KeyError`` at certificate-mint time. ``verification_attempted`` → ``reliable``
#: (an attempt is not a held verification, ADR-042); ``finding`` → ``verified`` (a finding
#: is a verified result promoted into the knowledge base).
_RUNG_TO_TRUST: dict[RunTrustRung, TrustLevel] = {
    "raw": "raw",
    "validity_passed": "valid",
    "reliability_confirmed": "reliable",
    "verification_attempted": "reliable",
    "verified": "verified",
    "finding": "verified",
}


def map_trust_level(run_rung: RunTrustRung) -> TrustLevel:
    """Reconcile a six-rung ADR-008 run-trust level to the four-value certificate level.

    Total over :data:`RunTrustRung`. Raises :class:`KeyError` on an unknown rung rather
    than guessing — an unmapped rung is a bug in the vocabulary sync, not a runtime input.
    """
    return _RUNG_TO_TRUST[run_rung]


@dataclass(frozen=True)
class SuiteOutcome:
    """What an eval suite found about a Bundle — the pure input to a :class:`Certificate`.

    ``run_trust`` is the *run's* six-rung ADR-008 level (mapped to four on mint);
    ``tier_status`` is the ADR-009 tier-gate verdict. ``real_drive`` is the EXP-019-class
    real-application drive link the charter §5 ``deployable`` bar requires — its presence
    is load-bearing for the ``deployable`` verdict. ``axis_detail`` carries human-readable
    notes (e.g. why a run could not reach ``verified``) for the report surface.
    """

    eval_suite: str
    scoreboard_row: str
    run_trust: RunTrustRung
    tier_status: TierStatus
    mlflow_run: str | None = None
    real_drive: str | None = None
    axis_detail: tuple[str, ...] = ()


def derive_verdict(outcome: SuiteOutcome, cert_trust: TrustLevel) -> str:
    """The deployability verdict string (charter §5), from tier status + certificate trust.

    * ``deployable`` — tier passed, certificate trust is ``verified``, and a real-drive
      link is present (all three; charter §5 is a conjunction).
    * ``capable-but-not-deployable`` — tier passed but a deployable gap remains (trust
      below ``verified`` and/or no real-drive link).
    * ``not-deployable`` — the tier gate failed.
    * ``inconclusive`` — the tier gate was incomplete (missing axes / data).
    """
    if outcome.tier_status == "fail":
        return "not-deployable"
    if outcome.tier_status == "incomplete":
        return "inconclusive"
    # tier passed
    if cert_trust == "verified" and outcome.real_drive is not None:
        return "deployable"
    return "capable-but-not-deployable"


def build_certificate(outcome: SuiteOutcome) -> Certificate:
    """Mint the ADR-009 :class:`Certificate` for ``outcome`` (pure; no I/O).

    Maps run trust → certificate trust, derives the deployability verdict, and echoes the
    suite / scoreboard-row / mlflow / real-drive references verbatim.
    """
    trust = map_trust_level(outcome.run_trust)
    return Certificate(
        scoreboard_row=outcome.scoreboard_row,
        trust_level=trust,
        eval_suite=outcome.eval_suite,
        verdict=derive_verdict(outcome, trust),
        mlflow_run=outcome.mlflow_run,
        real_drive=outcome.real_drive,
    )


def attach_certificate(bundle: AgentSystemBundle, cert: Certificate) -> AgentSystemBundle:
    """Return a NEW sealed Bundle carrying ``cert`` — body/model/tools unchanged.

    The manifest is frozen + content-addressed, so attaching a certificate is a new Bundle
    identity: ``digest`` is nulled BEFORE :meth:`~AgentSystemBundle.seal` so the recomputed
    content address covers the certificate (leaving the stale digest in place would hash
    the pre-attach content). Only ``certificate`` (and the derived ``digest``) change.
    """
    return bundle.model_copy(update={"certificate": cert, "digest": None}).seal()


__all__ = [
    "RunTrustRung",
    "SuiteOutcome",
    "TierStatus",
    "attach_certificate",
    "build_certificate",
    "derive_verdict",
    "map_trust_level",
]
