"""Per-EXP cloud-spend budget enforcement — ADR-050 §4.

A long-running EXP that includes cloud-tier actors has no
programmatic ceiling on spend by default. ADR-026 names cost as a gate
without specifying enforcement; this module provides the enforcement.

Typical use::

    budget = CloudBudget(sweep_id="EXP-060", max_dollars=10.0)
    # ... inside body / cell loop ...
    response, dollars = my_cloud_completion(prompt, model="claude-opus-4")
    budget.record(role="planner", dollars=dollars, model_id="claude-opus-4")

When the cumulative spend exceeds ``max_dollars``, ``record`` raises
:class:`BudgetExceededError` and the EXP's cell-loop is expected to
catch + record the budget-exceeded outcome as a distinct verdict
(NOT silently retry or downgrade).

Soft warning fires once at ``soft_warn_at`` fraction of the ceiling
(default 0.8) so the EXP can see "approaching cap" in its log /
labjobs feed before the hard stop.

Optional per-role sub-ceilings via ``by_role`` allow declaring "planner
gets $5, judge gets $3, executor gets $2 of the $10 budget" — useful
when one role is at risk of dominating spend (e.g. a long-context
judge against a many-short-call planner).
"""

from __future__ import annotations

import logging
import threading
from collections import Counter
from dataclasses import dataclass, field
from typing import Any

logger = logging.getLogger(__name__)


class BudgetExceededError(RuntimeError):
    """Raised when a ``CloudBudget.record`` call would push cumulative
    spend past ``max_dollars`` (or past a per-role sub-ceiling).

    Carries the role, attempted dollars, model_id, and the remaining
    headroom so callers can record the exact stop condition."""

    def __init__(
        self,
        *,
        role: str,
        attempted_dollars: float,
        model_id: str,
        remaining: float,
        sweep_id: str,
        reason: str,
    ) -> None:
        super().__init__(
            f"CloudBudget '{sweep_id}' would exceed: role={role!r} "
            f"model={model_id!r} attempted=${attempted_dollars:.4f} "
            f"remaining=${remaining:.4f} reason={reason}"
        )
        self.role = role
        self.attempted_dollars = attempted_dollars
        self.model_id = model_id
        self.remaining = remaining
        self.sweep_id = sweep_id
        self.reason = reason


@dataclass
class _RoleSpend:
    """Internal: per-role running total + per-model counter."""

    total_dollars: float = 0.0
    n_calls: int = 0
    by_model: Counter[str] = field(default_factory=Counter)


@dataclass
class CloudBudget:
    """Per-sweep cumulative cloud-spend tracker with hard + soft caps.

    Thread-safe: a single ``CloudBudget`` instance may be shared across
    threads (the typical EXP runs ``ThreadPoolExecutor`` over cells, and
    each cell calls ``record`` from its worker thread).

    Attributes:
        sweep_id: identifier for the EXP / dispatch this budget guards
            (e.g. ``"EXP-060"``). Surfaced in :class:`BudgetExceededError`.
        max_dollars: hard ceiling on cumulative spend across all roles.
        soft_warn_at: fraction of ``max_dollars`` at which to log a
            single soft warning. Default 0.8 (80%).
        by_role: optional dict ``{role: max_dollars_for_role}`` declaring
            per-role sub-ceilings. Sum of sub-ceilings may exceed
            ``max_dollars`` — the global cap still binds.
    """

    sweep_id: str
    max_dollars: float
    soft_warn_at: float = 0.8
    by_role: dict[str, float] = field(default_factory=dict)

    _spend: dict[str, _RoleSpend] = field(default_factory=dict, repr=False, compare=False)
    _total: float = field(default=0.0, repr=False, compare=False)
    _soft_fired: bool = field(default=False, repr=False, compare=False)
    _lock: threading.Lock = field(default_factory=threading.Lock, repr=False, compare=False)

    def __post_init__(self) -> None:
        if self.max_dollars < 0:
            raise ValueError(f"max_dollars must be >= 0, got {self.max_dollars}")
        if not 0 < self.soft_warn_at <= 1.0:
            raise ValueError(f"soft_warn_at must be in (0, 1], got {self.soft_warn_at}")
        for role, cap in self.by_role.items():
            if cap < 0:
                raise ValueError(f"by_role[{role!r}] must be >= 0, got {cap}")

    def record(self, *, role: str, dollars: float, model_id: str) -> None:
        """Charge ``dollars`` against ``role``. Atomic — either the
        charge lands or :class:`BudgetExceededError` is raised and no
        state mutates.

        ``dollars`` must be non-negative. A zero charge is a no-op (no
        spend recorded, no warning fired) and never raises — useful for
        "test what role would charge before actually calling" patterns.
        """
        if dollars < 0:
            raise ValueError(f"dollars must be >= 0, got {dollars}")
        if dollars == 0.0:
            return

        with self._lock:
            spend = self._spend.setdefault(role, _RoleSpend())
            # Check role sub-ceiling first (cheaper to fail on the
            # tighter constraint; preserves the global remaining as
            # accurate in the error message).
            role_cap = self.by_role.get(role)
            if role_cap is not None and spend.total_dollars + dollars > role_cap:
                raise BudgetExceededError(
                    role=role,
                    attempted_dollars=dollars,
                    model_id=model_id,
                    remaining=max(0.0, role_cap - spend.total_dollars),
                    sweep_id=self.sweep_id,
                    reason=f"role sub-ceiling ${role_cap:.4f}",
                )
            # Then the global ceiling.
            if self._total + dollars > self.max_dollars:
                raise BudgetExceededError(
                    role=role,
                    attempted_dollars=dollars,
                    model_id=model_id,
                    remaining=max(0.0, self.max_dollars - self._total),
                    sweep_id=self.sweep_id,
                    reason=f"global ceiling ${self.max_dollars:.4f}",
                )
            # Both caps passed — commit.
            spend.total_dollars += dollars
            spend.n_calls += 1
            spend.by_model[model_id] += 1
            self._total += dollars

            # Soft-warn at the threshold, exactly once per budget instance.
            if not self._soft_fired and self._total >= self.soft_warn_at * self.max_dollars:
                self._soft_fired = True
                logger.warning(
                    "CloudBudget %r at %.0f%% of cap ($%.4f / $%.4f) after role=%r model=%r",
                    self.sweep_id,
                    100 * self._total / max(1e-12, self.max_dollars),
                    self._total,
                    self.max_dollars,
                    role,
                    model_id,
                )

    def remaining(self) -> float:
        """Dollars still available against the global cap (>= 0)."""
        with self._lock:
            return max(0.0, self.max_dollars - self._total)

    def total_spent(self) -> float:
        """Cumulative dollars charged across all roles."""
        with self._lock:
            return self._total

    def fraction_spent(self) -> float:
        """``total_spent / max_dollars``, clamped to [0, 1]."""
        with self._lock:
            if self.max_dollars <= 0:
                return 1.0
            return min(1.0, self._total / self.max_dollars)

    def by_role_summary(self) -> dict[str, dict[str, Any]]:
        """Per-role breakdown: total dollars, n_calls, by-model counter.

        Returned dict is a copy; safe to mutate without affecting the
        live budget state.
        """
        with self._lock:
            return {
                role: {
                    "total_dollars": spend.total_dollars,
                    "n_calls": spend.n_calls,
                    "by_model": dict(spend.by_model),
                }
                for role, spend in self._spend.items()
            }

    def snapshot(self) -> dict[str, Any]:
        """One-call summary suitable for stamping into ExpRun cell records
        or labjobs progress messages.

        Returns a flat dict so it can be JSON-serialized into a trace."""
        with self._lock:
            return {
                "sweep_id": self.sweep_id,
                "max_dollars": self.max_dollars,
                "total_spent": self._total,
                "remaining": max(0.0, self.max_dollars - self._total),
                "fraction_spent": (
                    1.0 if self.max_dollars <= 0 else min(1.0, self._total / self.max_dollars)
                ),
                "by_role": {
                    role: {
                        "total_dollars": spend.total_dollars,
                        "n_calls": spend.n_calls,
                        "by_model": dict(spend.by_model),
                    }
                    for role, spend in self._spend.items()
                },
            }


__all__ = ["BudgetExceededError", "CloudBudget"]
