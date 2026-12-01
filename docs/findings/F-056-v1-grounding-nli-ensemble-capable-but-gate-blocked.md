---
doc_id: f-056-v1-grounding-nli-ensemble-capable-but-gate-blocked
title: "F-056: V1 document-grounding stronger-backend escalation (EXP-075c) — a DeBERTa-v3-large NLI ensemble is SAFE (false-support 0.021, CI-upper 0.068) and substantially MORE CAPABLE than the floor and MiniCheck (held-out macro-recall 0.409→0.675 CI-clean +0.266; the only backend that refutes, refute-recall 0.875) yet still fails the deployability gates — H1 on PRECISION only (the lexical floor is a degenerate abstain-everything baseline, so 'beat it on precision by 0.10' is ill-posed) and H3+H4 via one root cause: NLI OOD-contradiction (false-refute 0.333 on gold-abstain even at refute_tau=0.9). Verdict NEGATIVE-with-a-fix: add a relevance gate + re-frame H1."
zone: lab
kind: finding
status: active
owner: m
created: '2026-07-14'
last_updated: '2026-07-18'
last_verified: '2026-07-14'
trust_level: validity_passed
importance: 7
tags:
- lab
- finding
- privileged-core
- domain-verify
- document-grounding
- verifier-reliability
- nli-ensemble
- held-out
- gate-design
- adr-066
- adr-009
- exp-075c
depends_on:
- kind: doc
  target: exp-075c-v1-grounding-stronger-backend-nli-ensemble
- kind: doc
  target: f-055-v1-document-grounding-minicheck-safe-but-underpowered
- kind: doc
  target: exp-075-v1-document-grounding-reliability
- kind: doc
  target: adr-066-privileged-core-deployment-architecture
- kind: doc
  target: adr-004-reliability-discipline
- kind: doc
  target: adr-008-result-trust-lifecycle
- kind: doc
  target: adr-009-scoreboard-objective
- kind: code
  target: evals/document-grounding-gold-v0.2/manifest.json
---

# F-056: V1 document-grounding — a stronger backend is more capable but gate-blocked (EXP-075c)

## TL;DR

EXP-075c ran the F-055 stronger-backend escalation: a **DeBERTa-v3-large NLI
ensemble** (3 cross-encoders; entailment→grounding, contradiction→refute) vs the
lexical floor (A) and MiniCheck-Flan-T5 (B), on the **harder gold-v0.2** (n=151,
50 paraphrase-positive), with the operating point **selected on dev** (agg=max,
support_tau=0.25, refute_tau=0.9; dev macro-F1 0.626, H2-filter satisfied) and
**reported on held-out test** (n=90).

**The stronger backend is the most capable verifier by a wide margin, and stays
safe — but still fails the deployability gates, and the failures are diagnostic,
not just "not good enough":**

- ✅ **H2 (safety) PASS.** False-support **0.021** (CI-upper 0.068 ≤ 0.08). The
  ensemble does not leak, even selected for max recall.
- ✅ **Capability leaps.** Held-out **macro-recall 0.409 (floor) → 0.571 (MiniCheck)
  → 0.675 (ensemble)**; the recall edge over the floor is **+0.266, CI-clean
  [0.157, 0.362]**. It is the **only backend that refutes** at all: refute-recall
  **0.000 (floor/MiniCheck grounding-only) → 0.875 (ensemble)**. Per-class it is
  the most balanced (supported prec 0.957 / rec 0.524; refuted prec 0.724 / rec
  0.875; abstain prec 0.395 / rec 0.625).
- ❌ **H1 (beats floor) FAIL — but ONLY on precision.** Δmacro-recall +0.266
  (clean), Δmacro-**precision +0.008** (CI [-0.12, 0.24], includes 0). The floor's
  macro-precision is unbeatable-by-0.10 because **the floor is a degenerate
  abstain-everything baseline**: it abstains on ~all uncertain items
  (abstain-recall **1.0**, supported-recall **0.143**), so it earns high precision
  on the near-nothing it does predict. "Beat the floor on precision by ≥0.10" is
  therefore ill-posed as an H1 leg — see §Gate-design implication.
- ❌ **H3 (abstain calibration) FAIL** and ❌ **H4 (contradiction) FAIL** — **one
  shared root cause: NLI out-of-distribution contradiction.** The ensemble's
  refute-recall is excellent (0.875, CI-lower 0.714), but it **wrongly refutes
  1/3 of gold-abstain items** (false-refute-on-abstain **0.333** > 0.20 gate) —
  the classic NLI artifact of pushing topically-disjoint pairs toward
  "contradiction." This over-refutation is what fails H4's safety leg AND pollutes
  abstain routing (abstain-precision **0.395** < 0.70 → H3 fail). Crucially, the
  dev selection already pushed refute_tau to its **most conservative 0.9** and the
  artifact persists — so it is **not fixable by thresholding**; it needs a
  relevance/abstain gate before the contradiction check.
- ✅ **Contamination PASS.** Twin Δ = **0.018** — robust to paraphrase.

**Consequence:** the NLI ensemble is the strongest V1 grounding backend measured
so far (safe + high recall + real refutation) but is **not yet deployable** — its
`False`/abstain routing is corrupted by NLI OOD-contradiction, and the H1 gate as
written cannot certify any real backend against a degenerate floor. Two concrete
fixes follow (§Recommendations); neither is a threshold tweak. `trust_level: raw`.

## Source & method

- **Pre-registration:** `docs/exp/EXP-075c-v1-grounding-stronger-backend-nli-ensemble.md`
  (registered at `ceee197`). The F-055 recommendation-#2 stronger-backend escalation.
- **Gold set:** `document-grounding-gold-v0.2` (n=151: 70 supported / 40 refuted /
  41 abstain; **50 paraphrase-positive**, up from 22 — heavy-paraphrase supported
  items deliberately lower the lexical signal to weaken the floor). Stratified
  **dev=61 / test=90**. `manifest_sha256` checked at run start.
- **Held-out protocol (tune-and-claim separation):** the ensemble config
  (aggregation ∈ {mean,max} × support_tau × refute_tau) was selected on **dev** by
  max macro-F1 under a hard dev-false-support ≤ 0.05 filter, frozen, and all test
  metrics computed at that single config. Selected: **agg=max, support_tau=0.25,
  refute_tau=0.9**.
- **Backend:** `EnsembleNLIBackend` — `MoritzLaurer/DeBERTa-v3-large-mnli-fever-anli-ling-wanli`
  + `cross-encoder/nli-deberta-v3-large` + `microsoft/deberta-large-mnli`
  (per-model `id2label` verified; premise=span, hypothesis=claim). ~3.6 GB VRAM,
  deterministic. Baselines: floor (tau=0.6), MiniCheck-Flan-T5 (tau=0.10, F-055's
  best-safe point) re-measured on v0.2 test.
- **Stats:** item-level 95% bootstrap CIs (1000 resamples, seed 42) on test;
  deltas vs floor by paired bootstrap. Grading deterministic vs frozen gold.

## Headline numbers (held-out test, n=90, at the dev-selected config)

| metric | A (floor) | B (MiniCheck) | E (NLI ensemble) |
|---|---|---|---|
| macro precision | 0.683 | 0.700 | 0.692 |
| macro recall | 0.409 | 0.571 | **0.675** |
| false-support ⚠ | 0.042 | 0.000 | **0.021** [0.00, 0.068] |
| refute recall | 0.083 | 0.000 | **0.875** [0.71, 1.0] |
| abstain precision | 0.300 | 0.400 | 0.395 |
| paraphrase-pos recall | **0.000** | 0.667 | 0.567 |
| false-refute on gold-abstain | — | — | **0.333** |

Δ(E − floor): macro-precision **+0.008** [-0.12, 0.24] · macro-recall **+0.266**
[0.16, 0.36]. Gates: H1 **FAIL** (precision leg) · H2 **PASS** · H3 **FAIL** · H4
**FAIL** (false-refute leg) · contamination Δ 0.018 **PASS**.

## Interpretation

1. **A stronger backend delivers exactly the capability F-055 wanted — recall and
   refutation — while staying safe.** Recall +0.27 over the floor (CI-clean), the
   first backend to refute at all (0.875), balanced per-class. On any capability
   axis, the ensemble is the clear winner.
2. **Purpose-built grounding still beats strict NLI on pure paraphrase.** The
   backend smoke predicted it and the eval confirms: on paraphrase-positive
   supported items MiniCheck recalls **0.667** vs the ensemble's **0.567** — NLI
   entailment demands the claim's terms appear in the premise. The ensemble wins
   overall *because* it adds refutation, not because it grounds paraphrase better.
3. **H3 and H4 are the same failure.** The NLI OOD-contradiction artifact (high
   contradiction on unrelated pairs) makes the ensemble refute gold-abstain items
   (false-refute 0.333). That single behavior fails H4's safety leg and destroys
   abstain-precision (H3). It survived selection at the most conservative
   refute_tau=0.9 → **threshold tuning cannot fix it.** A relevance/topicality gate
   before the contradiction check is the structural fix.
4. **The H1 gate is mis-specified against a degenerate floor.** The lexical floor
   reaches high precision by abstaining on ~everything (supported-recall 0.143,
   abstain-recall 1.0). "Beat this on precision by ≥0.10" penalizes any backend
   that actually makes predictions. The ensemble is unambiguously better (recall,
   refutation, balance, CI-clean) yet "fails H1." The deployability predicate needs
   a frame that credits a useful verifier — macro-F1-vs-floor or
   recall-at-fixed-precision — not precision-vs-an-abstaining-baseline.

## Relationship to prior findings

- **Extends F-055** (EXP-075, MiniCheck safe-but-underpowered). F-055 recommended a
  stronger backend; F-056 measures it. Result: the stronger backend fixes the
  *recall/refutation* half of F-055's problem and holds safety, but surfaces two
  new blockers (NLI OOD-contradiction; the H1 frame) that F-055's single-backend
  view could not see.
- Both remain `raw`; both gate the ADR-066 V1 row, which stays un-numbered for
  deployment.

## Evidence links

- **Pre-reg:** `docs/exp/EXP-075c-...md` (`ceee197`).
- **Run of record:** `analysis/exp-075c/metrics.json` (full test metrics + gates +
  selected config); MLflow experiment `EXP-075c` (H1–H4 tags, selected_agg,
  tier=L1-local). Driver `scripts/exp075c_stronger_backend.py`.
- **Gold set:** `evals/document-grounding-gold-v0.2/` (`gold_sha256 a4bd368e…`),
  builder `scripts/gold_document_grounding_v0_2.py`.
- **Backend:** `scripts/document_grounding_backends.py::EnsembleNLIBackend`.
- **Prior:** F-055, EXP-075/EXP-075b (`analysis/exp-075/`).

## Limitations & honest framing

- **`trust_level: raw`.** Single run; reproducible from frozen v0.2 + committed
  drivers. A CONFIRMED-class claim needs an independent re-run + a second labeller.
- **Small held-out test (n=90) from one labeller, lab-doc-sourced.** The floor's
  degenerate-precision behavior is partly a property of the abstain-heavy gold
  balance; a differently-balanced set could move the H1 precision comparison.
- **Selection on dev (n=61) is thin** — the dev macro-F1 surface is noisy at that
  size; the chosen (max, 0.25, 0.9) is the dev optimum but its test generalization
  has wide CIs (e.g. abstain-precision CI [0.24, 0.55]).
- **The NLI OOD-contradiction diagnosis is inferred** from false-refute-on-abstain
  = 0.333 + the backend smoke; not yet isolated by an ablation (a relevance-gated
  re-run would confirm it).
- **No scoreboard deployable row claimed** — this blocks a V1 deployable claim on
  current backends and flags a gate-design fix; it does not certify one.

## Recommendations

1. **Add a relevance/topicality gate before the contradiction check** (e.g. require
   a minimum grounding/entailment or lexical-overlap signal before a `refuted`
   verdict is allowed). This is the structural fix for H3 + H4-false-refute and is
   the single highest-value next step. Pre-register as EXP-075d.
2. **Re-frame the H1 deployability leg** (propose to ADR-009): replace
   "beats floor on precision AND recall by ≥0.10" with **macro-F1 vs floor** (or
   recall at a fixed precision floor), so a degenerate abstain-everything baseline
   cannot block a genuinely better verifier. F-056 is the concrete motivating case.
3. **Ensemble + relevance gate is the leading V1 backend candidate;** keep
   Bespoke-MiniCheck-7B as the alternative for pure-paraphrase grounding (where NLI
   is structurally weaker than a purpose-built checker).
4. **Grow the held-out test** (n≥150) and add a second labeller before any V1
   deployable claim.

## Followups (none committed yet)

- EXP-075d: relevance-gated ensemble (fixes H3/H4) — proposed.
- ADR-009 amendment: re-frame the V1/document-grounding deployability leg — proposed.
- Gold-v0.3: larger held-out test + second labeller — proposed.

## Source artifacts

- `analysis/exp-075c/` (metrics.json, run.log, ExpRun trace/checkpoint).
- MLflow experiment `EXP-075c`.
- `evals/document-grounding-gold-v0.2/`.

## Promotion history
- 2026-07-18: raw -> validity_passed (by Matt Rachlin)
