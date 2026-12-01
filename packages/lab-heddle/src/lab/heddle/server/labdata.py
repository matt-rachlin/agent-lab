"""Read helpers over the lab's research + ops state (Phase 2 endpoints).

Straight reads off Postgres db ``lab`` (truth) for the Sweep Matrix, Queues &
Budgets, and the trajectory reader. No writes here — dispatch/steer stay the
gated paths in ``rest.py``. Every function is defensive: a missing table or a
down PG returns an empty/degraded shape, never raises into a request.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

import psycopg


def _lab_dsn() -> str:
    return os.environ.get("LAB_PG_DSN", "postgresql:///lab")


def _conn() -> psycopg.Connection:
    return psycopg.connect(_lab_dsn(), connect_timeout=5)


# --------------------------------------------------------------------------- #
# Experiments + sweep cells (Sweep Matrix, spec §5 B1)
# --------------------------------------------------------------------------- #
def list_experiments(*, limit: int = 300) -> list[dict[str, Any]]:
    # Order by real recency: the most-recent RUN time, falling back to the
    # pre-registration time for experiments that have not run yet. The old
    # ``ORDER BY max(r.run_id)`` sorted lexicographically over TEXT content-hash
    # run-ids (not time-sortable), so "newest first" was false — every recent
    # EXP was pushed past the LIMIT and invisible, and planned experiments
    # (max(run_id)=NULL) were truncated out entirely.
    sql = """
        SELECT e.slug, e.status, e.total_cells, e.pre_registered_at, e.plan_git_sha,
               count(r.run_id) AS cells_run,
               count(*) FILTER (WHERE r.status = 'done') AS cells_done,
               count(*) FILTER (WHERE r.status = 'error') AS cells_error,
               count(DISTINCT r.model_id) AS n_models,
               COALESCE(sum(r.cost_usd), 0) AS cost_usd
        FROM experiments e
        LEFT JOIN experiment_runs r ON r.experiment_id = e.experiment_id
        GROUP BY e.slug, e.status, e.total_cells, e.pre_registered_at, e.plan_git_sha
        ORDER BY COALESCE(max(r.started_at), e.pre_registered_at) DESC NULLS LAST
        LIMIT %s
    """
    try:
        with _conn() as conn, conn.cursor() as cur:
            cur.execute(sql, (limit,))
            rows = cur.fetchall()
    except Exception:
        return []
    return [
        {
            "slug": r[0],
            "status": r[1],
            "total_cells": r[2],
            "pre_registered_at": r[3].isoformat() if r[3] else None,
            "plan_git_sha": r[4],
            "cells_run": r[5],
            "cells_done": r[6],
            "cells_error": r[7],
            "n_models": r[8],
            "cost_usd": float(r[9]) if r[9] is not None else 0.0,
        }
        for r in rows
    ]


def experiment_cells(slug: str, *, limit: int = 4000) -> dict[str, Any]:
    """The cell grid for one experiment: model x config/task/seed with status."""
    sql = """
        SELECT r.run_id, COALESCE(m.litellm_id, m.name, r.model_id::text) AS model,
               r.task_id, r.config_hash, r.seed, r.status,
               r.trust_level, r.cost_usd, r.tokens_in, r.tokens_out, r.actual_turns
        FROM experiment_runs r
        JOIN experiments e ON e.experiment_id = r.experiment_id
        LEFT JOIN models m ON m.model_id = r.model_id
        WHERE e.slug = %s
        ORDER BY model, r.task_id, r.seed
        LIMIT %s
    """
    try:
        with _conn() as conn, conn.cursor() as cur:
            cur.execute(sql, (slug, limit))
            rows = cur.fetchall()
    except Exception:
        return {"slug": slug, "cells": [], "models": [], "tasks": []}
    cells = [
        {
            "run_id": r[0],
            "model_id": r[1],
            "task_id": r[2],
            "config_hash": (r[3] or "")[:8],
            "seed": r[4],
            "status": r[5],
            "trust_level": r[6],
            "cost_usd": float(r[7]) if r[7] is not None else None,
            "tokens_in": r[8],
            "tokens_out": r[9],
            "turns": r[10],
        }
        for r in rows
    ]
    models = sorted({c["model_id"] for c in cells if c["model_id"]})
    tasks = sorted({c["task_id"] for c in cells if c["task_id"]})
    return {"slug": slug, "cells": cells, "models": models, "tasks": tasks}


# --------------------------------------------------------------------------- #
# Queues + budgets (spec §5 D7)
# --------------------------------------------------------------------------- #
def spend_today() -> dict[str, Any]:
    per_actor_sql = """
        SELECT actor, tier, usd_spent_micros, call_count
        FROM actor_spend WHERE day = CURRENT_DATE
        ORDER BY usd_spent_micros DESC LIMIT 100
    """
    caps_sql = "SELECT actor, tier, cap_micros_per_day FROM actor_spend_caps"
    try:
        with _conn() as conn, conn.cursor() as cur:
            cur.execute(per_actor_sql)
            spend_rows = cur.fetchall()
            cur.execute(caps_sql)
            cap_rows = cur.fetchall()
    except Exception:
        return {"actors": [], "caps": [], "total_usd": 0.0}
    caps = {(c[0], c[1]): c[2] for c in cap_rows}
    actors = []
    total = 0.0
    for actor, tier, micros, calls in spend_rows:
        usd = (micros or 0) / 1_000_000
        total += usd
        cap = caps.get((actor, tier)) or caps.get(("*", tier))
        actors.append(
            {
                "actor": actor,
                "tier": tier,
                "usd": usd,
                "calls": calls,
                "cap_usd": (cap / 1_000_000) if cap else None,
            }
        )
    return {
        "actors": actors,
        "caps": [
            {"actor": c[0], "tier": c[1], "cap_usd": (c[2] or 0) / 1_000_000} for c in cap_rows
        ],
        "total_usd": total,
    }


def kill_switch_state() -> dict[str, Any]:
    """The ADR-026 global kill switch + daily budget singleton."""
    try:
        with _conn() as conn, conn.cursor() as cur:
            cur.execute("SELECT row_to_json(t) FROM agent_control t LIMIT 1")
            row = cur.fetchone()
    except Exception:
        return {"available": False}
    if not row or not row[0]:
        return {"available": True, "killed": False}
    data = row[0] if isinstance(row[0], dict) else json.loads(row[0])
    return {"available": True, **data}


# --------------------------------------------------------------------------- #
# Trajectory reader (unified — spec §5 B2)
# --------------------------------------------------------------------------- #
def read_trajectory(run_id: str) -> dict[str, Any]:
    """Best-effort per-cell trajectory from the ExpRun trace files.

    Reads ``analysis/EXP-*/trace-*.jsonl`` for the cell's steps. Loom-run
    trajectories come from the substrate replay (rest.py /api/runs/{id}), so
    this covers the non-substrate (sweep-cell) format. POST_HOC by nature.
    Shadow fence: never reads under /data/lab/exp030b/shadow.
    """
    from lab.core.settings import get_settings

    root = get_settings().code_root / "analysis"
    steps: list[dict[str, Any]] = []
    trace_path: str | None = None
    if root.exists():
        for p in sorted(root.rglob("trace-*.jsonl")):
            if "/exp030b/shadow" in str(p):
                continue
            try:
                for line in p.read_text().splitlines():
                    rec = json.loads(line)
                    if str(rec.get("run_id") or rec.get("cell_id") or "") == run_id:
                        steps.append(rec)
                        trace_path = str(p)
            except Exception:  # noqa: S112 — skip unreadable/partial trace files, keep scanning
                continue
            if steps:
                break
    return {"run_id": run_id, "source": "exprun-trace", "trace_path": trace_path, "steps": steps}


# --------------------------------------------------------------------------- #
# Dispatch dry-run preview (spec §5 D6) — READ-ONLY: runs the gate battery
# against a script and returns the verdict + argv, WITHOUT queueing anything.
# Real dispatch stays a deliberately-separate control action (a bigger safety
# surface); this is the "what would happen" preview.
# --------------------------------------------------------------------------- #
def dispatch_preview(script: str, spec: str | None = None) -> dict[str, Any]:
    from lab.core.settings import get_settings

    root = get_settings().code_root
    script_path = (root / script) if not Path(script).is_absolute() else Path(script)
    result: dict[str, Any] = {"script": str(script_path), "exists": script_path.exists()}
    if not script_path.exists():
        result["gate"] = "error"
        result["detail"] = "script not found"
        return result

    # ADR-039 surface detection + gate verdict (no dispatch).
    try:
        from lab.platform.dispatch import _adr_039_gate, _detect_agent_surface

        is_agent, reason = _detect_agent_surface(script_path)
        result["is_agent_surface"] = is_agent
        result["surface_reason"] = reason
        try:
            _adr_039_gate(script_path)
            result["adr039"] = "pass"
        except Exception as exc:
            result["adr039"] = "fail"
            result["adr039_detail"] = str(exc)[:400]
    except Exception as exc:
        result["adr039"] = "unknown"
        result["adr039_detail"] = str(exc)[:200]

    # Container argv preview if a spec was given.
    if spec:
        spec_path = root / "conf" / "agents" / f"{spec}.yaml"
        result["spec"] = str(spec_path)
        if spec_path.exists():
            try:
                from lab.platform.container_runner import dry_run_argv

                result["argv"] = dry_run_argv(str(spec_path))
            except Exception as exc:
                result["argv_error"] = str(exc)[:200]
        else:
            result["spec_error"] = "spec not found"
    return result


def list_container_specs() -> list[str]:
    from lab.core.settings import get_settings

    specs_dir = get_settings().code_root / "conf" / "agents"
    if not specs_dir.exists():
        return []
    return sorted(p.stem for p in specs_dir.glob("*.yaml"))
