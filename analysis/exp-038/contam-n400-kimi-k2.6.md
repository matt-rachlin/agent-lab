# EXP-038 — contamination probe (n=400) vs `kimi-k2.6-cloud`

- **Verdict:** **PASS**
- **Joint |Δ|:** `0.0250` (ceiling `≤ 0.05`)
- **Joint Δ (orig − perturbed):** `+0.0250`
- **Joint pass rates:** orig `0.0500`  perturbed `0.0250`
- **n total:** `400` (200 GAIA + 200 SWE)
- **Wall:** `1563.8s` at concurrency=`4`
- **Global seed:** `20260619` (numpy default_rng)

## Per-suite breakdown

### `gaia-lite-v0.1`

- n=`200`, errors=`0`
- orig pass rate: `0.0200` (4/200)
- perturbed pass rate: `0.0150` (3/200)
- Δ: `+0.0050`  |Δ|: `0.0050`

| Stratum | n | orig rate | perturbed rate | Δ |
|---|---|---|---|---|
| `1` | 68 | 0.0588 | 0.0441 | +0.0147 |
| `2` | 68 | 0.0000 | 0.0000 | +0.0000 |
| `3` | 64 | 0.0000 | 0.0000 | +0.0000 |

### `swe-bench-verified-v1.0`

- n=`200`, errors=`0`
- orig pass rate: `0.0800` (16/200)
- perturbed pass rate: `0.0350` (7/200)
- Δ: `+0.0450`  |Δ|: `0.0450`

| Stratum | n | orig rate | perturbed rate | Δ |
|---|---|---|---|---|
| `astropy/astropy` | 20 | 0.0000 | 0.0000 | +0.0000 |
| `django/django` | 20 | 0.0000 | 0.0000 | +0.0000 |
| `matplotlib/matplotlib` | 20 | 0.0500 | 0.0500 | +0.0000 |
| `mwaskom/seaborn` | 8 | 0.1250 | 0.0000 | +0.1250 |
| `pallets/flask` | 4 | 0.0000 | 0.0000 | +0.0000 |
| `psf/requests` | 20 | 0.0500 | 0.0000 | +0.0500 |
| `pydata/xarray` | 20 | 0.0500 | 0.0500 | +0.0000 |
| `pylint-dev/pylint` | 20 | 0.3500 | 0.0500 | +0.3000 |
| `pytest-dev/pytest` | 20 | 0.0000 | 0.0000 | +0.0000 |
| `scikit-learn/scikit-learn` | 16 | 0.1875 | 0.0625 | +0.1250 |
| `sphinx-doc/sphinx` | 16 | 0.0625 | 0.0625 | +0.0000 |
| `sympy/sympy` | 16 | 0.0625 | 0.1250 | -0.0625 |

## Sizing strategy

Only 50 tasks vendored per suite. To reach n=200/suite we run each task `4×` with distinct perturbation salts drawn from `numpy.random.default_rng(20260619)`. Twins are deterministic on `salt + slug`, so each round produces a syntactically distinct twin while leaving the original arm identical — repeated original calls expose any stochasticity in the upstream model at `temperature=0.0`.

## Scoring lanes

- GAIA — exact-match against `rubric.expected_answer` after stripping the `Final answer:` tail (matches the smoke probe wiring).
- SWE — prose-match scorer: model summarizes the issue, we check the summary mentions the title's key identifier (matches the smoke). The patch-runner lane is the separate sweep grade, not the contamination probe.

## Gate

EXP-038 contamination dispatch gate is **MET** at the ADR-004 ceiling of `|Δ| ≤ 0.05` absolute on the joint score.
