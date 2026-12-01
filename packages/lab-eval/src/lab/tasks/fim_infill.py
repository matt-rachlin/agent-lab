"""FIM / code-infilling task set — deterministic, machine-checkable, CPU-only.

The ``fim-infill-v1`` suite is ~100 fill-in-the-middle python tasks: each masks a
middle span (an expression / return / condition / loop body / function body /
statement) out of a small **self-contained** snippet, leaving a ``prefix`` and a
``suffix``. A model (a dLLM's native FIM, or an AR coder's FIM tokens) fills the
hole; the fill is graded **objectively** by either

- an **exec harness** — reconstruct ``prefix + fill + suffix`` and run it with a
  set of ``assert``s about the resulting function's behaviour (HumanEval-style),
  or
- **exact-match** on the canonical middle (for tasks whose answer is a stable
  literal, where execution would add no signal).

This is the eval surface for EXP-084 (plan EXP-D4 — "dLLM as draft/infill
sub-engine"). It mirrors the ``lab.tasks.diffusion`` schema conventions: pydantic
models, deterministic content-stable ids (``"{category}-{sha1(...)[:8]}"``), YAML
data under ``fim_data/`` loaded via ``importlib.resources`` so it ships with the
wheel, and a ``to_registry_tasks`` mapping onto the ``lab.tasks`` DB schema. Pure
stdlib + pydantic + yaml — **no torch, no network** — importable in the gate venv.

Determinism + machine-checkability are covered by unit tests: every task's own
canonical hole must pass its own grader.

Grading executes model-produced code, so :func:`grade_candidate` runs the
reconstructed program in a **subprocess with a timeout** (the standard
HumanEval-style containment-lite) rather than in-process ``exec``.
"""

from __future__ import annotations

import enum
import hashlib
import subprocess
import sys
from collections.abc import Iterable
from importlib.resources import files
from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, ConfigDict

from lab.tasks.registry import Task, TaskRubric

_DATA_PACKAGE = "lab.tasks"
_DATA_SUBDIR = "fim_data"

FIM_SUITE = "fim-infill-v1"


class FimCategory(enum.StrEnum):
    """The kind of span that is masked out (drives strat + reporting)."""

    EXPRESSION = "expression"
    RETURN_EXPR = "return_expr"
    CONDITION = "condition"
    LOOP_BODY = "loop_body"
    FUNCTION_BODY = "function_body"
    STATEMENT = "statement"


class FimTask(BaseModel):
    """One fill-in-the-middle task with a deterministic id and an objective check.

    ``prefix`` + ``hole`` + ``suffix`` reconstruct the original snippet; ``hole``
    is the canonical (reference) middle. ``kind`` selects the grader:
    ``"exec"`` runs ``harness`` against the reconstruction; ``"exact"`` compares
    the fill to ``hole`` after whitespace normalisation.
    """

    model_config = ConfigDict(extra="forbid")

    suite: str
    task_id: str
    category: FimCategory
    prefix: str
    hole: str
    suffix: str
    kind: Literal["exec", "exact"] = "exec"
    harness: str | None = None

    @property
    def machine_checkable(self) -> bool:
        # exact is always checkable; exec is checkable iff a harness is present.
        return self.kind == "exact" or bool(self.harness)

    def reconstruct(self, fill: str) -> str:
        """The full program with ``fill`` substituted for the masked middle."""
        return f"{self.prefix}{fill}{self.suffix}"


class FimGrade(BaseModel):
    """Outcome of grading one candidate fill against one task."""

    model_config = ConfigDict(extra="forbid")

    passed: bool
    kind: str
    reason: str = ""


def derive_fim_id(category: FimCategory, prefix: str, hole: str, suffix: str) -> str:
    """Deterministic content-stable id: ``"{category}-{sha1(p\\0h\\0s)[:8]}"``."""
    digest = hashlib.sha1(
        f"{prefix}\x00{hole}\x00{suffix}".encode(), usedforsecurity=False
    ).hexdigest()[:8]
    return f"{category.value}-{digest}"


def _parse_suite(raw: Any, source: str) -> list[FimTask]:
    if not isinstance(raw, dict) or "tasks" not in raw or "suite" not in raw:
        raise ValueError(f"{source}: expected a dict with `suite` and `tasks` keys")
    suite = str(raw["suite"])
    tasks: list[FimTask] = []
    seen: set[str] = set()
    for entry in raw["tasks"]:
        if not isinstance(entry, dict):
            raise ValueError(f"{source}: each task must be a mapping, got {type(entry)!r}")
        category = FimCategory(entry["category"])
        prefix = str(entry["prefix"])
        hole = str(entry["hole"])
        suffix = str(entry.get("suffix", ""))
        task_id = str(entry.get("id") or derive_fim_id(category, prefix, hole, suffix))
        if task_id in seen:
            raise ValueError(f"{source}: duplicate task id {task_id!r}")
        seen.add(task_id)
        kind = entry.get("kind", "exec")
        if kind not in ("exec", "exact"):
            raise ValueError(f"{source}: task {task_id!r} has invalid kind {kind!r}")
        harness = entry.get("harness")
        if kind == "exec" and not harness:
            raise ValueError(f"{source}: exec task {task_id!r} is missing a `harness`")
        tasks.append(
            FimTask(
                suite=suite,
                task_id=task_id,
                category=category,
                prefix=prefix,
                hole=hole,
                suffix=suffix,
                kind=kind,
                harness=str(harness) if harness else None,
            )
        )
    return tasks


def load_suite(path: Path) -> list[FimTask]:
    """Load a FIM suite from a YAML file on disk."""
    return _parse_suite(yaml.safe_load(path.read_text(encoding="utf-8")), str(path))


def load_fim_infill() -> list[FimTask]:
    """The bundled ``fim-infill-v1`` suite (~100 tasks)."""
    resource = files(_DATA_PACKAGE).joinpath(_DATA_SUBDIR, "fim_infill_v1.yaml")
    return _parse_suite(yaml.safe_load(resource.read_text(encoding="utf-8")), "fim_infill_v1.yaml")


def load_all() -> dict[str, list[FimTask]]:
    """All bundled FIM suites keyed by suite name."""
    return {FIM_SUITE: load_fim_infill()}


# --- grading ---------------------------------------------------------------


def _normalize(s: str) -> str:
    """Strip trailing whitespace per line + surrounding blank lines (exact-match)."""
    return "\n".join(line.rstrip() for line in s.strip().splitlines())


def grade_candidate(task: FimTask, fill: str, *, timeout_s: float = 5.0) -> FimGrade:
    """Grade a candidate fill objectively.

    ``exact`` tasks compare the whitespace-normalised fill to the canonical hole.
    ``exec`` tasks reconstruct ``prefix + fill + suffix``, append the task's
    ``harness``, and run it in a subprocess with ``timeout_s`` — a non-zero exit
    (assertion / exception / timeout) is a fail. Model output is untrusted, hence
    the subprocess boundary.
    """
    if task.kind == "exact":
        passed = _normalize(fill) == _normalize(task.hole)
        return FimGrade(
            passed=passed,
            kind="exact",
            reason="" if passed else "fill != canonical (normalised)",
        )

    if not task.harness:  # defensive — parser rejects this, but keep grader total
        return FimGrade(passed=False, kind="exec", reason="no harness")

    program = task.reconstruct(fill) + "\n" + task.harness + "\n"
    try:
        proc = subprocess.run(  # sandboxed-lite: fixed interpreter, timeout
            [sys.executable, "-c", program],
            capture_output=True,
            text=True,
            timeout=timeout_s,
            check=False,
        )
    except subprocess.TimeoutExpired:
        return FimGrade(passed=False, kind="exec", reason=f"timeout after {timeout_s:.1f}s")
    if proc.returncode == 0:
        return FimGrade(passed=True, kind="exec")
    err = (proc.stderr or proc.stdout or "").strip().splitlines()
    return FimGrade(
        passed=False,
        kind="exec",
        reason=err[-1][:200] if err else f"exit {proc.returncode}",
    )


def to_registry_tasks(tasks: Iterable[FimTask]) -> list[Task]:
    """Map FIM tasks onto the ``lab.tasks`` DB schema.

    The prefix+suffix (with an explicit ``<FILL>`` marker) becomes the task
    ``input``; the structured fill spec rides in ``success_predicate`` (type
    ``fim_infill``) so a driver can pull ``prefix``/``suffix``/``hole``/grader
    back without importing this module. A ``custom`` rubric marks it as
    grader-scored rather than exact-match at the DB layer.
    """
    rows: list[Task] = []
    for t in tasks:
        rows.append(
            Task(
                suite=t.suite,
                slug=t.task_id,
                category=t.category.value,
                input=f"{t.prefix}<FILL>{t.suffix}",
                success_predicate={
                    "type": "fim_infill",
                    "prefix": t.prefix,
                    "suffix": t.suffix,
                    "hole": t.hole,
                    "kind": t.kind,
                    "harness": t.harness,
                },
                rubric=TaskRubric(type="custom"),
            )
        )
    return rows


__all__ = [
    "FIM_SUITE",
    "FimCategory",
    "FimGrade",
    "FimTask",
    "derive_fim_id",
    "grade_candidate",
    "load_all",
    "load_fim_infill",
    "load_suite",
    "to_registry_tasks",
]
