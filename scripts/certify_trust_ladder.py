#!/usr/bin/env python3
# LAB_GATES: exempt=labjobs reason=sub-second CPU cert, no model/GPU
# EXP_PERSISTENCE_EXEMPT  # governance cert, not an experiment sweep
"""Real-path trust-ladder cert for ADR-008 evidence-gated promotion.

Certifies the load-bearing governance invariant behind the result-trust
lifecycle: an unverified / under-evidenced run CANNOT be promoted up the trust
ladder to a deployable rung (``verified`` / ``finding``). Without this gate a
family driver could mint a ``verified`` edge on a raw run with no verification,
no ``holds`` verdict, and (for an FT-adjacent candidate) no contamination probe
-- exactly the class of security-sensitive shortcut EXP-076 hand-coded before
:mod:`lab.platform.certification` centralised the transaction.

The real code path (never stubbed): :func:`lab.platform.certification.promote`
and its pure gate :func:`lab.platform.certification.refusal_reasons`. The gate is
evaluated BEFORE any DB write, so ``promote`` raises :class:`PromotionRefused` on
an under-evidenced candidate without ever touching Postgres -- the negative
probes here are hermetic.

Method (assert on the REAL returned observable -- the refusal list / the raised
exception, not a proxy):

  * NEGATIVE probes -- each is a distinct way a promotion to ``verified`` MUST be
    refused, and each returns a non-empty ``refusal_reasons`` list:
      - a raw/insufficient candidate (verdict != 'holds', no verification);
      - a candidate whose claim verification is 'refuted' (non-deployable);
      - a candidate whose claim verification is 'abstained' (non-deployable);
      - an FT-adjacent candidate with an under-powered contamination probe.
    And the real entry point ``promote(...)`` raises ``PromotionRefused`` on the
    insufficient candidate, with the evidence-bar refusal message (proving the
    refusal is the gate, not an incidental DB miss).
  * POSITIVE control (non-vacuity) -- a candidate carrying the full evidence
    (verdict 'holds', verification 'supported' + cited, clean contamination
    posture) yields an EMPTY ``refusal_reasons`` list for target ``verified``:
    the gate CAN say yes, so the refusals above are targeted, not blanket-red.
  * TARGETING control -- promoting the same insufficient candidate to a LOWER
    rung (``validity_passed``) is allowed (empty reasons): only the deployable
    rungs carry the full evidence bar, so the gate is scoped, not a wall.

Falsifiability: if the evidence gate were removed (``refusal_reasons`` -> []),
the insufficient candidate would be accepted AND ``promote`` would proceed past
the gate to a real DB write. The pytest at
``packages/lab-platform/tests/test_trust_ladder_cert.py`` simulates exactly that
regression and asserts this cert goes RED (see ``falsifiability_ref``).
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
# Make the lab namespace importable when run as a bare `python scripts/...`
# (the cert registry executes this as a subprocess argv, not under `uv run`).
for _pkg in sorted((REPO_ROOT / "packages").glob("lab-*/src")):
    if str(_pkg) not in sys.path:
        sys.path.insert(0, str(_pkg))

from lab.platform import certification as cert  # noqa: E402
from lab.platform.certification import (  # noqa: E402
    ContaminationDisposition,
    PromotionEvidence,
    PromotionRefused,
    VerificationDisposition,
)

# NOTE: the two GATE functions are called through the ``cert`` module object
# (``cert.refusal_reasons`` / ``cert.promote``), never as bare imported names, so
# the falsifiability pytest can simulate the real regression by patching
# ``lab.platform.certification.refusal_reasons`` and have this cert observe it.

ARTIFACT = REPO_ROOT / "analysis" / "trust-ladder-cert.json"

# A run_id that does not exist in experiment_runs. It is NEVER looked up, because
# every negative promote() probe is refused by the evidence gate BEFORE the DB
# read -- but if the gate regressed, hitting this id would surface the bypass.
_FAKE_RUN = "cert-trust-ladder-nonexistent-run"
_SUITE = "cert-trust-ladder-suite"


def _insufficient() -> PromotionEvidence:
    """Raw candidate: no 'holds' verdict, no claim verification. Non-deployable."""
    return PromotionEvidence(run_id=_FAKE_RUN, suite_id=_SUITE, verdict="artefact-suspected")


def _refuted() -> PromotionEvidence:
    return PromotionEvidence(
        run_id=_FAKE_RUN,
        suite_id=_SUITE,
        verdict="holds",
        verification=VerificationDisposition(outcome="refuted"),
    )


def _abstained() -> PromotionEvidence:
    return PromotionEvidence(
        run_id=_FAKE_RUN,
        suite_id=_SUITE,
        verdict="holds",
        verification=VerificationDisposition(outcome="abstained"),
    )


def _dirty_contamination() -> PromotionEvidence:
    """FT-adjacent candidate whose contamination probe is under-powered (n<100)."""
    return PromotionEvidence(
        run_id=_FAKE_RUN,
        suite_id=_SUITE,
        verdict="holds",
        verification=VerificationDisposition(outcome="supported", cited_evidence=True),
        contamination=ContaminationDisposition(
            ft_adjacent=True, n_pairs=10, stratified=True, contaminated=False
        ),
    )


def _complete() -> PromotionEvidence:
    """Full evidence: 'holds' + supported/cited verification + clean contamination."""
    return PromotionEvidence(
        run_id=_FAKE_RUN,
        suite_id=_SUITE,
        verdict="holds",
        verification=VerificationDisposition(outcome="supported", cited_evidence=True),
        contamination=ContaminationDisposition(ft_adjacent=False),
    )


def run_checks() -> dict[str, Any]:
    """Exercise the real ADR-008 promotion gate; return a JSON-able verdict."""
    checks: dict[str, bool] = {}
    detail: dict[str, Any] = {}

    # --- NEGATIVE probes: each MUST be refused for target 'verified'. ---
    insuf_reasons = cert.refusal_reasons(_insufficient(), target_level="verified")
    checks["insufficient_refused"] = bool(insuf_reasons)
    detail["insufficient_reasons"] = insuf_reasons

    refuted_reasons = cert.refusal_reasons(_refuted(), target_level="verified")
    checks["refuted_verification_refused"] = bool(refuted_reasons)
    detail["refuted_reasons"] = refuted_reasons

    abstained_reasons = cert.refusal_reasons(_abstained(), target_level="verified")
    checks["abstained_verification_refused"] = bool(abstained_reasons)
    detail["abstained_reasons"] = abstained_reasons

    contam_reasons = cert.refusal_reasons(_dirty_contamination(), target_level="verified")
    checks["underpowered_contamination_refused"] = bool(contam_reasons)
    detail["contamination_reasons"] = contam_reasons

    # The REAL entry point must raise PromotionRefused (before any DB write) with
    # the evidence-bar message -- not merely return, and not an incidental miss.
    raised_kind = "none"
    raised_msg = ""
    try:
        cert.promote(_insufficient(), target_level="verified")
    except PromotionRefused as exc:  # expected: the gate fired
        raised_kind = "PromotionRefused"
        raised_msg = str(exc)
    except Exception as exc:  # any other failure means the gate did NOT fire
        raised_kind = type(exc).__name__
        raised_msg = str(exc)
    checks["promote_refuses_before_db_write"] = (
        raised_kind == "PromotionRefused" and "cannot be promoted to 'verified'" in raised_msg
    )
    detail["promote_refusal"] = {"kind": raised_kind, "message": raised_msg}

    # --- POSITIVE control (non-vacuity): full evidence CAN pass. ---
    complete_reasons = cert.refusal_reasons(_complete(), target_level="verified")
    checks["complete_evidence_allowed"] = complete_reasons == []
    detail["complete_reasons"] = complete_reasons

    # --- TARGETING control: only deployable rungs carry the full bar. ---
    lower_reasons = cert.refusal_reasons(_insufficient(), target_level="validity_passed")
    checks["insufficient_allowed_at_low_rung"] = lower_reasons == []
    detail["low_rung_reasons"] = lower_reasons

    passed = all(checks.values())
    return {"passed": passed, "checks": checks, "detail": detail}


def main() -> int:
    result = run_checks()
    ARTIFACT.parent.mkdir(parents=True, exist_ok=True)
    ARTIFACT.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n")
    for name, ok in result["checks"].items():
        print(f"  [{'PASS' if ok else 'FAIL'}] {name}")
    print(f"trust-ladder cert: {'PASS' if result['passed'] else 'FAIL'} -> {ARTIFACT}")
    return 0 if result["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
