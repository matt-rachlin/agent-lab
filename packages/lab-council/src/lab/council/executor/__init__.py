"""External-executor contract + adapters (R39-R43, design §10).

An *executor* runs a self-contained task in an isolated workspace under a
hard security posture (workdir jail, scoped secrets, no messaging, no
un-granted network) and streams ``executor.*`` events onto the council bus.
v1 ships exactly one adapter: :class:`~lab.council.executor.claude_code.ClaudeCodeExecutor`,
a headless Claude Code instance behind an Ollama-served model.

Public surface is imported lazily (the package ``__init__`` stays light);
import the submodules directly for the concrete classes.
"""

from __future__ import annotations

from lab.council.executor.contract import (
    Artifact,
    CapabilityManifest,
    Constraints,
    Executor,
    ExecutorStatus,
    Result,
)

__all__ = [
    "Artifact",
    "CapabilityManifest",
    "Constraints",
    "Executor",
    "ExecutorStatus",
    "Result",
]
