---
doc_id: exp-053c-research-assistant-extractor-v2
title: 'EXP-053c: research-assistant extractor v2 — does decision-rule-directed
  claim-kind assignment (extractor prompt v2) lift the verifier-gradable claim
  share from ~0 to >=0.40 and clear the H1/H5 gates that free-choice kind
  assignment (v1) failed at BOTH tiers, with the L2 driver held fixed?'
zone: lab
kind: exp
status: complete
owner: m
created: '2026-07-10'
last_updated: '2026-07-15'
last_verified: '2026-07-15'
tags:
- lab
- exp
- bodies
- research-assistant
- verifier-grounded
- adr-042
- adr-039
- adr-035
- adr-008
- pre-registered
- dispatch-gated
- l2-cloud
- extractor-v2
depends_on:
- kind: doc
  target: exp-053-research-assistant-mvp
- kind: doc
  target: exp-053b-research-assistant-l2
- kind: doc
  target: f-050-research-assistant-l1-not-deployable-verifier-contract-holds
- kind: doc
  target: adr-042-verifier-grounded-emission
- kind: doc
  target: adr-004-reliability-discipline
- kind: doc
  target: adr-008-result-trust-lifecycle
- kind: doc
  target: adr-035-open-source-cloud-driven-agents
- kind: doc
  target: adr-039-agent-containerization-invariant
- kind: code
  target: packages/lab-bodies/src/lab/bodies/research_assistant/body.py
- kind: code
  target: packages/lab-bodies/src/lab/bodies/research_assistant/prompts.py
- kind: code
  target: conf/agents/research-assistant.yaml
- kind: code
  target: docs/exp/_data/research-assistant-labself-v0.1.yaml
- kind: code
  target: scripts/exp053_research_assistant.py
- kind: code
  target: scripts/research_assistant_perturbed_twin.py
---

> ⚠️ **DO-NOT-CITE (pre-0ff9790 retrieval path)** — retrieval numbers in this document predate the lancedb 10-row BM25 fix (commit `0ff9790`, 2026-07-14); the BM25/sparse half of `hybrid_query` scored against ≤10 rows. Source run for F-051. Disposition ledger: [`analysis/retrieval-evidence-audit-2026-07-16.md`](../../analysis/retrieval-evidence-audit-2026-07-16.md).


# EXP-053c: research-assistant extractor v2 (decision-rule-directed kind assignment)

Date created: 2026-07-10
Status: complete (see Results — 2026-07-10 run of record)
Pre-registered: this commit
Parents: `EXP-053` (§Followups, H5-fail branch: "rework the extractor —
structured-output prompt iteration") + `EXP-053b` (§Results, mechanism
insight: "suite/verifier-DIRECTED kind assignment"). Finding: `F-050`.

## Question

The two parents produced a **two-tier mechanism result** that motivates
exactly one change:

- **L1 (EXP-053, run of record `8d2183e9a101`)**: deepseek-r1-7b under
  the v1 extractor prompt labeled claims **eagerly and noisily** — a
  small gradable surface existed (H2 held at 0/9 FP) but ungraded rate
  was 0.9173 and extraction recall 0.4687. H1/H5 FAIL.
- **L2 (EXP-053b, smoke-gate verdict)**: kimi-k2.6-cloud under the
  **byte-identical** v1 prompt labeled ~100% of claims
  `citation`/`prose` — semantically defensible, but **zero
  verifier-gradable surface** (smoke v3: all claims `verifier: none`;
  probe v2 at n=150: 15 cells / 20 claims / 0 graded). The 400-cell
  sweep never dispatched; its smoke gate blocked it three times
  consistently.

Under the v1 prompt, claim-kind assignment is the driver model's
**free choice** — the gradable surface is a function of model
temperament (deepseek eager/noisy, kimi all-citation/zero-gradable),
not of the pipeline design. **The binding constraint on the ADR-042
pipeline is the extractor's kind policy, not driver capability — at
both tiers.**

This EXP changes exactly one variable versus EXP-053b: the extractor
prompt, v1 → v2, where v2 gives the extractor explicit **decision
rules** for kind assignment (plus one worked payload example per
verifier-backed kind) instead of leaving the kind label to model
choice. Everything else — suite, body pipeline, verifier stack, judge,
rubric, container spec, driver, seeds — is held byte-identical to
EXP-053b's pre-registered configuration.

## Method

### Tier declaration (ADR-035 — REQUIRED)

| field | value |
|---|---|
| **primary_layer** | `cloud` (L2 / Tier 1, Ollama Cloud open-source via the litellm route) |
| **rationale_for_not_L1** | Measured L1 failure, EXP-053 run of record `8d2183e9a101`: H1.a 0.3276 CI95 [0.2069, 0.4483] vs gate ≥0.70; H1.b 0.9173 CI95 [0.8959, 0.9372] vs gate ≤0.30; H5 0.4687 CI95 [0.4185, 0.5163] vs gate ≥0.80 — the same promotion evidence EXP-053b cited, unchanged. Additionally, single-variable discipline: EXP-053b's driver (kimi-k2.6-cloud) is HELD FIXED here so the extractor prompt version is the only variable; dropping back to L1 would add a second variable and make any delta uninterpretable. |
| **rationale_for_not_L2** | n/a — primary_layer is not `frontier`. L3 only with explicit cost authorization AND a measured L2 failure per ADR-035 recursive scarcity (see §Followups, H7-clears-H1-fails branch). |

### Models

| role | model | layer | route |
|---|---|---|---|
| driver | `kimi-k2.6-cloud` | cloud (L2) | litellm `:4000` → Ollama Cloud; unchanged from EXP-053b (route verified live 2026-07-10) |
| judge | `glm-5.2-cloud` | cloud | unchanged from EXP-053/053b (EXP-024 pattern) |

### Held fixed (everything except the extractor prompt version)

- **Eval suite**: `research-assistant-labself-v0.1`, frozen
  `2026-07-10T04:24:40Z` — byte-identical, no re-freeze, no edits.
- **Body pipeline**: `lab.bodies.research_assistant` — retrieve /
  draft / extract / grade / emit stages unchanged; the only delta is
  which extractor system prompt `_claim_extract` sends (see §Changed).
- **Retrieval**: `kb_query("lab-self", question, k=8, fusion="rrf")`,
  lab-self KB sealed 2026-06-17T14:01:19Z. Unchanged.
- **Verifier stack**: `lean_check` / `z3_solve` / `sympy_eval` /
  `hypothesis_check` per ADR-042 claim-shape table, in the
  Lean-equipped container spec (commit `c1d705d`: elan + Mathlib
  mounts) WITH the cloud-tier audit fix (commit `875b6d9`: LAB_PG_DSN
  in the derived spec — the EXP-053b probe/smoke v1 100%-infra-fail
  fix). Both fixes are inherited state, not variables: they were
  already live for EXP-053b's smoke v3 / probe v2.
- **Judge**: `glm-5.2-cloud`, temperature 0, same payload shape.
- **Rubric**: EXP-053 §Rubric verbatim (verified/refuted vs
  annotation → TP/FP/TN/FN; `unverified` → ungraded rate).
- **Container spec**: `conf/agents/research-assistant.yaml` per
  ADR-039.
- **Driver timeout**: `--draft-timeout 110` — the EXP-053b smoke-v3
  setting that produced full drafts at kimi latency (smoke v2's 60s
  body default truncated a draft at 59s wall). Recorded in run
  metadata; a single draft caps at 110s, under the 120s mean-wall
  kill criterion; typical cells run 55–90s.
- **Seeds**: N=8, recorded per cell; cell-to-cell variance via
  temperature sampling (frozen body API exposes no seed field — same
  written justification as EXP-053/053b and exp024).

### Changed vs EXP-053b (the single variable)

- **Extractor prompt version: v1 → v2** — selected via
  `ResearchAssistantConfig.extractor_prompt_version: "v2"`
  (`packages/lab-bodies/src/lab/bodies/research_assistant/body.py`;
  prompt text `EXTRACT_SYSTEM_V2` in
  `packages/lab-bodies/src/lab/bodies/research_assistant/prompts.py`).
  The v2 prompt makes claim-kind assignment **decision-rule-directed**:
  explicit rules for when a claim IS `arithmetic` / `algebraic` /
  `sat_unsat` / `logical_entailment` / `code_property` /
  `lean_theorem` (rather than the model's free choice), plus one
  worked payload example per verifier-backed kind. `EXTRACT_SYSTEM_V1`
  is retained verbatim in the same module so the two prompts are
  A/B-able and the version choice is explicit in every trace. **The
  exact v2 prompt text is committed at the same SHA as this doc** —
  the pre-reg commit freezes the prompt, per commit = pre-registration.
- **F-037 decoding-surface calibration**: NOT re-run — the driver is
  unchanged from EXP-053b, whose calibration PASSED on
  kimi-k2.6-cloud (think_rate 1.0, degenerate 0.167,
  `analysis/exp-053b/calibration.json`). The calibration is a
  per-model property of the draft surface; the extract turn was
  always structured-output. Result transfers.

### Arms + matrix

- **`arm-research-assistant` only** (main arm; ablation arms grounded
  at L1 per EXP-053 H3/H4, not re-run — unchanged from EXP-053b).
- 1 arm × 50 questions × 8 seeds = **400 question-cells**
  (~800–1,200 claim-cells).

### Cloud posture (ADR-035 / ADR-008)

- **Trust cap**: driver AND judge are cloud actors → all axes capped
  at **`validity_passed`** (cloud-dependent; no independent re-run)
  until an independent re-grade, per ADR-008. MLflow run tagged
  `tier=cloud` per ADR-035; any deployable claim characterizes as
  **"L2-clear"**, not L1-local.
- **Cost**: Ollama Cloud Pro subscription — no per-token bill.
  **Wall: ~7 h** at measured kimi latency (55–90 s/cell × 400 cells;
  slower than EXP-053b's original 2.5–3.5 h estimate, which predated
  the measured smoke-v3 timings and the 110s draft ceiling). Declared
  up front: this is the longest research-assistant sweep to date.
  GPU wall ~0 (no local model load; verifier subprocesses are CPU) —
  no gpu_lease contention with local sweeps.
- **Parallelism**: driver sequential per cell; judge shares the
  ≤3-distinct-models Ollama Cloud budget with the driver (noted,
  non-binding — unchanged from EXP-053b).

## Hypothesis

Gates H1.a / H1.b / H2 / H5 are **inherited verbatim** from
EXP-053/EXP-053b (same metric definitions, same thresholds, same
bootstrap-CI discipline, N=8 seeds, 95% CIs, 1000 resamples):

- **H1 (verifier-grounded accuracy + ungraded-claim rate)**:
  `arm-research-assistant` mean verifier-grounded accuracy ≥ **0.70**
  with 95% bootstrap CI lower bound ≥ **0.60** (H1.a), AND mean
  ungraded-claim rate ≤ **0.30** with CI upper bound ≤ **0.40**
  (H1.b). Metric per EXP-053 §Hypothesis (`unverified` excluded from
  numerator and denominator of H1.a).
- **H2 (verifier false-positive rate)**: `verified`-tagged claims
  actually correct at ≥ **95%** (95% bootstrap CI lower bound); i.e.
  verifier FP rate < **5%**. H2 passed at L1 (0/9 FP) on a tiny
  surface; the v2 prompt is DESIGNED to widen the gradable surface,
  so this gate protects against the failure mode where directed kind
  assignment shoves ungradable claims into verifier-backed kinds and
  the verifiers rubber-stamp malformed payloads.
- **H5 (extraction recall)**: claim extraction recovers ≥ **0.80** of
  annotated load-bearing claims per question (mean across 50
  questions, 95% CI lower bound ≥ **0.70**).
- **H7 (NEW — the directed-kind mechanism, this EXP's direct
  measurement)**: under the v2 prompt, the **verifier-gradable claim
  share** — extracted claims whose `kind` maps to a verifier tool
  (`lean_theorem`, `arithmetic`, `algebraic`, `integral`,
  `derivative`, `solve`, `sat_unsat`, `logical_entailment`,
  `code_property`) as a fraction of all extracted claims — is
  ≥ **0.40** (mean across the 400 cells, 95% bootstrap CI lower bound
  ≥ **0.30**, 1000 resamples). Baseline under v1 at the same driver:
  **~0** (EXP-053b smoke v3: 0 gradable; probe v2 n=150: 0/20 claims
  graded, all `verifier: none`). H7 is the mechanism gate: it
  measures whether decision-rule-directed kind assignment actually
  produces a gradable surface, independently of whether the graded
  claims are then accurate (H1) or complete (H5). Denominator note:
  the metric is computed over extracted claims (kind labels), not
  grading outcomes, so it CANNOT denominator-collapse the way the
  parents' H6 metric did.
- **H6 (contamination — AMENDED probe metric, pre-registered here)**:
  paired orig/perturbed eval at **n = 100** stratified by
  claim-shape, `--model kimi-k2.6-cloud --draft-timeout 110`, fresh
  output `analysis/exp-053c/contamination.json`. **Metric
  amendment**: the parents' pre-registered probe metric
  (verifier-grounded accuracy Δ) was **denominator-collapsed in BOTH
  parents** (EXP-053 §Correction: 5–17 graded cells per side at
  ungraded 0.92; EXP-053b probe v2: 0 graded claims — Δ undefined by
  construction). Per the EXP-053 correction's own declaration ("a
  pre-registered metric amendment (judge-accuracy-based Δ) is the
  honest fix — declared there, not patched here"), this EXP is the
  "there": the probe metric is **|Δ(orig − perturbed)| on
  full-denominator judge-answer-accuracy** — the glm-5.2-cloud judge
  verdict on the drafted answer vs annotation, denominator = ALL
  probe cells (the robust recompute already used in the EXP-053 H6
  correction, where it read orig 0.42–0.46 vs perturbed 0.51–0.52,
  the anti-contamination direction). Pass criterion:
  `|Δ| < 0.10` absolute. **Hard dispatch gate**: the sweep does not
  dispatch until this probe passes.

H3/H4 (mechanism checks) are **not re-run** — grounded at L1, see
§Arms.

Not FT: this EXP fine-tunes nothing; H6 is the pre-training-mix
overlap probe the parents' contamination posture requires (lab docs
with public mirrors). Re-run with a fresh artifact because (a) the v2
prompt changes what surface the extract turn exposes and (b) both
parent probe artifacts are unusable under the amended metric's
provenance requirements (the EXP-053 artifact was overwritten by a
zombie container — see EXP-053 §Correction item 1).

## Success / failure criteria

- **CONFIRMED (deployable at L2, extractor v2)**: H1 ∧ H2 ∧ H5 ∧ H6
  pass (∧ H7, which they structurally imply — H1.b ≤0.30 is
  unreachable at gradable share ~0). Consequences: deployable shape
  is **"research_assistant at L2 with extractor v2"**; ADR-042
  transitions `proposed → accepted`; `lab ask` is promoted from
  experimental with `--model kimi-k2.6-cloud` as default
  (containerized per ADR-039); scoreboard row tagged `tier=cloud` /
  L2-clear; trust capped at `validity_passed` pending independent
  re-grade per ADR-008.
- **PARTIAL (mechanism works, driver ceiling)**: H7 passes but H1
  fails → directed kind assignment produces the gradable surface,
  and the L2 driver still can't draft/grade accurately enough → the
  driver is the ceiling at L2; the L3 branch opens, ONLY with
  explicit cost authorization per ADR-035 recursive scarcity (this
  result is the measured-L2-failure evidence L3 requires). ADR-042
  stays `proposed`.
- **REFUTED (directed-prompt approach dead)**: H7 fails
  (gradable share < 0.40 or CI-lower < 0.30) → prompt-level decision
  rules do NOT reliably direct kind assignment; the next mechanism is
  **schema-constrained decoding** (structured outputs — grammar/JSON-
  schema enforcement at the decoder, so kind assignment is constrained
  by construction, not by instruction). ADR-042 stays `proposed`.
- **REFUTED (contract broken)**: H2 fails (verifier FP ≥ 5%) → the
  widened gradable surface broke the verifier-grounded contract
  (malformed-payload rubber-stamping per §Hypothesis H2 note);
  per-tool FP drilldown per EXP-053 §Pre-mortem; ADR-042 stays
  `proposed`.
- **H6 fails (|Δ| ≥ 0.10 on the amended metric)**: sweep does not
  dispatch (hard gate); finding caps at importance 5 per the
  contamination-gate discipline; suite-rework EXP (questions away
  from public-facing docs) precedes any re-attempt.

## Kill criteria

Inherited from EXP-053b (same thresholds, enforced in-loop by the
driver's fast-bail bookkeeping):

- **Claim-extraction blow-up**: mean claims/question > **15** → halt.
- **Wall-clock blow-up**: mean per-question wall > **120s** (after
  ≥30 cells) → halt.
- **Verifier flake**: verifier `unavailable` on > **30%** of
  applicable claims (after ≥30 applicable) → halt.
- **Transport-error rate**: > **5%** of cells failing with
  transport/rate-limit errors (Ollama Cloud 429/5xx via the litellm
  route) → halt (checked after ≥30 cells).

Smoke gate (EXP-053b shape + the v2-mechanism check): a 6-question
smoke (1 per verifier stratum + 1 citation) at
`--model kimi-k2.6-cloud --draft-timeout 110` must produce non-empty
`claims` per question, ≥1 `verified` AND ≥1 `unverified` observed
across the 6, **AND ≥2 verifier-gradable-labeled claims across the 6**
(kind in the H7 verifier-backed set) — the v2 mechanism must show up
in-smoke; this is exactly the gate that blocked EXP-053b's sweep three
times under v1, now with the explicit gradable-count floor.

## Contamination posture

Per the 2026-06-17 amendment: probe in scope (public-mirror overlap of
lab docs with the driver's pre-training mix, per EXP-053
§Contamination posture). Fresh probe REQUIRED with the AMENDED
full-denominator judge-answer-accuracy metric (details under H6 —
n=100 paired orig/perturbed, stratified by claim-shape, kimi driver,
`--draft-timeout 110`, pass at |Δ| < 0.10). Probe output:
`analysis/exp-053c/contamination.json` (fresh path — no artifact
sharing with either parent, per the EXP-053 overwrite incident).
Hard dispatch gate.

## Reproduction

```bash
# 0. Pre-dispatch dir (the exp-053 perm incident: the analysis mount
#    is rw but dir ownership matters to the container UID):
mkdir -p /data/lab/code/analysis/exp-053c
chmod o+rwx /data/lab/code/analysis/exp-053c

# 1. Register the plan (this file; commit first — commit = pre-reg;
#    the same SHA carries EXTRACT_SYSTEM_V2 + extractor_prompt_version):
lab exp register docs/exp/EXP-053c-research-assistant-extractor-v2.md

# 2. Contamination probe — AMENDED metric (hard dispatch gate).
#    NOTE: the twin script now takes --draft-timeout too:
python scripts/research_assistant_perturbed_twin.py --n 100 \
  --stratified --arms arm-research-assistant \
  --model kimi-k2.6-cloud \
  --draft-timeout 110 \
  --out analysis/exp-053c/contamination.json

# 3. Smoke (6 cells; must satisfy the smoke gate incl. the >=2
#    verifier-gradable-labeled claims floor):
~/scripts/lab-dispatch scripts/exp053_research_assistant_smoke.py \
  --model kimi-k2.6-cloud \
  --draft-timeout 110 \
  --exp-slug EXP-053c \
  --out analysis/exp-053c/smoke.json

# 4. DISPATCH-GATED — only after probe + smoke pass:
~/scripts/lab-dispatch scripts/exp053_research_assistant.py \
  --arms arm-research-assistant \
  --model kimi-k2.6-cloud \
  --exp-slug EXP-053c \
  --pre-reg docs/exp/EXP-053c-research-assistant-extractor-v2.md \
  --draft-timeout 110 \
  --out analysis/exp-053c/results.json

# 5. Analyze + write F-NNN. Target importance:
#    - H1+H2+H5+H6 (+H7) confirm: importance 7 (first deployable
#      verifier-grounded body; ADR-042 proposed -> accepted; L2-clear
#      with extractor v2).
#    - H7 pass, H1 fail: importance 6 (mechanism grounded, driver
#      ceiling named; L3 branch scoped).
#    - H7 fail: importance 5-6 (directed-prompt refuted at two data
#      points; schema-constrained decoding EXP queued).
```

## Dispatch dependencies

1. **v2 prompt + config landed at this SHA** — `EXTRACT_SYSTEM_V2`
   (+ `EXTRACT_SYSTEM_V1` retained verbatim) in
   `packages/lab-bodies/src/lab/bodies/research_assistant/prompts.py`
   and `extractor_prompt_version: "v2"` on `ResearchAssistantConfig`
   in `body.py`, with the version recorded per trace. In-progress in
   the working tree at authoring time; the pre-reg commit and the
   prompt text MUST land in the same commit (the commit freezes the
   variable).
2. **Trace records the prompt version** — smoke output must show
   `extractor_prompt_version: "v2"` in cell metadata before the sweep
   (guards against the default silently resolving to v1).
3. **litellm route** — `kimi-k2.6-cloud` re-verified live at dispatch
   (`/v1/models`); in-container route resolves the cloud model
   (pasta → tailnet IP gotcha applies to host services).
4. **Contamination probe** — fresh n=100 run, AMENDED metric, must
   PASS (hard gate; step 2 of §Reproduction).
5. **Smoke** — 6 cells incl. the ≥2 verifier-gradable-claims floor
   (step 3 of §Reproduction).
6. **Analysis dir perms** — step 0 of §Reproduction.
7. **Suite/KB/spec freeze check** — suite manifest hash equals the
   2026-07-10T04:24:40Z freeze; lab-self KB seal intact; container
   spec at `c1d705d` + `875b6d9` (Lean-equipped, LAB_PG_DSN present);
   body files unchanged after the pre-reg SHA.
8. **Calibration (inherited)** — EXP-053b's kimi-k2.6-cloud F-037
   calibration PASS (`analysis/exp-053b/calibration.json`) transfers;
   driver unchanged. No re-run.

## Out of scope

- **Schema-constrained decoding (structured outputs)** — the NEXT
  mechanism, pre-named in §Success/failure; scoped only if H7 fails
  here. Bundling it now would make an H7 pass uninterpretable
  (prompt rules? decoder constraint? both?).
- **L3 / frontier drivers** — only with explicit cost authorization
  AND this EXP's measured L2 failure per ADR-035 recursive scarcity.
- **Ablation arms** (no-verifier / no-retrieval) — grounded at L1;
  not re-run.
- **Suite rework, multi-turn, cross-KB, memory** — unchanged from
  EXP-053 §Out of scope.

## Followups gated on this result

- **CONFIRMED** → deployable shape "research_assistant at L2 with
  extractor v2"; ADR-042 `proposed → accepted`; `lab ask` promoted
  from experimental with `--model kimi-k2.6-cloud` default;
  scoreboard `research_assistant` lane row tagged L2-clear;
  independent re-grade queued to move trust past the cloud cap.
- **H7 passes, H1 fails** → the driver is the ceiling at L2; L3
  driver EXP scoped, dispatched ONLY with explicit cost authorization
  (this result supplies the measured-L2-failure evidence ADR-035
  requires).
- **H7 fails** → the directed-prompt approach is refuted (two-tier v1
  evidence + directed v2 evidence); next mechanism is
  schema-constrained decoding (structured outputs) as its own
  single-variable pre-reg.
- **H2 fails** → per-tool FP drilldown on the widened surface;
  ADR-042 amendment names the failing tool's per-call guard.
- **H6 fails** → sweep never dispatched; suite rework EXP
  (public-facing-doc contamination) before any re-attempt.
- **H5 fails with H7 passing** → kind assignment is fixed but claim
  COVERAGE is not — the extractor finds gradable kinds for the claims
  it emits while still dropping annotated load-bearing claims;
  extraction-coverage iteration (claim enumeration, not kind
  assignment) is the follow-on variable.

## Pre-dispatch amendment (2026-07-10, before any sweep cell ran)

The first smoke (pueue 149) failed with the prose-fallback signature.
Root cause: kimi spends 60–180s of REASONING on the extract turn and
hits `extract_timeout_sec` (30s default) — the reasoning burn that
`extract_max_tokens` addressed at the token level recurs at the
wall-clock level. Live A/B on the smoke's own q001 draft: with
ollama `think:false` on the extract turn only, the identical v2
labels (3 arithmetic + citation, correct payloads) arrive in **3.7s**
vs the timeout path.

Amended dispatch config (declared here BEFORE the sweep; no sweep
data existed at amendment time): `extract_think=false`
(`--extract-no-think`) on the extract turn only. The DRAFT turn keeps
the model's reasoning surface untouched (F-037 discipline — answer
quality is where reasoning matters; the extract turn is a
structured-output transform and v2's decision rules do the labeling
work). All gates, kill criteria, and every other held-fixed item are
unchanged. Probe verdict (judge_pass=true, |Δ|=0.04) predates this
amendment and is unaffected: the probe's contamination measurement is
draft-side (answer accuracy), not extract-side.

## Results (2026-07-10 — run TRUNCATED by the ADR-026 spend cap at 50/400 cells)

The record sweep (run `a0a944a9d8f3`, pueue 151) completed seed 0 for
all 50 questions, then hit the lab's own cost governance:
`SpendCapExceeded: actor 'research_assistant' tier-1 spend cap
reached` on every one of the remaining 350 cells (the day's cumulative
kimi spend across probe ×2, smokes ×3, and the sweep landed on the
ADR-026 per-actor cap). This is an authorization boundary, not infra:
raising it is a human decision by design.

Seed-0 clean subset (n=50 questions — NOT certifiable, N=1 vs the
pre-registered N=8, but the direction is strong):

| metric | seed-0 value | gate | read |
|---|---|---|---|
| judge answer accuracy | **0.840** | (H3/H4 aux) | vs 0.476 at L1 — the L2 driver is far better at answering |
| H5 extraction recall | **0.820** | ≥0.80 | driver's gate flag TRUE on the subset |
| H2 verifier FP | **0.0** (0 FP) | <5% | contract holds at L2 too |
| H7 gradable share | 0.167 | ≥0.40 | UNDER — sympy-only in this subset (32/192); lean/z3/hypothesis kinds that appeared in the smoke did not appear at seed 0 |
| H1.b ungraded | 0.833 | ≤0.30 | UNDER-performing; dominated by citation labels on the lookup-heavy suite |

**Status: BLOCKED ON SPEND AUTHORIZATION (user decision).** Options:
(a) raise/reset the ADR-026 cap for actor `research_assistant` and
re-dispatch the full N=8 sweep (~7h, no code change); (b) accept the
truncated run as directional evidence only. No verdict is rendered on
N=1. The H7/H1.b seed-0 shortfall also tempers expectations: even
with authorization, the current v2 rules may land PARTIAL (H5/H2
strong, H7/H1.b weak) — the citation-dominant labeling on a
lookup-heavy suite is a suite-composition interaction worth naming in
the eventual finding.

## Results (2026-07-10 — run of record, N=8, run `010235cf26ce`, pueue 161)

Full 400-cell sweep after the ADR-026 cap raise (research_assistant
tier-1 → $20/day ledger, matching the bakeoff precedent rows;
recorded ep4-20260710T194254Z-ae55). **400/400 cells, zero errors, no
kills, 17.4s mean wall** — the cleanest run of the campaign.

| H | Gate | Result | Verdict |
|---|---|---|---|
| H1.a grounded accuracy | ≥0.70, CI-lower ≥0.60 | **0.6098**, CI95 [0.5366, 0.6829] | **FAIL** (both legs) |
| H1.b ungraded rate | ≤0.30, CI-upper ≤0.40 | **0.8755**, CI95 [0.8573, 0.8922] | **FAIL** |
| H2 verifier FP-rate | <5% | **0.0211**, CI95 [0.0, 0.0526] (2 FP / 95 verified) | **PASS on point; CI-upper grazes 5.26%** — report both readings |
| H5 extraction recall | ≥0.80, CI-lower ≥0.70 | **0.5725**, CI95 [0.5225, 0.6200] | **FAIL** |
| H7 gradable share | ≥0.40, CI-lower ≥0.30 | **0.1913**, CI95 [0.1701, 0.2141] | **FAIL** |
| H6 contamination (amended metric) | \|Δ\| < 0.10 | 0.04 (probe, pre-dispatch) | **PASS** |

**Verdict: NOT CONFIRMED — research_assistant is not deployable at L2
with extractor v2.** The seed-0 preview (judge-acc 0.840) was a
favorable seed; at N=8 judge accuracy is 0.5875 CI [0.5375, 0.6350].

The two-tier-plus-iteration ledger, which is the real scientific
output:

| metric | L1 v1 (EXP-053) | L2 v2 (this run) | movement |
|---|---|---|---|
| grounded accuracy | 0.3276 | **0.6098** | +28pp — driver + directed kinds nearly double it |
| extraction recall | 0.4687 | **0.5725** | +10pp |
| judge answer accuracy | 0.4762 | **0.5875** | +11pp |
| verifier FP-rate | 0.0 (n=9) | **0.0211 (n=95)** | contract holds at 10× the graded volume |
| gradable claim share | ~0.10 | **0.1913** (all four verifiers firing: 113 sympy / 110 z3 / 25 lean / 4 hypothesis) | ~2×, from a directed prompt alone |
| ungraded rate | 0.9173 | 0.8755 | barely moves — the binding constraint |

**Mechanism conclusion:** prompt-level direction lifts every quality
metric but cannot move the ungraded mass — 81% of claims remain
citation/prose on this lookup-heavy suite. Per this pre-reg's own
followup branch: the next mechanism is **schema-constrained decoding**
(structured outputs forcing a verifier-kind distribution), and/or a
suite-composition rebalance (the 20/50 lookup stratum bounds H1.b
from below ≈0.40 even under perfect labeling of the rest). ADR-042
stays `proposed`. `lab ask` remains an experimental surface — at L2
it is a genuinely useful research tool (0.59 answer accuracy with a
0.98-precision verified-claim channel) that does not meet the lab's
deployable bar.
