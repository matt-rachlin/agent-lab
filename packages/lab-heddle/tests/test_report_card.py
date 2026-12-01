"""Pure tests for the pre-deployment report card (``lab.heddle.bundle.report_card``).

No DB, no MLflow, no lab-eval/lab-analyze imports — this is the pure core:
the 6→4 trust map, the verdict logic, certificate minting, and the digest-minting
attach. See ADR-079 (Bundle), ADR-009 (scoreboard), ADR-008 (trust).
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any, get_args

import pytest
from lab.heddle.bundle import (
    AgentSystemBundle,
    BodyRef,
    Certificate,
    ContainerRef,
    ModelPolicy,
    RunTrustRung,
    SuiteOutcome,
    attach_certificate,
    build_certificate,
    derive_verdict,
    map_trust_level,
)
from lab.heddle.bundle.report_card import _RUNG_TO_TRUST

_CREATED = datetime(2026, 7, 21, 12, 0, 0, tzinfo=UTC)


def _bundle(**overrides: Any) -> AgentSystemBundle:
    fields: dict[str, Any] = {
        "name": "assistant",
        "version": 1,
        "created_at": _CREATED,
        "body": BodyRef(name="coder", version="0.4"),
        "model": ModelPolicy(default="qwen3-coder-30b"),
    }
    fields.update(overrides)
    return AgentSystemBundle.declare(**fields)


def _outcome(**overrides: Any) -> SuiteOutcome:
    fields: dict[str, Any] = {
        "eval_suite": "pbs-agent-hard-v0.1",
        "scoreboard_row": "sb:0123456789abcdef",
        "run_trust": "verified",
        "tier_status": "pass",
    }
    fields.update(overrides)
    return SuiteOutcome(**fields)


# ----- the 6→4 trust map ---------------------------------------------------- #


def test_map_is_total_over_all_six_rungs() -> None:
    rungs = set(get_args(RunTrustRung))
    assert rungs == {
        "raw",
        "validity_passed",
        "reliability_confirmed",
        "verification_attempted",
        "verified",
        "finding",
    }
    # Every rung maps without KeyError, and the map covers exactly the rungs.
    assert set(_RUNG_TO_TRUST) == rungs
    for rung in rungs:
        map_trust_level(rung)


def test_map_specific_reconciliations() -> None:
    assert map_trust_level("raw") == "raw"
    assert map_trust_level("validity_passed") == "valid"
    assert map_trust_level("reliability_confirmed") == "reliable"
    # attempted != verified — an attempt is not a held verification (ADR-042).
    assert map_trust_level("verification_attempted") == "reliable"
    assert map_trust_level("verified") == "verified"
    # a finding is a verified result promoted into the KB.
    assert map_trust_level("finding") == "verified"


def test_map_raises_on_unknown_rung() -> None:
    with pytest.raises(KeyError):
        map_trust_level("bogus")  # type: ignore[arg-type]


# ----- certificate minting + verdicts --------------------------------------- #


def test_verified_pass_real_drive_is_deployable() -> None:
    outcome = _outcome(run_trust="verified", tier_status="pass", real_drive="EXP-019")
    cert = build_certificate(outcome)
    assert cert.trust_level == "verified"
    assert cert.verdict == "deployable"
    # echoes fields verbatim
    assert cert.eval_suite == outcome.eval_suite
    assert cert.scoreboard_row == outcome.scoreboard_row
    assert cert.real_drive == "EXP-019"


def test_reliable_pass_no_real_drive_is_capable_but_not_deployable() -> None:
    outcome = _outcome(run_trust="reliability_confirmed", tier_status="pass", real_drive=None)
    cert = build_certificate(outcome)
    assert cert.trust_level == "reliable"
    assert cert.verdict == "capable-but-not-deployable"


def test_verified_pass_but_no_real_drive_is_capable_but_not_deployable() -> None:
    outcome = _outcome(run_trust="verified", tier_status="pass", real_drive=None)
    cert = build_certificate(outcome)
    assert cert.trust_level == "verified"
    assert cert.verdict == "capable-but-not-deployable"


def test_tier_fail_is_not_deployable() -> None:
    outcome = _outcome(run_trust="verified", tier_status="fail", real_drive="EXP-019")
    assert build_certificate(outcome).verdict == "not-deployable"


def test_tier_incomplete_is_inconclusive() -> None:
    outcome = _outcome(run_trust="validity_passed", tier_status="incomplete")
    assert build_certificate(outcome).verdict == "inconclusive"


def test_derive_verdict_direct() -> None:
    assert derive_verdict(_outcome(tier_status="pass", real_drive="x"), "verified") == "deployable"
    assert (
        derive_verdict(_outcome(tier_status="pass", real_drive=None), "verified")
        == "capable-but-not-deployable"
    )
    assert derive_verdict(_outcome(tier_status="fail"), "verified") == "not-deployable"
    assert derive_verdict(_outcome(tier_status="incomplete"), "raw") == "inconclusive"


# ----- attach mints a new digest -------------------------------------------- #


def test_attach_changes_digest_not_body_or_model() -> None:
    bundle = _bundle()
    cert = build_certificate(_outcome(real_drive="EXP-019"))
    attached = attach_certificate(bundle, cert)

    assert attached.digest is not None
    assert attached.digest != bundle.digest  # a new content address
    assert attached.body == bundle.body
    assert attached.model == bundle.model
    assert attached.name == bundle.name
    assert attached.certificate == cert
    # the new digest verifies (attach nulled it before re-seal)
    attached.verify_digest()


def test_attached_verified_real_drive_built_bundle_has_no_blockers() -> None:
    bundle = _bundle(container=ContainerRef(image_digest="sha256:deadbeef"))
    cert = build_certificate(
        _outcome(run_trust="verified", tier_status="pass", real_drive="EXP-019")
    )
    attached = attach_certificate(bundle, cert)
    assert attached.deployability_blockers() == []


def test_attached_reliable_bundle_still_blocked() -> None:
    bundle = _bundle(container=ContainerRef(image_digest="sha256:deadbeef"))
    cert = build_certificate(
        _outcome(run_trust="reliability_confirmed", tier_status="pass", real_drive="EXP-019")
    )
    attached = attach_certificate(bundle, cert)
    blockers = attached.deployability_blockers()
    assert blockers  # not empty
    assert any("trust_level is 'reliable'" in b for b in blockers)


def test_build_certificate_returns_certificate_type() -> None:
    assert isinstance(build_certificate(_outcome()), Certificate)
