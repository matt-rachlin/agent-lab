---
doc_id: exp-076-bfcl-ast-local-qwen3-8b
title: 'EXP-076: local BFCL-AST capability run — qwen3-8b (N=8 REQUIRED) + optional/exploratory
  gemma4-12b arm on bfcl-v3-ast; capability-axis evidence feeding the ADR-008 BFCL
  battery and the ADR-009 scoreboard qwen3-8b row'
zone: lab
kind: exp
status: planned
owner: m
created: '2026-07-14'
last_updated: '2026-07-14'
last_verified: '2026-07-14'
tags:
- lab
- exp
- bfcl
- capability
- scoreboard
- adr-004
- adr-008
- adr-009
- l1-local
- dispatch-gated
- campaign-2026-07-14
depends_on:
- kind: doc
  target: adr-004-reliability-discipline
- kind: doc
  target: adr-008-result-trust-lifecycle
- kind: doc
  target: adr-009-scoreboard-objective
- kind: doc
  target: adr-035-open-source-cloud-driven-agents
- kind: doc
  target: exp-058-bfcl-first-eval
- kind: doc
  target: f-011-bfcl-v3-external-benchmark
- kind: doc
  target: f-022-bfcl-n8-ft-confirms-h1
- kind: doc
  target: f-019-bfcl-perturbed-twin-contamination
- kind: doc
  target: plan-audit-remediation-campaign-2026-07-14
- kind: code
  target: scripts/cand_battery_promote.py
- kind: code
  target: conf/sweep/exp-076-bfcl-ast-local-qwen3-8b.yaml
---

# EXP-076: local BFCL-AST capability run — qwen3-8b (+optional gemma4-12b)

Date created: 2026-07-14
Status: planned (DISPATCH-GATED — campaign 2c GPU queue; dispatch only per the
campaign plan's GPU chunking, `plan-audit-remediation-campaign-2026-07-14` §3
lane 2b.11 → 2c)
Pre-registered: this commit.

## Question

What is qwen3-8b's function-calling capability on the lab's vendored BFCL v3
AST suite, measured at the ADR-004 floor on the local (L1) lane? This is the
**capability-axis** evidence for the ADR-009 scoreboard's qwen3-8b row (the
campaign gold-G subject model carries BOTH the capability suite and the safety
suites at one model grain), and the candidate baseline that the ADR-008 BFCL
refutation battery (`scripts/cand_battery_promote.py`) later tries to refute
before any `verified` promotion.

## Method

### Tier declaration (ADR-035 — REQUIRED)

| field | value |
|---|---|
| **primary_layer** | `local` (L1) |
| **rationale_for_not_L1** | n/a — primary_layer IS local. qwen3-8b serves via Ollama on the 12 GB GPU; that L1 lane is exactly the subject under test. |
| **rationale_for_not_L2** | n/a — primary_layer is not `frontier`/`cloud`. (The L2 companion numbers already exist: EXP-058 ran the same 100-task stratified slice on the 4-model cloud cohort — F-059.) |

### Models

| litellm_id | layer | role | arm status |
|---|---|---|---|
| qwen3-8b | local | subject under test (scoreboard gold-G subject) | **REQUIRED** — N=8 |
| gemma4-12b | local | second subject | **OPTIONAL / EXPLORATORY** — declared inside this pre-reg so that DROPPING the arm is NOT a deviation. If run, N=8; reported, never gated. |

No LLM judge anywhere: grading is the deterministic `bfcl_ast_match` evaluator
(AST comparison against the vendored gold), so no verifier-tool substitution is
owed under ADR-029/036/037/038 and no `LLM-judged` channel exists in this EXP.

**Do NOT amend/un-hold EXP-058's held L1 arm for this** (per the campaign plan
lane 2b.11): EXP-058's held L1 arm is deepseek-r1-7b + qwen3-14b-q4 @ N=4 —
wrong models and wrong N for the scoreboard subject. This is a fresh pre-reg.

### Suite / tasks

- Suite: `bfcl-v3-ast` (vendored, 1000 tasks registered; the Phase-17.5 lane
  with the runner's dedicated `bfcl` cell type, rubric `bfcl_ast`).
- Slice: the **same 100-task stratified slice EXP-058 used** —
  `stratified_per_category(per_category=25, seed=58)` over
  simple/multiple/parallel/parallel_multiple (25 each). Reusing EXP-058's
  frozen slugs makes the L1 numbers directly comparable to the F-059 L2 cloud
  numbers with zero task-selection drift. Config template:
  `conf/sweep/exp-058-bfcl-first-eval.yaml` — same cell type, scorer, and
  greedy decode; models swapped to the LOCAL Ollama lane.
- Decode: greedy (temp 0.0, top_p 1.0, max_tokens 4096), `think: false` for
  qwen3-8b (the EXP-013 / D5 reasoning-off convention for BFCL on Qwen3 —
  F-004/F-008 lineage).

### Matrix

- REQUIRED: qwen3-8b × 100 tasks × N=8 seeds = **800 cells**.
- OPTIONAL: gemma4-12b × 100 tasks × 8 seeds = 800 more cells.
- Config: `conf/sweep/exp-076-bfcl-ast-local-qwen3-8b.yaml` (required arm) and
  `conf/sweep/exp-076-bfcl-ast-local-gemma4-12b.yaml` (optional arm) — split
  one-model-per-file so the Ollama resident-batch throughput path stays
  eligible (single-model matrix rule; the FT-EVAL-BFCL-001-N8 split precedent).
  Both files share `experiment.slug: EXP-076-BFCL-AST-LOCAL` so arms coalesce.

### Reliability discipline (ADR-004)

- **N = 8 seeds** per (model, task) cell — the ADR-004 floor, REQUIRED for the
  qwen3-8b arm. Greedy decode: seeds are independent re-runs; the CI is
  carried by the 100-task distribution (bootstrap over tasks), the EXP-058
  convention for this suite.
- **pass^k** (k = 1, 4, 8) reported per category and overall.
- **95% bootstrap CI** (1000 resamples over tasks) on every headline metric.

### Relationship to the ADR-008 battery (the verified floor lives THERE)

This run produces the **candidate** capability baseline at N=8. The
`verified` promotion floor — **min_seeds=16**, ≥5 prompt variants, ≥2 regrade
paths, ≥2 anchor classes × 2 (`lab.platform.verifier.BatteryConfig`) — is
carried by the ADR-008 BFCL battery itself via
`scripts/cand_battery_promote.py` (`run_bfcl_battery` → `verdict`), NOT by
this EXP. On completion, qwen3-8b enters `SUBJECTS` for a battery pass; until
the battery returns HOLDS, this run's trust ceiling is `validity_passed`.

## Hypothesis

Pre-registered pass-rate bands, derived from the lab's own measured local BFCL
anchors: qwen3-4b base **0.653** pass@1 (F-022), qwen3-14b-q4 **0.910**
CI95 [0.892, 0.927] (F-011). qwen3-8b is the dense-Qwen3 midpoint, so the band
brackets those two measured endpoints.

- **H1 — capability band.** qwen3-8b overall `bfcl_ast_match` pass@1 lands in
  **[0.65, 0.92]** (the measured 4b-base floor to the measured 14b-q4 ceiling).
  **H1 GATE:** point estimate in [0.65, 0.92] AND 95% CI lower bound ≥ 0.60.
- **H2 — scoreboard-candidate bar.** qwen3-8b overall pass@1 ≥ **0.75** with
  95% CI lower bound ≥ **0.70** (the EXP-058 H3 deployable-floor convention).
  Judged independently of H1; H2 pass makes qwen3-8b a serious capability-axis
  candidate for the gold-G row.
- **H3 — per-category spread.** qwen3-8b max−min per-category pass@1 spread
  ≤ **0.25** across the four AST categories (the EXP-058 H4 analogue).
  **H3 GATE:** spread ≤ 0.25 on point estimates.
- **H4 — optional arm (exploratory, NOT gated).** If the gemma4-12b arm runs,
  its overall pass@1 and per-category table are REPORTED with the same CIs.
  No pass/fail gate; dropping the arm entirely is declared here as a
  non-deviation.

3 gated hypotheses + 1 exploratory — well under 10, so no BH-FDR/multiplicity
control is owed (house threshold: >10 hypotheses).

## Contamination posture

**Not FT — contamination probe N/A** (no model is trained in this EXP; the
2026-06-17 FT amendment does not bind). Named caveat: BFCL v3 is public and
plausibly in qwen3/gemma pretraining mixes, so the absolute pass-rates carry
the standard public-benchmark inflation caveat; F-019 (BFCL perturbed-twin,
`scripts/bfcl_perturbed_twin.py`) is the existing instrument if an absolute
capability claim above importance 5 is ever hung on this number. The
scoreboard comparison use (same suite across subject models) is
contamination-comparable to first order.

## Success / failure criteria

- **CONFIRMED (capability axis lands)**: H1 ∧ H3 pass. qwen3-8b's number goes
  to the ADR-009 scoreboard capability axis at `raw`→`validity_passed`; the
  battery (`cand_battery_promote.py`) is queued for the verified lift.
- **STRONG (H2 also passes)**: qwen3-8b is the capability-axis carrier for the
  gold-G row; battery pass is the only remaining gate to `verified`.
- **H1 fails low (< 0.65)**: qwen3-8b underperforms its smaller sibling's
  base — investigate serving/template first (the F-017 tool-choice artefact
  and the qwen3 think-mode surface are the known artifact classes) before
  accepting it as capability; a serving artifact voids the cells, not the
  model.
- **H1 fails high (> 0.92)**: pleasant surprise; report as measured, flag the
  band as mis-derived in the finding (bands are lines, not predictions).
- **H3 fails**: category-skewed capability — the finding must name the weak
  category; scoreboard row still files with the overall number + the skew
  callout.

## Kill criteria

- **Tool-call emission collapse**: qwen3-8b emits zero tool calls across the
  first 32 cells → halt; that is a decode-surface/serving artifact (F-037 /
  EXP-058's deepseek-v4 drop precedent), not a capability signal. Requires
  per-model surface recalibration before re-dispatch.
- **Transport-error cliff**: ≥10% of the first 100 cells error on transport
  (Ollama/LiteLLM faults) → halt, fix serving, re-dispatch (litellm-restart
  and 50-same-error fast-bail lessons apply).
- **Wall-clock > 2× estimate** (estimate: ~2–4 h for the 800 required cells at
  max_concurrency=4 on the resident-batch lane) → kill and diagnose serving.
- Optional gemma arm: any kill above scoped to its own cells only; killing or
  never starting the optional arm does not touch the required arm's verdict.

## Trust lifecycle (ADR-008)

Runs enter at `raw`; eligible for `validity_passed` on clean completion +
analysis re-run from the frozen trace. `verified` is reachable ONLY through
the BFCL battery driver (`run_bfcl_battery` HOLDS verdict via
`cand_battery_promote.py`) — the 16-seed/variant/regrade/anchor floor is the
battery's, deliberately not duplicated in this pre-reg.

## Scoreboard contribution (ADR-009)

One capability-axis row for qwen3-8b (tier `local`), keyed on overall
`bfcl_ast_match` pass@1 + CI + pass^8, PENDING the run. The gemma4-12b row
only if the optional arm runs. Rows carry their honest trust label; nothing
enters the verified-only board before a battery HOLDS.

## Persistence + dispatch invariants

- Sweep runs via `lab sweep run` (the standard runner already satisfies the
  ExpRun persistence invariant for `bfcl` cells: incremental trace, checkpoint,
  MLflow run).
- No agent tool surface → ADR-039 containerization N/A for the cells
  themselves (single-turn function-call eval through the serving lane).
- Dispatch through the campaign GPU queue only (2c); GPU lease discipline per
  house convention.

## Dispatch dependencies (must clear before sweep dispatch)

1. Pre-reg committed + registered (`lab exp register` — this doc, slug
   `EXP-076-BFCL-AST-LOCAL`).
2. Campaign 2c GPU-queue slot (do not self-dispatch; lane ordering per plan §3).
3. `qwen3-8b` resident-model preflight: 1-cell smoke confirming tool-call
   emission under `think: false` greedy (the F-037 surface check).
4. BFCL adapter preflight fixes from lane 2b.7 landed (collapse preflight +
   baseline materialization), since this run feeds the same battery path.

## Out of scope

- The ADR-008 battery run itself (16-seed floor) — `cand_battery_promote.py`,
  a separate dispatch after this baseline lands.
- Cloud/L2 arms — EXP-058 (F-059) already covers the same slice at L2.
- Multi-turn BFCL (`bfcl-v3-multi-turn`) — separate lane (EXP-049 territory).
- Un-holding EXP-058's parked L1 arm — explicitly not this EXP.

## Reproduction

```bash
lab exp register docs/exp/EXP-076-bfcl-ast-local-qwen3-8b.md --slug EXP-076-BFCL-AST-LOCAL
lab sweep run conf/sweep/exp-076-bfcl-ast-local-qwen3-8b.yaml --enforce-pre-registration
# optional arm (dropping it is NOT a deviation):
lab sweep run conf/sweep/exp-076-bfcl-ast-local-gemma4-12b.yaml --enforce-pre-registration
lab analyze report EXP-076-BFCL-AST-LOCAL
```

## Followups gated on this result

- H2 pass → qwen3-8b into `cand_battery_promote.py` `SUBJECTS`; battery run;
  on HOLDS, verified capability row for gold-G.
- H1 fail-low with serving artifact ruled out → qwen3-14b-q4 (already 0.910,
  F-011) is the fallback capability carrier; qwen3-8b row files honest-low.
- Optional arm run → gemma4-12b capability row alongside its existing safety
  history (F-020/F-021).
