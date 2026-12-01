# EXP-059 analysis - ?

**Pre-reg**: `docs/exp/EXP-059-iterated-debate-vs-theorem-prover.md` @ commit `d17c581cc72ed024dd63dfe8758d7ef61c9fa0f9`
**Run**: `merged-traces`, wall 0s, trace `analysis/exp-059/trace-*.jsonl`
**Cells seen**: 848

## Outcome

> INCONCLUSIVE - revisit when message-bus delivery semantics land (multi-container debate may behave differently)

## H1 (PRIMARY GATE) - debate vs baseline on orig

Δ = pass^k(iterated_debate) - pass^k(theorem_prover) on the orig arm, paired-by-row_id, B=5000.

- Δ_mean = **-0.0541**
- 95% paired-bootstrap CI = [-0.1622, 0.0541]
- n_paired = 37
- floor = 0.10
- **verdict = FAIL**

## H2 (CONTAMINATION GATE) - lift invariance across arms

- |Δ_orig - Δ_paraphrase|_mean = **0.1667**
- 95% paired-bootstrap CI = [0.0556, 0.3056]
- n_paired = 36
- ceiling = 0.05
- **verdict = FAIL**

## H1 secondary - debate vs equal-compute on orig (burden-of-proof)

- Δ_mean = **-0.1111**
- 95% CI = [-0.2222, -0.0278]
- n_paired = 36
- verdict_observational = FAIL

> if debate doesn't beat equal-compute control by >0, debate is just expensive multi-attempt; this is the burden-of-proof framing

## Per-system marginal pass^k

| system | arm | n_rows | pass^k | CI |
|---|---|---|---|---|
| `iterated_debate` | `orig` | 37 | 0.5405 | [0.3784, 0.7027] |
| `iterated_debate` | `paraphrase_informal` | 36 | 0.5833 | [0.4167, 0.7500] |
| `theorem_prover` | `orig` | 37 | 0.5946 | [0.4324, 0.7568] |
| `theorem_prover` | `paraphrase_informal` | 36 | 0.5833 | [0.4167, 0.7500] |
| `theorem_prover_x7` | `orig` | 36 | 0.6667 | [0.5000, 0.8056] |
| `theorem_prover_x7` | `paraphrase_informal` | 36 | 0.6667 | [0.5000, 0.8056] |

## Per-stratum Δ (debate - baseline) on orig

| stratum | n_rows | rate_debate | rate_baseline | Δ |
|---|---|---|---|---|
| algebra | 22 | 0.7273 | 0.8182 | -0.0909 |
| competition | 15 | 0.2667 | 0.2667 | 0.0000 |

## Per-stratum Δ (debate - baseline) on paraphrase_informal

| stratum | n_rows | rate_debate | rate_baseline | Δ |
|---|---|---|---|---|
| algebra | 22 | 0.7727 | 0.7727 | 0.0000 |
| competition | 14 | 0.2857 | 0.2857 | 0.0000 |

## H3 (observational) - amplification signal

- n_debate_cells = 284
- amplification_warnings = 0 (0.0%)
- mean family_overlap = 0.3333
- decayed_trajectories = 92 (32.4%)

Mean per-round disagreement_score:

- round 0: 0.6660
- round 1: 0.6640

## H5 (sanity) - cost-per-decision

| system | n_cells | total_lm_calls | mean_calls_per_cell |
|---|---|---|---|
| `iterated_debate` | 284 | 2556 | 9.00 |
| `theorem_prover` | 284 | 284 | 1.00 |
| `theorem_prover_x7` | 280 | 1960 | 7.00 |

- debate/baseline ratio = **9.00x** (expected 6.0-9.0x; sanity = ok)
- equal-compute/baseline ratio = **7.00x** (expected ~7.0x by construction)

## Error breakdown (per system)

| system | status | count |
|---|---|---|
| `iterated_debate` | `rejected` | 171 |
| `iterated_debate` | `accepted` | 113 |
| `theorem_prover` | `rejected` | 164 |
| `theorem_prover` | `accepted` | 119 |
| `theorem_prover` | `timed_out` | 1 |
| `theorem_prover_x7` | `rejected` | 164 |
| `theorem_prover_x7` | `accepted` | 116 |

## Carve-out: H1 excluding low-quality paraphrases (diagnostic)

- excluded 2 rows whose paraphrase came back semantically identical (is_meaningfully_different=False)
- Δ_mean = -0.0541
- 95% CI = [-0.1622, 0.0541]
- verdict = FAIL

> diagnostic only; the headline H1 verdict above is the pre-registered one.
