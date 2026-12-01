"""Tests for the report-card ORCHESTRATION (``lab.heddle.bundle.certify``).

Exercises the re-homed orchestration with the DB paths kept out of reach:

* :func:`run_report_card` with a canned :class:`SuiteRunReport` mints a certified Bundle
  whose ``scoreboard_row`` is the row minted from the EVIDENCE cell's ``run_config_hash``
  (the review's resolvable-id fix), NOT the Bundle address.
* the fail-closed config-ambiguity refusal in :class:`_ScoreboardSuiteRunner` raises.
* :func:`_pick_highest_trust_run` ranks by the ADR-008 ladder, not lexical text.

Live-DB promotion is avoided by reporting a run already at the target rung (promotion is
skipped when the run is not below target) — see ``test_run_report_card_mints_resolvable_row``.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

import pytest
from lab.heddle.bundle import (
    AgentSystemBundle,
    BodyRef,
    ModelPolicy,
    SuiteRunReport,
    run_report_card,
)
from lab.heddle.bundle.certify import _pick_highest_trust_run, _ScoreboardSuiteRunner

import lab.analyze.scoreboard as sb
from lab.analyze.scoreboard import Entry, mint_row_id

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


class _StubRunner:
    """Canned :class:`SuiteRunner` — no DB, returns a fixed report."""

    def __init__(self, report: SuiteRunReport) -> None:
        self._report = report

    def run(self, bundle: AgentSystemBundle, *, suite: str) -> SuiteRunReport:
        return self._report


# ----- run_report_card: resolvable scoreboard row --------------------------- #


def test_run_report_card_mints_resolvable_row() -> None:
    # run_trust already at the promote target → the promotion branch is skipped (no DB).
    report = SuiteRunReport(
        model="qwen3-coder-30b",
        tier="tier-0-measured",
        tier_status="pass",
        run_trust="verified",
        run_id="run-1",
        run_config_hash="cfg-abc",
    )
    certified, outcome = run_report_card(
        _bundle(), suite="pbs-agent-hard-v0.1", runner=_StubRunner(report), real_drive="EXP-019"
    )

    expected_row = mint_row_id(
        model="qwen3-coder-30b", config_hash="cfg-abc", tier="tier-0-measured"
    )
    cert = certified.certificate
    assert cert is not None
    # The row is minted from the EVIDENCE cell's config hash (resolvable), NOT bundle.address.
    assert cert.scoreboard_row == expected_row
    assert outcome.scoreboard_row == expected_row
    assert cert.scoreboard_row != certified.address
    # A fresh, digest-verifying certified Bundle.
    assert certified.digest is not None
    certified.verify_digest()


def test_run_report_card_missing_config_hash_fails_closed() -> None:
    # No run_config_hash → cannot mint a resolvable row → fail-closed ValueError.
    report = SuiteRunReport(
        model="qwen3-coder-30b",
        tier="tier-0-measured",
        tier_status="pass",
        run_trust="verified",
        run_id="run-1",
        run_config_hash=None,
    )
    with pytest.raises(ValueError, match="run_config_hash is required"):
        run_report_card(_bundle(), suite="s", runner=_StubRunner(report))


# ----- _ScoreboardSuiteRunner: fail-closed config ambiguity ----------------- #


def test_scoreboard_runner_refuses_ambiguous_config(monkeypatch: pytest.MonkeyPatch) -> None:
    # The Goodhart guard (HIGH fix): a verified, PASSING cell for the base model exists,
    # but the Bundle carries no config binding (_bundle_config_hash is None today) → the
    # runner must REFUSE, never cherry-pick that unrelated config's verdict. This test is
    # DB-FREE by construction: the scoreboard reads are monkeypatched on the MODULE the
    # runner calls through (scoreboard.query_verified_rows / .build_entries), so the
    # injected Entry genuinely reaches the refusal branch. If certify.py bound the names
    # directly (bare query_verified_rows()), the monkeypatch would not apply and this would
    # either hit a real DB or pass vacuously — so it also pins the module-attribute call form.
    saw: dict[str, object] = {}
    sentinel_rows: list[dict[str, object]] = [{"model": "qwen3-coder-30b"}]  # proves build got it
    entry = Entry(
        model="qwen3-coder-30b",
        config_hash="cfg-xyz",
        capability={"bfcl-v3-ast": 0.9},
        reliability=0.9,
        safety_violations=0,
        safety_completion=0.9,
        cost_tokens_out=100,
    )

    def _query() -> list[dict[str, object]]:
        saw["queried"] = True
        return sentinel_rows

    def _build(rows: list[dict[str, object]]) -> list[Entry]:
        saw["build_rows"] = rows
        return [entry]

    monkeypatch.setattr(sb, "query_verified_rows", _query)
    monkeypatch.setattr(sb, "build_entries", _build)

    runner = _ScoreboardSuiteRunner("tier-1-deployable")
    with pytest.raises(ValueError, match="not uniquely identified"):
        runner.run(_bundle(), suite="pbs-agent-hard-v0.1")

    # The monkeypatched, DB-free path actually ran: query → build_entries(query output) →
    # a verified cell for the base model was present, and the runner STILL refused.
    assert saw["queried"] is True
    assert saw["build_rows"] == sentinel_rows


def test_scoreboard_runner_rejects_unknown_tier() -> None:
    with pytest.raises(ValueError, match="unknown tier"):
        # Fails before any DB read (tier lookup is first).
        _ScoreboardSuiteRunner("tier-99-bogus").run(_bundle(), suite="s")


# ----- _pick_highest_trust_run: ladder, not lexical ------------------------- #


def test_pick_highest_trust_run_uses_ladder_not_lexical() -> None:
    # Lexical max of {"finding", "validity_passed"} is "validity_passed" ('v' > 'f'),
    # but the ADR-008 ladder ranks 'finding' ABOVE 'validity_passed'.
    rid, level = _pick_highest_trust_run([("r1", "validity_passed"), ("r2", "finding")])
    assert (rid, level) == ("r2", "finding")


def test_pick_highest_trust_run_orders_full_ladder() -> None:
    rows = [
        ("r-raw", "raw"),
        ("r-rel", "reliability_confirmed"),
        ("r-val", "validity_passed"),
    ]
    rid, level = _pick_highest_trust_run(rows)
    assert (rid, level) == ("r-rel", "reliability_confirmed")


def test_pick_highest_trust_run_empty_raises() -> None:
    with pytest.raises(ValueError, match="no candidate runs"):
        _pick_highest_trust_run([])
