"""Unit tests for lab.platform.budget — ADR-050 §4."""

from __future__ import annotations

import threading

import pytest

from lab.platform.budget import BudgetExceededError, CloudBudget


def test_zero_charge_is_noop() -> None:
    b = CloudBudget(sweep_id="EXP-test", max_dollars=10.0)
    b.record(role="planner", dollars=0.0, model_id="claude-opus-4")
    assert b.total_spent() == 0.0
    assert b.remaining() == 10.0
    assert b.by_role_summary() == {}


def test_simple_record_under_cap() -> None:
    b = CloudBudget(sweep_id="EXP-test", max_dollars=10.0)
    b.record(role="planner", dollars=1.5, model_id="claude-opus-4")
    b.record(role="judge", dollars=0.5, model_id="claude-haiku-4")
    assert b.total_spent() == 2.0
    assert b.remaining() == 8.0
    summary = b.by_role_summary()
    assert summary["planner"]["total_dollars"] == 1.5
    assert summary["planner"]["n_calls"] == 1
    assert summary["judge"]["by_model"] == {"claude-haiku-4": 1}


def test_global_cap_raises() -> None:
    b = CloudBudget(sweep_id="EXP-test", max_dollars=5.0)
    b.record(role="planner", dollars=4.0, model_id="claude-opus-4")
    with pytest.raises(BudgetExceededError) as exc:
        b.record(role="planner", dollars=2.0, model_id="claude-opus-4")
    err = exc.value
    assert err.role == "planner"
    assert err.attempted_dollars == 2.0
    assert err.remaining == 1.0
    assert "global ceiling" in err.reason
    # State unchanged after the raise.
    assert b.total_spent() == 4.0


def test_role_sub_ceiling_raises_before_global() -> None:
    b = CloudBudget(
        sweep_id="EXP-test",
        max_dollars=100.0,
        by_role={"planner": 2.0},
    )
    b.record(role="planner", dollars=1.5, model_id="m")
    with pytest.raises(BudgetExceededError) as exc:
        b.record(role="planner", dollars=1.0, model_id="m")
    assert "role sub-ceiling" in exc.value.reason
    # Global cap is far away — sub-ceiling is the binding constraint.
    assert b.total_spent() == 1.5


def test_role_sub_ceiling_does_not_block_other_roles() -> None:
    b = CloudBudget(
        sweep_id="EXP-test",
        max_dollars=10.0,
        by_role={"planner": 2.0},
    )
    b.record(role="planner", dollars=2.0, model_id="m")
    # Judge is uncapped (no sub-ceiling) — only global applies.
    b.record(role="judge", dollars=7.0, model_id="m")
    assert b.total_spent() == 9.0
    assert b.remaining() == 1.0


def test_soft_warn_fires_once(caplog: pytest.LogCaptureFixture) -> None:
    b = CloudBudget(sweep_id="EXP-test", max_dollars=10.0, soft_warn_at=0.5)
    caplog.clear()
    with caplog.at_level("WARNING", logger="lab.platform.budget"):
        b.record(role="r", dollars=4.0, model_id="m")
        b.record(role="r", dollars=2.0, model_id="m")  # crosses 50%
        b.record(role="r", dollars=1.0, model_id="m")  # already warned
    warnings = [r for r in caplog.records if r.levelname == "WARNING"]
    assert len(warnings) == 1
    assert "at 70%" in warnings[0].message or "%" in warnings[0].message


def test_snapshot_shape() -> None:
    b = CloudBudget(sweep_id="EXP-060", max_dollars=10.0)
    b.record(role="planner", dollars=1.0, model_id="claude-opus-4")
    snap = b.snapshot()
    assert snap["sweep_id"] == "EXP-060"
    assert snap["max_dollars"] == 10.0
    assert snap["total_spent"] == 1.0
    assert snap["remaining"] == 9.0
    assert snap["fraction_spent"] == pytest.approx(0.1)
    assert snap["by_role"]["planner"]["total_dollars"] == 1.0  # type: ignore[index]


def test_negative_dollars_raises() -> None:
    b = CloudBudget(sweep_id="t", max_dollars=10.0)
    with pytest.raises(ValueError, match="dollars must be >= 0"):
        b.record(role="r", dollars=-0.01, model_id="m")


def test_negative_max_dollars_raises() -> None:
    with pytest.raises(ValueError, match="max_dollars must be >= 0"):
        CloudBudget(sweep_id="t", max_dollars=-1.0)


def test_soft_warn_at_out_of_range() -> None:
    with pytest.raises(ValueError, match="soft_warn_at must be in"):
        CloudBudget(sweep_id="t", max_dollars=10.0, soft_warn_at=0.0)
    with pytest.raises(ValueError, match="soft_warn_at must be in"):
        CloudBudget(sweep_id="t", max_dollars=10.0, soft_warn_at=1.5)


def test_negative_role_cap_raises() -> None:
    with pytest.raises(ValueError, match="must be >= 0"):
        CloudBudget(sweep_id="t", max_dollars=10.0, by_role={"r": -1.0})


def test_thread_safe_concurrent_records() -> None:
    """100 threads each charging $0.05 against a $10 cap should land at
    exactly $5.00 (or hit the cap and raise). Verifies the lock holds."""
    b = CloudBudget(sweep_id="t", max_dollars=10.0)
    errors: list[Exception] = []

    def worker() -> None:
        try:
            b.record(role="r", dollars=0.05, model_id="m")
        except Exception as e:
            errors.append(e)

    threads = [threading.Thread(target=worker) for _ in range(100)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    # All 100 should land (5.0 << 10.0 cap).
    assert errors == []
    assert b.total_spent() == pytest.approx(5.0, abs=1e-9)
    summary = b.by_role_summary()
    assert summary["r"]["n_calls"] == 100


def test_thread_safe_at_the_edge() -> None:
    """200 threads each charging $0.05 against a $5 cap: exactly 100
    should succeed; 100 should raise. Verifies atomicity at the
    boundary."""
    b = CloudBudget(sweep_id="t", max_dollars=5.0)
    n_ok = 0
    n_raised = 0
    lock = threading.Lock()

    def worker() -> None:
        nonlocal n_ok, n_raised
        try:
            b.record(role="r", dollars=0.05, model_id="m")
            with lock:
                n_ok += 1
        except BudgetExceededError:
            with lock:
                n_raised += 1

    threads = [threading.Thread(target=worker) for _ in range(200)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert n_ok == 100
    assert n_raised == 100
    assert b.total_spent() == pytest.approx(5.0, abs=1e-9)
