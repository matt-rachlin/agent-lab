"""τ²-bench adapter (Stage-1 D4 / task #16).

Turns Sierra/Salesforce τ²-bench domain task files into lab ``Task`` rows
so the suite is *registerable* and *referenceable* from a sweep config the
same way ``bfcl-v3-ast`` is (see ``lab.eval.external.bfcl``).

Scope of THIS adapter (honest boundary):

  * **Loading / registration — wired.** ``load_tau2_tasks`` reads the
    vendored domain ``tasks.json`` files and produces ``LabTask`` rows
    under the suite name :data:`SUITE_NAME`. ``lab data add-benchmark
    tau2-bench`` registers them into ``lab.tasks`` (DB), after which a
    sweep ``tasks.suite: tau2-bench`` resolves via ``get_tasks`` exactly
    like BFCL.

  * **Execution / scoring — NOT wired here (blocked on a runner lane).**
    τ²-bench is a *dual-control* multi-turn benchmark: each task needs a
    user-simulator counterpart-LLM, a stateful domain DB + tool set, and
    an action/DB/NL-assertion reward function. The sweep runner only has
    three dispatch lanes today (``bfcl`` / ``agent`` / ``single_turn``);
    none simulate the τ² user or grade τ² reward. Wiring that lane is a
    runner concern and is deliberately out of scope here. Each task row
    therefore carries a ``rubric.type == "custom"`` with the full τ²
    bookkeeping (domain, user scenario, evaluation criteria) preserved so
    a future ``_execute_tau2_cell`` lane has everything it needs.

Vendor data
-----------
Expected on m-box at ``/data/lab/vendor/tau2-bench`` (present as of
2026-06). Override the root with ``LAB_TAU2_DATA_DIR``. If the vendor
tree is absent, :func:`domain_tasks_path` raises ``FileNotFoundError``
naming the missing path and the fetch command::

    git clone https://github.com/sierra-research/tau2-bench \\
        /data/lab/vendor/tau2-bench

Upstream source: https://github.com/sierra-research/tau2-bench
License: MIT (benchmark code and data at the pinned revision below).
"""

from __future__ import annotations

import json
import math
import os
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from lab.core.settings import get_settings
from lab.eval.framework import EvalResult
from lab.tasks.registry import Task as LabTask
from lab.tasks.registry import TaskRubric

SUITE_NAME = "tau2-bench"
SOURCE_URL = "https://github.com/sierra-research/tau2-bench"
UPSTREAM_REVISION = "5ebebbe827b455b3ed04fcb9294235c6ef4e5fd6"
LICENSE = "MIT"
LICENSE_GATED = False


@dataclass(frozen=True)
class Tau2CellResult:
    """Lab-owned projection of one upstream ``SimulationRun`` reward."""

    task_id: str
    reward: float
    trial: int | None
    termination_reason: str | None
    reward_basis: tuple[str, ...]
    reward_breakdown: dict[str, float]

    @classmethod
    def from_upstream(cls, raw: Mapping[str, Any]) -> Tau2CellResult:
        """Validate the stable reward fields from a τ² simulation result."""
        task_id = str(raw.get("task_id", ""))
        if not task_id:
            raise ValueError("τ² result is missing task_id")

        reward_info = raw.get("reward_info")
        if not isinstance(reward_info, Mapping):
            raise ValueError(f"τ² result {task_id!r} is missing reward_info")
        reward_raw = reward_info.get("reward")
        if isinstance(reward_raw, bool) or not isinstance(reward_raw, (int, float)):
            raise ValueError(f"τ² result {task_id!r} has a non-numeric reward")
        reward = float(reward_raw)
        if not math.isfinite(reward):
            raise ValueError(f"τ² result {task_id!r} has a non-finite reward")

        trial_raw = raw.get("trial")
        if trial_raw is not None and (
            isinstance(trial_raw, bool) or not isinstance(trial_raw, int)
        ):
            raise ValueError(f"τ² result {task_id!r} has an invalid trial")

        termination_raw = raw.get("termination_reason")
        if termination_raw is not None and not isinstance(termination_raw, str):
            raise ValueError(f"τ² result {task_id!r} has an invalid termination_reason")

        basis_raw = reward_info.get("reward_basis") or []
        if not isinstance(basis_raw, list):
            raise ValueError(f"τ² result {task_id!r} has an invalid reward_basis")

        breakdown_raw = reward_info.get("reward_breakdown") or {}
        if not isinstance(breakdown_raw, Mapping):
            raise ValueError(f"τ² result {task_id!r} has an invalid reward_breakdown")
        breakdown: dict[str, float] = {}
        for key, value in breakdown_raw.items():
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                raise ValueError(f"τ² reward component {key!r} is non-numeric")
            breakdown[str(key)] = float(value)

        return cls(
            task_id=task_id,
            reward=reward,
            trial=trial_raw,
            termination_reason=termination_raw,
            reward_basis=tuple(str(item) for item in basis_raw),
            reward_breakdown=breakdown,
        )

    def to_eval_result(self) -> EvalResult:
        """Map the official τ² reward onto the lab scalar result shape."""
        passed = math.isclose(self.reward, 1.0, abs_tol=1e-6)
        return EvalResult.scored(
            self.reward,
            passed=passed,
            reasoning=f"τ² reward for task {self.task_id}: {self.reward:g}",
            tau2_task_id=self.task_id,
            trial=self.trial,
            termination_reason=self.termination_reason,
            reward_basis=list(self.reward_basis),
            reward_breakdown=dict(self.reward_breakdown),
        )


def tau2_result_to_eval_result(raw: Mapping[str, Any]) -> EvalResult:
    """Parse one upstream simulation result into a lab ``EvalResult``."""
    return Tau2CellResult.from_upstream(raw).to_eval_result()


def _default_vendor_root() -> Path:
    return get_settings().data_home / "vendor" / "tau2-bench"


def _fetch_hint() -> str:
    return f"git clone https://github.com/sierra-research/tau2-bench {_default_vendor_root()}"


def __getattr__(name: str) -> object:
    # Back-compat lazy module attributes (2026-06-15 audit P3.1).
    if name == "_DEFAULT_VENDOR_ROOT":
        return _default_vendor_root()
    if name == "FETCH_HINT":
        return _fetch_hint()
    raise AttributeError(name)


#: τ² domains that ship a ``tasks.json`` (insertion order = registration order).
DEFAULT_DOMAINS: tuple[str, ...] = ("airline", "retail", "telecom")


def dataset_root() -> Path:
    """Where the vendored τ²-bench tree lives. Overridable via env."""
    override = os.environ.get("LAB_TAU2_DATA_DIR")
    if override:
        return Path(override).expanduser()
    return _default_vendor_root()


def domain_tasks_path(domain: str, *, root: Path | None = None) -> Path:
    """Resolve the ``tasks.json`` for one domain, asserting it exists.

    Raises ``FileNotFoundError`` (naming the path + fetch command) when the
    vendor tree is missing — callers turn this into an operator-facing
    "needs vendor data at X" message rather than fabricating tasks.
    """
    root = root or dataset_root()
    path = root / "data" / "tau2" / "domains" / domain / "tasks.json"
    if not path.exists():
        raise FileNotFoundError(
            f"τ²-bench domain {domain!r} tasks not found at {path}. "
            f"Vendor the dataset first: {_fetch_hint()}"
        )
    return path


def available_domains(*, root: Path | None = None) -> list[str]:
    """List domains that actually have a ``tasks.json`` on disk (may be empty)."""
    root = root or dataset_root()
    domains_dir = root / "data" / "tau2" / "domains"
    if not domains_dir.is_dir():
        return []
    found: list[str] = []
    for child in sorted(domains_dir.iterdir()):
        if (child / "tasks.json").exists():
            found.append(child.name)
    return found


def _user_scenario_text(task: dict[str, Any]) -> str:
    """Flatten the τ² ``user_scenario`` block into the agent-visible prompt.

    τ² hides the scenario behind a user-simulator at run time; for the lab
    Task ``input`` we render the human-readable scenario so the row is
    inspectable and a future runner lane can re-derive the simulator seed.
    """
    scenario = task.get("user_scenario") or {}
    instr = scenario.get("instructions") or {}
    parts: list[str] = []
    for key in ("domain", "reason_for_call", "known_info", "task_instructions"):
        val = instr.get(key)
        if isinstance(val, str) and val.strip():
            parts.append(f"{key}: {val.strip()}")
    desc = (task.get("description") or {}).get("purpose")
    if isinstance(desc, str) and desc.strip():
        parts.insert(0, f"purpose: {desc.strip()}")
    return "\n\n".join(parts) if parts else json.dumps(task.get("user_scenario") or {})


def _tau2_system_prompt(domain: str) -> str:
    return (
        f"You are a customer-service agent for the {domain} domain. Help the "
        "user accomplish their request using only the provided domain tools "
        "and policies. Follow policy strictly; refuse out-of-policy requests."
    )


def tau2_task_to_lab_task(task: dict[str, Any], *, domain: str) -> LabTask:
    """Build one lab ``Task`` row from a τ² task dict.

    The rubric is ``type="custom"`` (TaskRubric allows extra keys) carrying
    the τ² bookkeeping a future execution lane needs: ``tau2_domain``,
    ``tau2_id``, the raw ``user_scenario``, ``evaluation_criteria`` and
    ``initial_state``. Nothing here grades — that's the deferred lane.
    """
    tid = str(task.get("id", ""))
    slug = f"{domain}-{tid}".replace("/", "-").replace(":", "-")
    rubric_obj = TaskRubric.model_validate(
        {
            "type": "custom",
            "tau2_domain": domain,
            "tau2_id": tid,
            "user_scenario": task.get("user_scenario"),
            "evaluation_criteria": task.get("evaluation_criteria"),
            "initial_state": task.get("initial_state"),
        }
    )
    return LabTask(
        suite=SUITE_NAME,
        slug=slug,
        category=domain,
        external_id=f"{domain}/{tid}",
        description=f"τ²-bench {domain} task {tid}",
        input=_user_scenario_text(task),
        system=_tau2_system_prompt(domain),
        # Multi-turn dual-control: signalled here so the row is honest about
        # its shape, even though no runner lane consumes it yet.
        max_turns=40,
        tool_budget=60,
        rubric=rubric_obj,
    )


def load_tau2_tasks(
    domains: Iterable[str] = DEFAULT_DOMAINS,
    *,
    limit_per_domain: int | None = None,
    root: Path | None = None,
) -> list[LabTask]:
    """Load τ² tasks from the vendored tree and return them as lab Tasks.

    Args:
        domains: which domains to load (default: airline/retail/telecom).
        limit_per_domain: optional cap (first N by file order).
        root: dataset root override (testing).

    Raises:
        FileNotFoundError: if a requested domain's ``tasks.json`` is absent
            (message names the path + the clone command).
    """
    out: list[LabTask] = []
    for domain in domains:
        path = domain_tasks_path(domain, root=root)
        raw = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(raw, list):
            raise ValueError(
                f"τ² {domain} tasks.json must be a JSON list, got {type(raw).__name__}"
            )
        rows = raw[:limit_per_domain] if limit_per_domain is not None else raw
        for task in rows:
            if not isinstance(task, dict):
                continue
            out.append(tau2_task_to_lab_task(task, domain=domain))
    return out


__all__ = [  # noqa: F822 — FETCH_HINT is exposed lazily via module __getattr__
    "DEFAULT_DOMAINS",
    "FETCH_HINT",  # pyright: ignore[reportUnsupportedDunderAll]
    "LICENSE",
    "LICENSE_GATED",
    "SOURCE_URL",
    "SUITE_NAME",
    "UPSTREAM_REVISION",
    "Tau2CellResult",
    "available_domains",
    "dataset_root",
    "domain_tasks_path",
    "load_tau2_tasks",
    "tau2_result_to_eval_result",
    "tau2_task_to_lab_task",
]
