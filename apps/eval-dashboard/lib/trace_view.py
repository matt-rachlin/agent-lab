"""Discovery, parsing, and summary helpers for ExpRun JSONL traces."""

from __future__ import annotations

import json
import math
from collections import Counter
from pathlib import Path
from typing import Any

TRACE_GLOB = "analysis/**/trace-*.jsonl"


def discover_traces(lab_home: Path | str = "/data/lab/code") -> list[Path]:
    """Return ExpRun trace paths ordered from newest to oldest."""
    root = Path(lab_home)
    traces = [path for path in root.glob(TRACE_GLOB) if path.is_file()]

    def modified_at(path: Path) -> float:
        try:
            return path.stat().st_mtime
        except OSError:
            return 0.0

    return sorted(traces, key=lambda path: (modified_at(path), str(path)), reverse=True)


def parse_trace(path: Path | str) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Parse a header-plus-cells JSONL trace, ignoring malformed cell lines."""
    header: dict[str, Any] = {}
    cells: list[dict[str, Any]] = []

    try:
        with Path(path).open(encoding="utf-8", errors="replace") as trace_file:
            header_seen = False
            for raw_line in trace_file:
                line = raw_line.strip()
                if not line:
                    continue

                if not header_seen:
                    header_seen = True
                    try:
                        candidate = json.loads(line)
                    except (json.JSONDecodeError, TypeError, ValueError):
                        continue
                    if isinstance(candidate, dict):
                        header = candidate
                    continue

                try:
                    candidate = json.loads(line)
                except (json.JSONDecodeError, TypeError, ValueError):
                    continue
                if isinstance(candidate, dict):
                    cells.append(candidate)
    except OSError:
        return {}, []

    return header, cells


def compute_summary(cells: list[dict[str, Any]]) -> dict[str, Any]:
    """Compute headline and grouped metrics for parsed trace cells."""
    count = len(cells)
    status_counts = Counter(_group_value(cell.get("status")) for cell in cells)
    category_counts = Counter(_group_value(cell.get("category")) for cell in cells)

    elapsed_values: list[float] = []
    for cell in cells:
        elapsed = cell.get("elapsed_ms")
        if isinstance(elapsed, bool) or not isinstance(elapsed, (int, float)):
            continue
        value = float(elapsed)
        if math.isfinite(value):
            elapsed_values.append(value)

    return {
        "n": count,
        "status_counts": dict(sorted(status_counts.items())),
        "verified_rate": (
            sum(cell.get("verified") is True for cell in cells) / count if count else 0.0
        ),
        "mean_elapsed_ms": (sum(elapsed_values) / len(elapsed_values) if elapsed_values else None),
        "category_counts": dict(sorted(category_counts.items())),
    }


def _group_value(value: Any) -> str:
    if value is None or value == "":
        return "(missing)"
    return str(value)
