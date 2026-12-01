# EXP-046 sweep analysis

Model: `deepseek-r1-7b`
N tasks: 244 | N seeds: 8 | k: 8
Wall: -1s | Total cells: 1898

## Headline

**pass^k** = 0.5504  CI=[0.4874, 0.6134]
**Gate**: pass^k >= 0.45 AND CI lower >= 0.35 -> **PASS**

**Verdict**: H1_PASS (deployable via Lean alt-path)
**Importance**: 7

## Per-stratum pass^k

| stratum | n_tasks | n_cells | pass^k | CI |
|---|---|---|---|---|
| competition | 78 | 618 | 0.2821 | [0.1795, 0.3846] |
| algebra | 68 | 544 | 0.7941 | [0.6912, 0.8824] |
| numbertheory | 59 | 472 | 0.5763 | [0.4576, 0.6949] |
| induction | 8 | 64 | 0.3750 | [0.1250, 0.7500] |
| other | 25 | 200 | 0.7200 | [0.5200, 0.8800] |

## Per-seed pass rate

| seed | n_tasks | pass_rate |
|---|---|---|
| 0 | 238 | 0.3571 |
| 1 | 238 | 0.3361 |
| 2 | 237 | 0.3502 |
| 3 | 237 | 0.3502 |
| 4 | 237 | 0.3333 |
| 5 | 237 | 0.3671 |
| 6 | 237 | 0.3460 |
| 7 | 237 | 0.3544 |

## Status breakdown

| status | count |
|---|---|
| rejected | 1232 |
| accepted | 663 |
| timed_out | 3 |
