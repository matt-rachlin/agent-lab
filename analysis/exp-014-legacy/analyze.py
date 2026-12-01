# ruff: noqa: S310  # fixed loopback MLflow endpoint, not user input
#!/usr/bin/env python3
"""EXP-014 / ARCH-BENCH-001 legacy readout (READ-ONLY analysis).

Reads:
  - runs_raw.csv  (dumped from Postgres db 'lab', experiment_id=60)
  - MLflow REST on :5050 for the per-run `score` metric (1.0 == pass)

Writes:
  - readout.json  (machine-readable)
Everything is regenerable by re-running this script (after re-dumping runs_raw.csv).
Trust cap: legacy/pre_registered=False -> HYPOTHESIS-GENERATING (ADR-008 validity_passed max).
"""

from __future__ import annotations

import csv
import json
import sys
import urllib.request
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, "/data/lab/code/packages/lab-sweep/src")
from lab.analyze.stats import (
    bootstrap_ci,
    cluster_bootstrap_ci,
    pass_caret_k,
)

HERE = Path("/data/lab/code/analysis/exp-014-legacy")
MLFLOW = "http://localhost:5050"
BOOT_SEED = 20260714  # fixed for reproducible CIs


def fetch_mlflow_scores(run_ids: set[str]) -> dict[str, float]:
    """run_name(==our run_id) -> score metric, searching MLflow exp 64."""
    scores: dict[str, float] = {}
    token = None
    body = {"experiment_ids": ["64"], "max_results": 1000}
    while True:
        if token:
            body["page_token"] = token
        req = urllib.request.Request(
            f"{MLFLOW}/api/2.0/mlflow/runs/search",
            data=json.dumps(body).encode(),
            headers={"Content-Type": "application/json"},
        )
        with urllib.request.urlopen(req, timeout=60) as r:
            payload = json.load(r)
        for run in payload.get("runs", []):
            name = run["info"].get("run_name", "")
            sc = None
            for mtr in run["data"].get("metrics", []):
                if mtr["key"] == "score":
                    sc = float(mtr["value"])
                    break
            if name in run_ids and sc is not None:
                scores[name] = sc
        token = payload.get("next_page_token")
        if not token:
            break
    return scores


def main() -> None:
    rows: list[dict] = []
    with open(HERE / "runs_raw.csv") as f:
        for row in csv.DictReader(f):
            rows.append(row)

    run_ids = {r["run_id"] for r in rows}
    scores = fetch_mlflow_scores(run_ids)

    # Attach pass/fail. A run "passed" iff MLflow score == 1.0.
    for r in rows:
        r["mlflow_score"] = scores.get(r["run_id"])
        r["passed"] = (r["mlflow_score"] is not None) and (r["mlflow_score"] >= 1.0)

    # Coverage sanity
    done = [r for r in rows if r["status"] == "done"]
    err = [r for r in rows if r["status"] == "error"]
    scored_done = [r for r in done if r["mlflow_score"] is not None]

    # ---- per-model pass rates -------------------------------------------
    # Two treatments of the 7 gpt-oss transport errors:
    #   (a) exclude errors (analyze only completed cells) -- primary
    #   (b) errors == fail (conservative sensitivity)
    def rate(items):
        return (sum(1 for r in items if r["passed"]) / len(items)) if items else None

    models = sorted({r["model"] for r in rows})
    per_model = {}
    for m in models:
        m_done = [r for r in scored_done if r["model"] == m]
        m_all = [r for r in rows if r["model"] == m]  # done+error
        # For treatment (b), error rows have passed=False already.
        passes_excl = [r["passed"] for r in m_done]
        mean_x, lo_x, hi_x, _ = bootstrap_ci(passes_excl, seed=BOOT_SEED)
        passes_incl = [r["passed"] for r in m_all]
        mean_i, lo_i, hi_i, _ = bootstrap_ci(passes_incl, seed=BOOT_SEED)

        # Cluster bootstrap by task (seeds within a task are correlated).
        cb = cluster_bootstrap_ci(
            [1.0 if r["passed"] else 0.0 for r in m_done],
            [r["task"] for r in m_done],
            seed=BOOT_SEED,
        )
        per_model[m] = {
            "n_cells_total": len(m_all),
            "n_done_scored": len(m_done),
            "n_error": sum(1 for r in m_all if r["status"] == "error"),
            "pass_rate_exclude_errors": round(mean_x, 4),
            "ci95_exclude_iid": [round(lo_x, 4), round(hi_x, 4)],
            "pass_rate_errors_as_fail": round(mean_i, 4),
            "ci95_errorsfail_iid": [round(lo_i, 4), round(hi_i, 4)],
            "cluster_bootstrap_by_task": {
                "mean": round(cb.mean, 4),
                "ci95": [round(cb.ci_lo, 4), round(cb.ci_hi, 4)],
                "effective_n_tasks": cb.effective_n,
                "n_obs": cb.n_obs,
            },
        }

    # ---- per category ----------------------------------------------------
    cats = sorted({r["category"] for r in rows})
    per_cat = {}
    for m in models:
        per_cat[m] = {}
        for c in cats:
            items = [r for r in scored_done if r["model"] == m and r["category"] == c]
            all_items = [r for r in rows if r["model"] == m and r["category"] == c]
            per_cat[m][c] = {
                "pass_rate": round(rate(items), 4) if items else None,
                "n_scored": len(items),
                "n_total": len(all_items),
                "n_error": sum(1 for r in all_items if r["status"] == "error"),
            }

    # ---- pass^k per task (k=3, all 3 seeds must pass) --------------------
    by_cell: dict[tuple[str, str], list[bool]] = defaultdict(list)
    for r in scored_done:
        by_cell[(r["model"], r["task"])].append(r["passed"])
    passk = {}
    for m in models:
        cell_pk = []
        for (mm, task), passes in by_cell.items():
            if mm != m:
                continue
            pk = pass_caret_k(passes, 3)  # None if <3 seeds
            cell_pk.append((task, len(passes), pk))
        # mean pass^3 over cells that have all 3 seeds
        eligible = [pk for (_, n, pk) in cell_pk if pk is not None]
        passk[m] = {
            "mean_pass_caret_3": round(sum(eligible) / len(eligible), 4) if eligible else None,
            "n_tasks_with_3_seeds": len(eligible),
            "n_tasks_partial": sum(1 for (_, n, pk) in cell_pk if pk is None),
            "n_tasks_all3_pass": sum(1 for (_, _, pk) in cell_pk if pk == 1.0),
            "n_tasks_all3_fail": sum(
                1 for (t, n, pk) in cell_pk if n == 3 and pk == 0.0 and not any(by_cell[(m, t)])
            ),
        }

    # ---- H1: gpt-oss - granite (pass@1 mean), paired-by-task difference --
    # Build per-task mean pass for each model over shared tasks (exclude errors).
    task_mean: dict[str, dict[str, float]] = defaultdict(dict)
    task_n: dict[str, dict[str, int]] = defaultdict(dict)
    for m in models:
        for (mm, task), passes in by_cell.items():
            if mm != m:
                continue
            task_mean[task][m] = sum(passes) / len(passes)
            task_n[task][m] = len(passes)
    g = "granite4"
    o = "gpt-oss"
    shared = [t for t in task_mean if g in task_mean[t] and o in task_mean[t]]
    diffs = [task_mean[t][o] - task_mean[t][g] for t in shared]
    # cluster/paired bootstrap on the per-task difference
    cb_diff = cluster_bootstrap_ci(diffs, shared, seed=BOOT_SEED)
    h1 = {
        "n_shared_tasks": len(shared),
        "mean_pass_gpt_oss": round(sum(task_mean[t][o] for t in shared) / len(shared), 4),
        "mean_pass_granite": round(sum(task_mean[t][g] for t in shared) / len(shared), 4),
        "mean_diff_oss_minus_granite": round(cb_diff.mean, 4),
        "diff_ci95_cluster_by_task": [round(cb_diff.ci_lo, 4), round(cb_diff.ci_hi, 4)],
        "effective_n_tasks": cb_diff.effective_n,
        "threshold_confirm": 0.094,
    }

    result = {
        "meta": {
            "experiment_db_id": 60,
            "experiment_slug": "ARCH-BENCH-001",
            "registration_slug": "EXP-014 (db exp 45, mlflow exp 48, abandoned)",
            "mlflow_experiment_runs_landed_in": 64,
            "suite": "pbs-agent-hard-v0.1",
            "seeds": [1, 2, 3],
            "trust": "raw (legacy=True, pre_registered=False) -> capped validity_passed",
            "readout_class": "HYPOTHESIS-GENERATING (not confirmatory)",
            "boot_seed": BOOT_SEED,
            "pass_definition": "MLflow metric score == 1.0",
        },
        "coverage": {
            "n_rows": len(rows),
            "n_done": len(done),
            "n_error": len(err),
            "n_done_with_mlflow_score": len(scored_done),
            "n_done_missing_score": len(done) - len(scored_done),
        },
        "per_model": per_model,
        "per_category": per_cat,
        "pass_caret_3": passk,
        "H1_moe_gt_ssm": h1,
    }

    (HERE / "readout.json").write_text(json.dumps(result, indent=2))
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
