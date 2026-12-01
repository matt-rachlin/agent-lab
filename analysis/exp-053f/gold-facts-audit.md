# EXP-053f gold-facts spot-audit (pre-reg dispatch dep #4)

**Artifact**: `analysis/exp-053f/gold-facts.json` — glm-5.2-cloud, temp 0,
suite `docs/exp/_data/research-assistant-labself-v0.1.yaml`.
**Status**: FROZEN as of 2026-07-11 (builder refuses overwrite without
`--force`; no further rebuilds permitted before the record run).

## Build history

| build | pueue | n_facts | verdict |
|---|---|---|---|
| 1 | 192 | 193 (mean 3.86/claim) | **REJECTED** — builder fed each claim's `ground_truth` annotation alongside the claim text; the model mined it for extra facts (q009 grew the MLflow run id `8ed13595f9bb`, exact pass^k/CI values, and the F-038 importance drop — none asserted by the gold claim). Denominator inflation, the pre-reg's first degenerate direction. |
| 2 | 193 | 91 (mean 1.82/claim, median 1, max 4, 50% single-fact) | **ACCEPTED** — builder fixed to decompose claim text only (`scripts/exp053f_build_gold_facts.py`, claim-only payload + "never add facts from outside the claim text" rule). |

## Spot-audit (build 2) — 10 questions, both degenerate directions

Sampled to cover the previous offenders, the compound extremes, and the
single-fact mass: q005, q009, q012, q021, q022, q031, q034, q038, q043, q045.

- **Inflation direction (explode-into-trivia)**: clear. q009 → exactly 2 facts,
  both asserted by the claim ("scoped to miniF2F-valid only" + "because it
  fails the cross-eval on miniF2F-test"); no run ids / metrics / importance
  facts remain. q043 → 3 facts, q045 → 3 facts, all present in the claim text.
  Entity resolution from the question ("Scoped" → "F-038's L1-deployable
  theorem-prover claim") is self-containment per the atomicity rules, not
  fact addition.
- **Collapse direction (1-fact-per-claim)**: clear. Genuinely compound claims
  split: q021 → 3 (delta mean / CI interval / CI lower), q034 → 3 (verdict /
  fallacy name / alternative unverified cause), q043 → 3, q045 → 3, q009 → 2.
  The 25/50 single-fact claims are genuinely atomic (arithmetic identities
  like q022 `0.965 - 0.833 = 0.132`; one-assertion entailment verdicts like
  q031/q038; q012's single marker assertion).
- **Conditional preservation**: q005 kept as one fact — the "only where
  predicates can't reach" scoping stays attached rather than being split off
  (the rule the pre-reg carries from stage-1 atomicity).

**Verdict: PASS.** Artifact frozen for the EXP-053f smoke → pilot → record
ladder. H5b denominator: 91 atomic facts over 50 questions / 50 gold claims.
