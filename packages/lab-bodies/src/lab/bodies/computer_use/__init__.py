"""lab.bodies.computer_use — sandboxed action-plan body + executor adapter.

The body (:mod:`lab.bodies.computer_use.computer_use`) emits an action plan
without executing it. The executor (:mod:`lab.bodies.computer_use.executor`)
dispatches that plan inside a podman + gVisor :class:`lab.agent.sandbox.Sandbox`
under the ADR-013 / ADR-027 / ADR-032 guard layer.
"""

from lab.bodies.computer_use.computer_use import computer_use_tools, plan
from lab.bodies.computer_use.executor import (
    Action,
    ActionKind,
    ComputerUsePlan,
    ExecStatus,
    ExecutionResult,
    ExecutorConfig,
    execute_plan,
)
from lab.bodies.computer_use.tools import (
    _propose_action_impl,
    _validate_action_impl,
    propose_action,
    validate_action,
)

__all__ = [
    "Action",
    "ActionKind",
    "ComputerUsePlan",
    "ExecStatus",
    "ExecutionResult",
    "ExecutorConfig",
    "_propose_action_impl",
    "_validate_action_impl",
    "computer_use_tools",
    "execute_plan",
    "plan",
    "propose_action",
    "validate_action",
]
