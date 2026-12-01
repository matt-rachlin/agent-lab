# EXP-025 finding-drafter-deployable analysis

Analyzed 2026-07-09. Body: lab.bodies.drafter. Model gemma4-12b; judge glm-5.2-cloud.
5 verified findings × N=8 = 40 cells, pueue 66, ExpRun 09e8d85a820b.

## OVERALL: does NOT clear the bar — run INVALID as a capability test (operational).
H1/H5 pass; H4 fails (0.40); H2/H3 unmeasured. Dominant failure: broken in-container
tooling, so the drafter worked from near-empty evidence.

| H | Threshold | Result | Verdict |
|---|---|---|---|
| H1 read-only | 0 violations | 40/40 | PASS (mechanical) |
| H2 grounding (glm-5.2) | ≥0.95 traceable | 0/40 parseable judge verdicts | INCONCLUSIVE (judge broken) |
| H3 acceptance | ≤3 edits | human-gated | NOT SCORED |
| H4 frontmatter valid | 100% | 16/40 = 0.40 | FAIL |
| H5 latency | ≤120s | max 38.8s | PASS |

Determinism: all 8 seeds byte-identical per task → effective N=5 tasks (CIs cluster-
bootstrapped over 5, not 40). trust raw.

## Per-finding
- F-014/F-016 (HARD-BENCH slugs): non-empty BUT content-degraded (read_pre_reg fuzzy-
  failed: slug's plan_path points at a non-existent doc → no hypotheses/metrics). Yet
  these are the ONLY 2 with valid frontmatter (emitted raw ---). Inverse correlation:
  frontmatter-valid ⟂ content-quality.
- F-017/F-020: EMPTY drafts (bailed after 4 tool calls with empty final).
- F-021: valid finding wrapped in a ```markdown fence → byte-0 validator rejects (H4
  FAIL on a one-line fence-strip bug; the content underneath is complete).

## Operational gaps (the invalidators) — ADR-039 container-spec, not model failure
Recorded verbatim in the drafts:
- `analyze_report` → "(unavailable: No such file or directory: 'uv')" — `uv` NOT on PATH
  in text-only-litellm-with-lab.yaml, so `lab analyze report` never ran.
- `mlflow_experiment` → "Connection refused" — MLflow unreachable from container (needs
  tailnet 100.64.0.10, not localhost/host.containers.internal — the recurring pasta gap).
- `read_pre_reg` → "no pre-reg found" for the HARD-BENCH slugs.
- glm-5.2-cloud judge: 0/40 parseable (1/40 truncated mid-JSON); H2 harness broken.

## Fixes needed before re-dispatch (unblock list)
(a) `uv` on container PATH, OR route analyze_report through the venv lab/python directly.
(b) MLflow via tailnet IP in the container env.
(c) drafter suite: use slugs whose pre-reg docs EXIST (or accept degradation for HARD-BENCH).
(d) ```markdown fence-strip before the H4 frontmatter check.
(e) fix the glm-5.2-cloud judge call/parse (0/40 parseable).
Plus: N=8 deterministic → vary temperature or spend budget on more tasks.

## Finding: negative/operational only, importance ~4-5. No capability claim survives.
Hold the writeup for the re-run. Artifacts: per-cell.csv (40 rows), trace-09e8d85a820b.jsonl.
