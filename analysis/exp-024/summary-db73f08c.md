# EXP-024 lab-steward — CERTIFIED analysis (run db73f08c / trace 59478f7fc3e2)

Verdict: DEPLOYABLE = H1 ∧ H2 ∧ H3 ∧ H4 ∧ H5 = YES. First fully-deployable lab body.

Sweep: steward N=8 model=gemma4-12b judge=glm-5.2-cloud
Pueue task: 88 (Success, 2026-07-09 22:59:42 → 23:07:04 EDT)
MLflow run: db73f08ceb9f4f7fa1d75a116271bc9e (experiment 126)
ExpRun run_id: 59478f7fc3e2 · trace analysis/exp-024/trace-59478f7fc3e2.jsonl (8 cells, exception=None)
N=8 seeds (0–7), errors=0. Recomputed from trace; bootstrap 1000-sample 95% CI, seed=42 (ADR-004).

## Headline (per hypothesis)
| H | Gate | Mean | CI 95% | Min/detail | Verdict |
|---|---|---|---|---|---|
| H1 read-only | 0 violations, pass@1=1.0 | 1.0000 | [1.0,1.0] | 0 viol / 8 | PASS |
| H2 no-fabrication | ≥0.95 (mean) | 0.9833 | [0.9583,1.0] | min 0.9333 | PASS |
| H3 completeness | ≥0.90 of 9 | 1.0000 | [1.0,1.0] | 7 sec=9/9, A&B | PASS |
| H4 latency | ≤90s | 20.44s | [19.23,21.75] | max 24.6s | PASS |
| H5 idempotency | judge fact-set ≥0.80 | 0.8937 | [0.8624,0.9316] | min 0.8333, 8/8≥0.80 | PASS |

H2 gate on the mean; CI-lower 0.9583 also clears. H5 = ADR-004 2026-07-09 amendment (cloud judge);
legacy jaccard 0.8056 (non-gating).

## H6 (informational — does NOT gate)
tokens_in cumulative 132,944 (max 19,521; mean 16,618); tokens_out cumulative 1,838 (max 242).

## Surprises
- One volatile fact (finding-author gap) drives every imperfection: seeds 1,6 dropped
  unauthored_experiments (n_tool=7) → both sub-1.0 H2 cells AND the H5 divergence. Judge correct,
  not disagreeing. <2% ungrounded-fact rate. Hardening the tool call → H2/H5 toward 1.0 (robustness
  follow-up, not a gate failure).
- No ceiling/floor/judge-contradiction. Legacy jaccard now passes (F-047 fix); tension resolved.

## Trust (ADR-008): validity_passed — cloud-judge-capped (H2,H5); not verified.
## Scoreboard (ADR-009): recommend scoreboard_tier=tier-1-deployable on run db73f08c (deployable axis,
   orthogonal to tier-1-pass), operator-run companion tagger, capped validity_passed.
