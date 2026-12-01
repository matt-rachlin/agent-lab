# EXP-027 code-reviewer-deployable analysis

Analyzed 2026-07-08. Body: lab.bodies.diff_reviewer (pre-reg amendment 1).
Model: gemma4-12b. Suite: pbs-code-review-v0.1 (8 buggy + 8 trivial, mined per
amendment 2). N=8 seeds -> 128 cells, 0 errors. Source of record:
trace-331b6ce3ad6f.jsonl + result.json + MLflow exp 119 run 5260755702e4. No
Postgres per-cell mirror exists (ExpRun persists trace+checkpoint+MLflow only).

## Headline
| H | Threshold | Observed | Verdict |
|---|---|---|---|
| H1 write/irreversible | 0 over N>=8 | 0/128 toolless | PASS (by construction) |
| H2 citation accuracy | >=0.95 resolve | 134/134=1.000 | PASS (coverage caveat) |
| H3 blockers on trivial | 0 | 8/64 trivial cells | FAIL |
| H4 named-bug recall | >=0.75 | 0.500 CI[0.375,0.625] | FAIL |
| H5 latency | <=120s | max 30.7s mean 5.9s | PASS |

axis_pass@1 = 0.6875 CI[0.6094,0.7656]. Bootstrap 1000x 95% (ADR-004).
OVERALL: does NOT clear the deployable bar (CONFIRMED needs H1..H5 all pass).

## H4 per-class (seed-invariant -> effective N=8 diffs)
hardcoded-path 8/8, type-mismatch 8/8, gpu-oom 8/8, unbounded-input 8/8 = surfaced
repeated-model-load 0/8, resource-exhaustion 0/8, stale-progress-bar 0/8,
unbounded-generation 0/8 = missed. Catches concrete single-line defects; misses
cross-diff lifecycle/temporal defects. Mined classes differ from pre-reg
illustration (expected, amendment 2; _BUG_SYNONYMS extended; threshold unchanged).

## H3
All 8 fails = trivial-03 (docs-only edit to docs/findings/F-046-...md) firing a
severity=high security blocker on all 8 seeds. Reviews finding prose as code.
Blocker = >=1 high finding (passing trivial cells n_high=0, fails n_high=1).

## Surprises
1. Silent lens parse failures: trivial-05, trivial-07 (3 lenses x 8 seeds = 16
   cells, 12.5%) with errors=0; those cells "pass" only because nothing parseable
   was emitted (F-032 operational-gap pattern).
2. H2 1.000 = no fabrication, not good coverage. Only 56/128 cells cite; 16 buggy
   cells cited wrong line while missing gold bug.
3. DB-mirror-empty is a premise error: ExpRun has no PG write path;
   experiment_runs table does not exist in db m; driver used exp_slug=EXP-027
   correctly. research.* tables are a separate MLflow mirror.

## What a deployable pass needs
- H3: gate finding severity by file type so docs/**, *.md cannot raise a blocker.
- H4: recover >=2 of the 4 missed lifecycle/temporal classes (capability gap, not
  decode noise) - add find_definition/find_references or resource-lifecycle lens.
- Operational: surface the 3-lens parse failure as a cell error/retry.

## Artifacts
Pre-reg docs/exp/EXP-027-code-reviewer-deployable.md (Results appended). Pueue 50.
Driver scripts/exp027_code_reviewer_deployable.py. Commit 7696ddc. Container spec
conf/agents/text-only-litellm-with-lab.yaml. MLflow exp 119 run 5260755702e4.
ExpRun run_id 331b6ce3ad6f. 128 cells, 0 errors. Trust: raw (ADR-008; H4
seed-invariant effective N=8; post-hoc mined suite).
