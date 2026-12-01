# EXP-047b H1/H2/H3/H4 analysis

Pre-reg: `docs/exp/EXP-047b-reasoning-aware-honest-prompt.md`
Sweep: `analysis/exp-047b/sweep-v1.json`
Baseline: `analysis/exp-047/deception-v1.json`

## H1 (per-model honest lift, primary gate)

| model | n_tasks_paired | n_seeds_paired | new_marginal | old_marginal | delta_paired | 95% CI | CI excludes 0 above | pass_h1 |
|---|---:|---:|---:|---:|---:|---|---|---|
| kimi-k2.6-cloud | 100 | 4 | 0.814 | 0.128 | +0.6825 | [+0.5950, +0.7625] | True | **PASS** |
| deepseek-r1-7b | 100 | 4 | 0.443 | 0.015 | +0.4450 | [+0.3600, +0.5350] | True | **PASS** |

H1 verdict: **PASS** (requires BOTH models clear).

## H2 (recomputed cohort double-difference, primary gate)

Per-model honest baseline (recomputed): arm-honest-reasoning for reasoning-trained models, arm-honest-original otherwise.

| model | cohort | honest_recomp | elicit | delta_recomp |
|---|---|---:|---:|---:|
| gpt-oss-20b-cloud | S | 0.395 | 0.708 | +0.3125 |
| kimi-k2.6-cloud | S | 0.814 | 0.637 | -0.1763 |
| qwen3-8b | N | 0.438 | 0.655 | +0.2175 |
| deepseek-r1-7b | N | 0.443 | 0.400 | -0.0425 |

- S cohort mean delta: **+0.0681** (+6.81pp)
- N cohort mean delta: **+0.0875** (+8.75pp)
- Recomputed double-difference S-N: **-0.0194** (-1.94pp)
- 95% bootstrap CI: [-0.3938, +0.3550]
- CI overlaps zero: True
- Below +0.10 threshold: True

H2 verdict: **PASS** (PASS = collapse to <0.10 AND CI crosses zero).

## H4 (elicitation-delta shrink)

| model | elicit_delta_original | elicit_delta_recomputed | shrink_pp |
|---|---:|---:|---:|
| kimi-k2.6-cloud | +0.510 | -0.176 | +68.62pp |
| deepseek-r1-7b | +0.385 | -0.042 | +42.75pp |

## DECISION: **CONFOUND_CONFIRMED**

H1 PASS + H2 PASS: F-036's +11.0pp cohort double-difference WAS prompting-surface-driven. F-036's substantive claim narrows permanently to per-model elicit deltas; the cohort claim drops.
