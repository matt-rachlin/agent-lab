# EXP-076-BFCL-AST-LOCAL — readout

Subject qwen3-8b · bfcl-v3-ast · 100 tasks × 8 seeds = 800 cells (all `done`) · DB exp 196 · MLflow 185 · pueue 343 · commit 86f64d82.
Evaluator `bfcl_ast_match` (deterministic AST, no judge), applied inline during the sweep (800/800 in eval_results).
Collapse preflight PASS (emission 1.0) — run is non-degenerate; the scores below bear it out.

## Headline (per hypothesis)

| H | Metric | Gate | Value | CI 95% | Verdict |
|---|---|---|---|---|---|
| H1 | overall pass@1 (capability band) | point ∈ [0.65,0.92] AND CI_lo ≥ 0.60 | 0.859 | [0.790, 0.923] | **PASS** |
| H2 | overall pass@1 (scoreboard-candidate bar) | ≥ 0.75 AND CI_lo ≥ 0.70 | 0.859 | [0.790, 0.923] | **PASS** |
| H3 | per-category spread | max−min ≤ 0.25 | 0.175 | — | **PASS** |

pass^8 mean = 0.85 over 100 tasks (high reliability; greedy re-runs). CI is cluster-bootstrap over the 100 tasks (ADR-004; seed=2026), effective_n = 100.

## Per-category

| Category | pass@1 | CI 95% |
|---|---|---|
| simple | 0.920 | [0.800, 1.000] |
| multiple | 0.840 | [0.680, 0.960] |
| parallel | 0.925 | [0.810, 1.000] |
| parallel_multiple | 0.750 | [0.580, 0.910] |

Weakest category `parallel_multiple` (0.75) — within the H3 spread gate; report-only callout.

## Verdict

**CONFIRMED + STRONG.** All 3 gated hypotheses pass. This is the clean capability-row candidate.

## Trust-readiness

Local subject ✓ · pre-registered ✓ · N=8 ✓ · deterministic evaluator ✓ · non-degenerate ✓.
Current ceiling `validity_passed`. **Eligible to climb toward `verified`** via the BFCL battery
(`scripts/cand_battery_promote.py`, 16-seed floor) — the verified floor lives THERE, not in this run.
Feeds the **capability axis** of the gold-G qwen3-8b scoreboard row-set.
Certify action: promote to `validity_passed`, queue the battery for the verified lift.

## Source artifacts

Cells 800 · MLflow run_ids per-cell (min 000f9f3b… / max ff8f5ce0…) · manifest_sha 0006e867… · bfcl_dataset_revision 61fc0608.
