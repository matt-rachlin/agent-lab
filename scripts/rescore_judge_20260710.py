"""Re-score pre-fix judge metrics from persisted evidence (2026-07-10 wave 4).

Context: commit 27339b5 fixed the CRITICAL judge-score collapse — before it,
every rubric-compliant JSON judge reply (1-5 scale) was clamped to 1.0 by
``parse_judge_response`` before the scale was applied. Suspect experiments:
EXP-002 / EXP-002b / EXP-003b / EXP-006 / EXP-006b / EXP-013 / EXP-020
(slug RAG-HELD-OUT-001) and finding F-006.

This script re-scores WITHOUT any new LLM calls, by re-parsing whatever
judge output text was actually persisted:

1. Enumerates every judged cell (``agent_logs.turns -> score_breakdown`` for
   the ``trajectory_judge`` / ``faithfulness`` metrics) for the affected
   experiments.
2. Attempts recovery of the raw 1-5 score from the persisted ``explanation``
   via the corrected parser (``parse_judge_score`` + ``rescale_to_unit``,
   scale ``one_to_five``). Recovery is gated on an explicit ``score: N`` /
   ``"score": N`` pattern being present — the parser's leading-number
   fallback is deliberately NOT trusted on prose reasoning text.
3. Samples trace JSONLs from MinIO per experiment to verify (for the record)
   that raw judge replies were not persisted in traces either.
4. Emits ``analysis/rescore-judge-2026-07-10/{rescore_data.json,
   coverage.csv, cells.csv}`` for the report.

Persisted-evidence model (verified 2026-07-10): the pre-fix pipeline stored
only ``{value (post-clamp), explanation (reasoning sentence)}`` per judged
cell; inspect ``.eval`` logs were written to a TemporaryDirectory and
deleted (see ``lab/sweep/runner/agent_cell.py``); ``eval_results`` has no
rows for these experiments; ``llm_call_trace`` is empty; MinIO holds only
``trajectory.jsonl`` per run (no judge records).
"""

# LAB_GATES: exempt=persistence,containerization reason=read-only re-analysis of persisted rows; no cells dispatched, no agent surface

from __future__ import annotations

import csv
import json
import re
from collections import Counter, defaultdict
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

import psycopg
from psycopg.rows import dict_row

from lab.core.settings import get_settings
from lab.eval.judge import parse_judge_score, rescale_to_unit
from lab.platform.labjobs import Job

#: exp label (as used in docs) -> experiments.slug in the lab DB
EXPERIMENTS: dict[str, str] = {
    "EXP-002": "EXP-002",
    "EXP-002b": "EXP-002b",
    "EXP-003b": "EXP-003b",
    "EXP-006": "EXP-006",
    "EXP-006b": "EXP-006b",
    "EXP-013": "EXP-013",  # abandoned; expect zero judged cells (verified below)
    "EXP-020": "RAG-HELD-OUT-001",
}

METRICS = ("trajectory_judge", "faithfulness")

#: Recovery gate: the persisted explanation must carry an explicit score
#: pattern before we let the tolerant parser near it. Prose reasoning that
#: merely *starts* with a digit must not be "recovered".
_SCORE_PATTERN = re.compile(r"[\"']?score[\"']?\s*[:=]\s*-?[0-9]", re.IGNORECASE)

OUT_DIR = Path(__file__).resolve().parent.parent / "analysis" / "rescore-judge-2026-07-10"

_CELL_SQL = """
SELECT e.slug AS exp_slug,
       m.litellm_id AS model,
       t.slug AS task,
       r.seed AS seed,
       r.config->>'name' AS condition,
       r.trace_path AS trace_path,
       a.turns->'score_breakdown' AS sb
FROM agent_logs a
JOIN experiment_runs r ON r.run_id = a.run_id
JOIN experiments e ON e.experiment_id = r.experiment_id
JOIN models m ON m.model_id = r.model_id
JOIN tasks t ON t.task_id = r.task_id
WHERE e.slug = ANY(%s)
ORDER BY e.slug, m.litellm_id, t.slug, r.seed
"""


@dataclass
class JudgedCell:
    exp: str
    metric: str
    model: str
    task: str
    seed: int
    condition: str | None
    persisted_value: float | None
    explanation: str | None
    status: str  # RECOVERED | PINNED_UNRECOVERABLE | NOANSWER_EMPTY |
    #              NOANSWER_UNPARSEABLE | JUDGE_ERROR | ZERO_UNRECOVERABLE |
    #              FRACTIONAL_AMBIGUOUS
    rescored_value: float | None


def _classify(value: float | None, explanation: str | None) -> tuple[str, float | None]:
    """Map a persisted (value, explanation) pair onto corrected-parser semantics."""
    text = (explanation or "").strip()
    if text and _SCORE_PATTERN.search(text):
        parsed = parse_judge_score(text)
        if parsed is not None:
            raw, _ = parsed
            return "RECOVERED", rescale_to_unit(raw, "one_to_five")
    if text == "empty judge response":
        return "NOANSWER_EMPTY", None
    if text.startswith("unparseable:"):
        return "NOANSWER_UNPARSEABLE", None
    if value is None:
        return "JUDGE_ERROR", None
    if value >= 1.0:
        # Pre-fix clamp: any rubric-compliant JSON reply with score in
        # {1..5} landed here. Raw score is unknowable from persisted data.
        return "PINNED_UNRECOVERABLE", None
    if value == 0.0:
        return "ZERO_UNRECOVERABLE", None
    return "FRACTIONAL_AMBIGUOUS", None


def fetch_cells(slugs: list[str]) -> list[dict[str, Any]]:
    with (
        psycopg.connect(get_settings().pg_dsn) as conn,
        conn.cursor(row_factory=dict_row) as cur,
    ):
        cur.execute(_CELL_SQL, (slugs,))
        return list(cur.fetchall())


def sample_trace_check(rows: list[dict[str, Any]], per_exp: int = 3) -> dict[str, dict[str, Any]]:
    """Download a few trace JSONLs per experiment; confirm no judge records."""
    from lab.core.minio_io import make_minio_client

    client = make_minio_client()
    picked: dict[str, list[str]] = defaultdict(list)
    for row in rows:
        exp = row["exp_slug"]
        tp = row["trace_path"]
        if tp and tp.startswith("s3://") and len(picked[exp]) < per_exp and tp not in picked[exp]:
            picked[exp].append(tp)
    result: dict[str, dict[str, Any]] = {}
    for exp, paths in picked.items():
        record_types: set[str] = set()
        judge_text_found = False
        for tp in paths:
            bucket, _, key = tp.removeprefix("s3://").partition("/")
            resp = client.get_object(bucket, key)
            try:
                data = resp.read().decode("utf-8")
            finally:
                resp.close()
                resp.release_conn()
            for line in data.splitlines():
                try:
                    obj = json.loads(line)
                except json.JSONDecodeError:
                    continue
                record_types.add(str(obj.get("type")))
                if "judge" in line.lower():
                    judge_text_found = True
        result[exp] = {
            "sampled": len(paths),
            "record_types": sorted(record_types),
            "judge_reply_in_trace": judge_text_found,
        }
    return result


def main() -> None:
    slugs = list(EXPERIMENTS.values())
    with Job("rescore-judge-2026-07-10") as job:
        rows = fetch_cells(slugs)
        bar = job.bar("cells", total=max(1, len(rows)))

        cells: list[JudgedCell] = []
        for i, row in enumerate(rows):
            sb = row["sb"] or {}
            for metric in METRICS:
                entry = sb.get(metric)
                if entry is None:
                    continue
                raw_v = entry.get("value")
                value = float(raw_v) if raw_v is not None else None
                explanation = entry.get("explanation")
                status, rescored = _classify(value, explanation)
                cells.append(
                    JudgedCell(
                        exp=row["exp_slug"],
                        metric=metric,
                        model=row["model"],
                        task=row["task"],
                        seed=int(row["seed"]),
                        condition=row["condition"],
                        persisted_value=value,
                        explanation=explanation,
                        status=status,
                        rescored_value=rescored,
                    )
                )
            bar.update(i + 1)

        trace_check = sample_trace_check(rows)

        # ---- aggregations -------------------------------------------------
        coverage: dict[tuple[str, str], Counter[str]] = defaultdict(Counter)
        for c in cells:
            coverage[(c.exp, c.metric)][c.status] += 1

        cov_rows: list[dict[str, Any]] = []
        for (exp, metric), counts in sorted(coverage.items()):
            judged = sum(counts.values())
            recovered = counts.get("RECOVERED", 0)
            cov_rows.append(
                {
                    "exp": exp,
                    "metric": metric,
                    "judged_cells": judged,
                    "recovered": recovered,
                    "pct_recoverable": round(100.0 * recovered / judged, 1) if judged else 0.0,
                    **{
                        k: counts.get(k, 0)
                        for k in (
                            "PINNED_UNRECOVERABLE",
                            "NOANSWER_EMPTY",
                            "NOANSWER_UNPARSEABLE",
                            "JUDGE_ERROR",
                            "ZERO_UNRECOVERABLE",
                            "FRACTIONAL_AMBIGUOUS",
                        )
                    },
                }
            )

        # original-vs-rescored per (exp, metric, model, condition) — the
        # granularity the original analyses reported at.
        groups: dict[tuple[str, str, str, str], list[JudgedCell]] = defaultdict(list)
        for c in cells:
            groups[(c.exp, c.metric, c.model, c.condition or "-")].append(c)
        group_rows: list[dict[str, Any]] = []
        for (exp, metric, model, condition), cs in sorted(groups.items()):
            persisted = [c.persisted_value for c in cs if c.persisted_value is not None]
            rescored = [c.rescored_value for c in cs if c.rescored_value is not None]
            group_rows.append(
                {
                    "exp": exp,
                    "metric": metric,
                    "model": model,
                    "condition": condition,
                    "n_judged": len(cs),
                    "original_mean": round(sum(persisted) / len(persisted), 4)
                    if persisted
                    else None,
                    "original_pass_rate": round(
                        sum(1 for v in persisted if v >= 1.0) / len(persisted), 4
                    )
                    if persisted
                    else None,
                    "rescored_mean": round(sum(rescored) / len(rescored), 4) if rescored else None,
                    "n_rescored": len(rescored),
                }
            )

        # missing experiments (registered but zero judged cells / zero runs)
        judged_exps = {c.exp for c in cells}
        absent = [s for s in slugs if s not in judged_exps]

        OUT_DIR.mkdir(parents=True, exist_ok=True)
        with (OUT_DIR / "rescore_data.json").open("w") as fh:
            json.dump(
                {
                    "generated": "2026-07-10",
                    "fix_commit": "27339b5",
                    "experiments": EXPERIMENTS,
                    "coverage": cov_rows,
                    "groups": group_rows,
                    "trace_sample_check": trace_check,
                    "experiments_with_zero_judged_cells": absent,
                },
                fh,
                indent=1,
            )
        with (OUT_DIR / "coverage.csv").open("w", newline="") as fh:
            w = csv.DictWriter(fh, fieldnames=list(cov_rows[0].keys()))
            w.writeheader()
            w.writerows(cov_rows)
        with (OUT_DIR / "cells.csv").open("w", newline="") as fh:
            w = csv.DictWriter(fh, fieldnames=list(asdict(cells[0]).keys()))
            w.writeheader()
            w.writerows(asdict(c) for c in cells)

        print(f"judged cells: {len(cells)} across {sorted(judged_exps)}")
        print(f"experiments with zero judged cells: {absent}")
        for r in cov_rows:
            print(
                f"{r['exp']:<18} {r['metric']:<17} judged={r['judged_cells']:>4} "
                f"recovered={r['recovered']} ({r['pct_recoverable']}%)"
            )
        print(f"trace sample check: {json.dumps(trace_check)}")
        print(f"wrote {OUT_DIR}/rescore_data.json, coverage.csv, cells.csv")


if __name__ == "__main__":
    main()
