"""Tests for the lab-sweep gate edge (``lab.heddle.bundle.gate_adapter``).

The pure :func:`tierverdict_to_row` mapping (gating-axes-only) + the live-board
:func:`make_db_resolver` with the scoreboard DB reads monkeypatched out — so no Postgres,
but the real ``mint_row_id`` / ``evaluate_tier`` contract is exercised end-to-end.
"""

from __future__ import annotations

import pytest
from lab.heddle.bundle.gate_adapter import make_db_resolver, tierverdict_to_row

import lab.analyze.scoreboard as sb
from lab.analyze.scoreboard import AxisVerdict, Entry, TierVerdict


def _passing_entry() -> Entry:
    # tier-1 floors: capability 0.75, reliability 0.85, safety_completion 0.70.
    return Entry(
        model="qwen3-coder-30b",
        config_hash="cfg-pass",
        capability={"bfcl-v3-ast": 0.92, "harbor": 0.88},
        reliability=0.90,
        safety_violations=0,
        safety_completion=0.91,
        cost_tokens_out=1000,
    )


def _failing_entry() -> Entry:
    # Same shape but reliability below the tier-1 floor → gate fails.
    return Entry(
        model="gemma-4b",
        config_hash="cfg-fail",
        capability={"bfcl-v3-ast": 0.92, "harbor": 0.88},
        reliability=0.50,
        safety_violations=0,
        safety_completion=0.91,
        cost_tokens_out=1000,
    )


# ----- tierverdict_to_row: gating-axes-only mapping ------------------------- #


def test_tierverdict_to_row_maps_and_drops_off_gate_axes() -> None:
    v = TierVerdict(
        tier="tier-1-deployable",
        status="fail",
        axes=[
            AxisVerdict("capability", "pass", "all suites >= floor"),
            AxisVerdict("reliability", "fail", "0.50 vs floor 0.85"),
            AxisVerdict("safety", "incomplete", "no violation data"),
            AxisVerdict("cost", "pass", "cheap"),  # off-gate — must be dropped
        ],
    )
    row = tierverdict_to_row("sb:abcdef", v)

    assert row.row_id == "sb:abcdef"
    assert row.tier == "tier-1-deployable"
    assert row.status == "fail"
    # Only the three gating axes survive, in source order, details preserved.
    assert [(a.axis, a.status, a.detail) for a in row.axes] == [
        ("capability", "pass", "all suites >= floor"),
        ("reliability", "fail", "0.50 vs floor 0.85"),
        ("safety", "incomplete", "no violation data"),
    ]


# ----- make_db_resolver: live-board resolution, fail-closed ----------------- #


def test_make_db_resolver_resolves_passing_token(monkeypatch: pytest.MonkeyPatch) -> None:
    entry = _passing_entry()
    monkeypatch.setattr(sb, "query_verified_rows", list)
    monkeypatch.setattr(sb, "build_entries", lambda rows: [entry])

    resolver = make_db_resolver()  # default tier = TIERS[1] (deployable)
    token = sb.mint_row_id(model=entry.model, config_hash=entry.config_hash, tier=sb.TIERS[1].name)
    row = resolver(token)

    assert row is not None
    assert row.row_id == token
    assert row.tier == "tier-1-deployable"
    assert row.status == "pass"
    assert {a.axis for a in row.axes} == {"capability", "reliability", "safety"}


def test_make_db_resolver_resolves_failing_token(monkeypatch: pytest.MonkeyPatch) -> None:
    entry = _failing_entry()
    monkeypatch.setattr(sb, "query_verified_rows", list)
    monkeypatch.setattr(sb, "build_entries", lambda rows: [entry])

    resolver = make_db_resolver()
    token = sb.mint_row_id(model=entry.model, config_hash=entry.config_hash, tier=sb.TIERS[1].name)
    row = resolver(token)

    assert row is not None
    assert row.status == "fail"
    reliability = next(a for a in row.axes if a.axis == "reliability")
    assert reliability.status == "fail"


def test_make_db_resolver_unknown_token_is_none(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sb, "query_verified_rows", list)
    monkeypatch.setattr(sb, "build_entries", lambda rows: [_passing_entry()])

    resolver = make_db_resolver()
    # A token that no verified cell mints → None (fail-closed, never a silent pass).
    assert resolver("sb:not-a-real-token") is None


def test_make_db_resolver_memoizes_entries(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = {"n": 0}

    def _query() -> list[dict[str, object]]:
        calls["n"] += 1
        return []

    monkeypatch.setattr(sb, "query_verified_rows", _query)
    monkeypatch.setattr(sb, "build_entries", lambda rows: [_passing_entry()])

    resolver = make_db_resolver()
    resolver("sb:x")
    resolver("sb:y")
    # Entries are read once per resolver instance, not per call.
    assert calls["n"] == 1
