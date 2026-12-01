# EXP-029c cap-scan judge evaluator — diagnostic 2026-06-18

## TL;DR

The "I/O-blocked" judge evaluator referenced in `docs/log/2026-06-17.md`
(in-flight item 3) and carried forward in `docs/log/2026-06-18.md`
("Tomorrow" item 4) **completed successfully on 2026-06-17 at ~05:26 EDT**,
roughly 2.5 hours after dispatch (started ~02:58 EDT). No restart needed.
F-026 v3 was already updated with the "amendment v2 — full judge eval
complete" section.

## What was running

`lab eval apply BAKEOFF-TIER1-001 --workers 4`, dispatched in the
background (not via pueue) on 2026-06-17 ~02:58 EDT to score the 256
cap-scan cells against `llm_judge_research_grounded` (evaluator_id
32042).

Cap-scan layout: 4 caps (8/16/30/60) × 2 models (gpt-oss-120b-cloud,
minimax-m3-cloud) × 4 tasks × 8 seeds = 256 cells.

## State now

| Check | Result |
|---|---|
| Process in `ps` | None — no live `lab eval apply` or `lab sweep` proc |
| pueue 187 (sweep run) | `Success`, ended 2026-06-17 02:57:21 |
| `llm_judge_research_grounded` rows on cap-scan cells | **256/256 (100%)** |
| Last judge evaluator write | `2026-06-17 05:26:27.93 EDT` |
| F-026 v3 amendment v2 section | Present, with full rubric table |

```sql
SELECT
  r.config->'extra'->>'task_max_turns_override' AS cap,
  COUNT(DISTINCT r.run_id) FILTER (WHERE er.evaluator_id = 32042) AS research_grounded_judge,
  COUNT(DISTINCT r.run_id) AS total_done
FROM experiment_runs r
LEFT JOIN eval_results er ON r.run_id = er.run_id
WHERE r.experiment_id = 97
  AND r.status = 'done'
  AND r.config->'extra'->>'task_max_turns_override' IS NOT NULL
GROUP BY 1 ORDER BY 1;
```

| cap | research_grounded_judge | total_done |
|---|---:|---:|
| 8 | 64 | 64 |
| 16 | 64 | 64 |
| 30 | 64 | 64 |
| 60 | 64 | 64 |

## Why the 6/17 log called it I/O-blocked

The 6/17 evening log was written before the eval finished. At the time
of the entry (~01:00-02:00 EDT window), deterministic evaluators had
landed but judge rows hadn't appeared yet, so the process looked stuck.
In reality the judge pass was simply running serially through the
remaining cells and finished ~3 hours later.

## Not the missing piece

`llm_judge_quality` (evaluator_id 12, the legacy quality axis) has zero
rows on the 256 cap-scan cells. That is by design — F-026 v3's
amendment uses `llm_judge_research_grounded` (the EXP-029-aware rubric
with citation + judge sub-axes). The legacy quality judge was not in
the cap-scan eval plan and shouldn't be restarted as part of this work.

## Decision

**Leave alone — already completed.** No restart, no kill, no rate-limit
needed.

## Recommendation for orchestrator

Strike "EXP-029c judge eval restart" from `docs/log/2026-06-18.md`
"Tomorrow" item 4 (or mark it landed) — the work was completed and
captured in F-026 v3 amendment v2 on 2026-06-17. The cap-confound
verdict (minimax-m3-cloud@cap60 as EXP-030 candidate) is already in
finding and was the basis for the EXP-030 v1/v2 dispatches the same day.

## pueue task IDs touched

None. Only inspected (`pueue status`, `pueue log 187`).
