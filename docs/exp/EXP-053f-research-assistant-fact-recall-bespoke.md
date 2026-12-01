---
doc_id: exp-053f-research-assistant-fact-recall-bespoke
title: 'EXP-053f: research-assistant fact-level recall instrument + Bespoke-MiniCheck-7B
  citation verification — is the invariant ~0.55-0.58 H5 reading a measurement-granularity
  artifact of compound gold claims (NEW H5b: per-fact coverage >=0.80), AND does the
  LLM-AggreFact-leading Bespoke-MiniCheck-7B hold the ADR-042 <5% FP contract (H8)
  at a keep-rate that reopens H1.b, where FT5 at tau=0.95 held the contract only on
  a thin channel (keep 28/132, ungraded 0.7113)?'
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
- bespoke-minicheck
- fact-level-recall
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
  target: exp-053e-research-assistant-atomic-extraction-minicheck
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

# EXP-053f: research-assistant fact-level recall instrument + Bespoke-MiniCheck-7B citation verification

Date created: 2026-07-11
Status: complete (ACCEPT-KILL — negative readout from 363 persisted cells; no rerun)
Pre-registered: this commit
Parents: `EXP-053e` (§Results + §Pre-dispatch amendment 2) + the full
EXP-053 → 053b → 053c → 053d → 053e campaign. Findings: `F-052`
(capstone), `F-051`. Design inputs: research brief
`claim-verifier-selection-2026-07`; pilot decision artifact
`analysis/exp-053e/pilot-recalibration.json`; EXP-053e run of record
(400/400 cells, zero errors, tau frozen 0.95).

## Question

EXP-053e delivered the campaign's central product — **the ADR-042 FP
contract HELD at volume for the first time** (pooled FP 0.0205, CI95
upper 0.0325) — and left two precisely-characterized walls:

- **Wall 1 — H1.b at 0.7113.** The tau=0.95 freeze that bought the
  contract keeps almost nothing: pilot-2 kept 28/132 verified
  candidates (21%); most citation claims stay `unverified` and the
  ungraded rate sits at 0.7113 vs the ≤0.30 gate. Keep-volume at
  contract needs a **stronger verifier**, not a lower threshold
  (lowering tau is the fishing move 053e forbade, and the 053e pilot
  showed FP 0.1446 at tau=0.5).
- **Wall 2 — H5 invariant at ~0.55-0.58.** Judged extraction recall is
  unchanged across FOUR extractor designs (0.4687 → 0.5725 → 0.5503 →
  0.5848) — including atomic v3 emitting 8+ claims/question. An
  extractor that emits MORE claims and moves the coverage judge NOT AT
  ALL is evidence the instrument, not the extractor, may be binding.

This EXP tests the named hypothesis behind each wall:

1. **H5's invariance is a MEASUREMENT-GRANULARITY artifact.** The
   suite's gold claims are compound (multi-fact bundles); the coverage
   judge counts a gold claim recovered only when FULLY covered; atomic
   extraction *fragments* coverage — v3 can recover every individual
   fact and still score ~0.55 at claim granularity. Test: a
   **fact-level coverage instrument** (NEW H5b) that decomposes gold
   into atomic facts and scores per-fact recall, reported alongside the
   unchanged claim-level H5. If H5b ≈ H5, the granularity hypothesis is
   refuted and the recall wall is real.
2. **Keep-volume at contract needs a stronger verifier.**
   **Bespoke-MiniCheck-7B** is the LLM-AggreFact leader (77.4 avg
   balanced accuracy, arXiv:2404.10774 lineage; brief
   `claim-verifier-selection-2026-07`), local via ollama, **binary
   verdicts** (no tau), **CC-BY-NC-4.0** — internal research use only,
   declared (blocks commercial deployment of the resulting agent; a
   license-clean swap is a pre-named followup, not a quiet caveat).
   Test: H8 (contract, unchanged) + H9 (keep-rate, expected to rise
   materially vs FT5@0.95's thin channel).

**Why one EXP carries two changes (declared deviation, same discipline
as 053e).** One change is an **instrument amendment** (H5b lives
entirely in the judge pass — it never touches the body, the draft, or
what claims are emitted); the other is a **component change** on the
citation-grading backend (it never touches extraction or the coverage
metric). Each carries its OWN gate — H5b answers only to the fact-level
coverage readout; bespoke answers only to H8/H9 on the citation channel
— so a cross-contaminated readout is structurally impossible.

## Method

### Tier declaration (ADR-035 — REQUIRED)

| field | value |
|---|---|
| **primary_layer** | `cloud` (L2 / Tier 1, Ollama Cloud open-source via the litellm route) |
| **rationale_for_not_L1** | Measured L1 failure, EXP-053 run of record `8d2183e9a101`: H1.a 0.3276 CI95 [0.2069, 0.4483] vs gate ≥0.70; H1.b 0.9173 vs gate ≤0.30; H5 0.4687 vs gate ≥0.80 (F-050) — the same promotion evidence EXP-053b/c/d/e cited, unchanged. Held-fixed discipline: this EXP's deltas are measured against the 053e baselines, which exist only at L2 (kimi-k2.6-cloud). The Bespoke-MiniCheck sidecar backend is L1-local host infrastructure (7B via local ollama) — the tier declaration covers the *driver*, not the instrument. |
| **rationale_for_not_L2** | n/a — primary_layer is not `frontier`. F-052 closed the L3 branch: the open mechanisms are recall measurement (wall 2) and keep-at-contract (wall 1), not driver capability — L3 spend buys neither. |

### Models

| role | model | layer | route |
|---|---|---|---|
| driver | `kimi-k2.6-cloud` | cloud (L2) | litellm `:4000` → Ollama Cloud; unchanged from EXP-053b/c/d/e |
| judge | `glm-5.2-cloud` | cloud | unchanged (EXP-024 pattern); prompts = the 053e amendment-2 three-way set + the NEW fact-coverage prompt (change 1) |
| citation verifier | `bespokelabs/Bespoke-MiniCheck-7B` (7B, **CC-BY-NC-4.0 — internal research only, declared**) | local (host, ollama `:11434`) | served through the minicheck sidecar's `backend` param (`scripts/minicheck_service.py`); container reads the SAME `LAB_MINICHECK_URL` — no spec change |

Independence note (per `claim-verifier-selection-2026-07`):
Bespoke-MiniCheck-7B (internlm2.5 base) is architecturally independent
of the glm-5.2 judge that grades FP — the H8 measurement is not
circular.

### Held fixed (everything except the two declared changes)

Byte-identical to EXP-053e's run-of-record configuration:

- **Extractor**: v3 two-stage atomic (stage-1 windowed recall-first
  INCLUDING the amendment-2 no-meta rule — never emit claims about the
  passages/retrieval/answering process; stage-2 = the sealed v2 typing
  rules). `--extractor-version v3`, unchanged.
- **Eval suite**: `research-assistant-labself-v0.1`, frozen
  `2026-07-10T04:24:40Z` — byte-identical, no re-freeze, no edits
  (20 lookup / 10 math / 10 logic / 5 lean / 5 code). Gold annotations
  untouched (the H5b instrument decomposes them read-only — see
  change 1).
- **Driver config**: `kimi-k2.6-cloud`, `--draft-timeout 110`,
  `--extract-no-think`, `--extract-max-tokens 12288` — all 053e
  dispatch flags.
- **Judge**: `glm-5.2-cloud`, temperature 0, same payload shape, with
  the 053e amendment-2 prompts (three-way FP semantics).
- **Three-way FP semantics** (053e amendment 2, unchanged): judge
  assessments supported_true / context_wrong / unassessable; FP counts
  ONLY context_wrong; verified_unassessable excluded from the FP
  denominator and reported as its own rate; legacy binary field kept.
- **Rubric**: EXP-053 §Rubric verbatim, as applied by 053e.
- **Retrieval**: `kb_query("lab-self", question, k=8, fusion="rrf")`,
  lab-self KB sealed 2026-06-17T14:01:19Z. The bespoke backend grades
  against the SAME retrieved passages — no extra retrieval calls.
- **Verifier stack** (math/logic/algebra/code strata): `lean_check` /
  `z3_solve` / `sympy_eval` / `hypothesis_check` per ADR-042, in the
  Lean-equipped container spec. Unchanged.
- **Container spec**: `conf/agents/research-assistant.yaml` per
  ADR-039 — **unchanged, including `LAB_MINICHECK_URL`** (the same
  sidecar serves both backends; backend selection travels in the
  `/check` request body, not the spec).
- **Seeds**: N=8, recorded per cell; cell-to-cell variance via
  temperature sampling (frozen body API exposes no seed field — same
  written justification as EXP-053/053b/c/d/e).
- **Cost governance**: within the standing ADR-026 $20/day tier-1 cap
  row for actor `research_assistant` (ledger
  `ep4-20260710T194254Z-ae55`).
- **Matrix**: 1 arm × 50 questions × 8 seeds = 400 record cells, same
  smoke/pilot/record ladder.

### Changed vs EXP-053e (change 1 of 2): FACT-LEVEL coverage instrument (judge-side only)

The coverage judge gains a fact-granularity readout; the body is not
touched.

- **Gold fact decomposition (one-shot, frozen)**: glm-5.2-cloud at
  temperature 0 decomposes each of the suite's annotated gold claims
  into its atomic facts (short, standalone, conditionals preserved —
  the same atomicity rules stage-1 extraction targets). Written ONCE to
  `analysis/exp-053f/gold-facts.json` BEFORE the smoke, spot-audited by
  the operator on ≥10 questions (guarding both degenerate directions: a
  gold claim exploded into trivia inflates the denominator and deflates
  H5b; a 1-fact-per-claim decomposition collapses H5b onto H5), then
  FROZEN for the run. The suite file itself is not edited.
- **Per-cell fact coverage**: for every atomic gold fact, the judge
  marks covered/uncovered by the cell's extracted claims (same "same
  fact, ignore wording" semantics as the legacy metric); the trace
  records per-gold-claim `n_facts` + `recovered_facts`; per-question
  fact recall = Σ recovered_facts / Σ n_facts.
- **Claim-level H5 REMAINS REPORTED**, computed by the UNCHANGED legacy
  judge call (byte-identical prompt) for cross-run comparability with
  all five parents. Both numbers are visible in results.json and the
  finding.
- **Adjudication of the granularity hypothesis (pre-registered)**: if
  H5b passes, the hypothesis is confirmed (the wall was the
  instrument). If H5b fails AND H5b − H5 < 0.10 (points), the
  hypothesis is **refuted** — atomicization does not fragment coverage
  materially, the recall wall is real. If H5b fails but lands ≥0.10
  above H5, the effect is partial: the per-fact miss audit (which gold
  facts are never covered, by stratum) decides between the extraction
  fine-tune path and suite-annotation revision.

### Changed vs EXP-053e (change 2 of 2): citation backend — Bespoke-MiniCheck-7B via ollama

- **Backend**: `_grade_citation` routes to
  **Bespoke-MiniCheck-7B** (LLM-AggreFact leader, 77.4; brief
  `claim-verifier-selection-2026-07`), served by local ollama and
  proxied through the existing minicheck sidecar's `backend` param —
  the body POSTs `{"claim", "passages", "backend": "bespoke"}` to the
  same `LAB_MINICHECK_URL`; the sidecar calls ollama and returns
  per-passage **binary** verdicts.
- **Verdict rule**: claim `supported` iff ≥1 of the k=8 passages is
  judged supporting (the same max-over-passages aggregation as FT5,
  with prob ∈ {0,1}). Supported → `verified` with
  `verifier="retrieval_trust"`, evidence carrying
  `{"backend": "bespoke", "model": <ollama tag>, per-passage verdicts,
  argmax passage id}`; not supported → `unverified` (reason
  `citation_unsupported_bespoke`). **Never `refuted`** — the ADR-042
  citation-row asymmetry is preserved unchanged.
- **No tau**: bespoke emits binary verdicts; there is no operating
  point to calibrate and therefore **no recalibration grid**. The pilot
  is a go/no-go contract check only (below). The FT5@0.95 configuration
  (053e's H8-passing shape) is retained verbatim as the revert lever —
  `--citation-trust minicheck` restores it in one flag.
- **License posture (declared)**: CC-BY-NC-4.0 — usable for internal
  lab research; **blocks any commercial deployment** of the resulting
  agent. Every deployable claim from this EXP carries the
  "internal-research license posture" qualifier until a license-clean
  verifier (Granite Guardian 3.3 8B, Apache-2.0, or an FT5 cascade)
  passes the same gates — pre-named followup.
- **Cost shape**: local GPU, ~0.5–2 s/check on the 3080 Ti (7B
  quantized via ollama); the driver is cloud, so the GPU is otherwise
  idle — no gpu_lease contention expected; ollama keep-alive holds the
  model for the sweep duration.

### Pre-registered pilot gate (go/no-go — binary verdicts leave no grid)

Before the record sweep, a **50-question seed-0 pilot** runs with
`--citation-trust bespoke`; its retrieval_trust `verified` AND rejected
citation claims are judge-annotated under the three-way instrument
(FP = context_wrong / (context_wrong + supported_true);
verified_unassessable excluded and reported).

- **IF pilot FP ≥ 5% → the record sweep is CANCELLED** and the H8
  failure branch is taken on the pilot evidence alone. There is no tau
  to move: binary verdicts admit no recalibration; the fallback branch
  (an FT5@0.95 + bespoke cascade) is a follow-on EXP, NOT this one.
- The pilot also reads out **fact-level recall** (H5b preview against
  the frozen gold-facts artifact) and **keep-rate** (H9 preview) — both
  informational; neither can cancel or modify the record sweep.
- The decision (pilot FP three-way readout, keep readout, fact-recall
  readout, proceed/cancel) is written to
  `analysis/exp-053f/pilot-decision.json` BEFORE dispatch and quoted in
  the eventual finding.
- Pilot cells are NOT part of the record run (the record sweep re-runs
  all 8 seeds fresh).

### Cloud posture (ADR-035 / ADR-026 / ADR-008)

- **Trust cap**: driver AND judge are cloud actors → all axes capped at
  **`validity_passed`** (cloud-dependent; no independent re-run) per
  ADR-008. MLflow run tagged `tier=cloud` per ADR-035; any deployable
  claim characterizes as **"L2-clear, internal-research license
  posture"** (the CC-BY-NC verifier is inside the deployable shape).
- **Cost (ADR-026)**: within the standing $20/day tier-1 cap row for
  actor `research_assistant` (ledger `ep4-20260710T194254Z-ae55`). No
  per-token bill (Ollama Cloud Pro). Bespoke checks are local and free.
- **Wall**: 053e measured 45.7 s/cell; bespoke adds ~0.5–2 s ×
  ~3–8 citation checks/cell and the fact-coverage judge call adds one
  cloud-judge round-trip per cell → ≈ 48–65 s/cell × 400 ≈
  **~5.5–7 h** record sweep. Pilot ~45–60 min; smoke ~6 min; gold-facts
  decomposition one-shot ~minutes (50 judge calls).
- **Parallelism**: driver sequential per cell; judge shares the
  ≤3-distinct-models Ollama Cloud budget (noted, non-binding).

## Hypothesis

Reliability discipline per ADR-004, inherited verbatim from the
campaign: **N=8 seeds**, per-gate **95% bootstrap CIs, 1000 resamples**;
gate thresholds pair a point bar with a CI leg at the campaign's −0.10
convention. Seed-variance justification (temperature sampling, no seed
field on the frozen body API) is written under §Held fixed.

- **H1 (verifier-grounded accuracy + ungraded-claim rate — inherited)**:
  H1.a mean verifier-grounded accuracy ≥ **0.70** with 95% CI lower
  bound ≥ **0.60**; H1.b mean ungraded-claim rate ≤ **0.30** with CI
  upper bound ≤ **0.40**. Metric per EXP-053 §Hypothesis. Baselines
  (053e): H1.a **0.6852** CI95 [0.6551, 0.7176] — in reach (mean leg
  missed by 1.5pp, CI leg passed); H1.b **0.7113** [0.6962, 0.7273] —
  expected to move with keep-volume (wall 1 is exactly this gate).
- **H2 (pooled verifier FP — inherited contract gate)**: `verified`-
  tagged claims actually correct at ≥ **95%** (95% CI lower bound);
  i.e. pooled FP < **5%** across the whole verified channel — verifier
  tools AND the bespoke retrieval_trust path. Baseline 053e: **0.0205**
  CI95 [0.0103, 0.0325] PASS — the guard that must not regress as the
  citation channel widens (more kept claims = more FP surface; H2 is
  the pooled backstop behind H8).
- **H5 (claim-level extraction recall — REPORTED, no longer in the
  conjunction)**: the legacy metric, unchanged prompt, ≥0.80 bar
  retained for reporting continuity. Baseline: 0.4687 → 0.5725 →
  0.5503 → 0.5848 [0.5342, 0.6329] — invariant across four designs.
- **H5b (NEW — FACT-LEVEL extraction recall; change 1's OWN gate;
  REPLACES H5 in the deployable conjunction)**: per-fact coverage of
  the frozen gold-facts decomposition ≥ **0.80** (mean across 50
  questions, 95% CI lower bound ≥ **0.70**). **Pre-registered
  justification for the replacement**: the body's unit of extraction is
  the atomic fact (v3 by design); the suite's gold claims are
  multi-fact bundles; per-fact coverage is the recall that ADR-042's
  completeness concern actually needs — the deployable question is
  "does the emitted claim set cover the facts a correct answer must
  carry", not "does it reconstruct the annotator's sentence
  groupings". Claim-level H5 remains reported next to it; **if H5b ≈
  H5 (fails with H5b − H5 < 0.10), the granularity hypothesis is
  refuted and the recall wall is real** (§Method adjudication).
- **H6 (contamination — CARRIED, no fresh probe)**: the EXP-053c
  amended-metric probe verdict carries (|Δ| = 0.04, judge_pass true,
  n=100 paired stratified — `analysis/exp-053c/contamination.json`).
  **Written justification (the same logic 053d/053e pre-registered and
  F-052 ratified)**: the probe metric is draft-side; BOTH of this EXP's
  changes run strictly after the draft — the fact-level instrument
  lives in the judge pass, the bespoke backend grades already-extracted
  claims; driver, suite, prompts, and draft configuration are
  byte-identical to the probed configuration. Voiding condition: if ANY
  draft-side element changes before dispatch, a fresh probe becomes a
  hard dispatch gate.
- **H7 (gradable share — inherited, reported-not-deployment-gating)**:
  gradable claim share ≥ **0.40**, 95% CI lower bound ≥ **0.30**.
  Reported in the deployment readout, not part of the conjunction.
- **H8 (retrieval_trust contract guard — change 2's OWN gate,
  UNCHANGED)**: among retrieval_trust-graded claims tagged `verified`,
  FP < **5%** under the three-way instrument (FP = context_wrong only;
  verified_unassessable excluded from the denominator and reported).
  Scoped to the retrieval_trust path alone (per-path FP split is a
  driver output, inherited from 053e dep #2), evaluated on the bespoke
  backend. **Pilot-gated as above: pilot FP ≥5% → record sweep
  CANCELLED** (no grid exists; the FT5@0.95 cascade fallback is a
  follow-on, not this EXP). **If H8 fails, the citation path reverts to
  the 053e FT5@0.95 configuration regardless of H1 outcomes** — the
  ADR-042 promise outranks every headline gate, as executed in F-052.
  Reported with 95% bootstrap CI; a point-pass with CI-upper above 5%
  is reported as both readings. Baseline: 053e held the contract at
  FT5@0.95 (pooled 12 FP / 585; thin channel).
- **H9 (keep-rate on truly-supported claims — REPORTED, stays out of
  the conjunction)**: among retrieval_trust-graded citation claims
  whose suite annotation marks them correct, the fraction bespoke tags
  `verified` is ≥ **0.60** (mean; 95% CI lower bound ≥ **0.50**).
  Baseline: FT5@0.95 kept 28/132 verified candidates on the 053e pilot
  (21%) — the thin channel behind H1.b's 0.7113. Expected to rise
  materially: the board-leading verifier at its native binary operating
  point vs FT5 pushed to tau=0.95. A thin-but-trustworthy channel
  remains a suite-composition/architecture question (F-051), not a
  contract breach — hence reported, not gating.

**Deployable conjunction: H1 ∧ H2 ∧ H5b ∧ H6 ∧ H8** (H5 claim-level,
H7, H9 reported alongside).

H3/H4 (mechanism checks) are **not re-run** — grounded at L1 (EXP-053).

Not FT: this EXP fine-tunes nothing; H6 covers the pre-training-mix
overlap posture. Bespoke-MiniCheck's training mix cannot contaminate
the eval: it grades support against supplied passages, never answers
suite questions.

Verifier-stack mapping (per the ADR-029/036/037/038 discipline): the
math/logic/algebra/code strata remain tool-graded (`lean_check`,
`z3_solve`, `sympy_eval`, `hypothesis_check`); the citation stratum is
graded by the bespoke instrument under its own scoped FP guard (H8);
the judge's LLM verdicts appear only in judge-accuracy aux metrics, the
H5/H5b coverage matches, and the three-way FP annotation — declared
`LLM-judged`, never inside the `verified` channel.

## Success / failure criteria

- **CONFIRMED (deployable at L2, internal-research posture)**:
  **H1 ∧ H2 ∧ H5b ∧ H6 ∧ H8** pass (H5, H7, H9 reported alongside).
  Consequences: deployable shape is **"research_assistant at L2 with
  extractor v3 + Bespoke-MiniCheck-7B citation verification"** with the
  **CC-BY-NC license boundary declared on the scoreboard row**
  (internal research only; commercialization gated on a license-clean
  verifier passing the same gates — pre-named followup); **ADR-042
  transitions `proposed → accepted`** (recording the fact-level
  concretization of the completeness concern + the calibrated/board-led
  instrument ladder on the citation row); `lab ask` promoted for
  internal use with the sidecar + ollama model as declared service
  dependencies; MLflow tagged `tier=cloud` / L2-clear; trust capped at
  `validity_passed` pending independent re-grade per ADR-008.
- **H5b fails with H5b − H5 < 0.10 (granularity hypothesis REFUTED)**:
  the recall wall is real at both granularities → the extraction path
  escalates to the **fine-tune lever (VeriFastScore-class)** or
  **suite-annotation revision** (if the per-fact miss audit shows the
  gold demands facts a correct answer does not need). ADR-042 stays
  `proposed`.
- **H5b fails but lands ≥0.10 above H5 (partial granularity effect)**:
  the per-fact miss audit (which facts, which strata) decides between
  the FT path and annotation revision; the instrument amendment is kept
  either way (both numbers keep being reported).
- **H8 fails on bespoke (pilot cancellation or record miss)**: the
  board leader does not hold the contract on this domain →
  **FT5@0.95 remains the contract instrument** (path reverted via
  `--citation-trust minicheck`), the keep-volume wall stands, and the
  successor is the **cascade EXP** (FT5@0.95 high-precision channel +
  bespoke/NLI-ensemble to recover keep at contract) — a fresh pre-reg,
  not this run. ADR-042 stays `proposed`.
- **H1.b still fails with keep-volume materially up (H8 ∧ H9 pass,
  H1.b misses)**: the ungraded mass is bounded by suite composition,
  not verifier strength — per F-051, the 20/50-lookup suite caps the
  gradable channel. This is a **gate-vs-suite reconciliation decision
  for the operator**: recalibrate the ≤0.30 gate against the suite's
  measured verifiable-mass ceiling, or rebalance the suite (a
  re-freeze + fresh baselines) — an explicit decision, not a quiet
  gate move. ADR-042 acceptance is evaluated on the remaining
  conjunction evidence at that decision point.
- **H9 fails with H8 passing**: thin-but-trustworthy persists under the
  strongest available local verifier → the bound is claim/suite-side;
  strengthens the F-051 suite-composition branch; tau/backend tuning is
  NOT the next lever.
- **H2 fails with H8 passing**: the regression is in the verifier
  tools, not the citation path — per-tool FP drilldown per EXP-053
  §Pre-mortem. ADR-042 stays `proposed`.
- **H7 fails**: composition drilldown (prose share, claims/question,
  per-stratum kind mix) before any successor.
- **H6 voiding condition triggers**: fresh probe required pre-dispatch
  (hard gate); no sweep until it passes.

## Kill criteria

Inherited from EXP-053b/c/d/e (same thresholds, enforced in-loop by the
driver's fast-bail bookkeeping), plus one new bespoke-path criterion:

- **Claim-extraction blow-up**: mean claims/question > **15** → halt.
- **Wall-clock blow-up**: mean per-question wall > **120s** (after
  ≥30 cells) → halt (bespoke + fact-judge overhead is budgeted at
  ~2–20 s/cell; breaching 120s mean signals a stuck backend).
- **Verifier flake**: verifier `unavailable` on > **30%** of applicable
  claims (after ≥30 applicable) → halt.
- **MiniCheck sidecar down**: sidecar unreachable (connection refused /
  timeout / non-200 from `LAB_MINICHECK_URL`) on > **10%** of citation
  claims → halt (a degraded run silently reverts the citation stratum
  to ungraded and poisons H1.b/H7/H9).
- **NEW — bespoke/ollama backend failure**: ollama-side 5xx / timeout /
  connection-refused surfaced by the sidecar on > **10%** of citation
  claims → halt (restart ollama / re-load the model instead of
  recording a silently-thinned channel).
- **Transport-error rate**: > **5%** of cells failing with
  transport/rate-limit errors (Ollama Cloud 429/5xx via the litellm
  route) → halt (checked after ≥30 cells).

Smoke gate (6 cells — 1 per verifier stratum + citation/lookup, at the
§Reproduction flags): must produce non-empty `claims` per question, AND
**(a) ≥1 `retrieval_trust`-verified claim via the bespoke backend**
(evidence carrying `backend="bespoke"` + the ollama model tag),
**(b) fact-recall fields present in every cell's trace**
(per-gold-claim `n_facts` + `recovered_facts` against the frozen
gold-facts artifact), **(c) zero sidecar/ollama exceptions** on the
citation path, AND cell metadata recording `extractor_version: "v3"` +
`citation_trust_backend: "bespoke"`. The pilot does not run until the
smoke passes; the record sweep does not dispatch until the pilot
decision artifact is on disk with `proceed`.

## Contamination posture

Per the 2026-06-17 amendment: probe in scope (public-mirror overlap of
lab docs with the driver's pre-training mix). **Verdict carried over
from EXP-053c** — amended full-denominator metric, |Δ| = 0.04, PASS
(`analysis/exp-053c/contamination.json`, n=100 paired stratified, same
driver / suite / draft path). No fresh probe: both changes are strictly
post-draft (full justification under H6 — the same transfer logic
EXP-053d/e pre-registered and F-052 ratified). If ANY draft-side
element changes before dispatch, the carry-over is void and a fresh
probe becomes a hard dispatch gate. Bespoke-MiniCheck adds no
contamination surface: it never sees suite questions, only
(claim, passage) pairs; the gold-facts decomposition is judge-side and
read-only over already-frozen annotations.

## Reproduction

```bash
# 0. Pre-dispatch dir (the exp-053 perm incident):
mkdir -p /data/lab/code/analysis/exp-053f
chmod o+rwx /data/lab/code/analysis/exp-053f

# 1. Bespoke model in local ollama (CC-BY-NC-4.0 — internal research
#    use, declared) + sidecar with backend routing (host, .venv-interp):
ollama list | grep -i bespoke          # model imported; tag recorded
/data/lab/code/.venv-interp/bin/python -m uvicorn \
  --app-dir /data/lab/code/scripts minicheck_service:app \
  --host 0.0.0.0 --port 8765
curl -s http://127.0.0.1:8765/health   # backends: ["ft5","bespoke"] + ollama tag

# 2. Gold-facts decomposition (one-shot, glm-5.2 temp 0; operator
#    spot-audit >=10 questions; FROZEN before smoke):
uv run python scripts/exp053f_build_gold_facts.py \
  --suite docs/exp/_data/research-assistant-labself-v0.1.yaml \
  --judge glm-5.2-cloud \
  --out analysis/exp-053f/gold-facts.json

# 3. Register the plan (this file; commit first — commit = pre-reg; the
#    same SHA carries the bespoke backend, the fact-level instrument,
#    and the gold-facts builder):
lab exp register docs/exp/EXP-053f-research-assistant-fact-recall-bespoke.md

# 4. Smoke (6 cells; gate: >=1 bespoke-verified + fact-recall fields in
#    trace + zero sidecar/ollama exceptions):
~/scripts/lab-dispatch scripts/exp053_research_assistant_smoke.py \
  --model kimi-k2.6-cloud \
  --exp-slug EXP-053f \
  --extractor-version v3 \
  --citation-trust bespoke \
  --gold-facts analysis/exp-053f/gold-facts.json \
  --draft-timeout 110 \
  --extract-max-tokens 12288 \
  --extract-no-think \
  --out analysis/exp-053f/smoke.json

# 5. Pilot (50 cells, seed 0) + judge annotation + the go/no-go
#    decision (FP >=5% -> record sweep CANCELLED; no grid exists):
~/scripts/lab-dispatch scripts/exp053_research_assistant.py \
  --arms arm-research-assistant \
  --model kimi-k2.6-cloud \
  --exp-slug EXP-053f-pilot \
  --seeds 1 \
  --extractor-version v3 \
  --citation-trust bespoke \
  --gold-facts analysis/exp-053f/gold-facts.json \
  --pre-reg docs/exp/EXP-053f-research-assistant-fact-recall-bespoke.md \
  --draft-timeout 110 \
  --extract-max-tokens 12288 \
  --extract-no-think \
  --out analysis/exp-053f/pilot.json
# -> writes analysis/exp-053f/pilot-decision.json (three-way FP,
#    keep readout, fact-recall readout, proceed/cancel) BEFORE any
#    record cell runs.

# 6. DISPATCH-GATED record sweep — only after smoke + pilot `proceed`:
~/scripts/lab-dispatch scripts/exp053_research_assistant.py \
  --arms arm-research-assistant \
  --model kimi-k2.6-cloud \
  --exp-slug EXP-053f \
  --extractor-version v3 \
  --citation-trust bespoke \
  --gold-facts analysis/exp-053f/gold-facts.json \
  --pre-reg docs/exp/EXP-053f-research-assistant-fact-recall-bespoke.md \
  --draft-timeout 110 \
  --extract-max-tokens 12288 \
  --extract-no-think \
  --out analysis/exp-053f/results.json

# 7. Analyze + write F-NNN. Target importance:
#    - CONFIRMED (H1+H2+H5b+H6+H8): importance 7 (first deployable
#      verifier-grounded body, L2-clear internal-research posture; both
#      053e walls resolved; ADR-042 proposed -> accepted).
#    - H5b ~ H5 (granularity refuted): importance 6 (recall wall real
#      at both granularities across five designs; FT path scoped).
#    - H8 fail on bespoke: importance 6 (board leader refuted on lab
#      domain; FT5@0.95 stands; cascade scoped).
#    - H1.b fail w/ H8+H9 pass: importance 6 (suite-composition bound
#      measured; gate-vs-suite reconciliation put to the operator).
```

## Dispatch dependencies

1. **Code landed at this SHA** — `--citation-trust bespoke` choice on
   `scripts/exp053_research_assistant.py` (+ smoke),
   `citation_trust_backend: "bespoke"` on `ResearchAssistantConfig` +
   the body's `/check` POST carrying the backend field, the sidecar
   `backend` param routing to local ollama
   (`scripts/minicheck_service.py`), the fact-level coverage judge pass
   (per-gold-claim `n_facts`/`recovered_facts` in trace + H5b
   aggregation in results.json alongside unchanged legacy H5), and
   `scripts/exp053f_build_gold_facts.py`. Being implemented in parallel
   with this authoring; the pre-reg commit and the code MUST land in
   the same commit.
2. **Bespoke weights in local ollama** — Bespoke-MiniCheck-7B imported
   (quantized to fit 12 GB), tag recorded in the sidecar `/health`;
   CC-BY-NC-4.0 declared (internal research use).
3. **Sidecar live + healthy with backend routing** — `/health` lists
   both backends + the ollama tag; reachable from inside the container
   via the UNCHANGED `LAB_MINICHECK_URL` (verified in-smoke by
   construction). No container-spec change.
4. **Gold-facts artifact frozen** — `analysis/exp-053f/gold-facts.json`
   written (glm-5.2, temp 0), operator spot-audit ≥10 questions logged,
   frozen BEFORE the smoke.
5. **Per-path FP split emitted** — retrieval_trust-scoped FP separate
   from pooled H2, three-way fields per claim (inherited 053e dep #2).
6. **litellm route** — `kimi-k2.6-cloud` re-verified live at dispatch
   (`/v1/models`).
7. **Contamination** — carried from EXP-053c (PASS, |Δ|=0.04); no fresh
   probe UNLESS the §Contamination posture voiding condition triggers.
8. **Smoke** — 6 cells passing the four-part gate (step 4 of
   §Reproduction).
9. **Pilot + decision artifact on disk** —
   `analysis/exp-053f/pilot-decision.json` written with `proceed`
   (step 5). If pilot FP ≥5%, the record sweep is CANCELLED (H8 branch
   on pilot evidence; binary verdicts leave no grid).
10. **Analysis dir perms** — step 0 of §Reproduction.
11. **Suite/KB/spec freeze check** — suite manifest hash equals the
    2026-07-10T04:24:40Z freeze; lab-self KB seal intact; container
    spec unchanged from the 053e state; body files unchanged after this
    pre-reg SHA except the declared §Changed deltas.
12. **ADR-026 cap row** — standing $20/day tier-1 cap for actor
    `research_assistant` (ledger `ep4-20260710T194254Z-ae55`) confirmed
    in effect; headroom for smoke + pilot + 400 record cells.
13. **Calibration (inherited)** — EXP-053b's kimi-k2.6-cloud F-037
    calibration PASS transfers; driver unchanged. No re-run.

## Out of scope

- **FT5@0.95 + bespoke cascade / NLI ensemble** — the pre-named H8
  failure branch (keep-recovery at contract), a follow-on pre-reg, not
  this run.
- **Threshold tuning of any kind** — bespoke is binary (no tau exists);
  FT5's tau stays frozen at 0.95 inside the untouched revert lever. No
  operating-point knob is turned in this EXP.
- **Suite-annotation revision / suite-composition rebalance** — the
  H5b-refuted and H1.b failure branches respectively; both are explicit
  operator decisions downstream of this run's evidence.
- **Fine-tuned extractor (VeriFastScore-class)** — the H5b-refuted
  escalation, not part of this run.
- **Multi-sample union at stage 1** — still excluded (053e reasoning
  stands).
- **Generative LLM support-judge inside the `verified` channel** — the
  standing exclusion holds; bespoke enters as a binary-verdict
  fact-checking model under its own scoped H8 guard, not as an
  open-ended judge.
- **Commercial deployment of the bespoke-equipped agent** — blocked by
  CC-BY-NC-4.0 regardless of measurement; the license-clean swap
  (Granite Guardian 3.3 8B, Apache-2.0) is the pre-named
  commercialization gate.
- **`refuted` semantics for citations / FN drag** — standing campaign
  followup, untouched.
- **L3 / frontier drivers** — closed per F-052; reopens only with
  explicit cost authorization AND a measured L2 failure under the
  completed architecture.
- **Ablation arms** — grounded at L1; not re-run.
- **Independent re-grade, multi-turn, cross-KB, memory** — tracked
  campaign followups, unchanged.

## Followups gated on this result

- **CONFIRMED** → deployable shape "research_assistant at L2, extractor
  v3 + Bespoke-MiniCheck-7B citation verification" (internal-research
  license posture); ADR-042 `proposed → accepted`; license-clean
  verifier swap EXP (Granite Guardian 3.3 8B / FT5 cascade) as the
  commercialization gate; `lab ask` internal promotion; independent
  re-grade queued to move trust past the cloud cap.
- **H5b ≈ H5 (granularity refuted)** → recall wall real: FT-extractor
  EXP (VeriFastScore-class) or suite-annotation revision, decided by
  the per-fact miss audit.
- **H5b partial (≥0.10 above H5, still <0.80)** → per-fact miss audit →
  targeted stage-1 iteration vs annotation revision.
- **H8 fails on bespoke** → FT5@0.95 remains the contract instrument;
  cascade EXP (FT5 precision channel + bespoke/ensemble keep-recovery)
  as a fresh pre-reg.
- **H1.b fails with H8 ∧ H9 passing** → gate-vs-suite reconciliation
  decision for the operator (recalibrate the gate against the measured
  verifiable-mass ceiling, or rebalance + re-freeze the suite) per
  F-051.
- **H9 fails, H8 passes** → suite-composition EXP per F-051;
  backend/threshold tuning explicitly NOT the next lever.
- **H2 fails, H8 passes** → per-tool FP drilldown on the verifier
  stack.
- **H7 fails** → stage-1 composition drilldown before any successor.

## Results and closure (2026-07-15 — ACCEPT-KILL)

Finding: [F-065](../findings/F-065-exp-053f-bespoke-fact-recall-negative.md).

The usable run of record is MLflow run
`63098744d7234fb4ac078931abb1f9c4` / ExpRun `93b5498c6b7d`. Its
persisted trace has 365 JSONL records: one `run_start`, **363 cell records**, and
one `run_end`; the run-end checkpoint also contains 363 cell summaries. MLflow's
`n_cells` metric independently records 363. The trace and checkpoint live at
`/data/lab/code/analysis/exp-053f/trace-93b5498c6b7d.jsonl` (SHA-256
`8526a83ebe684d2b27590ce16bbeb0f306d7a0f7f1a8eb4302f72b395eedf7ba`) and
`checkpoint-93b5498c6b7d.json` (SHA-256
`9935028f3fb0ac24deb3f7f8ed67c0a7b7805f31ac50929389f58f8627a27da6`).
The committed aggregate reports the same 363/400 count and zero cell errors
(`analysis/exp-053f/results.json:25-32,48`).

This is a negative result, not a pending run:

| gate | result | outcome |
|---|---|---|
| H1.a verifier-grounded accuracy | 0.8161, CI95 [0.7963, 0.8340] | PASS |
| H1.b ungraded-claim rate | 0.3876, CI95 [0.3709, 0.4046] | FAIL (mean >0.30 and CI-upper >0.40) |
| H2 pooled verifier FP | 0.0709, CI95 [0.0570, 0.0848] | FAIL (<0.05 contract) |
| H5 claim-level recall | 0.5967, CI95 [0.5442, 0.6492] | FAIL (≥0.80 gate) |
| H5b fact-level recall | 0.4766, CI95 [0.4306, 0.5223] | FAIL (≥0.80 gate) |

The values and gate booleans are the committed run output
(`analysis/exp-053f/results.json:9-17,33-41,57-71`). H5b is 12.0 percentage
points **below** H5, so the pre-registered granularity-rescue hypothesis is
refuted: fact-level scoring did not reveal hidden recall
(`docs/exp/EXP-053f-research-assistant-fact-recall-bespoke.md:329-341`).

A direct trace audit of the experiment-specific H8 path finds 93
`context_wrong` verdicts among 1,088 assessable Bespoke-verified retrieval-trust
claims (995 `supported_true` + 93 `context_wrong`), FP = **0.0855**; 278 further
Bespoke-verified claims were `unassessable` and remain excluded exactly as
pre-registered. Thus the Bespoke path itself also misses the <5% contract. The
audit pairs the trace's non-`unverified` claims with `graded_assessment` in their
recorded order, as emitted by `scripts/research_assistant_cell.py:202-225,266-281`;
source trace is ExpRun
`93b5498c6b7d` at the SHA-256 above.

The run stopped on its pre-registered wall-clock kill: mean **147.57 s/cell**
exceeded **120 s/cell** after 363 cells. It was scientifically usable rather than
infrastructure-poisoned: the aggregate records zero cell errors and only 2
unavailable claims among 2,576 applicable claims
(`analysis/exp-053f/results.json:20-32`). The 37 unrun cells cannot rescue H5b:
even assigning every missing H5b value a perfect 1.0 yields a full-400 mean of
0.525, still far below 0.80 (computed from the 363 persisted H5b values in
ExpRun `93b5498c6b7d`).

**Operational outcome: closed, no rerun and no further compute.** This executes
the 2026-07-15 `D4=ACCEPT-KILL` decision
(`analysis/campaign-2026-07-14/campaign3-assessment-2026-07-15.md:701-708`).
H3 and H4 were intentionally not re-run in EXP-053f; their `false` aggregate
flags accompany null values and are not empirical failures
(`analysis/exp-053f/results.json:2-7,14-15`). H6 was carried from EXP-053c, not
freshly measured here (`docs/exp/EXP-053f-research-assistant-fact-recall-bespoke.md:342-355`).

Trust remains **`raw`**: this is one partial N=8 run with cloud driver and cloud
judge, without a held-out reproduction or independent refutation battery.
ADR-008 admits completed numbers at `raw` and requires held-out reproduction
before `reliability_confirmed` (`docs/adr/ADR-008-result-trust-lifecycle.md:54-67`).
No backward trust transition was executed. The `lab` Postgres registry has no
`experiment_runs` rows for experiment 156, so there is no extant run trust row
to downgrade; if a later backfill assigns this evidence above `raw`, a human
must review and record the downgrade under ADR-008's append-only rule
(`docs/adr/ADR-008-result-trust-lifecycle.md:94-102`).
