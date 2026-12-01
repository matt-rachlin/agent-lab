# EXP-D5-rebaseline-2026-06 analysis

Analyzed: 2026-07-08. Sweeps `D5-REBASELINE-BFCL-001` (DB experiment_id 133,
MLflow experiment 116, pueue 47) + `D5-REBASELINE-GEMMA-CAP-001` (DB 134,
MLflow 117, pueue 48). 512/512 cells each, 0 errors, all cells graded by
`bfcl_ast_match` (mechanical AST), all cells stamped `raw -> validity_passed`
via the inline `bfcl_validity` gate (`eval_results.raw->bfcl->valid` present on
1024/1024 cells, none missing). Dispatch commit `3bf41ee`.

Comparators: executed originals `D5-BASELINE-BFCL-001` (DB 68, qwen) and
`D5-BASELINE-BFCL-GEMMA4-001` (DB 71, gemma), sequential-by-id task selection,
run 2026-06-14.

## Headline (per hypothesis)

| H | Gate (pre-reg) | Measured | Verdict |
|---|---|---|---|
| H1 (shift) | >=3pp shift on >=1 category vs sequential baseline | qwen `multiple` -12.5pp; gemma `simple` +12.5pp, `parallel` +12.5pp, `parallel_multiple` -13.3pp | **PASS (point estimate)** — but see caveat: NO per-category delta CI excludes 0 |
| H2 (preservation) | gemma4-12b clears post-stratified floors at >=85% | 448/512 = **0.8750** overall; Wilson 95% [0.844, 0.901] | **PASS** (point-estimate gate as pre-registered; CI lower 0.844 is marginally below 0.85 — the gate did not declare a CI floor) |

**Pre-registered consequence (H1 AND H2 confirmed):** corrected numbers become
the scoreboard baseline; original D5 floors retired. ADR-009 Ratchet
exception (2026-06-15 audit P7.12) covers the qwen downward move.

**H1 caveat (load-bearing):** with 8 tasks/category and a fully deterministic
seed axis (below), the shift resolution is 1 task = 12.5pp — a >=3pp gate is
below measurement resolution and trips on task-resampling noise alone. None of
the per-category deltas' task-cluster bootstrap CIs (B=1000, 95%) exclude 0.
H1 passes as written but does not evidence a *systematic* bias.

## Easy-item-bias verdict (audit P7.12 hypothesis)

**NOT SUPPORTED beyond CI overlap.** The audit predicted sequential-by-id
floors over-state capability (stratified floors should be lower). Observed:

- qwen overall: 0.8613 -> 0.8438 (**-1.8pp**, down — direction consistent, tiny)
- gemma overall: 0.8457 -> 0.8750 (**+2.9pp**, UP — direction opposite)

Both overall deltas are <3pp and well inside their two-sample task-bootstrap
CIs (qwen [-0.203, +0.156]; gemma [-0.127, +0.213]). Per-category shifts go in
both directions within each model. Pattern is consistent with n=8 task
resampling variance, not a systematic easy-item bias. The sequential floors
were not measurably inflated.

## Per-category tables

Wilson 95% CIs are cell-level (n=128) and anti-conservative because cells
cluster by task (seed axis deterministic); cluster CIs are task-level bootstrap
(resample 8 tasks, B=1000, 95%) — the honest interval.

### qwen3-4b-ft-toolcall-q4-latest (D5-BASELINE-BFCL-001 -> D5-REBASELINE-BFCL-001)

| Category | Old | Old Wilson | Old cluster CI | New | New Wilson | New cluster CI | Delta (new-old) | Delta cluster CI | Excl. 0? |
|---|---|---|---|---|---|---|---|---|---|
| simple | 0.8750 | [0.807, 0.922] | [0.625, 1.000] | 0.8750 | [0.807, 0.922] | [0.625, 1.000] | +0.000 | [-0.250, +0.375] | no |
| multiple | 1.0000 | [0.971, 1.000] | [1.000, 1.000] | 0.8750 | [0.807, 0.922] | [0.625, 1.000] | **-0.125** | [-0.375, +0.000] | no |
| parallel | 0.6953 | [0.611, 0.768] | [0.391, 1.000] | 0.7500 | [0.668, 0.817] | [0.375, 1.000] | +0.055 | [-0.383, +0.438] | no |
| parallel_multiple | 0.8750 | [0.807, 0.922] | [0.625, 1.000] | 0.8750 | [0.807, 0.922] | [0.625, 1.000] | +0.000 | [-0.250, +0.375] | no |
| **OVERALL** | **0.8613** | [0.829, 0.889] | [0.738, 0.969] | **0.8438** | [0.810, 0.873] | [0.688, 0.969] | -0.018 | [-0.203, +0.156] | no |

Scoreboard-shape pass^8 (suite vector, C(M,8)/C(N,8)): old 0.3003 -> new 0.2543.

### gemma4-12b (D5-BASELINE-BFCL-GEMMA4-001 -> D5-REBASELINE-GEMMA-CAP-001)

| Category | Old | Old Wilson | Old cluster CI | New | New Wilson | New cluster CI | Delta (new-old) | Delta cluster CI | Excl. 0? |
|---|---|---|---|---|---|---|---|---|---|
| simple | 0.8750 | [0.807, 0.922] | [0.625, 1.000] | 1.0000 | [0.971, 1.000] | [1.000, 1.000] | **+0.125** | [+0.000, +0.375] | no (touches 0) |
| multiple | 0.8750 | [0.807, 0.922] | [0.625, 1.000] | 0.8750 | [0.807, 0.922] | [0.625, 1.000] | +0.000 | [-0.375, +0.375] | no |
| parallel | 0.7500 | [0.668, 0.817] | [0.375, 1.000] | 0.8750 | [0.807, 0.922] | [0.625, 1.000] | **+0.125** | [-0.250, +0.500] | no |
| parallel_multiple | 0.8828 | [0.816, 0.928] | [0.648, 1.000] | 0.7500 | [0.668, 0.817] | [0.375, 1.000] | **-0.133** | [-0.508, +0.234] | no |
| **OVERALL** | **0.8457** | [0.812, 0.874] | [0.693, 0.969] | **0.8750** | [0.844, 0.901] | [0.750, 0.969] | +0.029 | [-0.127, +0.213] | no |

Scoreboard-shape pass^8 (suite vector): old 0.2590 -> new 0.3409.

## Scoreboard impact (ADR-009)

1. **Corrected D5 BFCL floor anchors** (per the pre-registered H1+H2
   consequence): qwen3-4b-ft-toolcall BFCL **0.8438** (was 0.8613, retired);
   gemma4-12b BFCL **0.8750** (was 0.8457, retired). The qwen move is downward
   — covered by the once-only ADR-009 Ratchet exception (audit P7.12); the
   gemma move is upward (normal ratchet direction).
2. **No tier-threshold crossing.** Both models still clear tier-0 capability
   0.60 and tier-1 capability 0.75 on the BFCL axis under the corrected
   numbers. `TIERS` in `packages/lab-sweep/src/lab/analyze/scoreboard.py`
   (0.60/0.70, 0.75/0.85) needs **no numeric change** (and must not be lowered
   per the ratchet rule).
3. **Follow-up (not done here, no commits):** the cohort-anchor comment in
   `scoreboard.py` (L52-56: "qwen3-14b 0.91 / gemma4 0.85 / gpt-oss 0.44
   BFCL") should be refreshed to cite the D5-REBASELINE numbers + this
   analysis; the finding that cites the re-recorded floors MUST link the
   ADR-009 Ratchet exception per the pre-reg.
4. **Live board rows unchanged today:** the board is verified-only
   (`query_verified_rows` filters `trust_level='verified'`); these cells are
   `validity_passed` and do not enter the board until the verifier battery runs.
5. **Pre-existing tension (not caused by this EXP):** with the audited-P1.1
   pass^k reliability axis, BFCL at ~0.85 pass rate yields suite-vector
   pass^8 ~= 0.25-0.34, far below the 0.70 reliability floor that was minted
   when reliability was computed as min(capability). Any future tier
   evaluation over these BFCL rows will fail the reliability axis regardless
   of sampler. Owed a separate look.

## Surprises / things to flag

1. **Seed axis is degenerate under greedy decoding.** 32/32 tasks in BOTH new
   sweeps are fully deterministic (0/16 or 16/16 across seeds). Effective N is
   8 tasks/category, not 128 cells. The originals had 3 non-deterministic
   tasks (qwen parallel_100 1/16, parallel_104 8/16; gemma
   parallel_multiple_101 1/16) — serving-level nondeterminism that has since
   disappeared. Wilson CIs at n=128 overstate precision ~4x.
2. **Cross-date drift confound.** 3 tasks overlap both samples (parallel_103,
   parallel_multiple_102, parallel_multiple_104). qwen flipped parallel_103
   from 16/16 (2026-06-14) to **0/16** (2026-07-08) with a near-miss output
   ('substance A' where the AST checker requires 'A'; error_type
   `parallel_function_checker_no_order:cannot_find_match`, same task_id).
   Gemma's 3 overlaps are all consistent. At least part of the old-vs-new
   delta is serving/model drift over the 24-day gap, not sampling.
3. **Scoreboard mirror "fail" stamps are not a verdict on these sweeps.** The
   `scoreboard_mlflow_mirror_done` log lines (`tier-0-measured: fail`,
   `tier-1-deployable: fail`) aggregate the worst entry across ALL models with
   `verified` rows on the global board; these sweeps' cells are excluded from
   that query entirely. F-032-class operational artifact; cell-level data
   above is the real result.
4. **H1's 3pp gate is under-resolved** at 8 tasks/category (12.5pp/task) — a
   gate-design note for the finding, not a result.

## Source artifacts

- Sweep slugs: `D5-REBASELINE-BFCL-001` (pueue 47), `D5-REBASELINE-GEMMA-CAP-001` (pueue 48)
- DB: `psql -d lab`, `experiments` ids 133 / 134; `experiment_runs` 512+512
  rows all `done`; `eval_results` via `bfcl_ast_match`
- MLflow: experiments 116 (512 runs) / 117 (512 runs), localhost:5050
- Wall: 11:29-11:55 (qwen) / 11:55-12:21 (gemma) EDT, ~26 min each
- Cost: local serving, cost_usd 0; tokens_out 161,369 (qwen) / 27,888 (gemma)
- Sweep configs: `conf/sweep/d5-rebaseline-bfcl-strat.yaml`,
  `conf/sweep/d5-rebaseline-gemma-cap-strat.yaml` (stratified 8/8/8/8, seed=7)
- Dispatch commit: `3bf41ee`
- Per-cell data: `per-cell.csv` (this dir; 2048 rows, all four sweeps)
- Container image hash `ba844623b865...`, no drift (`image_hash_drift: None`)
