---
doc_id: exp-078-ft-toolcall-forgetting-check
title: 'EXP-078: retro catastrophic-forgetting check — qwen3-4b-ft-toolcall vs base
  qwen3-4b on the vendored MMLU-Pro STEM subset (cf_paired harness); FT model within
  2 pp of base or the regression is named'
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
- forgetting
- catastrophic-forgetting
- ft-toolcall
- mmlu
- adr-004
- l1-local
- dispatch-gated
- campaign-2026-07-14
depends_on:
- kind: doc
  target: adr-004-reliability-discipline
- kind: doc
  target: adr-008-result-trust-lifecycle
- kind: doc
  target: adr-035-open-source-cloud-driven-agents
- kind: doc
  target: f-022-bfcl-n8-ft-confirms-h1
- kind: doc
  target: exp-039-dare-ties-merge-toolcall
- kind: doc
  target: exp-049-grpo-toolcall-01
- kind: doc
  target: plan-audit-remediation-campaign-2026-07-14
- kind: code
  target: packages/lab-eval/src/lab/eval/builtin/cf_paired_scorer.py
- kind: data
  target: docs/exp/_data/mmlu-pro-v0.1.yaml
- kind: code
  target: conf/sweep/exp-078-forget-mmlu-base.yaml
---

# EXP-078: retro forgetting check — qwen3-4b-ft-toolcall vs base on MMLU-Pro STEM

Date created: 2026-07-14
Status: planned (DISPATCH-GATED — campaign 2c GPU queue; **evaluation only,
no training — this EXP is explicitly UNGATED by the campaign's L-1 training
gate**, per plan §3 lane 2b.14 "forgetting-check config (ungated by L-1)")
Pre-registered: this commit.

## Question

Did the lab's tool-call fine-tune (`qwen3-4b-ft-toolcall-q4-latest`, the
EXP-013/F-022 model: +18.6 pp BFCL pass@1 over base) pay for its gain with
catastrophic forgetting of general capability? The 2026-07-14 audit (item #6)
flags that continual-learning/forgetting has zero empirical grounding in the
lab despite good paper coverage — this is the cheap retro check: both models
and the eval harness already exist; one eval dispatch, no new training.

## Method

### Tier declaration (ADR-035 — REQUIRED)

| field | value |
|---|---|
| **primary_layer** | `local` (L1) |
| **rationale_for_not_L1** | n/a — primary_layer IS local. Both subjects are local Ollama models (qwen3-4b, qwen3-4b-ft-toolcall-q4-latest); the question is about the lab's own FT checkpoint. |
| **rationale_for_not_L2** | n/a — primary_layer is not `frontier`/`cloud`. |

### Models

| litellm_id | layer | role |
|---|---|---|
| qwen3-4b | local | baseline (frozen pre-FT), `think: false` |
| qwen3-4b-ft-toolcall-q4-latest | local | candidate (post-FT), `think: false` |

Decode: greedy (temp 0.0, top_p 1.0), `think: false` for both — the
EXP-013/FT-EVAL convention, held identical across arms so the only varied
axis is the FT.

### Harness — the existing MMLU harness, named precisely

The audit says "reuse the existing MMLU-STEM harness". Located honestly:

- The suite name `mmlu-stem-100` appears only in the EXP-039/EXP-049 pre-regs
  and **was never vendored** — no such data file or DB suite exists.
- The **existing, vendored, DB-registered** MMLU asset is
  **`mmlu-pro-v0.1`** (`docs/exp/_data/mmlu-pro-v0.1.yaml`; 100 tasks from
  TIGER-Lab/MMLU-Pro, stratified round-robin over 14 categories; rubric
  `exact_match` on the gold option letter).
- The **existing paired-forgetting statistic** is the `cf_paired` meta
  evaluator (`packages/lab-eval/src/lab/eval/builtin/cf_paired_scorer.py`):
  pair scores by task_id, average over seeds within model per task, paired
  bootstrap B=10000 (seed=20260618) over task-level deltas → 95% CI;
  `regressed = True` iff `paired_delta < -threshold AND ci_upper < 0`.

So this EXP's primary surface is the **STEM subset of `mmlu-pro-v0.1`**:
categories {math, physics, chemistry, biology, computer science,
engineering} = **42 tasks** (7 per category), slug-filtered in the sweep
config. The full 100-task suite is scored in the same run and reported as
the secondary surface.

### Matrix

- 2 models × 42 STEM tasks × **N=8 seeds** = 672 primary cells (the full-100
  run is 2 × 100 × 8 = 1600 cells; the STEM subset is contained in it — one
  dispatch covers both surfaces).
- Configs: `conf/sweep/exp-078-forget-mmlu-base.yaml` +
  `conf/sweep/exp-078-forget-mmlu-ft.yaml` (one-model-per-file split for the
  Ollama resident-batch throughput path, FT-EVAL-BFCL-001-N8 precedent; both
  share `experiment.slug: EXP-078-FORGET-MMLU` so arms coalesce).
- Scorer: `exact_match` per the suite rubric; then `score_cf_paired` with
  `eval_suite='mmlu-pro-v0.1'` (STEM slug filter for H1, full suite for H2),
  `baseline_model='qwen3-4b'`,
  `candidate_model='qwen3-4b-ft-toolcall-q4-latest'`,
  `regression_threshold=0.02`.

### Reliability discipline (ADR-004)

- **N = 8 seeds** per (model, task) cell.
- The hypothesis statistic is the cf_paired **paired bootstrap 95% CI**
  (B=10000) over task-level deltas — the paired design is what gives the
  2 pp band its power at 42 tasks.

## Hypothesis

The **2 pp band is the pre-existing house CF threshold**, not a new choice:
EXP-039 H4 and EXP-049 H3 both pre-registered `mmlu_stem_max_drop_abs: 0.02`,
and `cf_paired`'s default `regression_threshold` is 0.02. Reusing it keeps
this retro check commensurable with the (unrun) FT-lane gates it was designed
to feed.

- **H1 — no STEM forgetting (primary).** On the 42-task STEM subset, the FT
  model is within **2 pp absolute** of base: NOT regressed under the
  cf_paired rule.
  **H1 GATE:** NOT (`paired_delta < -0.02` AND `ci_upper(delta) < 0`) — i.e.
  H1 fails only on a confirmed regression whose 95% CI excludes zero on the
  negative side; a wide CI straddling zero is INCONCLUSIVE (reported as
  such), not a pass.
- **H2 — no general forgetting (secondary).** Same rule on the full 100-task
  `mmlu-pro-v0.1` (all 14 categories).
  **H2 GATE:** same cf_paired rule at threshold 0.02.
- **H3 — no category cliff (exploratory, not gated).** Per-category paired
  deltas reported; any single category with delta < −0.10 is named in the
  finding as a targeted-forgetting flag even if H1/H2 pass on the average.

3 hypotheses — no BH-FDR/multiplicity control owed (house threshold: >10).

## Contamination posture (declared — this EXP evaluates an FT model)

This EXP trains nothing, but its candidate IS a fine-tuned model, so the
2026-06-17 FT contamination amendment is addressed explicitly rather than
waved off:

- **Training-mix overlap audit (the declared criterion):** the FT training
  mix is toolcall-only (the EXP-013 recipe; F-022 records the mix excludes
  its eval benchmarks) and contains **zero MMLU/MMLU-Pro items** — the eval
  suite does not overlap the FT training mix, which is the condition the
  amendment guards.
- **Base-model pretraining contamination cancels in the delta:** MMLU-Pro is
  public and plausibly in qwen3 pretraining; both arms share that exposure
  identically (same base weights), so the paired delta — the only gated
  quantity — is contamination-invariant to first order (the EXP-067
  delta-cancellation argument). Absolute scores carry the standard
  public-benchmark caveat and are not claimed as capability numbers.
- **Scope cap:** if a finding ever wants to hang an importance ≥5 *absolute*
  MMLU claim on this run, a paired orig/perturbed twin at n≥100 stratified
  (option-shuffle perturbation, the MMLU-CF instrument) must run first; the
  forgetting *delta* claim needs no probe under the audit above and is what
  this EXP grounds. A held-out re-slice of MMLU-Pro (the 12K-row source minus
  the vendored 100) is the escalation instrument if the twin is ever owed.

## Trust lifecycle (ADR-008)

Runs enter `raw` → `validity_passed` on clean completion + cf_paired analysis
re-run from the frozen rows. No battery driver exists for this axis, so
`verified` is out of reach for now — the finding files at its honest ceiling
and says so.

## Scoreboard contribution (ADR-009)

Not a scoreboard row (qwen3-4b-ft is not the gold-G subject). The result
feeds the FT-lane decision surface instead: EXP-039 (merge) and EXP-049
(GRPO) both carry 2 pp MMLU no-regression gates whose empirical plausibility
this retro check establishes; a confirmed H1 regression would also re-weight
merging-as-forgetting-mitigation (audit item #6's note).

## Success / failure criteria

- **CONFIRMED (H1 ∧ H2)**: no measurable forgetting at the house threshold —
  the F-022 BFCL gain was not paid for in general capability; the 2 pp gate
  in EXP-039/-049 stands as calibrated; finding files (importance ≤5 without
  the absolute-claim twin).
- **H1 fails (confirmed STEM regression)**: first empirical forgetting
  result in the lab — the finding quantifies the BFCL-gain-vs-STEM-loss
  trade explicitly; DoRA/merge (EXP-037b/EXP-039) get re-prioritized as
  mitigation; any future FT recipe inherits a mandatory CF gate at dispatch.
- **H2 fails but H1 passes**: forgetting concentrated outside STEM —
  H3's per-category table names where; same mitigation consequences, scoped.
- **INCONCLUSIVE (CI straddles zero with point delta < −0.02)**: report
  honestly; the widen-N followup (N=16 or the full 12K-row source re-slice)
  is the named successor, not a silent re-run.

## Kill criteria

- **Answer-extraction failure**: >10% of the first 100 cells produce no
  parseable option letter for either model → the exact_match surface is
  broken for this decode config; halt and fix extraction before burning
  cells (a parse artifact would masquerade as a capability delta).
- **Transport-error cliff**: ≥10% transport errors in the first 100 cells →
  halt, fix serving (litellm-restart / 50-same-error fast-bail lessons).
- **Wall-clock > 2× estimate** (estimate: ~1–3 h for 1600 short-completion
  cells at max_concurrency 4) → kill and diagnose.

## Dispatch dependencies (must clear before sweep dispatch)

1. Pre-reg committed + registered (slug `EXP-078-FORGET-MMLU`).
2. Campaign 2c GPU-queue slot (evaluation lane; explicitly ungated by L-1 —
   no training precondition).
3. Both models resident-servable via Ollama (`qwen3-4b`,
   `qwen3-4b-ft-toolcall-q4-latest` — both registered in the models table;
   1-cell smoke each).
4. Confirm the runner's MMLU exact_match cell path on 1 task (the suite has
   run under EXP-047 lineage tooling; smoke the standard sweep lane before
   the 1600-cell dispatch).

## Out of scope

- Any training or FT-recipe change — measurement only.
- The EXP-039/EXP-049 sweeps themselves (they remain their own pre-regs; this
  EXP only calibrates their shared CF gate).
- Vendoring a dedicated `mmlu-stem-100` suite — the STEM slug-filter over the
  existing vendored suite is the honest reuse; a dedicated suite is a
  followup only if H1 lands inconclusive from task-count starvation.
- Other forgetting surfaces (brutal/hard agentic suites already have FT
  history — F-023/F-024 cover those).

## Reproduction

```bash
lab exp register docs/exp/EXP-078-ft-toolcall-forgetting-check.md --slug EXP-078-FORGET-MMLU
lab sweep run conf/sweep/exp-078-forget-mmlu-base.yaml --enforce-pre-registration
lab sweep run conf/sweep/exp-078-forget-mmlu-ft.yaml --enforce-pre-registration
# paired analysis (cf_paired, STEM filter for H1, full suite for H2)
lab analyze report EXP-078-FORGET-MMLU
```

## Followups gated on this result

- H1/H2 pass → EXP-039/EXP-049 CF gates stand; audit item #6 closes as
  "measured".
- Confirmed regression → mitigation lane (merge/DoRA) re-prioritized; CF gate
  becomes mandatory in every FT dispatch preflight.
- Inconclusive → N=16 or held-out re-slice successor EXP.
