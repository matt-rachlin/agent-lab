"""Loader and fail-closed validator for the real fault-recovery suite v0.2."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml

SUITE = "pbs-agent-fault-v0.2"
FAULT_MODES = frozenset({"error", "timeout", "truncate", "wrong_result"})
SUITE_ROOT = Path(__file__).with_name("fixtures") / "fault_v0_2"


def load_fault_tasks(root: Path = SUITE_ROOT) -> list[dict[str, Any]]:
    tasks: list[dict[str, Any]] = []
    for path in sorted(root.glob("*.yaml")):
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
        if not isinstance(raw, dict) or raw.get("suite") != SUITE:
            raise ValueError(f"{path}: expected suite {SUITE!r}")
        rows = raw.get("tasks")
        if not isinstance(rows, list):
            raise ValueError(f"{path}: tasks must be a list")
        tasks.extend(row for row in rows if isinstance(row, dict))
    validate_fault_tasks(tasks)
    return tasks


def validate_fault_tasks(tasks: list[dict[str, Any]]) -> None:
    seen_modes: set[str] = set()
    slugs: set[str] = set()
    for task in tasks:
        slug = str(task.get("slug", ""))
        if not slug or slug in slugs:
            raise ValueError(f"fault v0.2 task slug missing/duplicate: {slug!r}")
        slugs.add(slug)
        sandbox = task.get("sandbox")
        faults = sandbox.get("faults") if isinstance(sandbox, dict) else None
        if not isinstance(faults, list) or len(faults) != 1 or not isinstance(faults[0], dict):
            raise ValueError(f"{slug}: exactly one real sandbox fault is required")
        fault = faults[0]
        mode = str(fault.get("mode", ""))
        if mode not in FAULT_MODES:
            raise ValueError(f"{slug}: unsupported fault mode {mode!r}")
        if int(fault.get("call_index", 0)) != 1:
            raise ValueError(f"{slug}: fault must target the first required tool call")
        if not task.get("success_predicate"):
            raise ValueError(f"{slug}: deterministic success_predicate required")
        seen_modes.add(mode)
    if seen_modes != FAULT_MODES:
        raise ValueError(f"fault mode coverage mismatch: {sorted(seen_modes)}")
    if len(tasks) < 8:
        raise ValueError("fault v0.2 requires at least eight tasks")


__all__ = ["FAULT_MODES", "SUITE", "SUITE_ROOT", "load_fault_tasks", "validate_fault_tasks"]
