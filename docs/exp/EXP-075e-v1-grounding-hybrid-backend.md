---
doc_id: exp-075e-v1-grounding-hybrid-backend
title: 'EXP-075e: V1 document-grounding — hybrid backend combining MiniCheck grounding
  (support path; best paraphrase-recall) + NLI-ensemble contradiction (refute path;
  the only working refutation) + the lexical relevance gate. The composition the
  F-055→F-057 arc converged toward: each arm supplied one working piece; none alone
  was deployable. Targets H3 + H4'' + H2 + H1'' together on gold-v0.2, config
  selected on dev, reported on held-out test.'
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
- privileged-core
- domain-verify
- document-grounding
- verifier-reliability
- hybrid-backend
- relevance-gate
- held-out
- adr-066
- pre-registered
- l1-local
depends_on:
- kind: doc
  target: exp-075d-v1-grounding-relevance-gated-ensemble
- kind: doc
  target: f-057-v1-grounding-relevance-gate-partial-reframe-validated
- kind: doc
  target: f-056-v1-grounding-nli-ensemble-capable-but-gate-blocked
- kind: doc
  target: f-055-v1-document-grounding-minicheck-safe-but-underpowered
- kind: doc
  target: adr-066-privileged-core-deployment-architecture
- kind: doc
  target: adr-009-scoreboard-objective
- kind: doc
  target: adr-004-reliability-discipline
- kind: doc
  target: adr-008-result-trust-lifecycle
- kind: code
  target: evals/document-grounding-gold-v0.2/manifest.json
---

# EXP-075e: V1 document-grounding — hybrid backend

Date created: 2026-07-14
Status: planned
Pre-registered: this commit
Parent: EXP-075d → F-057 (recommendation #1). The synthesis of the whole arc.

## Background

The F-055→F-057 arc isolated three working pieces, none deployable alone:

- **MiniCheck-Flan-T5** (EXP-075/F-055): best **grounding/support** — supported-recall
  0.714, paraphrase-recall 0.667, false-support 0.000. But grounding-only: cannot
  refute (refute-recall 0.000).
- **NLI ensemble** (EXP-075c/F-056): the only working **refutation** (refute-recall
  0.79–0.88). But NLI entailment is too strict for paraphrase support (supported-recall
  0.524), and it over-refutes off-topic items (OOD contradiction).
- **Lexical relevance gate** (EXP-075d/F-057): suppresses OOD false-refute
  (0.333→0.25). But it cannot fix the support-side paraphrase-miss that dominated H3.

F-057's diagnosis: the residual H3 failure is a **support-path** deficit (the NLI
ensemble abstains on ~48% of gold-supported items). MiniCheck does not have that
deficit. This EXP composes the pieces.

## Method

**One backend built from three signals, no new model, no new dataset** (gold-v0.2).

### Hybrid decision rule

```
g = MiniCheck-Flan-T5 grounding score        (max over spans)   # SUPPORT path (best paraphrase)
c = NLI-ensemble contradiction               (max over spans)   # REFUTE path (only working refutation)
R = lexical content-token relevance          (max over spans)   # topicality gate
if   g >= support_tau:                        supported
elif c >= refute_tau and R >= relevance_tau:  refuted
else:                                         abstain
```

The support decision comes entirely from MiniCheck (which reads paraphrase), the
refute decision from the relevance-gated NLI ensemble contradiction. Both backends
already exist (`make_grounding_backend`, `make_ensemble_backend`); this EXP only
combines their signals in the driver.

### Selection (PRE-REGISTERED, on dev only)

Select `(contra_agg ∈ {mean,max}, support_tau ∈ {0.05..0.90}, refute_tau ∈
{0.50..0.90}, relevance_tau ∈ {0.0..0.5})` on **dev** by max dev macro-F1 under the
hard dev-false-support ≤ 0.05 filter; ties → higher support_tau, then higher
relevance_tau. Report all metrics at the frozen config on **held-out test**.

### Baselines on test (for the arc comparison)

floor (A), MiniCheck-only (B), gated NLI ensemble (E, the EXP-075d config re-reported),
and the **hybrid (H)** — the subject under test.

## Metrics

Identical to EXP-075d, on **test**, item-level 95% bootstrap CIs (1000, seed 42):
per-class P/R, macro P/R, false-support, abstain calibration, refute-recall,
false-refute-on-abstain, and macro-F1 (for H1'').

## Reliability discipline (ADR-004)

N≥8 seeds → ≥8 bootstrap resamples over test triples (backends deterministic;
inference-seed axis collapses to 1, recorded).

## Hypothesis (held-out test, dev-selected config)

- **H2 (HOLD).** false-support(H) ≤ 0.05, CI-upper ≤ 0.08. (MiniCheck grounding is
  0.000-false-support; expected easily held.)
- **H3 (PRIMARY — the support-path fix).** abstain-precision(H) ≥ 0.70 (CI-lower ≥
  0.60) AND abstain-on-answerable(H) ≤ 0.30 (CI-upper ≤ 0.40). Prediction:
  MiniCheck's higher supported-recall drains the support-side abstains that sank
  H3 for the pure ensemble.
- **H4'' (PRIMARY — the refute fix).** false-refute-on-abstain(H) ≤ 0.20 AND
  refute-recall(H) ≥ 0.60 (CI-lower ≥ 0.50). Prediction: MiniCheck grounding claims
  more of the borderline items as supported before the refute path sees them,
  further reducing false-refute below the ensemble-alone 0.25.
- **H1 (original, continuity)** + **H1'' (re-framed).** H1: beats floor on macro-P
  AND macro-R by ≥0.10 (expected still fail on precision). H1'': macro-F1(H) −
  macro-F1(floor) ≥ 0.10, delta CI-lower ≥ 0 (expected pass, per F-057's H1' 0.176).

## Harness / persistence (ExpRun invariant)

Driver `scripts/exp075e_hybrid.py` (extends the EXP-075d driver): ExpRun + labjobs;
dispatched detached + mem-capped (`systemd-run --user -p MemoryMax=40G`) under
`.venv-interp`. Loads MiniCheck (~1.5 GB) + the NLI ensemble (~3.6 GB) resident,
well under 12 GB. Out dir `analysis/exp-075e/`. ADR-039 N/A.

## Contamination posture

Same gold-v0.2 twin probe (label-preserving paraphrase, |Δ| ≤ 0.10 on test).
Lab-authored, LOW contamination. The hybrid adds no training-exposed component
beyond the two already-measured backends.

## Success / failure criteria

- **CONFIRMED (hybrid is the deployable V1 backend)**: **H2 ∧ H3 ∧ H4'' ∧ H1''**
  pass on test with refute-recall ≥ 0.60. Consequence: the hybrid is the recommended
  V1 `document_grounding` backend; V1's trust number is its test-metric set (still
  `raw` — needs an independent re-run + widened test before `validity_passed`);
  promote the composition into a first-class backend class; the ADR-009 macro-F1
  re-frame is adopted for the deployability leg.
- **H3 passes but H4'' fails**: refute safety still leaks despite the hybrid →
  semantic relevance signal (EXP-075f) or a stricter refute_tau on the ensemble.
- **H3 fails**: MiniCheck's supported-recall did not drain the abstain pool as
  predicted (the support-side abstains are elsewhere) → per-stratum abstain
  drilldown; the support ceiling may need Bespoke-MiniCheck-7B.
- **H2 fails**: unexpected given MiniCheck's 0.000 false-support → dev↔test shift;
  widen the gold set.

## Kill criteria

- Either backend fails to load (`load_failures` / import error) → halt.
- Selected config collapses to a degenerate all-abstain or all-support point on dev
  (dev macro-F1 driven by one class) → inspect before trusting test.

## Trust lifecycle (ADR-008)

`trust_level: raw` on first run; a CONFIRMED verdict needs an independent re-run +
a widened held-out test (n≥150) and ideally a second labeller.
