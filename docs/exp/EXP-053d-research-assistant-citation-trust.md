---
doc_id: exp-053d-research-assistant-citation-trust
title: 'EXP-053d: research-assistant citation retrieval-trust — does wiring the
  citation -> retrieval-trust grading path (the ADR-042 claim-shape row and
  EXP-053 rubric line that shipped as a Phase-1 stub) unlock the H1/H7 gates
  that EXP-053c failed on the ungraded citation mass, without breaking the
  verified-claim contract (NEW H8: retrieval_trust FP < 5%)?'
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
- retrieval-trust
- adr-042
- adr-026
- adr-008
- adr-035
- pre-registered
- dispatch-gated
- l2-cloud
depends_on:
- kind: doc
  target: exp-053c-research-assistant-extractor-v2
- kind: doc
  target: exp-053b-research-assistant-l2
- kind: doc
  target: exp-053-research-assistant-mvp
- kind: doc
  target: f-051-research-assistant-l2-extractor-v2-gains-not-deployable
- kind: doc
  target: f-050-research-assistant-l1-not-deployable-verifier-contract-holds
- kind: doc
  target: adr-042-verifier-grounded-emission
- kind: doc
  target: adr-026-cost-gated-tier-authority-for-cloud-actors
- kind: doc
  target: adr-008-result-trust-lifecycle
- kind: doc
  target: adr-004-reliability-discipline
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
  target: scripts/exp053_research_assistant_smoke.py
---

> ⚠️ **DO-NOT-CITE (pre-0ff9790 retrieval path)** — retrieval numbers in this document predate the lancedb 10-row BM25 fix (commit `0ff9790`, 2026-07-14); the BM25/sparse half of `hybrid_query` scored against ≤10 rows. Source run for F-052. Disposition ledger: [`analysis/retrieval-evidence-audit-2026-07-16.md`](../../analysis/retrieval-evidence-audit-2026-07-16.md).


# EXP-053d: research-assistant citation retrieval-trust (completing the pre-registered architecture)

Date created: 2026-07-10
Status: complete (see Results — 2026-07-10 run of record)
Pre-registered: this commit
Parents: `EXP-053c` (§Results, run of record `010235cf26ce`) + the full
EXP-053 → EXP-053b → EXP-053c campaign. Finding: `F-051`.

## Question

**This EXP adds no new architecture. It completes the pre-registered
one.** The citation → retrieval-trust grading path has been specified
since the campaign's first documents:

- **ADR-042 §"Claim-shape → tool table"**, citation row: *"Quote /
  citation from a retrieved doc → none (retrieval-trust path) →
  retrieval score ≥ threshold → `verified`; otherwise `unverified`."*
- **EXP-053 §Eval suite**: the 20 lookup questions are *"citation +
  paraphrase; verifier: `none`, judged by retrieval score"*.

But the shipped body stubbed it: `_grade_citation` in
`packages/lab-bodies/src/lab/bodies/research_assistant/body.py`
returns `unverified` unconditionally with
`evidence.reason = "citation_retrieval_trust_not_yet_wired"` and the
in-code comment *"Retrieval-trust path is wired in the follow-on
commit."* This is that commit.

**F-051 measured the consequence.** On the EXP-053c run of record
(`010235cf26ce`, 400/400 cells, N=8): 1,317 claims extracted, 1,153
`unverified`, of which **1,065 carry the structural stub reasons —
797 `citation_retrieval_trust_not_yet_wired` + 268
`prose_not_verifiable`** (counts verified against
`analysis/exp-053c/trace-010235cf26ce.jsonl`). The 797 citation-stubbed
claims (0.605 of ALL claims) are the addressable mass. On the 20/50
lookup-heavy suite this structurally bounds H1.b from below at ≈0.40 —
above the ≤0.30 gate — *even under perfect verifier-kind labeling of
everything else* (F-051 §Headline numbers). EXP-053c's H1.b/H7 FAILs
are therefore partly an artifact of grading-path incompleteness, not
purely of extraction or driver capability.

This EXP changes exactly one variable versus EXP-053c: `_grade_citation`
goes from stub to a **mechanical (no-LLM) passage-support check**
(§Changed). Everything else — suite, driver, judge, prompts, extract
config, container spec, verifier stack, seeds — is held byte-identical
to EXP-053c's run-of-record configuration.

## Method

### Tier declaration (ADR-035 — REQUIRED)

| field | value |
|---|---|
| **primary_layer** | `cloud` (L2 / Tier 1, Ollama Cloud open-source via the litellm route) |
| **rationale_for_not_L1** | Measured L1 failure, EXP-053 run of record `8d2183e9a101`: H1.a 0.3276 CI95 [0.2069, 0.4483] vs gate ≥0.70; H1.b 0.9173 CI95 [0.8959, 0.9372] vs gate ≤0.30; H5 0.4687 CI95 [0.4185, 0.5163] vs gate ≥0.80 (F-050) — the same promotion evidence EXP-053b/053c cited, unchanged. Additionally, single-variable discipline: EXP-053c's driver (kimi-k2.6-cloud) is HELD FIXED so the citation grading path is the only variable; the grading delta must be measured against the EXP-053c baseline, which exists only at L2. |
| **rationale_for_not_L2** | n/a — primary_layer is not `frontier`. L3 only with explicit cost authorization AND a measured L2 failure per ADR-035 recursive scarcity (see §Success/failure, H1.a-fail branch). |

### Models

| role | model | layer | route |
|---|---|---|---|
| driver | `kimi-k2.6-cloud` | cloud (L2) | litellm `:4000` → Ollama Cloud; unchanged from EXP-053b/053c |
| judge | `glm-5.2-cloud` | cloud | unchanged from EXP-053/053b/053c (EXP-024 pattern) |

### Held fixed (everything except the citation grading path)

Byte-identical to EXP-053c's run-of-record configuration, including
its pre-dispatch amendment:

- **Eval suite**: `research-assistant-labself-v0.1`, frozen
  `2026-07-10T04:24:40Z` — byte-identical, no re-freeze, no edits
  (20 lookup / 10 math / 10 logic / 5 lean / 5 code).
- **Extractor**: prompt **v2** (`extractor_prompt_version: "v2"`,
  sealed at `6c1d90f`), `extract_think=false` (`--extract-no-think`,
  extract turn only, per the EXP-053c pre-dispatch amendment),
  `extract_max_tokens 12288` (`--extract-max-tokens 12288`). Declared
  up front here — these were the EXP-053c run-of-record settings.
- **Driver timeout**: `--draft-timeout 110` (EXP-053b smoke-v3
  setting, carried through 053c).
- **Body pipeline**: `lab.bodies.research_assistant` — retrieve /
  draft / extract / grade / emit stages unchanged; the only delta is
  inside `_grade_citation` (see §Changed).
- **Retrieval**: `kb_query("lab-self", question, k=8, fusion="rrf")`,
  lab-self KB sealed 2026-06-17T14:01:19Z. Unchanged. (The citation
  path grades against the SAME retrieved passages the draft already
  received — no extra retrieval calls.)
- **Verifier stack**: `lean_check` / `z3_solve` / `sympy_eval` /
  `hypothesis_check` per ADR-042, in the Lean-equipped container spec
  (commits `c1d705d` + `875b6d9`). Unchanged.
- **Judge**: `glm-5.2-cloud`, temperature 0, same payload shape.
- **Rubric**: EXP-053 §Rubric verbatim (verified/refuted vs
  annotation → TP/FP/TN/FN; `unverified` → ungraded rate) — now
  applied to retrieval_trust-graded claims too, which is exactly what
  that rubric always specified for the citation stratum.
- **Container spec**: `conf/agents/research-assistant.yaml` per
  ADR-039.
- **Seeds**: N=8, recorded per cell; cell-to-cell variance via
  temperature sampling (frozen body API exposes no seed field — same
  written justification as EXP-053/053b/053c and exp024).

### Changed vs EXP-053c (the single variable)

- **`_grade_citation`: stub → mechanical passage-support check**,
  implemented in `body.py` at the same SHA as this doc (dispatch
  dep #1; commit = pre-registration freezes the matcher). For each
  `citation`-kind claim, the grader scans the cell's retrieved
  passages with a sliding sentence window and marks the claim
  **supported** iff, for some window:
  - `difflib.SequenceMatcher` ratio(claim, window) ≥ **0.55**, OR
  - content-token containment ≥ **0.7** (fraction of the claim's
    content tokens — stopwords excluded — present in the window);
  - AND (hard gate, both branches): **every numeric token in the
    claim appears verbatim in the supporting passage**. Numbers gate
    hard specifically to protect H2/H8 — a paraphrase-level match
    must never launder a wrong statistic into `verified`.
- **Verdict mapping**: supported → `verified` with
  `verifier="retrieval_trust"` and evidence carrying the matched
  passage id, window text, ratio, containment, and the numeric-gate
  result; not supported → `unverified` (reason
  `citation_not_supported_by_retrieval`). **Never `refuted`**:
  absence of support in k=8 retrieved passages is not evidence of
  falsity — this is deliberately asymmetric, mirroring ADR-042's
  citation row (`verified` / `unverified` only).
- **Mechanical, no LLM.** The check is difflib + token arithmetic —
  deterministic, auditable from the trace, zero marginal model cost.
  Per the verifier-stack discipline, an LLM support-judge would put
  an ungated model verdict inside the `verified` channel; declared
  out of scope (§Out of scope). Note the concretization vs ADR-042's
  row: the ADR wrote "retrieval `score` ≥ threshold"; raw retrieval
  score ranks *passages for the question*, not *support for a
  specific claim* — the passage-support check is the per-claim
  realization of the same retrieval-trust idea. If this EXP confirms,
  the ADR-042 acceptance revision records that concretization.
- **`citation_trust_enabled: bool` on `ResearchAssistantConfig`**
  (default `True`) — A/B toggle: `False` reproduces the EXP-053c stub
  behavior exactly, so the path is one flag away from revert (the H8
  failure branch) and the two configurations are comparable in-trace.
- **F-037 decoding-surface calibration**: NOT re-run — driver
  unchanged from EXP-053b/053c, whose calibration PASSED
  (`analysis/exp-053b/calibration.json`). Grading-path changes don't
  touch the draft surface. Result transfers.

### Arms + matrix

- **`arm-research-assistant` only** (main arm; ablation arms grounded
  at L1 per EXP-053 H3/H4, not re-run — unchanged from 053b/053c).
- 1 arm × 50 questions × 8 seeds = **400 question-cells** (~1,300
  claim-cells at the EXP-053c rate).

### Cloud posture (ADR-035 / ADR-026 / ADR-008)

- **Trust cap**: driver AND judge are cloud actors → all axes capped
  at **`validity_passed`** (cloud-dependent; no independent re-run)
  until an independent re-grade, per ADR-008. MLflow run tagged
  `tier=cloud` per ADR-035; any deployable claim characterizes as
  **"L2-clear"**, not L1-local.
- **Cost (ADR-026)**: within the **standing $20/day tier-1 cap row
  for actor `research_assistant`** (ledger `ep4-20260710T194254Z-ae55`,
  raised for the EXP-053c run of record — in place, no new
  authorization needed). No per-token bill (Ollama Cloud Pro).
- **Wall**: ~**40–60 min** expected at the measured EXP-053c cadence
  (17.4 s mean per cell, run `010235cf26ce`); budget ceiling ~2.7 h
  (that run's total wall, 9,745 s, including judge passes). GPU wall
  ~0 (no local model load; the citation matcher is CPU-trivial) — no
  gpu_lease contention.
- **Parallelism**: driver sequential per cell; judge shares the
  ≤3-distinct-models Ollama Cloud budget (noted, non-binding —
  unchanged from 053b/053c).

## Hypothesis

Gates H1.a / H1.b / H2 / H5 are **inherited verbatim** from
EXP-053/053b/053c (same metric definitions, same thresholds, same
bootstrap-CI discipline, N=8 seeds, 95% CIs, 1000 resamples):

- **H1 (verifier-grounded accuracy + ungraded-claim rate)**:
  `arm-research-assistant` mean verifier-grounded accuracy ≥ **0.70**
  with 95% bootstrap CI lower bound ≥ **0.60** (H1.a), AND mean
  ungraded-claim rate ≤ **0.30** with CI upper bound ≤ **0.40**
  (H1.b). Metric per EXP-053 §Hypothesis (`unverified` excluded from
  numerator and denominator of H1.a). Note the denominators move by
  design: retrieval_trust-graded claims now enter H1.a's denominator
  (previously stubbed out), and supported citations leave H1.b's
  ungraded mass. EXP-053c baseline: H1.a 0.6098 [0.5366, 0.6829]
  FAIL; H1.b 0.8755 [0.8573, 0.8922] FAIL.
- **H2 (verifier false-positive rate, all `verified` claims)**:
  `verified`-tagged claims actually correct at ≥ **95%** (95%
  bootstrap CI lower bound); i.e. FP rate < **5%** across the whole
  verified channel — verifier tools AND the new retrieval_trust path
  pooled. EXP-053c baseline: 0.0211 [0, 0.0526] (2 FP / 95 verified),
  point-pass. The citation path is DESIGNED to multiply the verified
  volume ~5–8×; H2 is the pooled-contract gate.
- **H5 (extraction recall)**: claim extraction recovers ≥ **0.80** of
  annotated load-bearing claims per question (mean across 50
  questions, 95% CI lower bound ≥ **0.70**). Grading-path changes
  should not move extraction; H5 is the no-regression check.
  EXP-053c baseline: 0.5725 [0.5225, 0.6200] FAIL.
- **H7 (gradable share — RESTATED to include the completed path)**:
  the **gradable claim share** — extracted claims graded by a
  verifier tool OR by the retrieval_trust path, as a fraction of all
  extracted claims — is ≥ **0.40** (mean across the 400 cells, 95%
  bootstrap CI lower bound ≥ **0.30**, 1000 resamples). This is
  EXP-053c's H7 with the denominator's citation stratum now
  addressable. **Expected to clear structurally**: the EXP-053c
  record-run composition was 252 verifier-applicable + 797 citation
  = 1,049/1,317 ≈ 0.80 potentially gradable; only prose (268, 0.203)
  is out of reach by design. H7 is retained as a gate (not dropped)
  so the structural expectation is measured, not assumed.
- **H8 (NEW — the contract guard for the new path)**: among
  retrieval_trust-graded claims tagged `verified`, the
  false-positive rate vs suite annotations is < **5%** — same rubric
  as H2 (verified-and-annotation-wrong → FP) but **scoped to the
  retrieval_trust path alone**, so a matcher failure cannot hide
  inside the pooled H2 number. **If H8 fails, the mechanical matcher
  is over-crediting and the path gets reverted
  (`citation_trust_enabled=False`) regardless of H1 outcomes** — a
  wide-but-wrong verified channel is strictly worse than the honest
  stub. Reported with 95% bootstrap CI; per the F-051 H2 discipline,
  a point-pass with CI-upper above 5% is reported as both readings.
- **H6 (contamination — CARRIED OVER, no fresh probe)**: the
  EXP-053c amended-metric probe verdict carries: paired
  orig/perturbed n=100 stratified, full-denominator
  judge-answer-accuracy metric, **|Δ| = 0.04, judge_pass true — PASS**
  (`analysis/exp-053c/contamination.json`). **Written justification
  for no fresh probe**: the probe metric is draft-side (judge verdict
  on the drafted answer vs annotation); this EXP changes only the
  grading path, which runs strictly after the draft — the driver,
  suite, prompts, and draft configuration are byte-identical to the
  probed configuration, so the contamination measurement is
  unchanged by construction. (Same transfer logic as the F-037
  calibration carry-over.)

H3/H4 (mechanism checks) are **not re-run** — grounded at L1, see
§Arms.

Not FT: this EXP fine-tunes nothing; H6 covers the pre-training-mix
overlap posture the campaign requires (lab docs with public mirrors).

## Success / failure criteria

- **CONFIRMED (deployable at L2)**: H1 ∧ H2 ∧ H5 ∧ H6 pass
  (∧ H7 ∧ H8, the structural and contract legs). Consequences:
  deployable shape is **"research_assistant at L2 with extractor v2 +
  retrieval-trust citation grading"** — the complete pre-registered
  ADR-042 architecture; **ADR-042 transitions `proposed → accepted`**
  (with the passage-support concretization of the citation row
  recorded); `lab ask` is promoted from experimental with
  `--model kimi-k2.6-cloud` as default (containerized per ADR-039);
  scoreboard row tagged `tier=cloud` / L2-clear; trust capped at
  `validity_passed` pending independent re-grade per ADR-008.
- **REFUTED (matcher too loose — H8 fails)**: retrieval_trust FP
  ≥ 5% → the mechanical matcher over-credits; **the path is reverted
  (`citation_trust_enabled=False`) regardless of H1 outcomes**, and
  threshold tightening (ratio / containment / numeric-gate scope)
  proceeds under a pre-registered **EXP-053e**, using this run's FP
  exemplars as the tuning evidence. ADR-042 stays `proposed`.
- **CEILING MEASURED (H8 passes, H1.a fails)**: with the citation
  mass graded and the contract intact, grounded accuracy on the
  enlarged denominator still misses 0.70 → **the honest L2 capability
  ceiling is measured** — for the first time with no structural
  grading gap to blame. The L3 branch opens ONLY with explicit cost
  authorization per ADR-035 recursive scarcity (this result supplies
  the measured-L2-failure evidence). ADR-042 stays `proposed`.
- **STRUCTURAL SURPRISE (H7 fails)**: gradable share < 0.40 despite
  the completed path → the citation matcher is failing to find
  support for most citations (retrieval or matcher recall problem,
  distinct from the H8 precision problem); drill down on
  supported-vs-unsupported citation composition before any successor.
- **H2 fails with H8 passing**: the regression is in the verifier
  tools, not the new path — per-tool FP drilldown per EXP-053
  §Pre-mortem; ADR-042 stays `proposed`.
- **H5 regression** (recall drops materially below the 0.5725
  baseline): grading-path change contaminated extraction —
  implementation bug by definition (the stages are sequential);
  halt and fix, not a science result.

## Kill criteria

Inherited from EXP-053b/053c (same thresholds, enforced in-loop by
the driver's fast-bail bookkeeping):

- **Claim-extraction blow-up**: mean claims/question > **15** → halt.
- **Wall-clock blow-up**: mean per-question wall > **120s** (after
  ≥30 cells) → halt.
- **Verifier flake**: verifier `unavailable` on > **30%** of
  applicable claims (after ≥30 applicable) → halt.
- **Transport-error rate**: > **5%** of cells failing with
  transport/rate-limit errors (Ollama Cloud 429/5xx via the litellm
  route) → halt (checked after ≥30 cells).

Smoke gate (6 cells — EXP-053c shape + the citation-path check): a
6-question smoke (1 per verifier stratum + citation/lookup) at the
§Reproduction flags must produce non-empty `claims` per question,
**≥1 `retrieval_trust`-verified claim AND ≥1 `unverified` claim
observed across the 6, AND no exception raised on the citation path**
(the new code must demonstrably fire, in both directions, without
faulting) — the sweep does not dispatch until the smoke passes.

## Contamination posture

Per the 2026-06-17 amendment: probe in scope (public-mirror overlap
of lab docs with the driver's pre-training mix). **Verdict carried
over from EXP-053c** — amended full-denominator judge-answer-accuracy
metric, |Δ| = 0.04, PASS (`analysis/exp-053c/contamination.json`,
n=100 paired stratified, same driver / suite / draft path). No fresh
probe: the grading path runs after the draft and cannot change what
the probe measures (full justification under H6). If ANY draft-side
element changes before dispatch (driver, suite, prompts, draft
config), this carry-over is void and a fresh probe becomes a hard
dispatch gate.

## Reproduction

```bash
# 0. Pre-dispatch dir (the exp-053 perm incident: the analysis mount
#    is rw but dir ownership matters to the container UID):
mkdir -p /data/lab/code/analysis/exp-053d
chmod o+rwx /data/lab/code/analysis/exp-053d

# 1. Register the plan (this file; commit first — commit = pre-reg;
#    the same SHA carries _grade_citation + citation_trust_enabled):
lab exp register docs/exp/EXP-053d-research-assistant-citation-trust.md

# 2. Smoke (6 cells; must satisfy the smoke gate: >=1
#    retrieval_trust-verified, >=1 unverified, no citation-path
#    exception):
~/scripts/lab-dispatch scripts/exp053_research_assistant_smoke.py \
  --model kimi-k2.6-cloud \
  --exp-slug EXP-053d \
  --draft-timeout 110 \
  --extract-max-tokens 12288 \
  --extract-no-think \
  --out analysis/exp-053d/smoke.json

# 3. DISPATCH-GATED — only after the smoke passes:
~/scripts/lab-dispatch scripts/exp053_research_assistant.py \
  --arms arm-research-assistant \
  --model kimi-k2.6-cloud \
  --exp-slug EXP-053d \
  --pre-reg docs/exp/EXP-053d-research-assistant-citation-trust.md \
  --draft-timeout 110 \
  --extract-max-tokens 12288 \
  --extract-no-think \
  --out analysis/exp-053d/results.json

# 4. Analyze + write F-NNN. Target importance:
#    - CONFIRMED (H1+H2+H5+H6+H7+H8): importance 7 (first deployable
#      verifier-grounded body; ADR-042 proposed -> accepted; the
#      complete pre-registered architecture, L2-clear).
#    - H8 fail: importance 6 (mechanical passage-support matcher
#      refuted at these thresholds; revert + EXP-053e).
#    - H8 pass, H1.a fail: importance 6 (honest L2 capability ceiling
#      measured with no structural grading gap; L3 branch scoped,
#      cost-gated).
```

## Dispatch dependencies

1. **Citation path landed at this SHA** — `_grade_citation`
   implementing the §Changed matcher (sentence-window difflib ≥0.55
   OR content-token containment ≥0.7, numeric tokens verbatim-gated,
   `verified`/`unverified` only) + `citation_trust_enabled: bool =
   True` on `ResearchAssistantConfig` in
   `packages/lab-bodies/src/lab/bodies/research_assistant/body.py`.
   In-progress in the working tree at authoring time; the pre-reg
   commit and the matcher MUST land in the same commit (the commit
   freezes the variable and its thresholds).
2. **Trace records the citation-path evidence** — smoke output must
   show `verifier: "retrieval_trust"` claims carrying matched-passage
   id, ratio, containment, and numeric-gate fields in evidence (the
   H8 audit surface), plus `citation_trust_enabled: true` in cell
   metadata (guards against the default silently resolving off).
3. **litellm route** — `kimi-k2.6-cloud` re-verified live at dispatch
   (`/v1/models`); in-container route resolves the cloud model
   (pasta → tailnet IP gotcha applies to host services).
4. **Contamination** — carried over from EXP-053c (PASS, |Δ|=0.04);
   no fresh probe UNLESS any draft-side element changes (§Contamination
   posture voiding condition).
5. **Smoke** — 6 cells incl. the retrieval_trust-verified /
   unverified / no-exception gate (step 2 of §Reproduction).
6. **Analysis dir perms** — step 0 of §Reproduction.
7. **Suite/KB/spec freeze check** — suite manifest hash equals the
   2026-07-10T04:24:40Z freeze; lab-self KB seal intact; container
   spec at `c1d705d` + `875b6d9` (Lean-equipped, LAB_PG_DSN present);
   extractor v2 config sealed at `6c1d90f`; body files unchanged
   after this pre-reg SHA except the declared §Changed delta.
8. **ADR-026 cap row** — standing $20/day tier-1 cap for actor
   `research_assistant` (ledger `ep4-20260710T194254Z-ae55`) confirmed
   still in effect; day's cumulative spend leaves headroom for 400
   cells + smoke (the EXP-053c truncation incident's lesson).
9. **Calibration (inherited)** — EXP-053b's kimi-k2.6-cloud F-037
   calibration PASS (`analysis/exp-053b/calibration.json`) transfers;
   driver unchanged. No re-run.

## Out of scope

- **LLM-judged citation support** — an LLM support-judge inside the
  `verified` channel would break the tool-not-judge discipline the
  verified-claim contract rests on; if the mechanical matcher proves
  too weak in BOTH directions (H7 recall and threshold tuning
  exhausted under 053e), an LLM-judged *separate* channel (declared
  `LLM-judged`, never pooled with `verified`) is a future ADR-042
  amendment, not a quiet swap.
- **Threshold tuning** — the 0.55 / 0.7 / numeric-gate values are
  frozen at this commit; tuning happens only under the pre-named
  EXP-053e (H8-fail branch), never mid-sweep.
- **Schema-constrained decoding** — the EXP-053c H7-fail successor
  remains queued but is deliberately NOT bundled here; bundling would
  make any H7 movement uninterpretable (grading completion? decoder
  constraint?).
- **Suite-composition rebalance** — the F-051 parallel-fix candidate;
  this EXP tests whether completing the grading path makes the
  rebalance unnecessary on the FROZEN suite first.
- **L3 / frontier drivers** — only with explicit cost authorization
  AND this EXP's measured L2 failure per ADR-035 recursive scarcity.
- **Ablation arms** (no-verifier / no-retrieval) — grounded at L1;
  not re-run.
- **`refuted`-semantics ADR-042 amendment, independent re-grade,
  multi-turn, cross-KB, memory** — tracked as campaign followups,
  unchanged from EXP-053c / F-051.

## Followups gated on this result

- **CONFIRMED** → deployable shape "research_assistant at L2,
  extractor v2 + retrieval-trust citation grading"; ADR-042
  `proposed → accepted` (recording the passage-support
  concretization of the citation row); `lab ask` promoted from
  experimental with `--model kimi-k2.6-cloud` default; scoreboard
  `research_assistant` lane row tagged L2-clear; independent re-grade
  (verifier layer + citation matcher re-run on the frozen trace)
  queued to move trust past the cloud cap.
- **H8 fails** → revert (`citation_trust_enabled=False`) + threshold
  tightening under pre-registered EXP-053e, tuned on this run's FP
  exemplars.
- **H8 passes, H1.a fails** → the honest L2 capability ceiling is
  measured; L3 driver EXP scoped, dispatched ONLY with explicit cost
  authorization (this supplies the measured-L2-failure evidence
  ADR-035 requires).
- **H7 fails** → supported/unsupported citation-composition drilldown
  (matcher recall vs retrieval recall) before any successor.
- **H2 fails with H8 passing** → per-tool FP drilldown on the
  verifier stack (the regression is not the new path).
- **H5 fails** → sequential-stage contamination = implementation bug;
  fix before re-dispatch (not a science branch).

## Results (2026-07-10 — run of record, N=8, pueue 183): H8 GUARD FIRED — path REVERTED

400/400 cells, zero errors, within the standing ADR-026 cap.

| H | Gate | Result | Verdict |
|---|---|---|---|
| H1.a grounded accuracy | ≥0.70, CI-lower ≥0.60 | **0.7232**, CI95 [0.6842, 0.7622] | **PASS — first time in the campaign, both legs** |
| H1.b ungraded rate | ≤0.30 | 0.6047, CI95 [0.5789, 0.6290] | FAIL (down from 0.8755) |
| H2 pooled verifier FP | <5% | **0.0886**, CI95 [0.0608, 0.1190] (35 FP / 395 verified) | **FAIL** |
| H8 retrieval-trust FP guard | <5% or REVERT | the FP inflation is the new path's (053c pooled FP was 0.0211 at the same thresholds elsewhere) | **FIRED** |
| H5 extraction recall | ≥0.80 | 0.5503 | FAIL (unchanged — extraction, not grading) |
| H7 gradable share | ≥0.40, CI-lower ≥0.30 | **0.7868** (n=1318) | PASS |

**Verdict: NOT CONFIRMED — and the pre-registered H8 consequence is
executed: `citation_trust_enabled` default reverted to False** (same
commit as this Results section). H1.a's first-ever pass is real signal
— when the claim mass becomes measurable, the L2 driver's grounded
accuracy clears the deployable bar — but it was bought at a 8.9% FP
rate on the "verified" channel, and the ADR-042 promise (verified ⇒
correct at ≥95%) outranks every headline gate by design. A mechanical
matcher at difflib 0.55 / token-overlap 0.7 over-credits ~1 in 11
citations.

**Campaign conclusion (4 runs, one day):** the deployable bottleneck
decomposed into three separable mechanisms — driver capability (fixed
by L2: accuracy +28pp), kind-labeling policy (fixed by directed
extraction v2: gradable share 0.10→0.19→0.79 with citation grading),
and now **citation-support verification precision** (open: the
matcher needs held-out-calibrated thresholds or an NLI-class check —
EXP-053e, a daylight design decision, NOT threshold-fishing tonight).
H5 extraction recall (0.55 vs 0.80) is the fourth, untouched, axis.
ADR-042 stays `proposed`. `lab ask` stays experimental.

## Post-hoc ROC closure (2026-07-10, same night) — mechanical matching REFUTED at every operating point

Exhaustive threshold-grid analysis over the run-of-record's 258
annotation-graded retrieval_trust-verified claims (ratio 0.55–0.95 ×
token-overlap 0.70–0.95): **no configuration reaches FP < 5%.** Best
point: FP 5.62% at 34.5% keep-rate (ratio ≥0.90, overlap ≥0.85);
raw per-claim FP at the shipped thresholds 12.8%. The pre-registered
H8 failure branch's "tighten thresholds under a 053e" is therefore
CLOSED WITHOUT A SWEEP: mechanical text-similarity against retrieved
passages cannot satisfy the ADR-042 contract on this suite at any
useful support rate. EXP-053e's viable design space is an NLI-class /
LLM-judged support check (a new verifier component with its own
latency/cost/FP characterization) — a daylight build, pre-registered
fresh. This is a post-hoc analysis on frozen data used to KILL a
branch, not to select one — no thresholds were promoted from it.
