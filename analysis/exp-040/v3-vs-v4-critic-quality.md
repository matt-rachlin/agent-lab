# EXP-040 — v3 vs v4 critic quality

- n_pairs: 200

| metric    | v3                | v4                | delta (v4-v3) |
|-----------|-------------------|-------------------|---------------|
| precision | 0.2000 (CI 0.000-0.667) | 0.0000 (CI 0.000-0.000) | -0.2000 |
| recall    | 0.0100 (CI 0.000-0.033) | 0.0000 (CI 0.000-0.000) | -0.0100 |
| F1        | 0.0190            | 0.0000            | -0.0190 |

## Hypothesis check (binary-verdict variant)

- H1 (precision lift >= 0.10): FAIL
- H2 (recall drop <= 0.05): PASS

Pre-reg: docs/exp/EXP-040-verifier-critic-quality.md.
