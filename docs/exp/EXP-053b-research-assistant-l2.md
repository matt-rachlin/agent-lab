---
doc_id: exp-053b-research-assistant-l2
title: 'EXP-053b: research-assistant at L2 — does swapping the driver to kimi-k2.6-cloud
  (ADR-035 tier-2) clear the H1 accuracy + H5 extraction-recall gates that deepseek-r1-7b
  failed at L1, with the extractor prompt held identical?'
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
- driver-swap
depends_on:
- kind: doc
  target: exp-053-research-assistant-mvp
- kind: doc
  target: adr-004-reliability-discipline
- kind: doc
  target: adr-008-result-trust-lifecycle
- kind: doc
  target: adr-035-open-source-cloud-driven-agents
- kind: doc
  target: adr-039-agent-containerization-invariant
- kind: doc
  target: adr-042-verifier-grounded-emission
- kind: code
  target: packages/lab-bodies/src/lab/bodies/research_assistant/
- kind: code
  target: conf/agents/research-assistant.yaml
- kind: code
  target: docs/exp/_data/research-assistant-labself-v0.1.yaml
- kind: code
  target: scripts/exp053_research_assistant.py
- kind: code
  target: scripts/research_assistant_perturbed_twin.py
---

> ⚠️ **DO-NOT-CITE (pre-0ff9790 retrieval path)** — retrieval numbers in this document predate the lancedb 10-row BM25 fix (commit `0ff9790`, 2026-07-14); the BM25/sparse half of `hybrid_query` scored against ≤10 rows. L2 smoke-gate run used the pre-fix retrieval path. Disposition ledger: [`analysis/retrieval-evidence-audit-2026-07-16.md`](../../analysis/retrieval-evidence-audit-2026-07-16.md).


# EXP-053b: research-assistant at L2 (kimi-k2.6-cloud driver swap)

Date created: 2026-07-10
Status: complete (see Results — 2026-07-10 smoke-gate negative)
Pre-registered: this commit
Parent: `EXP-053` (§Followups, H1-fail-at-L1 + H5-fail branches)

## Question

EXP-053's L1 run of record (2026-07-10, 1200/1200 cells, zero errors)
split cleanly: the ADR-042 verifier-grounded **contract** holds (H2
FP-rate 0.0000) and retrieval is load-bearing (H4 +33.3pp), but the L1
driver `deepseek-r1-7b` is the bottleneck on **both drafting and
extraction** — H1.a grounded accuracy 0.3276 (gate ≥0.70), H1.b
ungraded rate 0.9173 (gate ≤0.30), H5 extraction recall 0.4687 (gate
≥0.80). Per the parent's pre-registered §Followups, this EXP dispatches
the **same body, same frozen suite, same verifier stack, same judge,
same rubric, same extractor prompt** with exactly one variable changed:
the driver model, promoted to L2 `kimi-k2.6-cloud` per ADR-035 tier-2.

If L2 clears H1 + H2 + H5 + H6, the deployable shape is
**"research_assistant at L2"** and ADR-042 transitions
`proposed → accepted`.

**One variable at a time — explicitly.** The parent's H5-fail branch
named an extractor rework ("structured-output prompt iteration"). That
is deliberately OUT of this EXP: the extractor prompt is held
byte-identical to the L1 run so the driver swap is the only variable.
If H5 still fails at L2, **EXP-053c** iterates the extractor prompt as
its own single-variable EXP. Bundling both here would make a pass
uninterpretable (driver? prompt? both?).

## Method

### Tier declaration (ADR-035 — REQUIRED)

| field | value |
|---|---|
| **primary_layer** | `cloud` (L2 / Tier 1, Ollama Cloud open-source via the litellm route) |
| **rationale_for_not_L1** | Measured L1 failure, EXP-053 run of record `8d2183e9a101` (arm-research-assistant, 400 cells within the 1200-cell sweep): H1.a 0.3276 CI95 [0.2069, 0.4483] vs gate ≥0.70; H1.b 0.9173 CI95 [0.8959, 0.9372] vs gate ≤0.30; H5 0.4687 CI95 [0.4185, 0.5163] vs gate ≥0.80. This is exactly the promotion evidence ADR-035 §"Scarcity discipline" requires. |
| **rationale_for_not_L2** | n/a — primary_layer is not `frontier`. L3 only with explicit cost authorization (parent §Out of scope, unchanged). |

### Models

| role | model | layer | route |
|---|---|---|---|
| driver | `kimi-k2.6-cloud` | cloud (L2) | litellm `:4000` → Ollama Cloud; route verified live 2026-07-10 (`/v1/models` lists it) |
| judge | `glm-5.2-cloud` | cloud | unchanged from parent (EXP-024 pattern) |

### Held fixed (everything except the driver)

- **Eval suite**: `research-assistant-labself-v0.1`, frozen
  `2026-07-10T04:24:40Z` — byte-identical, no re-freeze, no edits.
- **Body**: `lab.bodies.research_assistant` at the parent's SHA class
  (full implementation `8a023e5`; num_ctx=8192 + OLLAMA_HOST fixes
  `19909a8`). Frozen; any mid-sweep edit invalidates the run.
  **Including the claim-extractor prompt — byte-identical** (see
  §Question; the H5-fail rework is deferred to EXP-053c).
- **Retrieval**: `kb_query("lab-self", question, k=8, fusion="rrf")`,
  lab-self KB sealed 2026-06-17T14:01:19Z. Unchanged.
- **Verifier stack**: `lean_check` / `z3_solve` / `sympy_eval` /
  `hypothesis_check` per ADR-042 claim-shape table. The container spec
  is NOW Lean-equipped (spec commit `c1d705d`, elan + Mathlib mounts
  ported from with-lean.yaml) — this **restores the parent's
  pre-registered environment** rather than adding a variable: at L1 the
  Lean stratum infra-degraded ("lean binary not found", 8/233
  applicable claims soft-degraded, uniform across arms, <0.01 effect on
  H1.a). The 6-cell smoke must show ≥1 Lean claim actually graded
  (dispatch dep #4) so the fix is validated before the sweep.
- **Judge**: `glm-5.2-cloud`, temperature 0, same payload shape.
- **Rubric**: parent §Rubric verbatim (verified/refuted vs annotation →
  TP/FP/TN/FN; `unverified` → ungraded rate).
- **Container spec**: `conf/agents/research-assistant.yaml` per
  ADR-039.
- **Seeds**: N=8, recorded per cell; cell-to-cell variance via
  temperature sampling (frozen body API exposes no seed field — same
  written justification as the parent and exp024).

### Changed vs EXP-053 (the single variable)

- **Driver model**: `deepseek-r1-7b` (L1 local) → `kimi-k2.6-cloud`
  (L2, Ollama Cloud). Passed via the existing driver flag
  `--model kimi-k2.6-cloud` (verified present in
  `scripts/exp053_research_assistant.py` argparse).
- **F-037 decoding-surface calibration**: the parent's calibration was
  per-model (deepseek-r1-7b). kimi-k2.6 is a reasoning-trained model —
  per the F-037 confound memory, the body prompt shape must be
  re-calibrated on kimi-k2.6-cloud before dispatch (same script,
  `--model kimi-k2.6-cloud`, output to
  `analysis/exp-053b/calibration.json`). Dispatch gate, not a design
  change.

### Arms + matrix

- **`arm-research-assistant` only.** The H3/H4 ablation arms
  (no-verifier / no-retrieval) were mechanism checks and are already
  grounded at L1 (H4 PASS +33.3pp; H3 readout recorded). They do not
  re-run — 1 arm × 50 questions × 8 seeds = **400 question-cells**
  (~800–1,200 claim-cells).

### Cloud posture (ADR-035 / ADR-008)

- **Parallelism**: Ollama Cloud Pro allows 4 parallel requests per
  loaded model; the driver is sequential per cell, so the ceiling is
  not binding — it is noted because the judge (`glm-5.2-cloud`) shares
  the ≤3-distinct-models budget with the driver.
- **Trust cap**: the driver AND the judge are cloud actors. Per
  ADR-008 (mirroring EXP-024's phrasing): axes dependent on the cloud
  judge — and here the whole run, since the driver itself is
  `tier=cloud` — are **capped at `validity_passed`**
  (cloud-dependent; no independent re-run) until an independent
  re-grade. MLflow run tagged `tier=cloud` per ADR-035 so the
  scoreboard characterizes any deployable claim as **"L2-clear"**, not
  L1-local.
- **Cost**: Ollama Cloud Pro subscription — no per-token bill. Wall:
  driver sequential at ~20–30s/question (draft + extract + verifier
  subprocesses + judge) × 400 cells ≈ **2.5–3.5 h**. GPU wall: ~0
  (verifier subprocesses are CPU; no local model load — no
  gpu_lease contention with local sweeps).

## Hypothesis

Gates H1.a / H1.b / H2 / H5 are **inherited verbatim** from EXP-053
(same metric definitions, same thresholds, same bootstrap-CI
discipline, N=8 seeds, 95% CIs, 1000 resamples):

- **H1 (verifier-grounded accuracy + ungraded-claim rate)**:
  `arm-research-assistant` mean verifier-grounded accuracy ≥ **0.70**
  with 95% bootstrap CI lower bound ≥ **0.60** (H1.a), AND mean
  ungraded-claim rate ≤ **0.30** with CI upper bound ≤ **0.40**
  (H1.b). Metric definition per parent §Hypothesis (`unverified`
  excluded from numerator and denominator of H1.a).
- **H2 (verifier false-positive rate)**: `verified`-tagged claims
  actually correct at ≥ **95%** (95% bootstrap CI lower bound); i.e.
  verifier FP rate < **5%**. H2 passed at L1 (0/9 FP); it must not
  regress at L2 — a stronger drafter emitting more verifiable claims
  widens the surface this gate protects.
- **H5 (extraction recall)**: claim extraction recovers ≥ **0.80** of
  annotated load-bearing claims per question (mean across 50
  questions, 95% CI lower bound ≥ **0.70**) — with the extractor
  prompt IDENTICAL to L1. This is the cleanest read on whether
  extraction was driver-limited or prompt-limited.
- **H6 (contamination — fresh probe for the new driver)**: paired
  orig/perturbed eval at **n = 100** stratified by claim-shape, run
  with `--model kimi-k2.6-cloud`; pass criterion
  `|Δ(orig − perturbed)| < 0.10` absolute on verifier-grounded
  accuracy. The parent's L1 probe (|Δ| = 0.06, n=100 stratified,
  PASS) covers the **suite + retrieval surface** — a driver swap does
  not change the memorization exposure of the SUITE — but
  kimi-k2.6's **training mix differs** from deepseek-r1-7b's, so the
  model-side memorization risk must be re-measured. Same script
  (`scripts/research_assistant_perturbed_twin.py`), same n, same
  stratification, same pass bar. **Dispatch gate**: the sweep does not
  dispatch until this probe passes.

H3/H4 (mechanism checks) are **not re-run** — grounded at L1, see
§Arms.

Not FT: this EXP fine-tunes nothing; H6 is the pre-training-mix
overlap probe the parent's contamination posture requires (lab docs
with public mirrors), re-run because the driver's mix changed.

## Success / failure criteria

- **CONFIRMED (deployable at L2)**: H1 ∧ H2 ∧ H5 ∧ H6 pass at the
  gates above. Consequences: deployable shape is **"research_assistant
  at L2"**; ADR-042 transitions `proposed → accepted`; production
  surface is `lab ask --model kimi-k2.6-cloud` (containerized per
  ADR-039); scoreboard row tagged `tier=cloud` / L2-clear; trust
  capped at `validity_passed` pending independent re-grade per
  ADR-008.
- **PARTIAL (extractor-limited)**: H1 + H2 + H6 pass but H5 fails →
  the extractor prompt, not the driver, is the bottleneck →
  **EXP-053c** iterates the extractor (structured-output prompt
  iteration) as its own single-variable pre-reg. ADR-042 stays
  `proposed`.
- **REFUTED (design-limited)**: H1 fails at L2 → the body design
  needs rework beyond driver scaling (the parent's L1-bottleneck
  interpretation was wrong or incomplete); ADR-042 stays `proposed`
  and a design-rework EXP is scoped from the failure strata.
- **REFUTED (contract broken)**: H2 fails (verifier FP ≥ 5%) → the
  verifier-grounded contract broke under a stronger drafter; ADR-042
  stays `proposed`; per-tool FP drilldown per parent §Pre-mortem.
- **H6 fails (|Δ| ≥ 0.10)**: sweep does not dispatch (probe is a
  hard gate); finding caps at importance 5 per the parent's
  contamination posture; EXP-053c-suite reworks questions away from
  public-facing docs.

## Kill criteria

Inherited from EXP-053 (same thresholds, enforced in-loop by the
driver's fast-bail bookkeeping):

- **Claim-extraction blow-up**: mean claims/question > **15** → halt.
- **Wall-clock blow-up**: mean per-question wall > **120s** (after
  ≥30 cells) → halt.
- **Verifier flake**: verifier `unavailable` on > **30%** of
  applicable claims (after ≥30 applicable) → halt.

Cloud-specific addition:

- **Transport-error rate**: > **5%** of cells failing with
  transport/rate-limit errors (Ollama Cloud 429/5xx via the litellm
  route) → halt; the run is measuring cloud availability, not the
  body. Threshold checked after ≥30 cells.

Smoke gate (unchanged shape from parent): a 6-question smoke (1 per
verifier stratum + 1 citation) at `--model kimi-k2.6-cloud` must
produce non-empty `claims` per question, ≥1 `verified` and ≥1
`unverified` across the 6, AND ≥1 Lean-stratum claim actually graded
(validating spec `c1d705d`).

## Contamination posture

Per the 2026-06-17 amendment: probe in scope (public-mirror overlap of
lab docs with the driver's pre-training mix, per parent §Contamination
posture, unchanged). Fresh probe REQUIRED because the driver's
training mix changed — the L1 probe result does not transfer across
drivers. n=100 paired orig/perturbed, stratified by claim-shape, pass
at |Δ| < 0.10 (details under H6). Probe output:
`analysis/exp-053b/contamination.json`. Hard dispatch gate.

## Reproduction

```bash
# 0. Pre-dispatch dir (the exp-053 perm incident: the analysis mount
#    is rw but dir ownership matters to the container UID):
mkdir -p /data/lab/code/analysis/exp-053b
chmod o+rwx /data/lab/code/analysis/exp-053b

# 1. Register the plan (this file; commit first — commit = pre-reg):
lab exp register docs/exp/EXP-053b-research-assistant-l2.md

# 2. Decoding-surface calibration on the NEW driver (F-037 gate):
python scripts/exp053_decoding_surface_calibration.py \
  --model kimi-k2.6-cloud \
  --out analysis/exp-053b/calibration.json

# 3. Contamination probe on the NEW driver (hard dispatch gate):
python scripts/research_assistant_perturbed_twin.py --n 100 \
  --stratified --arms arm-research-assistant \
  --model kimi-k2.6-cloud \
  --out analysis/exp-053b/contamination.json

# 4. Smoke (6 cells; must satisfy the smoke gate incl. Lean grading):
~/scripts/lab-dispatch scripts/exp053_research_assistant_smoke.py \
  --model kimi-k2.6-cloud \
  --out analysis/exp-053b/smoke.json

# 5. DISPATCH-GATED — only after probe + calibration + smoke pass:
~/scripts/lab-dispatch scripts/exp053_research_assistant.py \
  --arms arm-research-assistant \
  --model kimi-k2.6-cloud \
  --seeds 8 \
  --out analysis/exp-053b/results-l2.json

# 6. Analyze + write F-NNN. Target importance:
#    - H1+H2+H5+H6 confirm: importance 7 (first deployable
#      verifier-grounded body; ADR-042 proposed -> accepted; L2-clear).
#    - H5-only fail: importance 5-6, EXP-053c queued.
```

## Dispatch dependencies

1. **Driver ExpRun slug** — `scripts/exp053_research_assistant.py`
   hardcodes `ExpRun(exp_slug="EXP-053", ...)` and
   `params.pre_reg = docs/exp/EXP-053-...md`. Needs an `--exp-slug` /
   `--pre-reg` pair of flags (default: current values) so 053b runs
   record under **EXP-053b** (the registrar-derived slug) with this doc as pre_reg (~5 LOC; same
   for the smoke script's label if it embeds the slug). Without this,
   the run of record lands under the parent's slug and
   `--enforce-pre-registration` checks the wrong registration.
2. **litellm route** — `kimi-k2.6-cloud` verified live 2026-07-10
   (`/v1/models` via `lab.core.settings` litellm_url/key). Re-verify
   at dispatch. Note the body reaches the model via the same
   OLLAMA_HOST/litellm pathway fixed in `19909a8` — confirm in smoke
   that the in-container route resolves the cloud model (pasta →
   tailnet IP gotcha applies to host services).
3. **Calibration** — F-037 decoding-surface calibration on
   kimi-k2.6-cloud (step 2 above) must PASS.
4. **Lean-equipped container spec validated** — spec `c1d705d` landed
   post-L1-run; smoke must show ≥1 Lean claim graded (not
   soft-degraded) before the sweep.
5. **Contamination probe** — fresh n=100 run at kimi-k2.6-cloud must
   PASS (hard gate).
6. **Analysis dir perms** — step 0 above.
7. **Suite/body/KB freeze check** — suite manifest mtime/hash equals
   the 2026-07-10T04:24:40Z freeze; body files unchanged since the
   parent SHA class; lab-self KB seal intact.

## Out of scope

- **Extractor prompt iteration** — EXP-053c (explicitly deferred; see
  §Question).
- **L3 / frontier drivers** — only with explicit cost authorization
  AND a measured L2 failure per ADR-035 recursive scarcity.
- **Ablation arms** (no-verifier / no-retrieval) — grounded at L1;
  not re-run.
- **Suite rework, multi-turn, cross-KB, memory** — unchanged from
  parent §Out of scope.

## Followups gated on this result

- **CONFIRMED** → deployable shape "research_assistant at L2";
  ADR-042 `proposed → accepted`; production surface
  `lab ask --model kimi-k2.6-cloud`; scoreboard `research_assistant`
  lane row tagged L2-clear; independent re-grade queued to move trust
  past the cloud cap.
- **H5 fails at L2** → **EXP-053c**: extractor structured-output
  prompt iteration (single-variable, same L2 driver).
- **H1 fails at L2** → body design rework beyond driver scaling;
  scope from failure strata (drafting vs grading vs retrieval-use).
- **H2 fails** → per-tool FP drilldown; ADR-042 amendment names the
  failing tool's per-call guard.
- **H6 fails** → sweep never dispatched; suite rework EXP
  (public-facing-doc contamination) before any L2 re-attempt.

## Results (2026-07-10 — smoke-gate verdict: BLOCKED, early negative)

The full 400-cell sweep did NOT dispatch — its own smoke gate blocked
it, three times consistently, and that blockage IS the result:

| step | outcome |
|---|---|
| Calibration (F-037, kimi) | PASS — think_rate 1.0, degenerate 0.167 (`analysis/exp-053b/calibration.json`) |
| Probe/smoke v1 | 100% infra-fail — cloud-tier lab_completion audits to Postgres; derived spec lacked LAB_PG_DSN (fixed, commit 875b6d9) |
| Smoke v2 (60s draft timeout) | all claims unverified; one draft empty at 59s wall (kimi hits the 60s body default) |
| Smoke v3 (110s draft timeout, full drafts) | **all claims `verifier: none` — zero verifier-gradable surface** |
| Probe v2 (n=150, running at verdict time) | corroborates at scale: 15 cells / 20 claims / 0 graded, all `none` |

**Early verdict: the L2 driver swap does not rescue the pipeline.**
Under the pre-registered byte-identical extractor prompt,
kimi-k2.6-cloud labels ~100% of lab-self claims `citation`/`prose` —
semantically defensible labels that produce NO verifier-gradable
claims. Compare L1 deepseek: eager (sometimes wrong) labeling gave a
small gradable surface (ungraded 0.9173); L2 kimi: conservative
labeling gives none (ungraded ≈ 1.0). **The binding constraint on the
ADR-042 pipeline is the extractor's free-choice kind policy, not
driver capability — at both tiers.**

Mechanism insight for the successor: claim-kind assignment should be
suite/verifier-DIRECTED (schema-constrained, e.g. "this question's
claims grade via sympy_eval — emit an `expression` payload") rather
than extractor-chosen. That is the pre-registered EXP-053c (extractor
iteration) branch, now with a two-tier mechanism result behind it.

H1/H2/H5 verdicts: not measurable (gate-blocked before the sweep);
H6: probe v2's pre-registered metric is denominator-collapsed by
construction (0 graded claims) — documenting the same metric fragility
found in the parent's H6 correction. ADR-042 stays `proposed`.
