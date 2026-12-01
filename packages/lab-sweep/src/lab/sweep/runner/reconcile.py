"""Partial-run recovery: reconcile a sweep's expected matrix against the DB rows,
per-cell traces, and checkpoints (Codex EXPANSIONS sweep.py:163).

The sweep CLI has run/status/cancel but no way to answer "what did NOT finish, and
why?" after a crash / OOM / ``pueue kill``. This module computes that reconciliation
from three sources of truth:

* **expected matrix** — ``models x seeds x prompt-families`` from the sweep YAML.
* **DB rows** — ``experiment_runs`` for the experiment, keyed by ``(model, seed,
  prompt)`` with their status (``done`` / ``error``).
* **on-disk trace** — each done row's ``trace_path`` column; a done row whose trace
  file is missing is flagged (checkpoint/trace drift).

It is **read-only**. ``sweep retry-failed`` uses the result to drive a normal
``sweep run --resume`` (which idempotently skips rows already ``done``), so recovery
never double-runs a completed cell.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import psycopg

from lab.core.settings import get_settings
from lab.sweep.config import SweepConfig


@dataclass
class CellState:
    model: str
    seed: int
    prompt: str
    status: str  # 'done' | 'error' | 'missing'
    trace_ok: bool  # done row whose trace file exists on disk


@dataclass
class Reconciliation:
    slug: str
    experiment_found: bool
    expected: int
    done: int
    failed: int
    missing: int
    trace_drift: int  # done rows with no trace pointer, or a local trace file that is absent
    cells: list[CellState] = field(default_factory=list)

    @property
    def incomplete(self) -> list[CellState]:
        """Cells that a resume must (re)run: failed or never-run."""
        return [c for c in self.cells if c.status in ("error", "missing")]

    @property
    def clean(self) -> bool:
        return self.missing == 0 and self.failed == 0 and self.trace_drift == 0


def _trace_present(trace_path: str | None) -> bool:
    """Is a done cell's trace actually recorded?

    A NULL/empty pointer is real drift (done, but nothing persisted). A remote
    object-store URI (``s3://…`` and friends, detected by a ``scheme://`` prefix)
    is assumed present — we don't pay a network round-trip to stat it here. A plain
    local path is checked on disk.
    """
    if not trace_path:
        return False
    if "://" in trace_path:
        return True  # remote store; not locally stat-able, treat as present
    return Path(trace_path).exists()


def _prompt_families(config: SweepConfig) -> list[str]:
    if config.prompts:
        return [p.family for p in config.prompts]
    return ["default"]


def reconcile_sweep(config: SweepConfig) -> Reconciliation:
    """Reconcile the expected matrix against DB rows + on-disk traces. Read-only."""
    slug = config.experiment.slug
    families = _prompt_families(config)
    expected_keys: set[tuple[str, int, str]] = {
        (model, seed, fam) for model in config.models for seed in config.seeds for fam in families
    }

    present: dict[tuple[str, int, str], tuple[str, str | None]] = {}
    experiment_found = False
    with psycopg.connect(get_settings().pg_dsn) as conn, conn.cursor() as cur:
        cur.execute("SELECT experiment_id FROM experiments WHERE slug = %s", (slug,))
        row = cur.fetchone()
        if row is not None:
            experiment_found = True
            experiment_id = row[0]
            cur.execute(
                """
                SELECT m.litellm_id, r.seed, COALESCE(p.family, 'default'),
                       r.status, r.trace_path
                FROM experiment_runs r
                JOIN models m ON m.model_id = r.model_id
                LEFT JOIN prompts p ON p.prompt_id = r.prompt_id
                WHERE r.experiment_id = %s
                """,
                (experiment_id,),
            )
            for litellm_id, seed, fam, status, trace_path in cur.fetchall():
                key = (str(litellm_id), int(seed), str(fam))
                # Keep the "best" row per cell: a done row wins over an error row.
                prev = present.get(key)
                if prev is None or (prev[0] != "done" and status == "done"):
                    present[key] = (str(status), trace_path)

    cells: list[CellState] = []
    done = failed = missing = trace_drift = 0
    for key in sorted(expected_keys):
        model, seed, fam = key
        rec = present.get(key)
        if rec is None:
            cells.append(CellState(model, seed, fam, "missing", trace_ok=False))
            missing += 1
            continue
        status, trace_path = rec
        if status == "done":
            trace_ok = _trace_present(trace_path)
            if not trace_ok:
                trace_drift += 1
            cells.append(CellState(model, seed, fam, "done", trace_ok=trace_ok))
            done += 1
        else:
            cells.append(CellState(model, seed, fam, "error", trace_ok=False))
            failed += 1

    return Reconciliation(
        slug=slug,
        experiment_found=experiment_found,
        expected=len(expected_keys),
        done=done,
        failed=failed,
        missing=missing,
        trace_drift=trace_drift,
        cells=cells,
    )
