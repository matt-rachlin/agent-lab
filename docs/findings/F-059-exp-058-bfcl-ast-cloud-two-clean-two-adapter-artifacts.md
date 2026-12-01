---
doc_id: f-059-exp-058-bfcl-ast-cloud-two-clean-two-adapter-artifacts
title: 'F-059: EXP-058 (BFCL v3 AST, cloud/L2 cohort, N=8) — glm-5.1-cloud 0.904
  [0.850, 0.954] and qwen3-coder-480b-cloud 0.880 [0.815, 0.942] are CLEAN and
  clear the 0.70 deployable floor (H3 PASS); gpt-oss-120b (0.399) and kimi-k2.6
  (0.386) are ADAPTER ARTIFACTS (ollama-cloud tool_choice=auto structural
  collapse), NOT capability. The EXP''s headline goal — cross-published
  comparability — is UNMET: published BFCL-AST baselines were never fetched and
  2/4 backends are adapter-biased. ADR-048 disposition: NEEDS-MORE (do NOT
  accept). Trust raw (single dispatch).'
zone: lab
kind: finding
status: active
owner: m
created: '2026-07-14'
last_updated: '2026-07-14'
last_verified: '2026-07-14'
trust_level: raw
importance: 5
tags:
- lab
- finding
- bfcl
- tool-calling
- function-calling
- cloud
- l2-cloud
- adapter-artifact
- tool-choice
- third-party-benchmark
- adr-048
- adr-008
- adr-035
- exp-058
depends_on:
- kind: doc
  target: exp-058-bfcl-first-eval
- kind: doc
  target: adr-004-reliability-discipline
- kind: doc
  target: adr-008-result-trust-lifecycle
- kind: doc
  target: adr-009-scoreboard-objective
- kind: doc
  target: adr-035-open-source-cloud-driven-agents
- kind: doc
  target: adr-048-third-party-eval-harness
- kind: doc
  target: f-017-bfcl-tool-choice-artefact
- kind: doc
  target: f-037-exp-047b-confound-confirmed
- kind: doc
  target: f-011-bfcl-v3-external-benchmark
- kind: code
  target: conf/sweep/exp-058-bfcl-first-eval.yaml
- kind: code
  target: packages/lab-eval/src/lab/eval/external/bfcl.py
- kind: artifact
  target: analysis/EXP-058/per-cell.csv
- kind: artifact
  target: analysis/EXP-058/per-model-category.csv
---

# F-059: EXP-058 BFCL v3 AST (cloud/L2) — two clean deployable backends, two adapter artifacts, cross-published goal UNMET

trust_level: raw — single dispatch, no re-run, no verification battery (ADR-008
floor). NOT citable above `raw`; basis in §Trust below.

Date: 2026-07-14
Source: EXP-058 (`EXP-058-BFCL-FIRST-EVAL`), pre-registered at commit `89fb420`,
dispatched cloud-only (local GPU parked), analyzed 2026-07-14 from the frozen
per-cell grades committed at `8fd162c`.

## TL;DR

The lab's first attempt at a cross-published BFCL number landed a real,
useful **capability** result on two backends and a real **infrastructure**
lesson on the other two — but did NOT land the thing the EXP was built for.

1. **Two CLEAN, deployable backends (H3 PASS).** On the vendored BFCL v3 **AST**
   suite (4 categories: simple / multiple / parallel / parallel_multiple, 25/cat
   stratified, seed=58, N=8 seeds; deterministic `bfcl_ast_match`, no LLM judge):
   - **glm-5.1-cloud: 0.904 [0.850, 0.954]**, N=800 — CI-lo 0.850 clears the
     ADR-009 0.70 deployable floor with room. Broad: per-category spread 0.130
     (H4 PASS).
   - **qwen3-coder-480b-cloud: 0.880 [0.815, 0.942]**, N=731 — CI-lo 0.815 also
     clears 0.70. The 731 (vs 800) is a deterministic spend-cap truncation of its
     `simple` tail (see §Error floor), which biases it marginally DOWN.
2. **Two ADAPTER ARTIFACTS — do NOT read as capability.** gpt-oss-120b-cloud
   (0.399 [0.300, 0.488]) and kimi-k2.6-cloud (0.386 [0.293, 0.479]) score low
   for **structural tool-call-surface** reasons, not function-calling
   incompetence. Both ran `tool_choice="auto"` (the ollama-cloud backend ignores
   `"required"` except on openai routes — F-017), and the emission-collapse
   preflight only caught the *zero*-emission case (deepseek-v4-pro, dropped
   pre-run), missing these *partial/structural* collapses. **Their 0.39 numbers
   are not citeable as a BFCL capability signal.**
3. **The EXP's headline goal is UNMET.** EXP-058 existed to produce "the first
   lab BFCL number an outside reader can sanity-check against the public
   leaderboard." That requires (a) published baselines to compare against and
   (b) an unbiased adapter on every backend. Neither holds: the published-AST
   baselines were **never fetched** (H1 is not formally evaluable), and 2 of 4
   backends are adapter-biased.

**Net:** a `tier=cloud` (L2) deployability read on glm-5.1 and qwen3-coder-480b
for BFCL-AST function-calling — real and usable — wrapped around an UNMET
cross-published-comparability goal. Importance is capped at 5 by that miss.

## Gates & verdicts

| H | Gate (pre-registered) | Result | Verdict |
|---|---|---|---|
| H1 | \|lab_acc − published_acc\| < 0.15 per model, else intra-adapter seed-spread < 0.05 | published BFCL-AST baselines **never fetched** (`scripts/exp058_fetch_published_bfcl_numbers.py` + `analysis/exp-058/published-baseline.json` do not exist). Secondary clause: all 4 seed-spreads pass (0.023–0.040) | **NOT FORMALLY EVALUABLE.** The seed-spread pass proves determinism ONLY — not absence of adapter bias. The gating hypothesis is unmet. |
| H2 | max(L2) − max(L1) ≥ 0.10, CI excludes 0 | L1 arm parked (GPU); not run | **HELD / NOT EVALUABLE.** Cross-run peek (NOT a verdict): glm-5.1 0.904 ≈ local `qwen3-14b-q4` 0.910 (F-011) → H2 will likely **FAIL** (L2 ties L1 on this surface). |
| H3 | ≥1 model overall-acc 95% CI-lo ≥ 0.70 | glm-5.1 CI-lo **0.850**; qwen3-coder-480b CI-lo **0.815** | **PASS** (two backends clear it) |
| H4 | best-L2 per-category spread ≤ 0.25 | glm-5.1 spread **0.130** (0.845 parallel_multiple → 0.975 multiple) | **PASS** |

## Headline numbers

Per-model BFCL-AST overall accuracy (task-bootstrap 95% CI, 1000× resamples):

| Model | N cells | overall acc | 95% CI | CI-lo ≥ 0.70? | Status |
|---|---|---|---|---|---|
| **glm-5.1-cloud** | 800 | **0.904** | [0.850, 0.954] | yes | **CLEAN — deployable** |
| **qwen3-coder-480b-cloud** | 731¹ | **0.880** | [0.815, 0.942] | yes | **CLEAN — deployable** |
| gpt-oss-120b-cloud | 800 | 0.399 | [0.300, 0.488] | no | **ADAPTER ARTIFACT** |
| kimi-k2.6-cloud | 800 | 0.386 | [0.293, 0.479] | no | **ADAPTER ARTIFACT** |

¹ 731 (not 800) = deterministic spend-cap truncation of the `simple` tail
(131/200 cells graded); biases qwen marginally DOWN. See §Error floor.

Per-category (from `analysis/EXP-058/per-model-category.csv`):

| Model | simple | multiple | parallel | parallel_multiple |
|---|---|---|---|---|
| glm-5.1-cloud | 0.880 | 0.975 | 0.915 | 0.845 |
| qwen3-coder-480b-cloud | 0.939¹ | 0.955 | 0.855 | 0.790 |
| gpt-oss-120b-cloud | 0.705 | 0.890 | **0.000** | **0.000** |
| kimi-k2.6-cloud | 0.615 | 0.240 | 0.570 | 0.120 |

## Why the two low scores are adapter artifacts, not capability

Both low scorers fail *structurally*, in patterns that a `tool_choice` surface
fix would move — not in the diffuse way genuine incompetence looks:

- **gpt-oss-120b-cloud — parallel-tool-emission collapse.** Scores exactly
  **0.000 on BOTH parallel categories** (parallel + parallel_multiple), with
  **400/400** of those cells failing as `parallel_function_checker_no_order:wrong_count`
  — i.e. it emits a *single* tool call where N parallel calls are required. It is
  otherwise competent (0.890 multiple, 0.705 simple). This is a
  one-call-per-turn emission ceiling under `tool_choice="auto"`, not a reasoning
  failure.
- **kimi-k2.6-cloud — wrong-func-name on simple + no-match on parallel.**
  `simple_function_checker:wrong_func_name` ×191 and
  `parallel_function_checker_no_order:cannot_find_match` ×247 dominate its errors
  — it is calling *the wrong function* / not producing matchable calls, the
  signature of a tool-spec/renderer surface mismatch rather than a capability
  gap.

Both ran `tool_choice="auto"` because the ollama-cloud backend ignores
`"required"` except on openai routes (F-017). The EXP's emission-collapse
preflight caught only the *zero*-emission case (deepseek-v4-pro, dropped
pre-run) and let these *partial/structural* collapses through the smoke gate.

## Error floor — clean, not infra noise

The 2.16% error floor is **all `SpendCapExceeded`** on qwen3-coder-480b-cloud
(the core-llm tier-1 $2 cap): a clean deterministic cutoff, not transport/infra
noise. It truncated qwen's `simple` category to 131/200 graded cells (its best
category), so the qwen 0.880 is if anything a mild **under**-estimate. All other
three backends graded a full 800 cells. No transport-error or timeout family
appears in the grades.

## ADR-048 disposition — NEEDS-MORE (do NOT accept)

EXP-058 was the gating experiment for ADR-048's `proposed → accepted`
transition. **This finding does NOT authorize that transition.** ADR-048 stays
`proposed`; disposition = **NEEDS-MORE**. The pre-reg's own rule ("H1 fails for
any model → ADR-048 stays proposed") is satisfied twice over: H1 is not even
evaluable, and 2/4 backends are adapter-biased.

Two independent paths to `accepted` (either suffices, both are cleaner):

1. **Fix the tool-call surface + re-run.** Give gpt-oss-120b and kimi-k2.6 a
   `tool_choice` route that actually forces multi-call emission (openai-route
   `"required"`, or a per-model renderer/system-prompt fix), extend the
   emission-collapse preflight to catch *partial* collapse (not just zero), and
   re-run the full cohort. Then all four backends carry unbiased numbers.
2. **Fetch + pin published AST baselines and scope acceptance to the clean
   backends.** Implement `scripts/exp058_fetch_published_bfcl_numbers.py`,
   materialize `analysis/exp-058/published-baseline.json`, pin the BFCL-v3
   dataset-revision SHA (see §Contamination), and accept ADR-048 scoped to
   glm-5.1 + qwen3-coder-480b only (the two backends with valid numbers).

Until one path lands, the scoreboard column `external_bfcl_v3_live` stays
`candidate` — no promotion from this run.

## Notes — reusable model-surface signals (carry forward)

Two backend-surface facts worth reusing before any future ollama-cloud
tool-calling dispatch (both under `tool_choice="auto"`, F-017 regime):

- **gpt-oss-120b-cloud parallel-tool-emission collapse.** Emits one tool call
  per turn; scores exact 0.000 on any BFCL parallel category
  (`parallel_function_checker:wrong_count`, 400/400 here). Needs a forced
  multi-call emission route before it can be scored on parallel function-calling.
- **kimi-k2.6-cloud wrong-func-name on simple.** `wrong_func_name` ×191 on
  `simple` + `cannot_find_match` ×247 on parallel — a tool-spec/renderer surface
  mismatch, not a reasoning gap. Recalibrate its tool surface before trusting any
  low BFCL number for it.

The general lesson: the emission-collapse preflight must catch *partial /
structural* collapse (single-call-where-N-required, wrong-func-name), not only
the *zero*-emission case it currently gates on.

## Tier (ADR-035)

`tier=cloud` (L2) end-to-end — all four backends are Ollama-Cloud / core-llm
cloud routes. Per ADR-035 this finding makes **no** `tier=local` deployability
claim: the glm-5.1 / qwen3-coder-480b deployable read is a cloud-tier read only.
The local qwen3-14b-q4 0.910 (F-011) referenced in the H2 peek is a separate L1
measurement and is used only as a consistency peek, never as a gate input.

## Contamination posture

Per ADR-048 §"Trust gate", the 2026-06-17 PaCoST-style paired orig/perturbed
probe does NOT apply to BFCL (synthetic function-calling prompts, not retrieved
documents). **What IS owed and currently MISSING**: the BFCL-v3
dataset-revision SHA is **not pinned** in the analysis artifacts. ADR-048
§"Contamination posture" requires any per-model number cited as cross-published
to carry that SHA. This is a **TODO** and is a hard precondition for any real
cross-published comparability claim (blocks ADR-048 accept-path #2).

## Trust (ADR-008) — why `raw`

Single dispatch, no re-run, no verification battery. Per the ADR-008 ladder
(`raw → validity_passed → …`), a first-and-only sweep sits at `raw`: the grades
are deterministic (`bfcl_ast_match`, no judge) and the seed-spreads are tight
(0.023–0.040), but no eval-validity gate has been run over the cells and no spot
re-run has confirmed the recorded scores. The two adapter-artifact backends
further mean the cohort is not internally clean. **Not citable above `raw`.** The
promotion path is the ADR-048 accept-path #1 re-run (which is also the
verification battery for the clean backends).

Importance **5**: two genuinely useful cloud-tier deployable reads (glm-5.1,
qwen3-coder-480b clear 0.70 CI-lo), but the EXP's headline cross-published goal
is UNMET (no published baselines + 2/4 adapter-biased), which caps the finding
below the level where it would move ADR-048 or the scoreboard. The importance-≥7
evidence-link rule is not triggered; evidence links are carried anyway.

## Evidence links

- **Pre-reg**: `docs/exp/EXP-058-bfcl-first-eval.md`, commit `89fb420` (ADR-004:
  commit = pre-registration). Dispatch reconciliation (cloud-only, AST
  substitution, deepseek-v4-pro drop) recorded in the doc + sweep YAML header.
- **Sweep**: slug `EXP-058-BFCL-FIRST-EVAL`,
  `conf/sweep/exp-058-bfcl-first-eval.yaml` (frozen 100-slug stratified list,
  seed=58); 4 models × 8 seeds × 100 tasks = 3200 case-cells.
- **MLflow**: experiment **183** (`EXP-058-BFCL-FIRST-EVAL`).
- **Analysis (grades committed at `8fd162c`)**: `analysis/EXP-058/per-cell.csv`
  (per-cell valid/error_type/finish_reason), `analysis/EXP-058/per-model-category.csv`
  (per-model × category accuracy).

## Relationship to prior findings

- **F-011 (BFCL v3 external benchmark, local incumbent)**: consistency peek
  only. glm-5.1-cloud 0.904 ≈ local qwen3-14b-q4 0.910 → the L2-beats-L1
  premise (H2) will likely fail on this surface. Not a gate input.
- **F-017 (BFCL tool-choice artefact)**: the root cause here — ollama-cloud
  ignores `tool_choice="required"` except on openai routes. This finding is the
  second consumer of that lesson; the adapter artifacts are its direct
  consequence.
- **F-037 (decoding-surface confound)**: same family as the deepseek-v4-pro
  pre-run drop (zero-emission collapse); the gpt-oss/kimi cases are the
  *partial*-collapse cousins the preflight missed.

## Recommendations

1. **Cite glm-5.1-cloud and qwen3-coder-480b-cloud only** as the EXP-058 BFCL-AST
   deployable result (cloud tier). Do NOT cite gpt-oss-120b's 0.399 or
   kimi-k2.6's 0.386 as capability numbers anywhere.
2. **Hold ADR-048 at `proposed`** (disposition NEEDS-MORE). Pick accept-path #1
   (surface fix + re-run) or #2 (fetch/pin published AST + scope to clean
   backends).
3. **Extend the emission-collapse preflight** to catch partial/structural
   collapse (single-call-where-N, wrong-func-name), not only zero-emission.
4. **Pin the BFCL-v3 dataset-revision SHA** in the analysis artifacts before any
   cross-published claim.

## Followups (named, none committed)

1. **Tool-surface fix + full re-run** for gpt-oss-120b + kimi-k2.6 (accept-path
   #1) — also the verification battery for the two clean backends.
2. **`scripts/exp058_fetch_published_bfcl_numbers.py`** + `published-baseline.json`
   + dataset-revision SHA pin (accept-path #2 / H1 evaluability).
3. **Partial-collapse preflight** upgrade in the BFCL smoke gate.
4. **L1 arm** (deepseek-r1-7b / qwen3-14b-q4) when the GPU returns → makes H2
   formally evaluable.

## Source artifacts

- EXP: `docs/exp/EXP-058-bfcl-first-eval.md` (pre-reg `89fb420`)
- Sweep: `conf/sweep/exp-058-bfcl-first-eval.yaml` (slug `EXP-058-BFCL-FIRST-EVAL`)
- Adapter: `packages/lab-eval/src/lab/eval/external/bfcl.py`
- Analysis: `analysis/EXP-058/{per-cell.csv, per-model-category.csv}` (commit `8fd162c`)
- MLflow: experiment 183
- Priors: `docs/findings/F-011-bfcl-v3-external-benchmark.md`,
  `docs/findings/F-017-*.md`, `docs/findings/F-037-*.md`
- Gating ADR: `docs/adr/ADR-048-third-party-eval-harness.md` (stays `proposed`)
</content>
</invoke>
