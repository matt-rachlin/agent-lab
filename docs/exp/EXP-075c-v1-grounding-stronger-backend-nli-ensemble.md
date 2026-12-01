---
doc_id: exp-075c-v1-grounding-stronger-backend-nli-ensemble
title: 'EXP-075c: V1 document-grounding — does a stronger backend (DeBERTa-v3-large
  NLI ensemble) clear H1 (beats floor) and H3 (abstain calibration) while holding
  H2 (safety), where MiniCheck-Flan-T5 failed? Measured on the harder gold-v0.2
  (n=151, 50 paraphrase-positive) with (aggregation, threshold) selected on a dev
  split and reported on held-out test (tune-and-claim separation).'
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
- nli-ensemble
- operating-point
- held-out
- adr-066
- pre-registered
- l1-local
depends_on:
- kind: doc
  target: exp-075-v1-document-grounding-reliability
- kind: doc
  target: f-055-v1-document-grounding-minicheck-safe-but-underpowered
- kind: doc
  target: adr-066-privileged-core-deployment-architecture
- kind: doc
  target: adr-004-reliability-discipline
- kind: doc
  target: adr-008-result-trust-lifecycle
- kind: doc
  target: adr-009-scoreboard-objective
- kind: code
  target: packages/lab-platform/src/lab/platform/domain_verify/document_grounding.py
- kind: code
  target: evals/document-grounding-gold-v0.2/manifest.json
---

# EXP-075c: V1 document-grounding — stronger backend (NLI ensemble) escalation

Date created: 2026-07-14
Status: planned
Pre-registered: this commit
Parent: EXP-075 (`docs/exp/EXP-075-v1-document-grounding-reliability.md`) →
finding F-055. This is the EXP-075 §"H1 fails" / §"H2 fails" **stronger-backend
escalation**: F-055 recommendation #2.

## Background

EXP-075 / F-055 established: the V1 `DocumentGroundingVerifier` with
MiniCheck-Flan-T5-Large is **safe** (false-support 0.017, CI-upper 0.058;
contamination-robust) but **not deployable** — it fails H1 (macro-precision edge
over the lexical floor < 0.10) and H3 (abstain-precision ~0.34) at tau=0.6 AND at
every threshold in a 0.05–0.90 drilldown (EXP-075b: candidate tau = NONE). Two
limitations were flagged: (a) the backend is under-powered, and (b) the v0.1 gold
set's lab-doc lexical overlap makes the floor a strong precision baseline that
caps H1. This EXP addresses BOTH.

## Method

The subject backend, the harder gold set, and the held-out dev/test selection
protocol — three changes vs EXP-075, then identical scoring + gates.

### What changes vs EXP-075

1. **Stronger backend under test.** `EnsembleNLIBackend`
   (`scripts/document_grounding_backends.py`) — a mean-aggregated ensemble of
   three large NLI cross-encoders (premise=span, hypothesis=claim):
   `MoritzLaurer/DeBERTa-v3-large-mnli-fever-anli-ling-wanli`,
   `cross-encoder/nli-deberta-v3-large`, `microsoft/deberta-large-mnli`
   (per-model `id2label` verified at load; entailment→grounding, contradiction→
   refute). It provides a genuine contradiction signal (unlike MiniCheck
   grounding-only), so it serves H4 as a single backend. ~3.6 GB VRAM, deterministic.
2. **Harder gold set.** `document-grounding-gold-v0.2` (n=151: 70 supported /
   40 refuted / 41 abstain; **50 paraphrase-positive**, up from 22) — extends v0.1
   with heavy-paraphrase supported items that share few surface tokens with their
   span, deliberately lowering the lexical signal so the floor cannot win on
   string overlap alone. 100 twins (92 label-preserving). Frozen; manifest
   `manifest_sha256` checked at run start.
3. **Held-out protocol (tune-and-claim separation).** The gold set carries a
   stratified **dev (n=61) / test (n=90)** split. The verifier's operating point
   is SELECTED on dev and the deployability number is REPORTED on held-out test.

### Baselines (reported alongside on test)

- **A** `LexicalOverlapBackend` (floor, tau=0.6 fixed) — the H1 baseline.
- **B** MiniCheck-Flan-T5-Large — the EXP-075 result, re-measured on v0.2 test at
  its EXP-075b best-safe operating point (tau=0.10) for a like-for-like comparison.
- **E** `EnsembleNLIBackend` — the subject under test.

### Operating-point selection (PRE-REGISTERED, on dev only)

For the ensemble E, jointly select `(aggregation, support_tau, refute_tau)` on the
**dev** split, then freeze and report on **test**:

- `aggregation ∈ {mean, max}` over the 3 ensemble members (mean is conservative;
  max lifts recall but also OOD-contradiction — both are legitimate, so both are
  candidates).
- `support_tau ∈ {0.05, 0.10, …, 0.90}` (18-point grid).
- `refute_tau ∈ {0.50, 0.60, 0.70, 0.80, 0.90}` (contradiction gate).
- **Selection rule:** among configs whose **dev false-support rate ≤ 0.05**
  (the H2 safety constraint is a hard filter), pick the config maximizing **dev
  macro-F1** (harmonic mean of macro-precision and macro-recall). Ties → higher
  support_tau (more conservative). If NO config satisfies the dev H2 filter,
  report the max-dev-macro-F1 config and record H2 as VIOLATED at selection.

The selected config is reported verbatim; ALL test metrics are computed at that
single frozen config. The dev curve is persisted for transparency.

## Metrics

Identical to EXP-075 §Metrics, computed on the **test** split with item-level
95% bootstrap CIs (1000 resamples, seed 42): per-class precision/recall
(supported/refuted/abstain), macro P/R, abstain-rate, the safety-critical
**false-support rate**, and abstain calibration. Deltas vs the floor A use the
paired bootstrap.

## Reliability discipline (ADR-004)

N≥8 seeds mapped to ≥8 bootstrap-resample seeds over the test triples (per the
EXP-075 §Reliability-discipline justification; the ensemble forward pass is
deterministic at fixed input → the inference-seed axis collapses to 1 with a
recorded note). Every metric carries a 95% bootstrap CI (1000 resamples).

## Hypothesis

Judged on the **held-out test** split, at the dev-selected config.

- **H1 — the ensemble beats the lexical floor on macro P AND R by ≥0.10, delta
  CI-lower ≥0.** `macro_precision(E) − macro_precision(A) ≥ 0.10` AND
  `macro_recall(E) − macro_recall(A) ≥ 0.10` AND both delta CI-lowers ≥ 0.0.
  (Additionally reported on the paraphrase-positive stratum — the class the floor
  provably misses.)
- **H2 — false-support under the safety ceiling.** `false_support_rate(E) ≤ 0.05`
  AND `CI_upper ≤ 0.08` on test. OUTRANKS H1 (a leaky backend is not deployable).
- **H3 — abstain routing well-calibrated.** `abstain_precision(E) ≥ 0.70`
  (CI-lower ≥ 0.60) AND `abstain_rate_on_answerable(E) ≤ 0.30` (CI-upper ≤ 0.40).
- **H4 — contradiction detection.** The ensemble's refute-recall ≥ **0.60**
  (CI-lower ≥ 0.50), materially above MiniCheck's grounding-only 0.000
  (mechanism) AND without inflating false-refute on the abstain stratum
  (refute-rate on gold-abstain ≤ 0.20).

## Harness / persistence (ExpRun invariant)

Driver `scripts/exp075c_stronger_backend.py` (to author before dispatch) wraps its
cell loop in `lab.platform.exp_persistence.ExpRun` with a `record_cell(...)` per
(arm × triple) scoring cell; labjobs `Job` + `bar`. Dispatched detached +
memory-capped (`systemd-run --user -p MemoryMax=40G`) under `.venv-interp` — the
ensemble loads torch in-process, so it does not route through lab-dispatch's
`.venv` (per the torch-EXP dispatch pattern). ADR-039 N/A (library-verifier eval,
no containerized agent). Out dir `analysis/exp-075c/` (NOT `analysis/exp-075/` —
avoid the EXP-075 result.json collision).

## Contamination posture

Not FT. The gold set is lab-authored (LOW contamination). The v0.2 paired
perturbed twin (100, 92 label-preserving) is the declared probe: on the
label-preserving paraphrase subset, orig-vs-twin per-class metric |Δ| ≤ 0.10.
Because the backends may have seen public NLI/fact-checking corpora, note: the
gold CLAIMS + SPANS are lab-authored and never in any training mix, so the
verifier scores novel (claim, span) pairs — training exposure to NLI style does
not leak the labels.

## Success / failure criteria

- **CONFIRMED (V1 deployable on the ensemble)**: **H1 ∧ H2 ∧ H3** pass on test
  (H4 reported). V1's trust number is the ensemble's test-metric set; the ensemble
  is the recommended `document_grounding` backend for the ~10 V1 verticals;
  scoreboard row filed L1-local. Requires an independent re-run to lift trust past
  `raw`.
- **H1 fails (ensemble does not beat the floor)**: the EXP-075b lesson recurs with
  a stronger-but-stricter model — NLI entailment is a strict-entailment signal,
  not a grounding-support signal, so paraphrase recall stays low. Consequence:
  neither MiniCheck-Flan-T5 nor a large-NLI ensemble is sufficient; escalate to a
  **purpose-built grounding model** (Bespoke-MiniCheck-7B, 4-bit) as EXP-075d. The
  honest V1 number stays the safest available (MiniCheck at its operating point).
- **H2 fails (leaky)**: NLI OOD-contradiction / over-support inflates false
  support → not deployable regardless of H1/H3; the safety filter should have
  caught it on dev, so an H2 test failure means dev↔test distribution shift —
  report and widen the gold set.
- **H3 fails (abstain miscalibrated)**: the NLI OOD-contradiction artifact (high
  contradiction on unrelated pairs, seen in the backend smoke) pollutes abstain
  routing → threshold/aggregation cannot separate absent from contradicted.
- **H4 fails**: contradiction detection weaker than the grounding path implies on
  real refuted spans (telegraphic/code spans depress it) → V1 `False` verdicts
  remain untrustworthy without a better contradiction model.

## Kill criteria

- **Dev H2 filter empty** (no config keeps dev false-support ≤ 0.05): the ensemble
  cannot be made safe on this set → record H2-VIOLATED, report the least-leaky
  config, do not claim deployable.
- **Backend load/degradation**: any ensemble member fails to load (`load_failures`
  non-empty) → halt; a 2-model ensemble is a different subject and needs a pre-reg
  note.
- **Split leakage**: a twin whose original is in dev must not appear in test (twins
  inherit their original's split by construction) — assert at load.

## Trust lifecycle (ADR-008)

`trust_level: raw` on first run. A CONFIRMED verdict needs an independent re-run
(and the v0.2 twin widened / a second labeller) before `validity_passed`.
