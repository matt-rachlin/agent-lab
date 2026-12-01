"""Real-world-action rules on the existing steer policy engine (Wave 4 §50).

Proves the :class:`lab.heddle.runs.policy.Policy` extension: the SAME engine that
gates steer commands now also gates a deployed agent's real-world **actions** —
spend caps, domain allowlists, and time windows — through the SAME priority /
deny-wins / ``default_effect`` machinery and the SAME :class:`Verdict` /
:class:`PolicyDenied` receipt shape. Each rule is fail-closed: in-bounds actions
are allowed, out-of-bounds actions are denied.

The rules *compose* existing platform primitives rather than fork them: the
per-day spend cap reads the ADR-026 ledger (:mod:`lab.platform.spend`) via an
injected :class:`SpendLedger`; the domain allowlist reuses the squid
``dstdomain`` subdomain semantics of :mod:`lab.platform.egress_policy`.
"""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import pytest
from lab.heddle.runs.policy import (
    Action,
    DomainAllowlistRule,
    Policy,
    PolicyDenied,
    SpendCapRule,
    SpendLedger,
    TimeWindowRule,
    action_policy,
    adr026_spend_ledger,
    load_policy,
)


class _FakeLedger:
    """In-memory :class:`SpendLedger` for per-day spend-cap tests."""

    def __init__(self, spent: dict[tuple[str, int], float] | None = None) -> None:
        self._spent = spent or {}

    def spent_usd(self, *, actor: str, tier: int) -> float:
        return self._spent.get((actor, tier), 0.0)


# --- spend cap: per-action --------------------------------------------------- #


def test_spend_cap_per_action_allows_in_bounds_denies_over() -> None:
    pol = action_policy(action_rules=(SpendCapRule(cap_usd=1.0),))
    assert pol.check_action(Action.spend("agent", 0.50)).allowed
    assert pol.check_action(Action.spend("agent", 1.0)).allowed  # boundary: <= cap
    over = pol.check_action(Action.spend("agent", 1.01))
    assert not over.allowed
    assert "per-action cap" in over.reason


def test_spend_cap_ignores_non_spend_actions() -> None:
    # A rule scoped to spend does not gate an action with no cost (e.g. egress).
    pol = action_policy(
        action_rules=(SpendCapRule(cap_usd=1.0),),
        default_effect="allow",
    )
    assert pol.check_action(Action.outbound("agent", "example.com")).allowed


# --- spend cap: per-day (composes the ADR-026 ledger) ------------------------ #


def test_spend_cap_per_day_composes_ledger() -> None:
    ledger: SpendLedger = _FakeLedger({("agent", 1): 4.00})
    pol = action_policy(action_rules=(SpendCapRule(cap_usd=5.0, scope="per_day", tier=1),))
    # 4.00 already spent + 0.50 = 4.50 <= 5.00 → allowed.
    assert pol.check_action(Action.spend("agent", 0.50), ledger=ledger).allowed
    # 4.00 + 1.50 = 5.50 > 5.00 → denied.
    over = pol.check_action(Action.spend("agent", 1.50), ledger=ledger)
    assert not over.allowed
    assert "per-day spend cap" in over.reason


def test_spend_cap_per_day_fails_closed_without_ledger() -> None:
    # An unverifiable cumulative cap must never permit a spend.
    pol = action_policy(action_rules=(SpendCapRule(cap_usd=5.0, scope="per_day"),))
    verdict = pol.check_action(Action.spend("agent", 0.01))
    assert not verdict.allowed
    assert "fail-closed" in verdict.reason


def test_adr026_spend_ledger_adapter_composes_platform_spend(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # The production adapter delegates to lab.platform.spend.get_spent_micros —
    # no ledger is reimplemented in the policy engine.
    import lab.platform.spend as spend_mod

    seen: dict[str, object] = {}

    def fake_get_spent_micros(*, actor: str, tier: int, day: object = None) -> int:
        seen["actor"], seen["tier"] = actor, tier
        return 2_500_000  # $2.50

    monkeypatch.setattr(spend_mod, "get_spent_micros", fake_get_spent_micros)
    ledger = adr026_spend_ledger()
    assert ledger.spent_usd(actor="agent", tier=1) == pytest.approx(2.50)
    assert seen == {"actor": "agent", "tier": 1}


# --- domain allowlist (composes egress_policy dstdomain semantics) ----------- #


def test_domain_allowlist_allows_listed_denies_others() -> None:
    pol = action_policy(
        action_rules=(DomainAllowlistRule(allowed_domains=("api.github.com", ".pypi.org")),)
    )
    assert pol.check_action(Action.outbound("agent", "api.github.com")).allowed
    # Leading-dot entry matches subdomains (squid dstdomain semantics reused).
    assert pol.check_action(Action.outbound("agent", "files.pypi.org")).allowed
    assert pol.check_action(Action.outbound("agent", "pypi.org")).allowed
    denied = pol.check_action(Action.outbound("agent", "evil.example.com"))
    assert not denied.allowed
    assert "not on the allowlist" in denied.reason
    # A bare (non-dot) entry does NOT match a subdomain.
    assert not pol.check_action(Action.outbound("agent", "evil.github.com")).allowed


# --- time window ------------------------------------------------------------- #


def _at(hour: int, *, weekday_from: str = "2026-07-20") -> datetime:
    # 2026-07-20 is a Monday (weekday 0); adjust hour only.
    return datetime.fromisoformat(f"{weekday_from}T{hour:02d}:00:00").replace(tzinfo=UTC)


def test_time_window_allows_in_window_denies_outside() -> None:
    pol = action_policy(action_rules=(TimeWindowRule(start_hour=9, end_hour=17),))
    assert pol.check_action(Action(actor="a", at=_at(9))).allowed
    assert pol.check_action(Action(actor="a", at=_at(16))).allowed
    outside = pol.check_action(Action(actor="a", at=_at(17)))  # end is exclusive
    assert not outside.allowed
    assert "outside the allowed window" in outside.reason
    assert not pol.check_action(Action(actor="a", at=_at(3))).allowed


def test_time_window_wraps_past_midnight() -> None:
    pol = action_policy(action_rules=(TimeWindowRule(start_hour=22, end_hour=6),))
    assert pol.check_action(Action(actor="a", at=_at(23))).allowed
    assert pol.check_action(Action(actor="a", at=_at(2))).allowed
    assert not pol.check_action(Action(actor="a", at=_at(12))).allowed


def test_time_window_day_restriction() -> None:
    # Weekdays only (Mon-Fri = 0..4); 2026-07-20 is Monday, 2026-07-25 Saturday.
    pol = action_policy(
        action_rules=(TimeWindowRule(start_hour=0, end_hour=24, days=(0, 1, 2, 3, 4)),)
    )
    assert pol.check_action(Action(actor="a", at=_at(12))).allowed
    assert not pol.check_action(Action(actor="a", at=_at(12, weekday_from="2026-07-25"))).allowed


# --- scoping, composition, deny-wins ----------------------------------------- #


def test_action_rule_actor_scope() -> None:
    pol = action_policy(
        action_rules=(SpendCapRule(cap_usd=1.0, actors=("billing",)),),
        default_effect="allow",
    )
    # The rule only applies to actor "billing"; another actor is unmatched →
    # default_effect (allow) governs.
    assert pol.check_action(Action.spend("other", 100.0)).allowed
    assert not pol.check_action(Action.spend("billing", 100.0)).allowed


def test_deny_wins_across_mixed_action_rules() -> None:
    # In-window (time allows) but off-allowlist (domain denies) → deny wins.
    pol = action_policy(
        action_rules=(
            TimeWindowRule(start_hour=0, end_hour=24),
            DomainAllowlistRule(allowed_domains=("api.github.com",)),
        )
    )
    act = Action.outbound("agent", "evil.example.com", at=_at(12))
    verdict = pol.check_action(act)
    assert not verdict.allowed
    # In-window AND on-allowlist → allowed.
    ok = Action.outbound("agent", "api.github.com", at=_at(12))
    assert pol.check_action(ok).allowed


def test_action_policy_fails_closed_by_default() -> None:
    # action_policy() defaults to default_effect="deny": an action no rule
    # addresses is refused.
    pol = action_policy(action_rules=(DomainAllowlistRule(allowed_domains=("api.github.com",)),))
    # A spend action is not addressed by a domain rule → default deny.
    verdict = pol.check_action(Action.spend("agent", 0.01))
    assert not verdict.allowed
    assert "default policy" in verdict.reason


# --- reused verdict/receipt shape + assert_action_authorized ----------------- #


def test_assert_action_authorized_raises_policy_denied() -> None:
    pol = action_policy(action_rules=(SpendCapRule(cap_usd=1.0),))
    pol.assert_action_authorized(Action.spend("agent", 0.5))  # no raise
    with pytest.raises(PolicyDenied, match="per-action cap"):
        pol.assert_action_authorized(Action.spend("agent", 2.0))


def test_action_verdict_uses_the_shared_receipt_shape() -> None:
    pol = action_policy(action_rules=(SpendCapRule(cap_usd=1.0),))
    verdict = pol.check_action(Action.spend("agent", 2.0))
    d = verdict.as_dict()
    assert d["allowed"] is False
    assert d["reason"]
    assert "spend_cap" in str(d["rule"])  # the action rule names itself in the receipt


# --- serialization: the discriminated union round-trips through JSON --------- #


def test_action_rules_json_round_trip(tmp_path: Path) -> None:
    pol = Policy(
        default_effect="deny",
        action_rules=(
            SpendCapRule(cap_usd=5.0, scope="per_day", tier=1, priority=2),
            DomainAllowlistRule(allowed_domains=(".github.com",), reason="only GitHub"),
            TimeWindowRule(start_hour=9, end_hour=17, days=(0, 1, 2, 3, 4)),
        ),
    )
    path = tmp_path / "action_policy.json"
    path.write_text(pol.model_dump_json())
    loaded = load_policy(str(path))
    assert loaded == pol
    # The discriminator rebuilt the concrete rule types.
    assert isinstance(loaded.action_rules[0], SpendCapRule)
    assert isinstance(loaded.action_rules[1], DomainAllowlistRule)
    assert isinstance(loaded.action_rules[2], TimeWindowRule)


def test_default_policy_has_no_action_rules_and_allows() -> None:
    # Back-compat: an unconfigured policy has an empty action-rule set and its
    # open default lets any action through (the steer-path default posture).
    pol = Policy()
    assert pol.action_rules == ()
    assert pol.check_action(Action.spend("agent", 999.0)).allowed
