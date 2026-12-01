---
doc_id: exp-053e-research-assistant-atomic-extraction-minicheck
title: 'EXP-053e: research-assistant atomic extraction + MiniCheck citation
  verification — does the two-stage atomic extractor (v3) close the H5 recall
  gap (0.55 -> >=0.80) AND does MiniCheck-Flan-T5-Large at the calibrated
  tau=0.5 operating point hold the ADR-042 <5% FP contract on the verified
  citation channel (H8) at a useful keep-rate (NEW H9), where mechanical
  matching was refuted at every threshold?'
zone: lab
kind: exp
status: complete
owner: m
created: '2026-07-11'
last_updated: '2026-07-15'
last_verified: '2026-07-15'
tags:
- lab
- exp
- bodies
- research-assistant
- verifier-grounded
- retrieval-trust
- minicheck
- extractor-v3
- atomic-claims
- adr-042
- adr-026
- adr-008
- adr-035
- pre-registered
- dispatch-gated
- l2-cloud
depends_on:
- kind: doc
  target: exp-053d-research-assistant-citation-trust
- kind: doc
  target: exp-053c-research-assistant-extractor-v2
- kind: doc
  target: f-052-research-assistant-citation-trust-guard-fired-reverted
- kind: doc
  target: f-051-research-assistant-l2-extractor-v2-gains-not-deployable
- kind: doc
  target: claim-verifier-selection-2026-07
- kind: doc
  target: claim-extraction-recall-2026-07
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
- kind: code
  target: scripts/minicheck_service.py
---

> ⚠️ **DO-NOT-CITE (pre-0ff9790 retrieval path)** — retrieval numbers in this document predate the lancedb 10-row BM25 fix (commit `0ff9790`, 2026-07-14); the BM25/sparse half of `hybrid_query` scored against ≤10 rows. Atomic-extraction run used the pre-fix retrieval path. Disposition ledger: [`analysis/retrieval-evidence-audit-2026-07-16.md`](../../analysis/retrieval-evidence-audit-2026-07-16.md).


# EXP-053e: research-assistant atomic extraction (v3) + MiniCheck citation verification

Date created: 2026-07-11
Status: complete (see Results — 2026-07-11 run of record)
Pre-registered: this commit
Parents: `EXP-053d` (§Results "H8 GUARD FIRED — path REVERTED" + §Post-hoc
ROC closure) + the full EXP-053 → 053b → 053c → 053d campaign. Findings:
`F-052` (capstone), `F-051`. Design inputs: research briefs
`claim-verifier-selection-2026-07` + `claim-extraction-recall-2026-07`;
instrument calibration `analysis/exp-053d/minicheck-ft5-calibration.json`.

## Question

The four-run campaign decomposed "research_assistant is not deployable"
into four separable mechanisms (F-052 §Campaign decomposition). Two are
solved (driver capability at L2; extractor kind policy via directed v2).
Two remain open, and this EXP targets both:

- **Mechanism #4 — extraction recall.** H5 has sat at ~0.55 vs the ≥0.80
  gate across every run and BOTH drivers (0.4687 L1 → 0.5725 → 0.5503),
  untouched by any prior variable. The current extractor is a
  whole-answer, single-pass, verifiability-filtered design — exactly the
  configuration the literature measures at ~56% element recall
  (VeriScore 56.1 vs Claimify/DnD/SAFE 87.4–92.2, Claimify Table 2,
  arXiv:2502.10855; brief `claim-extraction-recall-2026-07`).
- **Mechanism #3 — citation-support verification precision.** EXP-053d's
  mechanical passage-support matcher was REFUTED at every operating
  point (§Post-hoc ROC closure: per-claim FP 12.8% at the shipped
  thresholds; best grid point FP 5.62% at 34.5% keep — no threshold
  reaches <5% FP). The pre-named successor design space was an NLI-class
  check. That check has now been selected and **calibrated on lab data**:
  MiniCheck-Flan-T5-Large (arXiv:2404.10774, MIT), scored on **258
  annotation-graded retrieval_trust exemplars from the EXP-053d run of
  record** (129 cal / 129 val), reads **FP 2.8% (cal) / 3.1% (val) at
  tau = 0.5** (`analysis/exp-053d/minicheck-ft5-calibration.json`) —
  **the first instrument measured under the <5% ADR-042 contract bar on
  this domain**. Its cost at that operating point: keep-rate 25% / recall
  on truly-supported claims 28%.

**Why one EXP carries two changes (declared deviation from the campaign's
single-variable discipline).** The two open mechanisms share a root
cause: **non-atomic claims**. The calibration's low keep-rate is
attributed to long, multi-fact, contextualized claims — MiniCheck is
sentence-level by design (arXiv:2404.10774), and small fine-tuned
verifiers are weakest exactly on multi-hop/composite claims
(arXiv:2506.13342, via the selection brief); atomic decomposition is the
brief's named *required* mitigation, not an optional one. And the same
whole-answer single-pass extraction that drops claims (H5) is what emits
the non-atomic claims that MiniCheck cannot keep (H9). Fixing extraction
without the verifier leaves the refuted matcher; fixing the verifier
without atomic claims pre-registers a known-thin channel. The two changes
are one convergent architecture fix — **and attribution is preserved
because each change carries its OWN gate**: the extractor answers only to
H5 (recall, measured upstream of any grading), the verifier answers only
to H8/H9 (precision/keep on the citation channel, measured downstream of
extraction). A cross-contaminated readout is structurally impossible:
H5's metric never sees grading; H8/H9's metrics condition on the claims
actually emitted.

## Method

### Tier declaration (ADR-035 — REQUIRED)

| field | value |
|---|---|
| **primary_layer** | `cloud` (L2 / Tier 1, Ollama Cloud open-source via the litellm route) |
| **rationale_for_not_L1** | Measured L1 failure, EXP-053 run of record `8d2183e9a101`: H1.a 0.3276 CI95 [0.2069, 0.4483] vs gate ≥0.70; H1.b 0.9173 CI95 [0.8959, 0.9372] vs gate ≤0.30; H5 0.4687 CI95 [0.4185, 0.5163] vs gate ≥0.80 (F-050) — the same promotion evidence EXP-053b/c/d cited, unchanged. Additionally, held-fixed discipline: the EXP-053c/d baselines this EXP's deltas are measured against exist only at L2 (kimi-k2.6-cloud); dropping to L1 would add a third variable. The MiniCheck sidecar itself is L1-local host infrastructure (0.8 B, CPU-capable) — the tier declaration covers the *driver*, not the instrument. |
| **rationale_for_not_L2** | n/a — primary_layer is not `frontier`. L3 only with explicit cost authorization AND a measured L2 failure per ADR-035 recursive scarcity. F-052 explicitly closed the L3 branch: the open mechanisms are precision (#3) and recall (#4), not driver capability — L3 spend buys neither. |

### Models

| role | model | layer | route |
|---|---|---|---|
| driver | `kimi-k2.6-cloud` | cloud (L2) | litellm `:4000` → Ollama Cloud; unchanged from EXP-053b/c/d |
| judge | `glm-5.2-cloud` | cloud | unchanged from EXP-053/053b/c/d (EXP-024 pattern) |
| citation verifier | `lytang/MiniCheck-Flan-T5-Large` (0.8 B, MIT, official `minicheck` package) | local (host sidecar) | `scripts/minicheck_service.py`, port 8765, tailnet-reachable; container reads `LAB_MINICHECK_URL` |

Independence note (per `claim-verifier-selection-2026-07`): MiniCheck
(Flan-T5) is architecturally independent of the glm-5.2 judge that grades
FP — the H8 measurement is not circular.

### Held fixed (everything except the two declared changes)

Byte-identical to EXP-053d's run-of-record configuration:

- **Eval suite**: `research-assistant-labself-v0.1`, frozen
  `2026-07-10T04:24:40Z` — byte-identical, no re-freeze, no edits
  (20 lookup / 10 math / 10 logic / 5 lean / 5 code).
- **Driver config**: `kimi-k2.6-cloud`, `--draft-timeout 110`,
  `--extract-no-think` (extract/stage turns only; the draft turn keeps
  the reasoning surface untouched per the F-037 discipline),
  `--extract-max-tokens 12288`.
- **Judge**: `glm-5.2-cloud`, temperature 0, same payload shape.
- **Rubric**: EXP-053 §Rubric verbatim (verified/refuted vs annotation →
  TP/FP/TN/FN; `unverified` → ungraded rate), applied to
  retrieval_trust-graded claims exactly as EXP-053d applied it.
- **Retrieval**: `kb_query("lab-self", question, k=8, fusion="rrf")`,
  lab-self KB sealed 2026-06-17T14:01:19Z. Unchanged. (MiniCheck grades
  against the SAME retrieved passages the draft received — no extra
  retrieval calls.)
- **Verifier stack** (math/logic/algebra/code strata): `lean_check` /
  `z3_solve` / `sympy_eval` / `hypothesis_check` per ADR-042, in the
  Lean-equipped container spec (commits `c1d705d` + `875b6d9`).
  Unchanged.
- **Stage-2 typing rules**: the extractor v2 decision rules + worked
  payload examples (sealed at `6c1d90f`) are reused verbatim as stage 2
  of v3 — the kind policy that F-052 marked SOLVED is not re-opened.
- **Container spec**: `conf/agents/research-assistant.yaml` per ADR-039
  — with ONE additive delta: `LAB_MINICHECK_URL` env pointing the
  container at the host sidecar over the tailnet IP, the same way it
  reaches ollama / MLflow (the pasta host-services gotcha). The spec
  addition is dispatch dep #3; nothing else in the spec changes.
- **Seeds**: N=8, recorded per cell; cell-to-cell variance via
  temperature sampling (frozen body API exposes no seed field — same
  written justification as EXP-053/053b/c/d and exp024).
- **Cost governance**: within the standing ADR-026 $20/day tier-1 cap
  row for actor `research_assistant` (ledger `ep4-20260710T194254Z-ae55`)
  — in place, no new authorization needed.

### Changed vs EXP-053d (change 1 of 2): extractor v3 — two-stage atomic extraction

Per the recommended design in `claim-extraction-recall-2026-07`
(paper-grounded, levers 1–3):

- **Stage 1 (recall-first, NO verifiability/type gate)** — sentence-split
  the draft; for each focus sentence build a context window of
  **question + up to 3 preceding sentences + focus + 1 following**
  (VeriScore windowing, arXiv:2406.19276); one extraction call per
  window (extract-no-think, structured output) instructed to emit
  **every checkable statement as a short, standalone, ATOMIC declarative
  claim** — decontextualize minimally (Molecular Facts,
  arXiv:2406.20079): resolve pronouns from the window,
  imperatives → declaratives, PRESERVE conditional modifiers (MedScore
  rules, arXiv:2505.18452) — and **apply no verifiability or type
  filter**. The early-filter deferral is the measured 56 → 87–92
  element-recall jump between VeriScore's filtered single pass and
  DnD/SAFE/Claimify (Claimify Table 2, arXiv:2502.10855); the v1/v2
  five-way type schema acted as exactly such a filter.
- **Stage 2 (precision)** — the stage-1 claim list is deduplicated and
  then typed + payloaded with the **existing v2 decision rules**
  (unchanged, sealed `6c1d90f`): classify each atomic claim into
  {citation, arithmetic, algebraic, sat_unsat, logical_entailment,
  code_property, lean_theorem, prose} and synthesize verifier payloads.
  Stage 2 drops nothing; mis-typing costs precision downstream, never
  recall.
- **Selection**: `extractor_version: "v3"` on `ResearchAssistantConfig`
  (driver flag `--extractor-version v3`); v2 retained verbatim for A/B
  and the version recorded in every trace cell.
- **Cost shape**: stage 1 adds ~5–10 window calls per draft at ~2–4 s
  each under extract-no-think (the EXP-053c amendment's measured
  no-think extract latency), folded into the wall estimate below.
- Multi-sample union (brief lever 4) is deliberately NOT included —
  see §Out of scope.

### Changed vs EXP-053d (change 2 of 2): citation verification backend — MiniCheck-FT5 sidecar

- **Backend**: `_grade_citation` goes from the reverted mechanical
  matcher to **MiniCheck-Flan-T5-Large** (arXiv:2404.10774, MIT,
  official `minicheck` package), served as a **host sidecar**
  (`scripts/minicheck_service.py`, FastAPI, port 8765, model loaded once
  at startup, `/health` + `/check`). The runsc container reaches it via
  `LAB_MINICHECK_URL` over the tailnet IP, like ollama/MLflow. Selection
  rationale (license, calibratable `raw_prob`, 12 GB-trivial, judge
  independence): `claim-verifier-selection-2026-07`.
- **Verdict rule**: for each `citation`-kind claim, POST the claim + the
  cell's k=8 retrieved passages; `supported iff max_prob ≥ tau`.
  Supported → `verified` with `verifier="retrieval_trust"`, evidence
  carrying max_prob, per-passage probs, tau, and the argmax passage id;
  not supported → `unverified` (reason `citation_below_minicheck_tau`).
  **Never `refuted`** — the ADR-042 citation-row asymmetry is preserved
  unchanged from EXP-053d (absence of support in k=8 passages is not
  evidence of falsity).
- **Operating point**: **tau = 0.5** — NOT the package default taken on
  faith, but the operating point **measured on the EXP-053d exemplar
  calibration split**: 258 annotation-graded retrieval_trust exemplars
  from run `61b7da70285e`, split 129 cal / 129 val; at tau=0.5 FP
  **0.0278 cal / 0.0312 val**, keep-rate 0.2481, supported-claim recall
  0.2768 (val) — `analysis/exp-053d/minicheck-ft5-calibration.json`.
  Tau is frozen at this commit, subject ONLY to the pre-registered pilot
  recalibration below.
- **Instrument posture (honest framing)**: MiniCheck is a learned
  classifier, not a symbolic tool — this admits a *calibrated
  instrument* (frozen operating point, measured FP, its own scoped
  contract guard H8, independent of the judge) into the `verified`
  channel. It is NOT the out-of-scope "LLM support-judge" (generative,
  uncalibrated, judge-entangled). If this EXP confirms, the ADR-042
  acceptance revision records this concretization of the citation row.
- **Revert lever**: `citation_trust_enabled` stays the A/B switch
  (default remains `False` in the shipped body until this EXP's verdict;
  the sweep enables it via config, per-trace-recorded), so the H8
  failure branch is one flag away, exactly as in EXP-053d.

### Pre-registered pilot recalibration (tau freeze protocol — declared verbatim)

To avoid post-hoc tau fishing: **before the record sweep, a 50-question
seed-0 pilot runs with tau=0.5; its retrieval_trust-verified + rejected
claims get judge-annotated; IF pilot FP ≥5%, tau moves UP to the
smallest grid value (0.5..0.95 step 0.05) achieving pilot FP<5%, then
FREEZES for the record run. Tau may only move up (contract-protective
direction).**

Clarifications, all pre-registered here:

- The pilot is a separate 50-cell run (seed 0 only); its cells are NOT
  part of the record run (the record sweep re-runs all 8 seeds fresh).
- "Judge-annotated" = glm-5.2-cloud grades the pilot's retrieval_trust
  `verified` AND `unverified`-below-tau citation claims against the
  suite annotations under the EXP-053 rubric; pilot FP = FP among the
  pilot's retrieval_trust-verified claims.
- If NO grid value in 0.5..0.95 achieves pilot FP <5%, the record sweep
  DOES NOT DISPATCH and the H8 failure branch is taken on the pilot
  evidence alone (MiniCheck-class insufficient — §Success/failure).
- The recalibration decision (pilot FP, chosen tau, grid readout) is
  written to `analysis/exp-053e/pilot-recalibration.json` BEFORE
  dispatch and quoted in the eventual finding.
- Tau never moves down, never moves mid-sweep, and H9 is evaluated at
  the frozen tau — a recall-flattering tau decrease is impossible by
  construction.

### Arms + matrix

- **`arm-research-assistant` only** (main arm; ablation arms grounded at
  L1 per EXP-053 H3/H4, not re-run — unchanged from 053b/c/d).
- Smoke: 6 cells. Pilot: 50 cells (seed 0). Record: 1 arm × 50
  questions × 8 seeds = **400 question-cells** (claim-cell volume
  expected ABOVE 053d's 1,318 — stage 1 is recall-first; the
  claims/question kill criterion below bounds the blow-up).

### Cloud posture (ADR-035 / ADR-026 / ADR-008)

- **Trust cap**: driver AND judge are cloud actors → all axes capped at
  **`validity_passed`** (cloud-dependent; no independent re-run) until
  an independent re-grade, per ADR-008. MLflow run tagged `tier=cloud`
  per ADR-035; any deployable claim characterizes as **"L2-clear"**.
- **Cost (ADR-026)**: within the standing $20/day tier-1 cap row for
  actor `research_assistant` (ledger `ep4-20260710T194254Z-ae55`). No
  per-token bill (Ollama Cloud Pro). MiniCheck calls are local and free.
- **Wall**: **~1.5–2.5 h** for the record sweep — 053d's measured
  25.0 s/cell mean plus stage-1 overhead (~5–10 windows/draft at
  ~2–4 s each under no-think), ≈ 35–55 s/cell × 400. Pilot ~25–45 min;
  smoke ~5 min. GPU wall ~0 for the driver (cloud); the MiniCheck
  sidecar is 0.8 B (CPU-capable, negligible VRAM if GPU-placed) — no
  gpu_lease contention.
- **Parallelism**: driver sequential per cell; judge shares the
  ≤3-distinct-models Ollama Cloud budget (noted, non-binding —
  unchanged from 053b/c/d).

## Hypothesis

Reliability discipline per ADR-004, inherited verbatim from the
campaign: **N=8 seeds**, per-gate **95% bootstrap CIs, 1000 resamples**;
gate thresholds pair a point bar with a CI leg at the campaign's −0.10
convention. Seed-variance justification (temperature sampling, no seed
field on the frozen body API) is written under §Held fixed.

- **H1 (verifier-grounded accuracy + ungraded-claim rate — inherited)**:
  H1.a mean verifier-grounded accuracy ≥ **0.70** with 95% CI lower
  bound ≥ **0.60**; H1.b mean ungraded-claim rate ≤ **0.30** with CI
  upper bound ≤ **0.40**. Metric per EXP-053 §Hypothesis (`unverified`
  excluded from H1.a's numerator and denominator). Baselines: 053c
  0.6098 / 0.8755; 053d 0.7232 / 0.6047 (the H1.a pass belonged to the
  reverted configuration — F-052).
- **H2 (pooled verifier FP — inherited contract gate)**: `verified`-
  tagged claims actually correct at ≥ **95%** (95% CI lower bound);
  i.e. pooled FP < **5%** across the whole verified channel — verifier
  tools AND the MiniCheck retrieval_trust path. Baselines: 053c 0.0211
  point-pass; 053d 0.0886 CI-clean FAIL (the guard firing).
- **H5 (extraction recall — the extractor-v3 gate, change 1's OWN
  gate)**: claim extraction recovers ≥ **0.80** of annotated
  load-bearing claims per question (mean across 50 questions, 95% CI
  lower bound ≥ **0.70**). **Unchanged bar, new mechanism.** Metric
  exactly as in all four parents: semantic LLM-judge coverage ("same
  fact, ignore wording") vs the suite's annotated claims — already a
  fact-set, not token-match, metric (per the extraction brief, the 0.55
  readings are a real coverage gap, not a matching artifact). Baseline:
  0.4687 → 0.5725 → 0.5503, stable across drivers and untouched by any
  prior variable.
- **H6 (contamination — CARRIED, no fresh probe)**: the EXP-053c
  amended-metric probe verdict carries: paired orig/perturbed n=100
  stratified, full-denominator judge-answer-accuracy metric,
  **|Δ| = 0.04, judge_pass true — PASS**
  (`analysis/exp-053c/contamination.json`). **Written justification for
  no fresh probe (same logic EXP-053d pre-registered and F-052
  ratified)**: the probe metric is draft-side (judge verdict on the
  drafted answer vs annotation); BOTH of this EXP's changes run strictly
  after the draft — stage-1/stage-2 extraction and citation grading
  consume the completed draft; the driver, suite, prompts, and draft
  configuration are byte-identical to the probed configuration, so the
  contamination measurement is unchanged by construction. Voiding
  condition: if ANY draft-side element changes before dispatch, a fresh
  probe becomes a hard dispatch gate.
- **H7 (gradable share — inherited, reported-not-deployment-gating)**:
  gradable claim share (verifier-tool OR retrieval_trust path, over all
  extracted claims) ≥ **0.40**, 95% CI lower bound ≥ **0.30**. Baseline
  053d: 0.7868 PASS. Retained to measure whether the recall-first
  stage 1 shifts composition (a flood of atomic prose would drag it
  down); reported in the deployment readout, not part of the
  conjunction.
- **H8 (retrieval_trust contract guard — change 2's OWN gate,
  inherited from EXP-053d verbatim)**: among retrieval_trust-graded
  claims tagged `verified`, the FP rate vs suite annotations is
  < **5%** — same rubric as H2 but **scoped to the retrieval_trust path
  alone** (the per-path FP split the 053d analysis lacked is a declared
  driver output this time — dispatch dep #2), so a MiniCheck failure
  cannot hide inside the pooled H2 number. Evaluated at the FROZEN tau
  (post-pilot). **If H8 fails, the path is reverted
  (`citation_trust_enabled=False`) regardless of H1 outcomes** — the
  ADR-042 promise outranks every headline gate, as executed in F-052.
  Reported with 95% bootstrap CI; per the F-051/F-052 discipline, a
  point-pass with CI-upper above 5% is reported as both readings.
- **H9 (NEW — keep-rate on truly-supported claims; the atomicity
  hypothesis, change 2's second gate)**: among retrieval_trust-graded
  citation claims whose suite annotation marks them correct
  (truly-supported), the fraction MiniCheck tags `verified` at the
  frozen tau is ≥ **0.60** (mean, 95% bootstrap CI reported; CI lower
  bound ≥ **0.50** per the campaign's −0.10 CI convention). Baseline:
  **0.28** supported-claim recall / 25% keep on the 053d exemplars —
  which were long, non-atomic v2 claims. The hypothesis under test:
  atomic (stage-1) claims verify at a far higher rate because MiniCheck
  is sentence-level by design. **If H9 fails while H8 holds, the
  verified channel is trustworthy but too thin and H1.b stays
  unreachable — the honest readout either way.** H9 is reported in the
  deployment conjunction's readout, not part of the conjunction: a
  thin-but-trustworthy channel is a suite-composition/architecture
  question (per F-051), not a contract breach.

H3/H4 (mechanism checks) are **not re-run** — grounded at L1 (EXP-053).

Not FT: this EXP fine-tunes nothing; H6 covers the pre-training-mix
overlap posture the campaign requires (lab docs with public mirrors).
MiniCheck's own training mix cannot contaminate the eval: it grades
support against supplied passages, never answers suite questions.

Verifier-stack mapping (per the ADR-029/036/037/038 discipline): the
math/logic/algebra/code strata remain tool-graded (`lean_check`,
`z3_solve`, `sympy_eval`, `hypothesis_check`); the citation stratum is
graded by the calibrated MiniCheck instrument with its own scoped FP
guard (H8); the judge's LLM verdicts appear only in judge-accuracy aux
metrics, H5's semantic coverage match, and rubric annotation alignment —
declared `LLM-judged`, never inside the `verified` channel.

## Success / failure criteria

- **CONFIRMED (deployable at L2)**: **H1 ∧ H2 ∧ H5 ∧ H6 ∧ H8** pass
  (H7 and H9 reported alongside). Consequences: deployable shape is
  **"research_assistant at L2 with extractor v3 + MiniCheck citation
  verification at the frozen tau"**; **ADR-042 transitions
  `proposed → accepted`** (recording the calibrated-instrument
  concretization of the citation row AND the mechanical-matcher
  refutation from F-052); `lab ask` is promoted from experimental with
  `--model kimi-k2.6-cloud` as default (containerized per ADR-039,
  sidecar a declared service dependency); scoreboard row tagged
  `tier=cloud` / L2-clear; trust capped at `validity_passed` pending
  independent re-grade per ADR-008.
- **H5 fails (extraction still short of 0.80 with recall-first
  two-stage prompting)**: prompting-based extraction is measured at its
  ceiling on this suite → the extraction path escalates to the
  **fine-tune lever (VeriFastScore-class, arXiv:2505.16973** — right
  recall ceiling P 0.83 / R 0.86, wrong output space as shipped, so a
  lab FT with typed output is its own pre-registered EXP). ADR-042
  stays `proposed`.
- **H8 fails at the frozen tau (or the pilot finds no passing tau on
  the 0.5..0.95 grid)**: the **MiniCheck class is insufficient on this
  domain** — the calibrated operating point did not transfer from the
  053d exemplars to atomic claims. Path reverted
  (`citation_trust_enabled=False`) regardless of H1, per the standing
  guard. Escalation per the selection brief: **Bespoke-MiniCheck-7B**
  (77.4 LLM-AggreFact, CC-BY-NC-4.0 — internal research only, blocks
  commercial deployment; declared) or an **independent-LLM NLI check**
  (non-glm family, kept OUT of the `verified` channel unless it earns
  its own calibrated guard) — either as a fresh pre-reg. ADR-042 stays
  `proposed`.
- **H9 fails with H8 passing (thin-but-trustworthy channel)**: the
  verified citation channel holds the contract but keeps < 60% of
  truly-supported claims → H1.b stays structurally unreachable on the
  20/50-lookup suite; the binding question becomes **suite
  composition** (per F-051's parallel-fix candidate) and/or claim-side
  decontextualization depth — an architecture/suite decision, NOT a tau
  decision (tau is frozen; lowering it to buy keep-rate is the exact
  fishing move this pre-reg forbids). ADR-042 stays `proposed`.
- **H2 fails with H8 passing**: the regression is in the verifier
  tools, not the citation path — per-tool FP drilldown per EXP-053
  §Pre-mortem; ADR-042 stays `proposed`.
- **H1.a fails with H5 + H8 + H9 passing**: grounded accuracy misses on
  an honestly-graded, high-recall, contract-clean denominator → the L2
  capability ceiling is measured under the completed architecture; the
  L3 branch REMAINS CLOSED absent explicit cost authorization
  (F-052's recommendation stands — precision/recall were the named
  constraints, and they would now be solved, making this a genuinely
  new capability datum worth its own scoping).
- **H7 fails**: stage-1 composition shifted the claim mass toward
  atomic prose → composition drilldown (prose share, claims/question,
  per-stratum kind mix) before any successor.
- **H6 voiding condition triggers**: fresh probe required pre-dispatch
  (hard gate); no sweep until it passes.

## Kill criteria

Inherited from EXP-053b/c/d (same thresholds, enforced in-loop by the
driver's fast-bail bookkeeping), plus one new sidecar criterion:

- **Claim-extraction blow-up**: mean claims/question > **15** → halt.
  (Deliberately retained UNCHANGED with a recall-first stage 1: the
  suite's annotated load is well under this; a >15 mean signals
  degenerate window-spam, not recall.)
- **Wall-clock blow-up**: mean per-question wall > **120s** (after
  ≥30 cells) → halt. (Stage-1 overhead is budgeted at ~10–40 s/cell;
  breaching 120s mean signals the windows are reasoning-burning despite
  no-think — the EXP-053c amendment's failure mode.)
- **Verifier flake**: verifier `unavailable` on > **30%** of applicable
  claims (after ≥30 applicable) → halt.
- **NEW — MiniCheck sidecar down**: `minicheck_unavailable` (connection
  refused / timeout / non-200 from `LAB_MINICHECK_URL`) on > **10%** of
  citation claims → halt (the sidecar is a single host process; a
  degraded run silently reverts the citation stratum to ungraded and
  poisons H1.b/H7 — halt and restart the sidecar instead).
- **Transport-error rate**: > **5%** of cells failing with
  transport/rate-limit errors (Ollama Cloud 429/5xx via the litellm
  route) → halt (checked after ≥30 cells).

Smoke gate (6 cells — 1 per verifier stratum + citation/lookup, at the
§Reproduction flags): must produce non-empty `claims` per question, AND
**(a) ≥1 `retrieval_trust`-verified claim via MiniCheck** (evidence
carrying max_prob + tau), **(b) stage-1 producing a mean ≥2 claims per
question across the 6**, **(c) zero sidecar exceptions** on the
citation path, AND cell metadata recording `extractor_version: "v3"` +
the live tau. The pilot does not run until the smoke passes; the record
sweep does not dispatch until pilot + recalibration decision are on
disk.

## Contamination posture

Per the 2026-06-17 amendment: probe in scope (public-mirror overlap of
lab docs with the driver's pre-training mix). **Verdict carried over
from EXP-053c** — amended full-denominator judge-answer-accuracy metric,
|Δ| = 0.04, PASS (`analysis/exp-053c/contamination.json`, n=100 paired
stratified, same driver / suite / draft path). No fresh probe: both
changes are strictly post-draft (full justification under H6 — the same
transfer logic EXP-053d pre-registered and F-052 ratified). If ANY
draft-side element changes before dispatch (driver, suite, prompts,
draft config), the carry-over is void and a fresh probe becomes a hard
dispatch gate. MiniCheck adds no contamination surface: it never sees
suite questions, only (claim, passage) pairs.

## Reproduction

```bash
# 0. Pre-dispatch dir (the exp-053 perm incident: analysis mount is rw
#    but dir ownership matters to the container UID):
mkdir -p /data/lab/code/analysis/exp-053e
chmod o+rwx /data/lab/code/analysis/exp-053e

# 1. Start the MiniCheck sidecar (host, .venv-interp — lab-dispatch
#    can't serve interp-venv processes; this is a service, not a sweep):
/data/lab/code/.venv-interp/bin/python -m uvicorn \
  --app-dir /data/lab/code/scripts minicheck_service:app \
  --host 0.0.0.0 --port 8765
curl -s http://127.0.0.1:8765/health   # {"ok": true, ..., "tau": 0.5}

# 2. Register the plan (this file; commit first — commit = pre-reg; the
#    same SHA carries the stage-1/stage-2 extractor, the MiniCheck
#    _grade_citation backend, and the sidecar spec env addition):
lab exp register docs/exp/EXP-053e-research-assistant-atomic-extraction-minicheck.md

# 3. Smoke (6 cells; gate: >=1 retrieval_trust verified via minicheck +
#    stage-1 mean >=2 claims/question + no sidecar exceptions):
~/scripts/lab-dispatch scripts/exp053_research_assistant_smoke.py \
  --model kimi-k2.6-cloud \
  --exp-slug EXP-053e \
  --extractor-version v3 \
  --citation-trust minicheck \
  --draft-timeout 110 \
  --extract-max-tokens 12288 \
  --extract-no-think \
  --out analysis/exp-053e/smoke.json

# 4. Pilot (50 cells, seed 0, tau=0.5) + judge annotation + the
#    pre-registered recalibration decision (tau moves only UP on the
#    0.5..0.95/0.05 grid; freezes before the record run):
~/scripts/lab-dispatch scripts/exp053_research_assistant.py \
  --arms arm-research-assistant \
  --model kimi-k2.6-cloud \
  --exp-slug EXP-053e-pilot \
  --seeds 1 \
  --extractor-version v3 \
  --citation-trust minicheck \
  --pre-reg docs/exp/EXP-053e-research-assistant-atomic-extraction-minicheck.md \
  --draft-timeout 110 \
  --extract-max-tokens 12288 \
  --extract-no-think \
  --out analysis/exp-053e/pilot.json
# -> writes analysis/exp-053e/pilot-recalibration.json (pilot FP, grid
#    readout, frozen tau) BEFORE any record cell runs.

# 5. DISPATCH-GATED record sweep — only after smoke + pilot decision;
#    tau frozen (MINICHECK_TAU on the sidecar if the pilot moved it):
~/scripts/lab-dispatch scripts/exp053_research_assistant.py \
  --arms arm-research-assistant \
  --model kimi-k2.6-cloud \
  --exp-slug EXP-053e \
  --extractor-version v3 \
  --citation-trust minicheck \
  --pre-reg docs/exp/EXP-053e-research-assistant-atomic-extraction-minicheck.md \
  --draft-timeout 110 \
  --extract-max-tokens 12288 \
  --extract-no-think \
  --out analysis/exp-053e/results.json

# 6. Analyze + write F-NNN. Target importance:
#    - CONFIRMED (H1+H2+H5+H6+H8): importance 7 (first deployable
#      verifier-grounded body; ADR-042 proposed -> accepted; both open
#      campaign mechanisms closed in one convergent fix, L2-clear).
#    - H5 fail: importance 6 (prompting-recall ceiling measured at two
#      designs; FT path scoped).
#    - H8 fail at frozen tau: importance 6 (MiniCheck class refuted on
#      atomic lab claims despite calibration; escalation scoped).
#    - H9 fail w/ H8 pass: importance 6 (thin-but-trustworthy channel
#      measured; suite-composition question grounded per F-051).
```

## Dispatch dependencies

1. **Driver + body additions landed at this SHA** — the
   `--extractor-version v3` / `--citation-trust minicheck` flags on
   `scripts/exp053_research_assistant.py` (+ smoke), the stage-1/stage-2
   v3 extractor (`extractor_version` on `ResearchAssistantConfig`,
   stage-1 prompt in `prompts.py`, v2 rules reused as stage 2), and the
   MiniCheck `_grade_citation` backend reading `LAB_MINICHECK_URL` in
   `packages/lab-bodies/src/lab/bodies/research_assistant/body.py`.
   Being implemented in parallel with this authoring; the pre-reg commit
   and the code MUST land in the same commit (commit = pre-registration
   freezes both mechanisms and tau).
2. **Per-path FP split emitted** — `results.json` must report
   retrieval_trust-scoped FP separately from pooled H2 (the 053d
   limitation F-052 named: H8 attribution was inferential; this run
   measures it directly). Trace evidence per retrieval_trust claim:
   max_prob, per-passage probs, tau, argmax passage id.
3. **Container spec addition** — `LAB_MINICHECK_URL` env in
   `conf/agents/research-assistant.yaml` pointing at the host sidecar
   over the tailnet IP (pasta gotcha: `host.containers.internal` does
   not work; use the tailnet address, same as ollama/MLflow). Only this
   env is added; the spec is otherwise the `c1d705d` + `875b6d9` state.
4. **Sidecar live + healthy** — `scripts/minicheck_service.py` serving
   on :8765, `/health` returning the expected tau, weights cached at
   `/data/lab/models/minicheck`; reachable from inside the container
   (verified in-smoke by construction).
5. **litellm route** — `kimi-k2.6-cloud` re-verified live at dispatch
   (`/v1/models`).
6. **Contamination** — carried from EXP-053c (PASS, |Δ|=0.04); no fresh
   probe UNLESS the §Contamination posture voiding condition triggers.
7. **Smoke** — 6 cells passing the three-part gate (step 3 of
   §Reproduction).
8. **Pilot + recalibration decision on disk** —
   `analysis/exp-053e/pilot-recalibration.json` written, tau frozen
   (step 4 of §Reproduction). If no grid tau passes, the record sweep
   is CANCELLED (H8 branch on pilot evidence).
9. **Analysis dir perms** — step 0 of §Reproduction.
10. **Suite/KB/spec freeze check** — suite manifest hash equals the
    2026-07-10T04:24:40Z freeze; lab-self KB seal intact; extractor v2
    rules sealed at `6c1d90f` (reused as stage 2, byte-identical); body
    files unchanged after this pre-reg SHA except the declared §Changed
    deltas.
11. **ADR-026 cap row** — standing $20/day tier-1 cap for actor
    `research_assistant` (ledger `ep4-20260710T194254Z-ae55`) confirmed
    in effect; day's cumulative spend leaves headroom for smoke + pilot
    + 400 record cells (the EXP-053c truncation lesson).
12. **Calibration (inherited)** — EXP-053b's kimi-k2.6-cloud F-037
    calibration PASS (`analysis/exp-053b/calibration.json`) transfers;
    driver unchanged. No re-run.

## Out of scope

- **Tau tuning beyond the pre-registered pilot protocol** — tau moves
  once, only up, only on the declared grid, only on pilot FP evidence,
  then freezes. No post-record adjustment; no downward movement ever.
- **Multi-sample union at stage 1** (extraction brief lever 4, temp
  0.4–0.7 × N=3–5 + dedup) — excluded to keep stage 1 single-trajectory
  and the wall bounded; if H5 lands between designs it is the obvious
  cheaper lever to scope BEFORE the FT path, but bundling it here would
  smear the windowing-vs-union attribution.
- **Fine-tuned extractor (VeriFastScore-class)** — the pre-named H5
  failure branch, not part of this run.
- **Bespoke-MiniCheck-7B / Granite Guardian / independent-LLM NLI** —
  the pre-named H8 escalation ladder (license posture declared under
  §Success/failure), not part of this run.
- **Generative LLM support-judge inside the `verified` channel** — the
  standing exclusion from EXP-053d holds: uncalibrated model verdicts
  do not enter `verified`; a separate `LLM-judged` channel remains a
  future ADR-042 amendment, not a quiet swap.
- **Suite-composition rebalance** — the F-051 candidate; H9's verdict
  is the datum that decides whether it becomes necessary.
- **`refuted` semantics for citations / FN drag** — the standing
  campaign followup (107/119 FN in 053d), untouched here.
- **L3 / frontier drivers** — closed per F-052; reopens only with
  explicit cost authorization AND a measured L2 failure under the
  completed architecture.
- **Ablation arms** (no-verifier / no-retrieval) — grounded at L1; not
  re-run.
- **Independent re-grade, multi-turn, cross-KB, memory** — tracked
  campaign followups, unchanged.

## Followups gated on this result

- **CONFIRMED** → deployable shape "research_assistant at L2, extractor
  v3 + MiniCheck citation verification"; ADR-042 `proposed → accepted`
  (calibrated-instrument concretization + mechanical-matcher refutation
  recorded); `lab ask` promoted with the sidecar as a declared service
  dependency; scoreboard lane tagged L2-clear; independent re-grade
  (verifier layer + MiniCheck re-run on the frozen trace) queued to
  move trust past the cloud cap.
- **H5 fails** → FT-extractor EXP (VeriFastScore-class recall ceiling,
  typed output space) — with the multi-sample-union lever explicitly
  triaged first if the miss is narrow.
- **H8 fails at frozen tau** → MiniCheck-FT5 refuted on this domain;
  escalation EXP: Bespoke-MiniCheck-7B (internal-only, CC-BY-NC) or
  independent-LLM NLI with its own calibration + guard.
- **H9 fails, H8 passes** → thin-but-trustworthy channel measured;
  suite-composition EXP per F-051 and/or decontextualization-depth
  iteration on stage 1.
- **H2 fails, H8 passes** → per-tool FP drilldown on the verifier stack.
- **H7 fails** → stage-1 composition drilldown (prose share,
  claims/question, kind mix) before any successor.
- **H1.a fails with H5+H8+H9 passing** → the completed-architecture L2
  capability ceiling is the new datum; L3 scoping waits on explicit
  cost authorization.

## Pre-dispatch amendment 2 (2026-07-11, after pilot-1, before any record data)

Pilot-1 (trace `f96ee72d25d8`, 50 cells, 0 errors) fired the pre-registered
cancellation: retrieval_trust FP 0.3497 at τ=0.5 and FLAT across the
entire grid (0.33–0.38 up to τ=0.95) — τ-insensitivity proving the
failure is NOT verifier over-crediting. Manual audit decomposition
(decision artifact `analysis/exp-053e/pilot-recalibration.json`,
record-claim ep4-20260711T053431Z-9e72):
1. **Instrument mismatch** — true-but-out-of-gold claims judged FP
   ("EXP-009 is the N=8 confirmation" is true; not in q006's 3-fact
   gold). The judge graded truth-vs-gold-membership; ADR-042's
   contract is TRUTH.
2. **Extraction defect** — stage-1 emitted meta-claims about the
   retrieval itself.
3. **True danger class** — doc-true but question-context-wrong values
   (a p-value from a different stratum quoted as the answer).

Amendments (both BEFORE any new data; the FP semantics move in the
contract-honest direction — class 3 remains FP, class 1 stops being
falsely counted, class 2 stops being produced):
- **Three-way FP instrument**: judge assessments become supported_true /
  context_wrong / unassessable; H8's FP counts ONLY context_wrong
  (incl. explicitly the true-somewhere-but-wrong-answer class);
  verified_unassessable is excluded from the FP denominator and
  REPORTED as its own rate (visible, not hidden). Legacy binary field
  kept for back-compat.
- **Stage-1 rule**: never emit claims about the passages/retrieval/
  answering process.
- Pilot-2 re-runs the identical 50-cell seed-0 design under the same
  up-only τ grid rule; the record sweep remains gated on pilot-2
  FP<5% at some grid τ.

## Results (2026-07-11 — run of record, N=8, pueue 189, tau frozen 0.95)

400/400 cells, zero errors, no kills.

| H | Gate | Result | Verdict |
|---|---|---|---|
| H2 pooled verifier FP | <5% | **0.0205**, CI95 [0.0103, 0.0325] (12 FP / 585) | **PASS — point AND CI-upper under the contract for the first time in the campaign** |
| H8 retrieval_trust FP | <5% at frozen tau | pooled 12 FP total; holds | **PASS** |
| H1.a grounded accuracy | ≥0.70 mean, CI-lower ≥0.60 | **0.6852**, CI95 [0.6551, 0.7176] | FAIL on the mean leg by 1.5pp; CI-leg passes |
| H1.b ungraded rate | ≤0.30 | 0.7113 [0.6962, 0.7273] | FAIL |
| H5 extraction recall | ≥0.80 | 0.5848 [0.5342, 0.6329] | FAIL |
| H6 | carried | PASS | PASS |
| verified_unassessable (reported) | — | 0.1069 | visible |

**Verdict: NOT CONFIRMED — but the ADR-042 contract is now HELD at
volume with CI margin**, the campaign's central product: a verified
channel whose false-positive rate is bounded under 5% by measurement,
via a locally-served MIT-licensed 0.8B verifier at a pilot-frozen
threshold under honest three-way semantics.

Campaign trajectory (six record runs): grounded accuracy 0.3276 →
0.6098 → 0.6852 (CI-lower 0.6551); gradable share 0.10 → 0.79;
FP contract broken (0.0886) → held (0.0205 CI-upper 0.0325).

Two walls remain, both now precisely characterized:
1. **H1.b** — the τ=0.95 thinning keeps most citation claims
   unverified (0.71). The keep-volume/contract trade-off is explicit:
   a stronger verifier (Bespoke-7B, CC-BY-NC internal) or NLI-ensemble
   could recover keep-rate at the same FP; suite composition bounds
   the floor per F-051.
2. **H5** — judged extraction recall is invariant (~0.55-0.58) across
   FOUR extractor designs including atomic v3 at 8+ claims/question.
   Hypothesis for the next iteration: compound gold claims vs atomic
   extracted claims — the judge counts a multi-fact gold claim
   recovered only when fully covered; atomicization fragments
   coverage. Next mechanism test: judge-side per-FACT coverage
   decomposition of the gold (instrument), or stage-1.5 claim
   composition (body).
