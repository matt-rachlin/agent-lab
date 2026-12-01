# LABJOBS_EXEMPT: one-shot S3 read of 128 traces, sub-minute.
"""Materialize EXP-018 (COMP-SCOUT-SYNTH-001) researcher-arm answers into
analysis/exp-032/candidate_answers.json as {task_slug: {seed: answer}}."""

from __future__ import annotations

import json
from pathlib import Path

import psycopg

from lab.core.minio_io import make_minio_client
from lab.core.settings import get_settings

OUT = Path("analysis/exp-032/candidate_answers.json")
EXP_ID = 92  # COMP-SCOUT-SYNTH-001


def researcher_answer(trace_bytes: bytes) -> str | None:
    for line in trace_bytes.decode("utf-8", "replace").splitlines():
        if not line.strip():
            continue
        d = json.loads(line)
        rr = d.get("raw_response") or {}
        pipe = rr.get("pipeline") or {}
        so = pipe.get("stage_outputs") or []
        if so and isinstance(so[0], dict):
            ans = so[0].get("answer")
            if isinstance(ans, str) and ans.strip():
                return ans
    return None


def main() -> int:
    s = get_settings()
    cli = make_minio_client()
    bucket = s.s3_bucket
    rows = []
    with psycopg.connect(s.pg_dsn) as conn, conn.cursor() as cur:
        cur.execute(
            """
            select r.run_id, t.slug, r.seed, r.status, r.trace_path
            from experiment_runs r join tasks t on t.task_id=r.task_id
            where r.experiment_id=%s and r.config->>'name' like 'pipeline%%'
            order by t.slug, r.seed
            """,
            (EXP_ID,),
        )
        rows = cur.fetchall()
    cand: dict[str, dict[str, str]] = {}
    n_ok = n_empty = n_notrace = 0
    per_task: dict[str, int] = {}
    for _run_id, slug, seed, _status, trace_path in rows:
        if not trace_path or not trace_path.startswith("s3://"):
            n_notrace += 1
            continue
        key = trace_path.split(f"s3://{bucket}/", 1)[-1]
        try:
            obj = cli.get_object(bucket, key)
            data = obj.read()
        except Exception as e:
            print(f"FETCH-ERR {slug} seed={seed}: {e}")
            n_notrace += 1
            continue
        ans = researcher_answer(data)
        if ans:
            cand.setdefault(slug, {})[str(seed)] = ans
            per_task[slug] = per_task.get(slug, 0) + 1
            n_ok += 1
        else:
            n_empty += 1
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(cand, indent=1, ensure_ascii=False), encoding="utf-8")
    print(f"rows={len(rows)} ok={n_ok} empty={n_empty} notrace={n_notrace}")
    print(f"tasks_covered={len(cand)} / expected 16")
    for slug in sorted(per_task):
        print(f"  {slug}: {per_task[slug]}/8 seeds")
    total_chars = sum(len(v) for m in cand.values() for v in m.values())
    print(f"wrote {OUT}  total_answer_chars={total_chars}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
