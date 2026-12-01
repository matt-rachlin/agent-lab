#!/usr/bin/env python3
"""Backfill ExpRun on-disk output into the Postgres `lab` DB (experiment_runs).

WHY THIS EXISTS
---------------
`lab.platform.exp_persistence.ExpRun` writes MLflow + on-disk trace/checkpoint
but never inserts `experiment_runs` rows. The normal DB-write path
(`lab.sweep.runner.persistence._insert_run`) is only reached by the SweepConfig
runner, which resolves `model_id`/`task_id` FKs from the DB before it starts.
ExpRun-driven experiments bypass that entirely, so they show as
`status=planned` with 0 runs in `lab exp list` even after completing.

This script reconciles the on-disk ExpRun traces into `experiment_runs`,
matching the shape the normal path produces.

SCOPE / GRANULARITY
-------------------
`experiment_runs` is PER-CELL: one row per (experiment, model, task, seed,
config_hash). run_id is a deterministic hash of those (see
`lab.sweep.config.run_id`) so re-runs are idempotent (ON CONFLICT skip/update).

FK OBSTACLE (the crux — read before running with --apply):
  experiment_runs.model_id -> models(model_id)   NOT NULL
  experiment_runs.task_id  -> tasks(task_id)     NOT NULL
For the diffusion T2I class (EXP-080/081/082) NEITHER the models
(z-image-turbo, sdxl-base, ...) NOR the tasks (suite lab-internal-100-v1)
exist in the DB. The `models` table is LLM-shaped (litellm_id UNIQUE NOT NULL,
backend NOT NULL, context_max/output_max). So this backfill MUST create
supporting model + task rows first. That is a schema-semantics decision — see
the module docstring in the report; do not --apply without sign-off.

SAFETY
------
- Default mode is DRY-RUN: reports what it WOULD create, writes nothing.
- --validate-rollback: does the full insert inside a transaction and ROLLS
  BACK — proves FKs resolve and counts are right, commits nothing.
- --apply: the only mode that commits. Refuses unless --i-understand-fk is
  also passed (guards the semantic decision above).
- Idempotent: deterministic run_id + ON CONFLICT; safe to re-run.

Only the DIFFUSION T2I class is implemented (the class EXP-082 belongs to).
Other ExpRun classes (interp EXP-069/074, grounding EXP-075x, research-assistant
EXP-053x, orchestrator EXP-072) have incompatible cell ontologies (no model
field, question_id instead of task_slug, single-model patching, etc.) and are
explicitly REFUSED with a reason — they need their own mapping decisions.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import psycopg
from psycopg.types.json import Json

from lab.core.settings import get_settings

ANALYSIS_ROOT = Path("/data/lab/code/analysis")

# Minimal publisher hints for known diffusion models; default 'unknown'.
_MODEL_PUBLISHER = {
    "sdxl-base": "stability-ai",
    "z-image-turbo": "tongyi",
    "flux1-dev-int4": "black-forest-labs",
    "sana-sprint-1.6b": "nvidia",
}


def _deterministic_run_id(
    exp_slug: str, model: str, task_slug: str, config_hash: str, seed: int
) -> str:
    """Mirror lab.sweep.config.run_id: sha256 of pipe-joined identity, 24 hex."""
    parts = [exp_slug, model, task_slug, config_hash, str(seed), "default", "default"]
    return hashlib.sha256("|".join(parts).encode()).hexdigest()[:24]


def _config_hash(params: dict[str, Any]) -> str:
    """Stable 16-hex hash of the sampleable run params (suite/resolution/metrics)."""
    payload = {
        "suite": params.get("suite"),
        "resolution": params.get("resolution"),
        "metrics": sorted(params.get("metrics") or []),
    }
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode()).hexdigest()[:16]


@dataclass
class ExpDisk:
    slug: str
    dir: Path
    params: dict[str, Any]
    mlflow_run_id: str | None
    cells: dict[tuple[str, str, int], dict[str, Any]]  # (model,task,seed)->best cell
    categories: dict[str, str] = field(default_factory=dict)  # task_slug->category
    first_ts: str | None = None
    last_ts: str | None = None


class RefusedClass(Exception):
    pass


def _load_disk(slug: str) -> ExpDisk:
    """Load + dedup all trace-*.jsonl under analysis/<slug>. Refuse non-T2I shapes."""
    d = ANALYSIS_ROOT / slug.lower()
    if not d.is_dir():
        # try the exact-case variant
        d = ANALYSIS_ROOT / slug
    if not d.is_dir():
        raise FileNotFoundError(f"no analysis dir for {slug} under {ANALYSIS_ROOT}")

    traces = sorted(d.glob("trace-*.jsonl"))
    if not traces:
        raise FileNotFoundError(f"no trace-*.jsonl in {d}")

    params: dict[str, Any] = {}
    mlflow_run_id: str | None = None
    best: dict[tuple[str, str, int], dict[str, Any]] = {}
    categories: dict[str, str] = {}
    first_ts: str | None = None
    last_ts: str | None = None
    saw_data = False
    saw_model = False

    for tf in traces:
        for line in tf.read_text().splitlines():
            if not line.strip():
                continue
            try:
                r = json.loads(line)
            except json.JSONDecodeError:
                continue
            if r.get("_event") == "run_start":
                if r.get("params"):
                    params = r["params"]
                mlflow_run_id = mlflow_run_id or r.get("run_id")
                continue
            if r.get("_event"):
                continue
            saw_data = True
            # T2I class gate: needs model + task_slug + scores.
            if "task_slug" not in r:
                raise RefusedClass(
                    f"{slug}: cell has no 'task_slug' (keys={sorted(r)[:8]}); "
                    "not the T2I model x task x seed shape."
                )
            if "model" not in r:
                raise RefusedClass(
                    f"{slug}: cells carry no 'model' field (e.g. grounding/NLI "
                    "experiments) — model_id FK is NOT NULL and cannot be mapped."
                )
            saw_model = True
            seed = r.get("seed")
            if seed is None:
                raise RefusedClass(f"{slug}: cell missing 'seed'.")
            key = (r["model"], r["task_slug"], int(seed))
            prev = best.get(key)
            if prev is None or (r.get("verified") and not prev.get("verified")):
                best[key] = r
            categories.setdefault(r["task_slug"], r.get("category"))
            ts = r.get("_recorded_at")
            if ts:
                first_ts = ts if first_ts is None or ts < first_ts else first_ts
                last_ts = ts if last_ts is None or ts > last_ts else last_ts

    if not saw_data:
        raise RefusedClass(f"{slug}: no data cells (run_start only / never completed).")
    if not saw_model:
        raise RefusedClass(f"{slug}: no model-bearing cells.")

    return ExpDisk(
        slug=slug,
        dir=d,
        params=params,
        mlflow_run_id=mlflow_run_id,
        cells=best,
        categories=categories,
        first_ts=first_ts,
        last_ts=last_ts,
    )


# ---------- DB helpers (all take an open cursor; caller controls the txn) ----------


def _get_experiment(cur: psycopg.Cursor, slug: str) -> dict[str, Any]:
    cur.execute(
        "SELECT experiment_id, status, pre_registered_at FROM experiments WHERE slug = %s",
        (slug,),
    )
    row = cur.fetchone()
    if not row:
        raise LookupError(f"experiment slug {slug!r} not in experiments table")
    return {"experiment_id": row[0], "status": row[1], "pre_registered_at": row[2]}


def _upsert_model(cur: psycopg.Cursor, model: str) -> int:
    """Ensure a models row for a diffusion model name. Returns model_id.

    SEMANTIC NOTE: the models table is LLM-shaped. We register the diffusion
    model with backend='diffusers' and litellm_id=<name> (there is no litellm
    route). context_max/output_max stay NULL. This is the row that needs a
    human decision before --apply.
    """
    cur.execute("SELECT model_id FROM models WHERE litellm_id = %s", (model,))
    row = cur.fetchone()
    if row:
        return int(row[0])
    cur.execute(
        """
        INSERT INTO models (publisher, name, variant, quant, backend, litellm_id,
                            capabilities, notes)
        VALUES (%(publisher)s, %(name)s, NULL, NULL, 'diffusers', %(litellm_id)s,
                %(caps)s, %(notes)s)
        RETURNING model_id
        """,
        {
            "publisher": _MODEL_PUBLISHER.get(model, "unknown"),
            "name": model,
            "litellm_id": model,
            "caps": ["text-to-image"],
            "notes": "backfilled from ExpRun (diffusion T2I); not an LLM route",
        },
    )
    return int(cur.fetchone()[0])


def _upsert_task(cur: psycopg.Cursor, suite: str, slug: str, category: str | None) -> int:
    cur.execute("SELECT task_id FROM tasks WHERE suite = %s AND slug = %s", (suite, slug))
    row = cur.fetchone()
    if row:
        return int(row[0])
    cur.execute(
        """
        INSERT INTO tasks (suite, external_id, slug, category, difficulty, payload)
        VALUES (%(suite)s, NULL, %(slug)s, %(category)s, NULL, %(payload)s)
        RETURNING task_id
        """,
        {
            "suite": suite,
            "slug": slug,
            "category": category,
            "payload": Json({"kind": "t2i-prompt", "category": category}),
        },
    )
    return int(cur.fetchone()[0])


def _insert_run(
    cur: psycopg.Cursor,
    *,
    run_id: str,
    experiment_id: int,
    model_id: int,
    task_id: int,
    config_hash: str,
    config: dict[str, Any],
    seed: int,
    status: str,
    trace_path: str,
    latency_ms: int | None,
    cost_gpu_sec: float | None,
    error: str | None,
    mlflow_run_id: str | None,
    pre_registered: bool,
) -> None:
    cur.execute(
        """
        INSERT INTO experiment_runs
            (run_id, experiment_id, model_id, task_id, config_hash, config, seed,
             status, trace_path, latency_ms, cost_gpu_sec, error,
             started_at, completed_at, mlflow_run_id, trust_level, pre_registered, legacy)
        VALUES
            (%(run_id)s, %(experiment_id)s, %(model_id)s, %(task_id)s, %(config_hash)s,
             %(config)s, %(seed)s, %(status)s, %(trace_path)s, %(latency_ms)s,
             %(cost_gpu_sec)s, %(error)s, NOW(), NOW(), %(mlflow_run_id)s,
             'raw', %(pre_registered)s, true)
        ON CONFLICT (run_id) DO NOTHING
        """,
        {
            "run_id": run_id,
            "experiment_id": experiment_id,
            "model_id": model_id,
            "task_id": task_id,
            "config_hash": config_hash,
            "config": Json(config),
            "seed": seed,
            "status": status,
            "trace_path": trace_path,
            "latency_ms": latency_ms,
            "cost_gpu_sec": cost_gpu_sec,
            "error": error,
            "mlflow_run_id": mlflow_run_id,
            "pre_registered": pre_registered,
        },
    )


@dataclass
class Plan:
    exp: ExpDisk
    experiment_id: int
    exp_status: str
    pre_registered: bool
    suite: str
    config_hash: str
    config: dict[str, Any]
    models: list[str]
    tasks: list[str]
    n_runs: int
    n_done: int
    n_error: int


def _build_plan(cur: psycopg.Cursor, exp: ExpDisk) -> Plan:
    meta = _get_experiment(cur, exp.slug)
    suite = exp.params.get("suite") or f"{exp.slug.lower()}-adhoc"
    chash = _config_hash(exp.params)
    config = {
        "suite": suite,
        "resolution": exp.params.get("resolution"),
        "metrics": exp.params.get("metrics"),
        "source": "exprun-backfill",
    }
    models = sorted({m for (m, _t, _s) in exp.cells})
    tasks = sorted({t for (_m, t, _s) in exp.cells})
    n_done = sum(1 for c in exp.cells.values() if c.get("status") == "ok")
    n_error = len(exp.cells) - n_done
    return Plan(
        exp=exp,
        experiment_id=meta["experiment_id"],
        exp_status=meta["status"],
        pre_registered=meta["pre_registered_at"] is not None,
        suite=suite,
        config_hash=chash,
        config=config,
        models=models,
        tasks=tasks,
        n_runs=len(exp.cells),
        n_done=n_done,
        n_error=n_error,
    )


def _apply_plan(cur: psycopg.Cursor, plan: Plan) -> dict[str, int]:
    """Create supporting rows + insert runs using the open cursor. Returns counts."""
    exp = plan.exp
    model_ids = {m: _upsert_model(cur, m) for m in plan.models}
    task_ids = {t: _upsert_task(cur, plan.suite, t, exp.categories.get(t)) for t in plan.tasks}

    inserted = 0
    for (model, task_slug, seed), cell in exp.cells.items():
        status = "done" if cell.get("status") == "ok" else "error"
        s_per_image = cell.get("s_per_image")
        latency_ms = int(s_per_image * 1000) if isinstance(s_per_image, (int, float)) else None
        cost_gpu_sec = float(s_per_image) if isinstance(s_per_image, (int, float)) else None
        error = None
        if status == "error":
            se = cell.get("score_errors") or cell.get("error")
            error = json.dumps(se) if isinstance(se, dict) else (str(se) if se else "failed")
        rid = _deterministic_run_id(exp.slug, model, task_slug, plan.config_hash, seed)
        cfg = dict(plan.config)
        cfg["scores"] = cell.get("scores")
        _insert_run(
            cur,
            run_id=rid,
            experiment_id=plan.experiment_id,
            model_id=model_ids[model],
            task_id=task_ids[task_slug],
            config_hash=plan.config_hash,
            config=cfg,
            seed=seed,
            status=status,
            trace_path=str(exp.dir),
            latency_ms=latency_ms,
            cost_gpu_sec=cost_gpu_sec,
            error=error,
            mlflow_run_id=exp.mlflow_run_id,
            pre_registered=plan.pre_registered,
        )
        inserted += 1

    # Flip the experiments row so `lab exp list` shows done + timestamps + total.
    cur.execute(
        """
        UPDATE experiments
           SET status = 'done',
               started_at = COALESCE(started_at, %(started)s),
               completed_at = %(completed)s,
               total_cells = %(total)s
         WHERE experiment_id = %(eid)s
        """,
        {
            "started": exp.first_ts,
            "completed": exp.last_ts,
            "total": plan.n_runs,
            "eid": plan.experiment_id,
        },
    )
    return {"models": len(model_ids), "tasks": len(task_ids), "runs": inserted}


def _print_plan(plan: Plan) -> None:
    print(f"\n=== BACKFILL PLAN: {plan.exp.slug} (experiment_id={plan.experiment_id}) ===")
    print(f"  current experiments.status : {plan.exp_status}  -> would set 'done'")
    print(f"  pre_registered             : {plan.pre_registered}")
    print(f"  task suite                 : {plan.suite}")
    print(f"  config_hash                : {plan.config_hash}")
    print(f"  window                     : {plan.exp.first_ts} .. {plan.exp.last_ts}")
    print(f"  mlflow_run_id (from trace) : {plan.exp.mlflow_run_id}")
    print("  --- supporting rows to CREATE (FK obstacle) ---")
    print(f"  models  ({len(plan.models)}): {plan.models}")
    print(f"  tasks   ({len(plan.tasks)}): suite={plan.suite}, e.g. {plan.tasks[:3]} ...")
    print("  --- experiment_runs to INSERT ---")
    print(f"  runs    ({plan.n_runs}): done={plan.n_done}  error={plan.n_error}")
    # show a couple of sample rows
    print("  sample run_ids:")
    for (m, t, s), _c in list(plan.exp.cells.items())[:3]:
        rid = _deterministic_run_id(plan.exp.slug, m, t, plan.config_hash, s)
        print(f"    {rid}  model={m} task={t} seed={s}")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--experiment", required=True, help="EXP slug, e.g. EXP-082")
    mode = ap.add_mutually_exclusive_group()
    mode.add_argument("--dry-run", action="store_true", default=True, help="(default) report only")
    mode.add_argument(
        "--validate-rollback",
        action="store_true",
        help="do the full insert then ROLLBACK (commits nothing; proves FKs resolve)",
    )
    mode.add_argument("--apply", action="store_true", help="COMMIT the backfill (durable)")
    ap.add_argument(
        "--i-understand-fk",
        action="store_true",
        help="required with --apply: acknowledges creating models/tasks FK rows",
    )
    args = ap.parse_args()

    try:
        exp = _load_disk(args.experiment)
    except RefusedClass as e:
        print(f"REFUSED: {e}", file=sys.stderr)
        return 2
    except FileNotFoundError as e:
        print(f"ERROR: {e}", file=sys.stderr)
        return 1

    dsn = get_settings().pg_dsn

    if args.apply:
        if not args.i_understand_fk:
            print(
                "REFUSED: --apply requires --i-understand-fk (FK rows will be created).",
                file=sys.stderr,
            )
            return 2
        with psycopg.connect(dsn) as conn, conn.cursor() as cur:
            plan = _build_plan(cur, exp)
            _print_plan(plan)
            counts = _apply_plan(cur, plan)
            conn.commit()
        print(f"\nAPPLIED + COMMITTED: {counts}")
        return 0

    if args.validate_rollback:
        with psycopg.connect(dsn) as conn, conn.cursor() as cur:
            plan = _build_plan(cur, exp)
            _print_plan(plan)
            counts = _apply_plan(cur, plan)
            # verify what lab exp list would show, inside the txn
            cur.execute(
                "SELECT status, total_cells FROM experiments WHERE experiment_id = %s",
                (plan.experiment_id,),
            )
            st, tc = cur.fetchone()
            cur.execute(
                "SELECT COUNT(*) FROM experiment_runs WHERE experiment_id = %s",
                (plan.experiment_id,),
            )
            n = cur.fetchone()[0]
            print(
                f"\n  IN-TXN VERIFY: experiments.status={st} total_cells={tc} "
                f"| experiment_runs count={n}"
            )
            print(f"  would-create counts: {counts}")
            conn.rollback()
            print("  ROLLED BACK — nothing committed.")
        return 0

    # dry-run
    with psycopg.connect(dsn) as conn, conn.cursor() as cur:
        plan = _build_plan(cur, exp)
        _print_plan(plan)
    print("\nDRY-RUN — no writes. Use --validate-rollback to prove FKs, --apply to commit.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
