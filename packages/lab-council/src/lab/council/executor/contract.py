"""External-executor contract (R39, design §10).

The contract is the stable seam between council and any executor adapter:

* :class:`CapabilityManifest` — what an adapter accepts, the tools it wields,
  the secret *names* it declares, and whether it needs network. Advertised by
  :meth:`Executor.manifest`; council uses it to validate a request's
  :class:`Constraints` before spawning anything.
* :class:`Constraints` — the *grant*: the workspace jail, the subset of
  declared secrets actually injected, whether network egress is allowed, the
  (always-on in v1) no-messaging posture, a wall-clock timeout, and the
  registry card to run behind.
* :class:`Result` — the durable outcome: run id, status, collected artifacts
  (path + sha256 + size), transcript path, token usage, and a reason.

Enforcement of the constraints is *preventive* (design amendment 1): the
Claude Code adapter builds a kernel-level sandbox (bwrap) + a scoped settings
profile *around* the spawn rather than watching for violations and killing.
The adapter still detects blocked actions in the stream and records them.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

# The executor_runs lifecycle (design amendment 3). ``pending`` is written
# BEFORE spawn; the finalizer transitions it exactly once. A SIGKILLed run
# left ``running`` past its timeout is reaped to ``timeout``.
ExecutorStatus = Literal[
    "pending",
    "running",
    "completed",
    "failed",
    "violation",
    "timeout",
]


class CapabilityManifest(BaseModel):
    """What an executor adapter can do (R39).

    ``declared_secrets`` are *names only* — values are scoped in at invoke
    time via :class:`Constraints.allowed_secrets` (never inlined, R40).
    """

    model_config = ConfigDict(extra="forbid")

    adapter: str
    accepts: list[str] = Field(default_factory=list)
    tools: list[str] = Field(default_factory=list)
    declared_secrets: list[str] = Field(default_factory=list)
    needs_network: bool = False


class Constraints(BaseModel):
    """The security grant council hands an adapter (R40, design §10).

    ``no_messaging`` is **always True in v1** (NG7): the validator rejects a
    ``False`` value outright — there is no supported path to a council-launched
    executor with a messaging surface.
    """

    model_config = ConfigDict(extra="forbid")

    workspace: Path
    allowed_secrets: list[str] = Field(default_factory=list)
    allow_network: bool = False
    no_messaging: bool = True
    timeout_s: int = 1800
    model_card: str

    @model_validator(mode="after")
    def _check(self) -> Constraints:
        if not self.no_messaging:
            raise ValueError(
                "no_messaging must be True (v1 never wires a messaging surface "
                "for a council-launched executor, NG7)"
            )
        if self.timeout_s <= 0:
            raise ValueError(f"timeout_s must be positive, got {self.timeout_s}")
        return self


class Artifact(BaseModel):
    """A file created/modified by the run, with content hash + size (R42)."""

    model_config = ConfigDict(extra="forbid")

    path: str  # relative to the workspace root
    sha256: str
    bytes: int


class Result(BaseModel):
    """The durable outcome of an :meth:`Executor.invoke` (R39, R42)."""

    model_config = ConfigDict(extra="forbid")

    run_id: str
    ok: bool
    status: ExecutorStatus
    artifacts: list[Artifact] = Field(default_factory=list)
    transcript_path: str | None = None
    usage: dict[str, Any] = Field(default_factory=dict)
    events_emitted: int = 0
    reason: str | None = None


class Executor(ABC):
    """The adapter contract (R39). An adapter advertises a manifest and runs
    a task under the given constraints, streaming ``executor.*`` onto the bus
    and returning a durable :class:`Result`."""

    @abstractmethod
    def manifest(self) -> CapabilityManifest:
        """Describe what this adapter accepts and needs."""
        raise NotImplementedError

    @abstractmethod
    def invoke(self, task: str, constraints: Constraints) -> Result:
        """Run ``task`` under ``constraints``; stream events; return a Result."""
        raise NotImplementedError
