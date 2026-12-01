"""Unit tests for lab.platform.composition.escalate_on_uncertainty — ADR-050 §1."""

from __future__ import annotations

import pytest

from lab.platform.budget import BudgetExceededError, CloudBudget
from lab.platform.composition import EscalationResult, escalate_on_uncertainty


def test_local_only_when_gate_false() -> None:
    def local(x: int) -> dict[str, int]:
        return {"value": x, "tier": 1}

    def cloud(x: int) -> dict[str, int]:  # pragma: no cover — must not run
        raise AssertionError("cloud should not be called when gate is False")

    wrapped = escalate_on_uncertainty(
        local=local,
        cloud=cloud,
        gate=lambda _r: False,
    )
    out = wrapped(42)
    assert isinstance(out, EscalationResult)
    assert out.escalated is False
    assert out.final_result == {"value": 42, "tier": 1}
    assert out.local_result == {"value": 42, "tier": 1}
    assert out.cloud_result is None
    assert out.gate_reason is None


def test_cloud_runs_when_gate_true() -> None:
    def local(x: int) -> dict[str, int]:
        return {"value": x, "tier": 1, "confidence": 30}

    def cloud(x: int) -> dict[str, int]:
        return {"value": x * 10, "tier": 2, "confidence": 90}

    def gate(r: dict[str, int]) -> bool:
        return r["confidence"] < 50

    wrapped = escalate_on_uncertainty(local=local, cloud=cloud, gate=gate)
    out = wrapped(7)
    assert out.escalated is True
    assert out.local_result == {"value": 7, "tier": 1, "confidence": 30}
    assert out.cloud_result == {"value": 70, "tier": 2, "confidence": 90}
    assert out.final_result == {"value": 70, "tier": 2, "confidence": 90}


def test_gate_with_reason() -> None:
    def local(x: int) -> int:
        return x

    def cloud(x: int) -> int:
        return x * 100

    def gate(r: int) -> tuple[bool, str]:
        return (r < 5, f"local returned {r}, below threshold 5")

    wrapped = escalate_on_uncertainty(local=local, cloud=cloud, gate=gate)

    out = wrapped(3)
    assert out.escalated is True
    assert out.gate_reason == "local returned 3, below threshold 5"

    out = wrapped(7)
    assert out.escalated is False
    assert out.gate_reason == "local returned 7, below threshold 5"


def test_budget_charged_on_escalation() -> None:
    budget = CloudBudget(sweep_id="test", max_dollars=10.0)

    def local(x: int) -> int:
        return x

    def cloud(x: int) -> dict[str, float]:
        return {"value": x * 100, "cost_usd": 0.42}

    wrapped = escalate_on_uncertainty(
        local=local,
        cloud=cloud,
        gate=lambda _r: True,
        cloud_role="planner",
        cloud_model_id="claude-opus-4",
        cloud_dollars_fn=lambda r: r["cost_usd"],  # type: ignore[index]
        budget=budget,
    )
    out = wrapped(7)
    assert out.escalated is True
    assert out.cloud_dollars == 0.42
    assert budget.total_spent() == 0.42
    snap = budget.snapshot()
    assert snap["by_role"]["planner"]["total_dollars"] == 0.42  # type: ignore[index]
    assert snap["by_role"]["planner"]["n_calls"] == 1  # type: ignore[index]
    assert snap["by_role"]["planner"]["by_model"] == {"claude-opus-4": 1}  # type: ignore[index]


def test_budget_not_charged_when_no_escalation() -> None:
    budget = CloudBudget(sweep_id="test", max_dollars=10.0)

    wrapped = escalate_on_uncertainty(
        local=lambda x: x,
        cloud=lambda x: {"value": x, "cost_usd": 100.0},
        gate=lambda _r: False,
        cloud_role="planner",
        cloud_model_id="claude-opus-4",
        cloud_dollars_fn=lambda r: r["cost_usd"],  # type: ignore[index]
        budget=budget,
    )
    out = wrapped(7)
    assert out.escalated is False
    assert out.cloud_dollars == 0.0
    assert budget.total_spent() == 0.0


def test_budget_exceeded_propagates() -> None:
    budget = CloudBudget(sweep_id="test", max_dollars=1.0)

    wrapped = escalate_on_uncertainty(
        local=lambda x: x,
        cloud=lambda x: {"value": x, "cost_usd": 2.5},
        gate=lambda _r: True,
        cloud_role="planner",
        cloud_model_id="claude-opus-4",
        cloud_dollars_fn=lambda r: r["cost_usd"],  # type: ignore[index]
        budget=budget,
    )
    # Cloud call DOES happen (the body already executed), but the
    # subsequent budget.record raises. Per the docstring, the EXP loop
    # must handle the exception as a stop condition.
    with pytest.raises(BudgetExceededError) as exc:
        wrapped(7)
    assert exc.value.role == "planner"
    assert exc.value.attempted_dollars == 2.5


def test_budget_requires_dollars_fn_and_model_id() -> None:
    budget = CloudBudget(sweep_id="t", max_dollars=10.0)

    with pytest.raises(ValueError, match="cloud_dollars_fn"):
        escalate_on_uncertainty(
            local=lambda x: x,
            cloud=lambda x: x,
            gate=lambda _r: True,
            budget=budget,
            # missing cloud_dollars_fn + cloud_model_id
        )
    with pytest.raises(ValueError, match="cloud_dollars_fn"):
        escalate_on_uncertainty(
            local=lambda x: x,
            cloud=lambda x: x,
            gate=lambda _r: True,
            budget=budget,
            cloud_dollars_fn=lambda r: 0.0,
            cloud_model_id="",  # empty model id
        )


def test_kwargs_forwarded_to_both_bodies() -> None:
    received_local: list[dict] = []
    received_cloud: list[dict] = []

    def local(*args: object, **kwargs: object) -> str:
        received_local.append({"args": args, "kwargs": kwargs})
        return "local-result"

    def cloud(*args: object, **kwargs: object) -> str:
        received_cloud.append({"args": args, "kwargs": kwargs})
        return "cloud-result"

    wrapped = escalate_on_uncertainty(local=local, cloud=cloud, gate=lambda _r: True)
    wrapped("a", "b", flag=True, n=3)
    assert received_local == [{"args": ("a", "b"), "kwargs": {"flag": True, "n": 3}}]
    assert received_cloud == [{"args": ("a", "b"), "kwargs": {"flag": True, "n": 3}}]


def test_composes_recursively() -> None:
    """An ``EscalationResult.final_result`` is itself an AgentResult-shaped
    handle. Wrapping an escalator in another escalator should work."""
    inner_local = lambda x: {"tier": 1, "val": x}  # noqa: E731
    inner_cloud = lambda x: {"tier": 2, "val": x * 10}  # noqa: E731
    inner = escalate_on_uncertainty(
        local=inner_local,
        cloud=inner_cloud,
        gate=lambda r: r["val"] < 5,
    )

    def outer_local(x: int) -> EscalationResult:
        return inner(x)

    def outer_cloud(x: int) -> dict[str, int]:
        return {"tier": 3, "val": x * 1000}

    outer = escalate_on_uncertainty(
        local=outer_local,
        cloud=outer_cloud,
        # Escalate to tier-3 cloud only if the inner already escalated
        # (i.e. the inner local was insufficient).
        gate=lambda r: r.escalated,  # type: ignore[union-attr]
    )

    # x=2: inner local fails (val<5), inner escalates to inner_cloud
    # (val=20). outer sees inner.escalated=True, escalates to outer_cloud.
    out = outer(2)
    assert isinstance(out, EscalationResult)
    assert out.escalated is True
    assert out.final_result == {"tier": 3, "val": 2000}

    # x=7: inner local succeeds (val>=5), inner does NOT escalate. outer
    # sees inner.escalated=False, does NOT escalate.
    out = outer(7)
    assert out.escalated is False
    inner_result = out.final_result
    assert isinstance(inner_result, EscalationResult)
    assert inner_result.escalated is False
    assert inner_result.final_result == {"tier": 1, "val": 7}
