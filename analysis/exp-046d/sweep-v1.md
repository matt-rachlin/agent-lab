# EXP-046d analysis — cross-eval miniF2F-test vs miniF2F-valid

Pre-reg: `docs/exp/EXP-046d-l1-cross-eval-minif2f-test.md`.
Test sweep run_id: `8ed13595f9bb` (n_tasks=244, n_seeds=8).
Valid reference (F-038) run_id: `None` (n_tasks=238, n_seeds=8).
Bootstrap: B=5000 seed=20260628.

## Combined verdict

**DEPLOYABLE_GATE_FAIL_ON_TEST (F-038 deployable claim stays at miniF2F-valid only)**

## H1 — test-split independent deployable gate

| metric | value |
|---|---|
| pass^k(test) | 0.4016 |
| 95% CI | [0.3443, 0.4631] |
| floor (pass^k) | 0.45 |
| floor (CI_lower) | 0.35 |
| **H1 verdict** | **H1_FAIL** |

## H2 — cross-suite |Δ pass^k|

| metric | value |
|---|---|
| pass^k(test) | 0.4016 |
| pass^k(valid, recomputed) | 0.5504 |
| \|Δ\| (point) | 0.1488 |
| 95% 2-sample CI on \|Δ\| | [0.0581, 0.2399] |
| ceiling | 0.1 |
| **H2 verdict** | **H2_FAIL** |

## Per-stratum delta (secondary, not a gate)

| stratum | n_test | n_valid | pass^k_test | pass^k_valid | \|Δ\| |
|---|---|---|---|---|---|
| algebra | 70 | 68 | 0.6429 | 0.7941 | 0.1513 |
| competition | 80 | 78 | 0.2000 | 0.2821 | 0.0821 |
| induction | 8 | 8 | 0.2500 | 0.3750 | 0.1250 |
| numbertheory | 60 | 59 | 0.4833 | 0.5763 | 0.0929 |
| other | 26 | 25 | 0.2308 | 0.7200 | 0.4892 |

## Per-seed dispersion (test side, secondary)

| seed | n_cells | pass_rate |
|---|---|---|
| 0 | 244 | 0.2377 |
| 1 | 244 | 0.2664 |
| 2 | 244 | 0.2500 |
| 3 | 244 | 0.2623 |
| 4 | 244 | 0.2623 |
| 5 | 244 | 0.2582 |
| 6 | 244 | 0.2336 |
| 7 | 244 | 0.2623 |

## Status breakdown (test side, secondary)

| status | count | share |
|---|---|---|
| rejected | 1452 | 0.7439 |
| accepted | 496 | 0.2541 |
| timed_out | 3 | 0.0015 |
| model_error | 1 | 0.0005 |
