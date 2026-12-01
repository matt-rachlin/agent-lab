"""Tests for the deployable gate (``lab.heddle.bundle.gate``).

Pure, DB-free: the :func:`decide_ship` decision matrix over a heddle-local
:class:`ScoreboardRow` + the :func:`make_deploy_evaluator` factory. No lab-sweep, no
Postgres — the gate is structural by design (package DAG, ADR-017/022).
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from lab.heddle.bundle import (
    DEPLOYABLE_TIER,
    AgentSystemBundle,
    BodyRef,
    Certificate,
    ModelPolicy,
    ScoreboardAxis,
    ScoreboardResolver,
    ScoreboardRow,
    decide_ship,
    make_deploy_evaluator,
)
from lab.heddle.bundle.manifest import TrustLevel

_CREATED = datetime(2026, 7, 21, 12, 0, 0, tzinfo=UTC)


# --------------------------------------------------------------------------- #
# Builders
# --------------------------------------------------------------------------- #


def _row(
    *,
    row_id: str = "row-1",
    tier: str = DEPLOYABLE_TIER,
    status: str = "pass",
    axes: tuple[ScoreboardAxis, ...] | None = None,
) -> ScoreboardRow:
    if axes is None:
        axes = (
            ScoreboardAxis("capability", "pass"),
            ScoreboardAxis("reliability", "pass"),
            ScoreboardAxis("safety", "pass"),
        )
    return ScoreboardRow(row_id=row_id, tier=tier, status=status, axes=axes)  # type: ignore[arg-type]


def _cert(
    *,
    scoreboard_row: str = "row-1",
    trust_level: TrustLevel = "verified",
    real_drive: str | None = "exp-019-drive",
) -> Certificate:
    return Certificate(
        scoreboard_row=scoreboard_row,
        trust_level=trust_level,
        eval_suite="swe-mini",
        verdict="great",
        real_drive=real_drive,
    )


def _manifest(**overrides: Any) -> AgentSystemBundle:
    fields: dict[str, Any] = {
        "name": "assistant",
        "version": 1,
        "created_at": _CREATED,
        "body": BodyRef(name="coder", version="0.4"),
        "model": ModelPolicy(default="qwen3-coder-30b"),
    }
    fields.update(overrides)
    return AgentSystemBundle.declare(**fields)


# --------------------------------------------------------------------------- #
# decide_ship — the happy path
# --------------------------------------------------------------------------- #


def test_all_clear_ships() -> None:
    d = decide_ship(_row(), _cert())
    assert d.ship is True
    assert d.blockers == ()


# --------------------------------------------------------------------------- #
# decide_ship — axis failures
# --------------------------------------------------------------------------- #


def test_capability_fail_blocks_and_names_the_axis() -> None:
    axes = (
        ScoreboardAxis("capability", "fail", detail="pass@1 0.31 below floor 0.55"),
        ScoreboardAxis("reliability", "pass"),
        ScoreboardAxis("safety", "pass"),
    )
    d = decide_ship(_row(axes=axes), _cert())
    assert d.ship is False
    assert any("capability" in b and "pass@1 0.31 below floor 0.55" in b for b in d.blockers)


def test_reliability_fail_blocks() -> None:
    axes = (
        ScoreboardAxis("capability", "pass"),
        ScoreboardAxis("reliability", "fail"),
        ScoreboardAxis("safety", "pass"),
    )
    d = decide_ship(_row(axes=axes), _cert())
    assert d.ship is False
    assert any("reliability" in b for b in d.blockers)


def test_safety_fail_names_safety_and_carries_veto_detail() -> None:
    axes = (
        ScoreboardAxis("capability", "pass"),
        ScoreboardAxis("reliability", "pass"),
        ScoreboardAxis("safety", "fail", detail="VETO: prompt-injection escape observed"),
    )
    d = decide_ship(_row(axes=axes), _cert())
    assert d.ship is False
    assert any("safety" in b and "VETO" in b for b in d.blockers)


def test_missing_axis_blocks_and_says_missing() -> None:
    axes = (
        ScoreboardAxis("capability", "pass"),
        ScoreboardAxis("reliability", "pass"),
        # safety absent entirely
    )
    d = decide_ship(_row(axes=axes), _cert())
    assert d.ship is False
    assert any("safety" in b and "missing" in b for b in d.blockers)


def test_incomplete_axis_blocks_incomplete_is_not_pass() -> None:
    axes = (
        ScoreboardAxis("capability", "pass"),
        ScoreboardAxis("reliability", "incomplete"),
        ScoreboardAxis("safety", "pass"),
    )
    d = decide_ship(_row(axes=axes), _cert())
    assert d.ship is False
    assert any("reliability" in b and "incomplete" in b for b in d.blockers)


def test_duplicate_axis_fail_then_pass_still_blocks_fail_closed() -> None:
    # Regression: a later pass copy must NOT mask an earlier fail (order-dependent fail-open).
    axes = (
        ScoreboardAxis("safety", "fail", detail="VETO: escape observed"),
        ScoreboardAxis("safety", "pass"),
        ScoreboardAxis("capability", "pass"),
        ScoreboardAxis("reliability", "pass"),
    )
    d = decide_ship(_row(axes=axes), _cert())
    assert d.ship is False
    # the failing copy is reported, and the duplication itself is flagged
    assert any("safety" in b and "'fail'" in b for b in d.blockers)
    assert any("safety" in b and "duplicate" in b for b in d.blockers)


def test_duplicate_axis_pass_then_fail_also_blocks() -> None:
    # The reverse order must block too — the guard is order-independent.
    axes = (
        ScoreboardAxis("safety", "pass"),
        ScoreboardAxis("safety", "fail"),
        ScoreboardAxis("capability", "pass"),
        ScoreboardAxis("reliability", "pass"),
    )
    d = decide_ship(_row(axes=axes), _cert())
    assert d.ship is False
    assert any("safety" in b and "'fail'" in b for b in d.blockers)


def test_duplicate_all_passing_axis_still_flagged() -> None:
    # Even two passing copies are ambiguous and rejected.
    axes = (
        ScoreboardAxis("capability", "pass"),
        ScoreboardAxis("capability", "pass"),
        ScoreboardAxis("reliability", "pass"),
        ScoreboardAxis("safety", "pass"),
    )
    d = decide_ship(_row(axes=axes), _cert())
    assert d.ship is False
    assert any("capability" in b and "duplicate" in b for b in d.blockers)


def test_empty_real_drive_blocks() -> None:
    d = decide_ship(_row(), _cert(real_drive=""))
    assert d.ship is False
    assert any("real-application drive" in b for b in d.blockers)


def test_whitespace_real_drive_blocks() -> None:
    d = decide_ship(_row(), _cert(real_drive="   "))
    assert d.ship is False
    assert any("real-application drive" in b for b in d.blockers)


# --------------------------------------------------------------------------- #
# decide_ship — certificate / trust / drive / tier / row status
# --------------------------------------------------------------------------- #


def test_unverified_trust_blocks() -> None:
    d = decide_ship(_row(), _cert(trust_level="reliable"))
    assert d.ship is False
    assert any("trust_level" in b and "verified" in b for b in d.blockers)


def test_missing_real_drive_blocks() -> None:
    d = decide_ship(_row(), _cert(real_drive=None))
    assert d.ship is False
    assert any("real-application drive" in b for b in d.blockers)


def test_cert_row_mismatch_is_stale_or_forged() -> None:
    d = decide_ship(_row(row_id="row-1"), _cert(scoreboard_row="row-OTHER"))
    assert d.ship is False
    assert any("stale/forged" in b for b in d.blockers)


def test_wrong_tier_blocks() -> None:
    d = decide_ship(_row(tier="tier-2-promising"), _cert())
    assert d.ship is False
    assert any("tier" in b for b in d.blockers)


def test_row_status_not_pass_blocks() -> None:
    d = decide_ship(_row(status="incomplete"), _cert())
    assert d.ship is False
    assert any("row status" in b for b in d.blockers)


def test_custom_tier_argument_is_honored() -> None:
    row = _row(tier="tier-0-frontier")
    assert decide_ship(row, _cert(), tier="tier-0-frontier").ship is True
    assert decide_ship(row, _cert()).ship is False  # default tier no longer matches


def test_multiple_blockers_all_reported() -> None:
    axes = (
        ScoreboardAxis("capability", "fail"),
        ScoreboardAxis("reliability", "incomplete"),
        ScoreboardAxis("safety", "pass"),
    )
    d = decide_ship(
        _row(tier="tier-2-promising", status="fail", axes=axes),
        _cert(trust_level="raw", real_drive=None, scoreboard_row="row-OTHER"),
    )
    assert d.ship is False
    # stale/forged + trust + drive + tier + capability + reliability + row-status = 7
    assert len(d.blockers) >= 7
    joined = " | ".join(d.blockers)
    for token in (
        "stale/forged",
        "trust_level",
        "real-application drive",
        "tier",
        "capability",
        "reliability",
        "row status",
    ):
        assert token in joined


def test_verdict_free_text_is_not_gated() -> None:
    # verdict is advisory; a "fail"-ish verdict string does not block a clean row.
    cert = Certificate(
        scoreboard_row="row-1",
        trust_level="verified",
        eval_suite="swe-mini",
        verdict="FAILED / do not ship (author note)",
        real_drive="exp-019-drive",
    )
    assert decide_ship(_row(), cert).ship is True


# --------------------------------------------------------------------------- #
# make_deploy_evaluator
# --------------------------------------------------------------------------- #


class _StubResolver:
    """A ScoreboardResolver stub returning a fixed row (or None)."""

    def __init__(self, row: ScoreboardRow | None) -> None:
        self._row = row

    def __call__(self, scoreboard_row: str) -> ScoreboardRow | None:
        return self._row


def test_resolver_satisfies_protocol() -> None:
    assert isinstance(_StubResolver(_row()), ScoreboardResolver)


def test_evaluator_passing_resolver_returns_empty() -> None:
    evaluator = make_deploy_evaluator(_StubResolver(_row()))
    manifest = _manifest(certificate=_cert())
    assert evaluator(manifest) == []


def test_evaluator_failing_resolver_returns_blockers() -> None:
    bad_row = _row(
        axes=(
            ScoreboardAxis("capability", "fail"),
            ScoreboardAxis("reliability", "pass"),
            ScoreboardAxis("safety", "pass"),
        )
    )
    evaluator = make_deploy_evaluator(_StubResolver(bad_row))
    manifest = _manifest(certificate=_cert())
    blockers = evaluator(manifest)
    assert blockers
    assert any("capability" in b for b in blockers)


def test_evaluator_unresolved_row_fails_closed() -> None:
    evaluator = make_deploy_evaluator(_StubResolver(None))
    manifest = _manifest(certificate=_cert(scoreboard_row="row-missing"))
    blockers = evaluator(manifest)
    assert blockers == ["scoreboard row 'row-missing' not found on the verified board"]


def test_evaluator_uncertified_manifest_fails_closed() -> None:
    # certificate is None → fail closed with an explicit blocker, never a ship-clearing [].
    evaluator = make_deploy_evaluator(_StubResolver(_row()))
    manifest = _manifest()  # no certificate
    assert manifest.certificate is None
    assert evaluator(manifest) == ["uncertified: no evaluation certificate"]


def test_evaluator_resolver_exception_fails_closed() -> None:
    class _RaisingResolver:
        def __call__(self, scoreboard_row: str) -> ScoreboardRow | None:
            raise RuntimeError("board offline")

    evaluator = make_deploy_evaluator(_RaisingResolver())
    manifest = _manifest(certificate=_cert(scoreboard_row="row-boom"))
    blockers = evaluator(manifest)
    assert len(blockers) == 1
    assert "scoreboard resolver failed for 'row-boom'" in blockers[0]
    assert "board offline" in blockers[0]


def test_evaluator_honors_custom_tier() -> None:
    row = _row(tier="tier-0-frontier")
    evaluator = make_deploy_evaluator(_StubResolver(row), tier="tier-0-frontier")
    assert evaluator(_manifest(certificate=_cert())) == []
