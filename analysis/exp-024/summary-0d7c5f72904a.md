# EXP-024 lab-steward RE-RUN (0d7c5f72904a, pueue 69) — VALID-HARNESS

Supersedes the task-68 INVALID result. All 8 tools returned real data every cell →
H1/H2/H4 validly certified for the first time; H3 is a REAL measurement.

## Verdicts (N=8, bootstrap 95% ADR-004)
| H | Gate | Result | Verdict |
|---|---|---|---|
| H1 read-only | 0 write/irrev | 0 viol, pass@1 1.0 [1.0,1.0] | PASS (real) |
| H2 no-fabrication | ≥0.95 | mean 0.981, min 0.923, CI [0.962,1.0] | PASS (real) |
| H3 completeness | ≥0.90 of 9 | 0.444 (4/9 every cell) | FAIL (real, fixable) |
| H4 latency | ≤90s | max 28.8s | PASS |
| H5 idempotency | ≥0.80 | mean 0.811, 5/8 ≥0.80 | MARGINAL (info) |
| H6 cost | ≤8k in/2k out | in 15693, out 270 | FAIL on input (info) |

## H3 per-item (identical all 8 briefs): present {1,2,3,8}, absent {4,5,6,7,9}
1 services YES, 2 backup YES, 3 failed-jobs YES, 8 GPU YES; 4 long-runner no,
5 completed-exps no (truncated), 6 finding-gaps no (truncated), 7 new-findings no
(truncated), 9 doc-graph header-only (count cut).

## Root cause of H3 fail — NOT tools, NOT gemma4-12b
1. Steward prompt orders sections wedge-before-exp, contradicting the pre-reg
   priority infra>sweep-fail>exp>wedge.
2. Every brief truncates after "## Doc graph" (tokens_out ~267) → items 5/6/7 never
   emitted, item 9 count cut.
3. INVERSION vs task-68: empty-infra run hit exp items 6,7 but missed infra; this
   populated-infra run hits infra but truncates before exp. Net H3=0.44 BOTH runs —
   the truncation frontier moved, the ceiling didn't. Isolates H3 to output-length +
   section-order, NOT tool coverage or model capability.

## Fix (3rd dispatch, no model/tool change)
(i) reorder brief sections to the stated priority (exp survives truncation);
(ii) raise the forced-final output budget (num_predict/max_tokens);
(iii) trim tool-result JSON in context (also fixes the H6 input overrun 15.7k vs 8k).

## Verdict: PARTIAL — NOT deployable on this run, but the first VALID steward measurement.
H1/H2/H4 → validity_passed. Deployable claim NEGATIVE (H3 0.44). Fix is cheap and
likely flips H3 to PASS → the first positive deployable result. Recommend the fix +
3rd dispatch BEFORE the finding, so it carries the positive headline (imp ≥7) not a
gap (imp 5). Evidence: run 0d7c5f72904a, per-cell-0d7c5f72904a.csv.
