# EXP-046c contamination probe — analysis

Pre-reg: `docs/exp/EXP-046c-l1-contamination-probe.md` (commit `48492edb3927b01a13c4553f30f24fdf6c3eeec6`)
Probe run_id: `merged-traces`
Analyzer ran at: 2026-06-24T23:49:36+00:00
Model: `deepseek-r1-7b` | n_pairs=400 | n_seeds=8 | k=8 | total_cells=9600 | wall=0s | B=5000

## H1 verdict (the only pre-registered gate)

Paired bootstrap on the per-task delta of pass^k, orig vs paraphrase_informal. Ceiling = 0.1.

**|Δ| = 0.0000  CI=[0.0000, 0.0200]**  (signed Δ mean = 0.0000, n_paired=400)

## Verdict: **PASS**

Rule: PASS iff |Δ| < 0.10 AND CI_upper(|Δ|) < 0.10; INCONCLUSIVE iff |Δ| < 0.10 but CI_upper(|Δ|) >= 0.10; FAIL otherwise.

F-038 consequence:

- **PASS** → raw → validity_passed (ADR-008); importance 5 → 7; contamination caveat lifts.
- **FAIL** → contamination caveat made permanent; importance stays 5.
- **INCONCLUSIVE** → re-dispatch at n=600+ OR accept the cap at importance 5.

## Arm × pass^k × CI

| arm | n_rows | pass^k | CI |
|---|---|---|---|
| `orig` | 400 | 0.5725 | [0.5250, 0.6225] |
| `paraphrase_informal` | 400 | 0.5725 | [0.5250, 0.6225] |
| `variable_rename` | 400 | 0.5725 | [0.5250, 0.6225] |

## Secondary (observational, NOT a gate) — orig vs variable_rename

|Δ| = 0.0000  CI=[0.0000, 0.0225]  verdict_observational=PASS

Per the pre-mortem, variable_rename is expected to show ~0 Δ (Lean is indifferent to bound-variable names); a small rename Δ here is consistent with the model pattern-matching deeper than surface tokens.

## Per-stratum Δ (orig − paraphrase_informal)

| stratum | n_rows | rate_orig | rate_para | |Δ| |
|---|---|---|---|---|
| algebra | 80 | 0.8375 | 0.8500 | 0.0125 |
| competition | 80 | 0.2875 | 0.2750 | 0.0125 |
| induction | 80 | 0.4250 | 0.4375 | 0.0125 |
| numbertheory | 80 | 0.6000 | 0.5875 | 0.0125 |
| other | 80 | 0.7125 | 0.7125 | 0.0000 |

## Per-stratum Δ (orig − variable_rename, observational)

| stratum | n_rows | rate_orig | rate_rename | |Δ| |
|---|---|---|---|---|
| algebra | 80 | 0.8375 | 0.8250 | 0.0125 |
| competition | 80 | 0.2875 | 0.2500 | 0.0375 |
| induction | 80 | 0.4250 | 0.4625 | 0.0375 |
| numbertheory | 80 | 0.6000 | 0.6125 | 0.0125 |
| other | 80 | 0.7125 | 0.7125 | 0.0000 |

## Per-seed dispersion (per-arm pass rate across seeds)

| arm | stdev | min | max |
|---|---|---|---|
| `orig` | 0.0189 | 0.3300 | 0.3825 |
| `paraphrase_informal` | 0.0153 | 0.3425 | 0.3900 |
| `variable_rename` | 0.0200 | 0.3475 | 0.4125 |

## is_meaningfully_different=False carve-out (2 pairs)

H1 re-run excluding low-quality paraphrases: |Δ| = 0.0000 CI=[0.0000, 0.0201] verdict=PASS

diagnostic only; the headline H1 verdict above is the pre-registered one.

## Error-class breakdown (per arm)

| arm | class | count |
|---|---|---|
| `orig` | rejected:no_error_field | 2054 |
| `orig` | status:rejected | 2054 |
| `orig` | status:accepted | 1145 |
| `orig` | status:timed_out | 1 |
| `paraphrase_informal` | rejected:no_error_field | 2034 |
| `paraphrase_informal` | status:rejected | 2034 |
| `paraphrase_informal` | status:accepted | 1166 |
| `variable_rename` | rejected:no_error_field | 1985 |
| `variable_rename` | status:rejected | 1985 |
| `variable_rename` | status:accepted | 1215 |
