"""lab.bodies.plan_then_execute — separated planner + executor.

LLMCompiler-shape (Kim et al. ICML 2024 arXiv:2312.04511): a planner
LAR emits a typed DAG of steps; an executor LAR runs each step (with
parallelism within a layer when possible) and yields the final answer.

Distinct from `supervisor` (which fans-out to specialist callables)
and from `chain_of_verification` (which is plan→answer→verify→revise).
Plan-then-execute separates the planning model from the execution
model — a natural fit for ADR-026: planner can be tier-1 cloud,
executor tier-0 local.

Tier per ADR-026: planner_model + executor_model are independent.
Actor names: ``plan_then_execute_planner``, ``plan_then_execute_executor``.
"""

from lab.bodies.plan_then_execute.body import (
    PlanStep,
    PlanThenExecuteResult,
    plan_then_execute,
)

__all__ = ["PlanStep", "PlanThenExecuteResult", "plan_then_execute"]
