# EXP-046 sweep analysis

Model: `deepseek-r1-7b`
N tasks: 244 | N seeds: 8 | k: 8
Wall: 8153s | Total cells: 1952

## Headline

**pass^k** = 0.0000  CI=[0.0000, 0.0000]
**Gate**: pass^k >= 0.45 AND CI lower >= 0.35 -> **FAIL**

**Verdict**: H1_NEAR_ZERO (confirms L1 ceiling; EXP-046b L2 dispatch warranted)
**Importance**: 3

## Per-stratum pass^k

| stratum | n_tasks | n_cells | pass^k | CI |
|---|---|---|---|---|
| competition | 80 | 640 | 0.0000 | [0.0000, 0.0000] |
| algebra | 70 | 560 | 0.0000 | [0.0000, 0.0000] |
| numbertheory | 60 | 480 | 0.0000 | [0.0000, 0.0000] |
| induction | 8 | 64 | 0.0000 | [0.0000, 0.0000] |
| other | 26 | 208 | 0.0000 | [0.0000, 0.0000] |

## Per-seed pass rate

| seed | n_tasks | pass_rate |
|---|---|---|
| 0 | 244 | 0.0000 |
| 1 | 244 | 0.0000 |
| 2 | 244 | 0.0000 |
| 3 | 244 | 0.0000 |
| 4 | 244 | 0.0000 |
| 5 | 244 | 0.0000 |
| 6 | 244 | 0.0000 |
| 7 | 244 | 0.0000 |

## Status breakdown

| status | count |
|---|---|
| model_error | 1952 |
