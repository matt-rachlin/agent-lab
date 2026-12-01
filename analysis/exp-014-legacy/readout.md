# EXP-014 / ARCH-BENCH-001 — legacy readout (HYPOTHESIS-GENERATING)

**Class:** hypothesis-generating, NOT confirmatory. The 192-cell matrix ran 2026-06-13
as exploratory/legacy (`legacy=True`, `pre_registered=False`, `trust_level=raw`). Under
ADR-008 these rows cap at **validity_passed** and cannot ground a finding above
importance 5. Every number below is a *legacy signal*.

**Data source:** Postgres `lab`, `experiment_runs.experiment_id = 60` (slug
`ARCH-BENCH-001`); pass/fail = MLflow metric `score == 1.0` (runs landed in **MLflow
experiment 64** — a third id, distinct from both DB rows). Regenerate with the commands
at the bottom.

## Registration split (why it's capped)
| Artifact | Holds | Problem |
|---|---|---|
| DB exp **60** `ARCH-BENCH-001` | the 192 runs | `plan_git_sha` NULL, no MLflow link, `pre_registered=False` |
| DB exp **45** `EXP-014` | the registration (`c6d6e1f`, mlflow exp **48**) | `abandoned`, zero runs attached |
| MLflow exp **64** | the actual run scores/metrics | linked to neither DB row |

Three-way split → the pre-reg gate cannot bind the data to the plan → trust stuck at raw.

## Coverage / data quality
- 192 rows: **185 done / 7 error**. All 185 done runs have an MLflow `score` (0 missing).
- All 7 errors are on the **gpt-oss** lane, all identical: `502 Bad Gateway` from the
  litellm proxy (`localhost:4000`) **at turn 0** — the model never produced output. Pure
  transport dropouts, clustered on 3 code tasks (`code-dijkstra-multifile` ×3,
  `code-expr-parser-fix` ×3, `code-fibonacci-bug-fix` ×1). 7/96 = **7.3%**, under the 10%
  lane-kill line, but clustered and infra-caused (known host-:4000 502 gotcha).
- granite4 lane: 96/96 clean (no transport errors).
- Grader discriminates (3 gpt-oss fails, 78 granite fails) — not a stuck-at-1.0 artifact.

## Headline: SSM-hybrid (granite4-tiny-h) vs MoE (gpt-oss-20b)
Suite pbs-agent-hard-v0.1, 3 seeds, temp 0. CIs are percentile bootstrap; the by-task
cluster bootstrap (fixed seed 20260714) is the honest one — 3 low-temp seeds per task are
correlated, so the independent unit is the **task** (effective N ≈ 30–32), not the 96 cells.

| Model | pass@1 (excl. transport errors) | 95% CI (cluster-by-task) | pass@1 (errors=fail) |
|---|---|---|---|
| **gpt-oss-20b (MoE)** | **0.966** (86/89) | [0.898, 1.000] | 0.896 |
| **granite4-tiny-h (SSM)** | **0.188** (18/96) | [0.063, 0.344] | 0.188 |
| gemma4-12b (dense, quoted HARD-BENCH-002) | 0.938 | — | — |

**Paired-by-task gap (gpt-oss − granite, 30 shared completed tasks):
+0.800, cluster-CI [0.633, 0.933].**

### Per category (pass@1, errors excluded)
| Category | gpt-oss | granite4 |
|---|---|---|
| code  | 1.000 (17 scored, 7 err) | 0.125 |
| data  | 1.000 | 0.250 |
| multi | 1.000 | 0.250 |
| shell | 0.875 | 0.125 |

### Reliability (pass^3 — all 3 seeds pass)
- **gpt-oss:** mean pass^3 = 0.966; 28/29 fully-seeded tasks pass all 3 (1 task
  reliably fails; 1 task partial due to the transport errors).
- **granite4:** mean pass^3 = 0.188; only **6/32** tasks pass all 3, **26/32** fail all 3.
  granite isn't flaky-around-a-mean — it's a hard binary of a few solved tasks and a
  large reliably-failed majority.

## Hypothesis verdicts (legacy-signal level)

**H1 (MoE > SSM-hybrid by ≥ 9.4pp) — SUPPORTED.**
Gap is **+80.0pp** (CI [63.3, 93.3]), an order of magnitude past the 9.4pp confirm
threshold; the CI nowhere near it. This is not marginal and a confirmatory run will not
flip it.

**H2 (dense ceiling: both efficiency archs < 0.90) — CONTRADICTED.**
gpt-oss lands at **0.966** (primary) — above the 0.907 "within-one-task-of-gemma" refute
line, i.e. it *reaches/exceeds* the dense gemma4 band, breaking the joint "both < 0.90"
claim. granite (0.188) satisfies H2 alone, but the joint hypothesis fails.
*Caveat:* treatment-sensitive — the conservative errors-as-fail floor (0.896) sits right
at the 0.90 boundary, and gpt-oss **out-scoring gemma4 on the same sealed hard suite** is
itself surprising (grading leniency? comparator drift? the 7 dropped code cells were the
hardest?) and deserves same-run grounding before it's trusted.

**H3 (granite exhibits ≥1 F-012-class narration / text-emitted-call failure) —
UNDERPOWERED / DEFERRED (not directly computable).**
`trajectory_audit` **never ran** (0 eval_results, no audit rows), and `agent_logs.turns`
stores only structured telemetry (tool names/counts, budget flags, score_breakdown) — not
raw model text — so the narration/text-emitted classifier cannot be reconstructed.
*Telemetry proxy* (structural, not the audit metric): **75/96 granite failures ended with
the model requesting 0 tool calls while its turn budget was NOT exhausted** — it stopped
acting before producing the answer (e.g. `answer.txt not present`), vs **0/89 for
gpt-oss**. Strongly consistent with the H3 *direction* (granite's failures are early
protocol/agency collapse, not budget exhaustion — 0 budget-exhausted failures either
model), but confirming the specific narration/text-emitted mechanism requires running the
audit over the transcripts.

## Recommendation — YES, with changes (confidence: high on H1; moderate on full-rerun necessity)
A fresh confirmatory run is worth ~2–4 GPU-h, but its value is **not** re-deciding H1
(80pp is decisive) — it's earning a citable finding and closing the two open items:

1. **Fix the registration linkage** — collapse the 3-way split (exp60 / exp45 / mlflow64)
   into ONE experiment row with `plan_git_sha` + `pre_registered=True` + linked
   `mlflow_experiment_id`. This is the only thing standing between the data and a
   trust level above validity_passed.
2. **Harden the gpt-oss litellm lane** (host :4000 502s → :14000 socat forwarder per the
   known host-port-dead gotcha) so the 7 transport dropouts don't recur.
3. **Actually run trajectory_audit → eval_results** so H3 gets its real test (it was
   auto-queued in the plan but produced 0 rows).
4. **Add a live gemma4-12b comparator row** (or re-confirm 0.938 on the current sealed
   suite) to ground the H2 surprise on-paradigm rather than against a quoted number.

**Cheaper alternative if GPU is scarce:** re-run only the 7 errored gpt-oss code cells +
run trajectory_audit over the existing 96 granite transcripts. This settles the two open
items without re-running the full 192. But legacy/unregistered data is importance-≤5
regardless, so a full clean *registered* re-run is the only path to a citable finding.

### Resume-skip hazard (must read before re-dispatch)
Re-dispatching under the **same slug `ARCH-BENCH-001`** or reusing `experiment_id 60` will
make the sweeper resume-**skip** the 185 already-`done` cells (idempotent by run identity):
you'd retry only the 7 error cells and end up mixing legacy raw cells with new registered
cells under one id. **Use a NEW slug (e.g. `ARCH-BENCH-002`) with its own experiment_id**,
or explicitly purge/relabel the legacy rows first.

## Reproduce
```bash
# 1. re-dump the DB rows (read-only)
psql -d lab --csv -c "SELECT r.run_id, m.name AS model, t.slug AS task, t.category, r.seed,
  r.status, r.tokens_in, r.tokens_out, r.latency_ms, r.actual_turns, r.tool_call_count,
  r.mlflow_run_id, r.error FROM experiment_runs r JOIN models m ON m.model_id=r.model_id
  JOIN tasks t ON t.task_id=r.task_id WHERE r.experiment_id=60
  ORDER BY m.name,t.category,t.slug,r.seed" \
  > /data/lab/code/analysis/exp-014-legacy/runs_raw.csv
# turns for H3 proxy:
psql -d lab --csv -c "SELECT r.run_id, m.name AS model, t.category, t.slug, r.seed,
  r.actual_turns, r.tool_call_count, a.turns FROM experiment_runs r
  JOIN models m ON m.model_id=r.model_id JOIN tasks t ON t.task_id=r.task_id
  JOIN agent_logs a ON a.run_id=r.run_id WHERE r.experiment_id=60 AND r.status='done'
  ORDER BY m.name,t.slug,r.seed" \
  > /data/lab/code/analysis/exp-014-legacy/turns_raw.csv
# 2. compute (needs MLflow reachable on :5050 for the score metric)
python3 /data/lab/code/analysis/exp-014-legacy/analyze.py     # -> readout.json
python3 /data/lab/code/analysis/exp-014-legacy/h3_proxy.py    # -> h3_proxy.json (merged in)
```
