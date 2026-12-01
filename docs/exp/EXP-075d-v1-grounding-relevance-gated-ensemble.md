---
doc_id: exp-075d-v1-grounding-relevance-gated-ensemble
title: 'EXP-075d: V1 document-grounding — a lexical relevance gate on the NLI-ensemble
  refute path. EXP-075c/F-056 showed the ensemble is safe + capable but over-refutes
  off-topic gold-abstain items (false-refute 0.333, NLI OOD-contradiction) which
  fails H3 (abstain calibration) and H4. Fix: block the refuted verdict unless a
  lexical relevance signal confirms the span is on-topic with the claim. Same
  gold-v0.2 dev/test; (agg, support_tau, refute_tau, relevance_tau) selected on dev,
  reported on held-out test. Primary targets H3+H4 while holding H2 and refute-recall.'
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
- relevance-gate
- nli-ensemble
- held-out
- adr-066
- pre-registered
- l1-local
depends_on:
- kind: doc
  target: exp-075c-v1-grounding-stronger-backend-nli-ensemble
- kind: doc
  target: f-056-v1-grounding-nli-ensemble-capable-but-gate-blocked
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

# EXP-075d: V1 document-grounding — relevance-gated NLI ensemble

Date created: 2026-07-14
Status: planned
Pre-registered: this commit
Parent: EXP-075c → F-056 (`docs/findings/F-056-...md`). This is F-056
recommendation #1 (the highest-value fix): add a relevance gate before the
contradiction check.

## Background

EXP-075c / F-056 established: the DeBERTa-v3-large NLI ensemble is **safe**
(held-out false-support 0.021) and **the most capable** V1 backend (macro-recall
0.675, the only backend that refutes at all — refute-recall 0.875), but it
**over-refutes off-topic gold-abstain items** (false-refute-on-abstain **0.333**)
because NLI pushes topically-disjoint (premise, hypothesis) pairs toward
"contradiction" (an out-of-distribution artifact). That single behavior fails
**H4** (safety leg) and destroys **H3** (abstain-precision 0.395). It persisted at
the most conservative refute_tau=0.9 → it is **not fixable by thresholding**.

## Method

One change vs EXP-075c: a **relevance gate on the refute path**. Everything else
(gold-v0.2, dev/test split, backends, metrics, bootstrap) is identical, so the
result isolates the gate's effect.

### The relevance gate

A `refuted` verdict is emitted only when the cited span is actually **on-topic**
with the claim, measured by a **lexical content-token relevance** signal
`R(claim, span)` (reusing `lab.platform.domain_verify.document_grounding`'s
content-token tokenizer): the symmetric content-token containment
`max(|C∩S|/|C|, |C∩S|/|S|)` over spans (max-over-spans). The gated decision rule:

```
g = ensemble grounding (entailment) signal   (max over spans)
c = ensemble contradiction signal            (max over spans)
R = lexical relevance signal                 (max over spans)
if   g >= support_tau:                 supported
elif c >= refute_tau and R >= relevance_tau: refuted
else:                                  abstain          # off-topic -> abstain, not refute
```

Rationale: gold-refuted items (negation / entity-swap / numeric) echo the span's
subject → high R; the OOD false-refute cases are topically-disjoint → low R →
forced to abstain. The **support path is unchanged** (entailment already implies
topicality), so H1/H2 support behavior is untouched; the gate only cleans the
refute path. This is deterministic and adds no model.

### Selection (PRE-REGISTERED, on dev only)

Select `(aggregation ∈ {mean,max}, support_tau ∈ {0.05..0.90}, refute_tau ∈
{0.50..0.90}, relevance_tau ∈ {0.0, 0.1, 0.2, 0.3, 0.4, 0.5})` jointly on **dev**
by max dev macro-F1 under the hard filter **dev false-support ≤ 0.05**; ties →
higher support_tau, then higher relevance_tau. `relevance_tau=0.0` reduces to the
ungated EXP-075c rule, so the gate can only help selection, never hurt it. Report
all metrics at the frozen config on **held-out test**.

### Baselines (on test)

- floor (A, tau=0.6), MiniCheck (B, tau=0.10) — as EXP-075c, for continuity.
- **ungated ensemble (E0)** — the EXP-075c config, re-reported on the same test
  split, so the gate's delta is explicit.
- **relevance-gated ensemble (E)** — the subject under test.

## Metrics

Identical to EXP-075c (per-class precision/recall, macro P/R, abstain-rate,
false-support, abstain calibration, refute-recall, false-refute-on-abstain), on
**test**, item-level 95% bootstrap CIs (1000 resamples, seed 42). Additionally,
the **re-framed H1'** (F-056 rec #2): macro-F1(E) vs macro-F1(floor) — reported so
the finding can speak to the deployability-frame question, without replacing the
pre-registered H1.

## Reliability discipline (ADR-004)

N≥8 seeds mapped to ≥8 bootstrap resamples over test triples (backends
deterministic at fixed input; inference-seed axis collapses to 1, recorded).

## Hypothesis (judged on held-out test at the dev-selected config)

- **H4' (PRIMARY — the fix).** The gate suppresses OOD false-refute while keeping
  real refutation: `false_refute_on_abstain(E) ≤ 0.20` (was 0.333 ungated) AND
  `refute_recall(E) ≥ 0.60` (CI-lower ≥ 0.50). This is the load-bearing target.
- **H3' (PRIMARY — the fix).** Abstain routing recovers:
  `abstain_precision(E) ≥ 0.70` (CI-lower ≥ 0.60) AND
  `abstain_rate_on_answerable(E) ≤ 0.30` (CI-upper ≤ 0.40).
- **H2 (HOLD).** `false_support_rate(E) ≤ 0.05` AND CI-upper ≤ 0.08.
- **H1 (original, continuity) + H1' (re-framed).** H1: macro-P AND macro-R beat
  the floor by ≥0.10 (expected to still fail on precision per F-056). H1':
  `macro_F1(E) − macro_F1(floor) ≥ 0.10` with delta CI-lower ≥ 0 — the F-056
  proposed frame under which a genuinely-better verifier can pass.

## Harness / persistence (ExpRun invariant)

Driver `scripts/exp075d_relevance_gated.py` (extends the EXP-075c driver): ExpRun
+ labjobs; dispatched detached + mem-capped (`systemd-run --user -p
MemoryMax=40G`) under `.venv-interp`. Out dir `analysis/exp-075d/`. ADR-039 N/A.

## Contamination posture

Same gold-v0.2 twin probe (label-preserving paraphrase, |Δ| ≤ 0.10 on the test
subset). Lab-authored, LOW contamination. The relevance gate is deterministic
lexical code — no new training-exposed component.

## Success / failure criteria

- **CONFIRMED (relevance gate fixes the ensemble)**: **H4' ∧ H3' ∧ H2** pass on
  test AND refute-recall stays ≥ 0.60. Consequence: the relevance-gated ensemble
  is the recommended V1 backend; V1's trust number is its test-metric set (still
  `raw`, needs an independent re-run). If **H1'** also passes, the deployability
  case is complete under the re-framed gate and motivates the ADR-009 amendment.
- **H4' passes but H3' fails**: the gate fixed refute-safety but abstain is still
  polluted by the support/abstain boundary (a support-threshold problem, not a
  refute one) → tune support_tau or add a support-side abstain signal.
- **H4' fails (gate does not restore refute-safety without killing recall)**: the
  lexical relevance signal is too coarse (real refutes share too few surface
  tokens, or OOD pairs share too many) → escalate to a semantic relevance signal
  (embedding cosine) as EXP-075e; report the lexical gate's best trade-off.
- **H2 fails**: unexpected (the gate does not touch the support path); would
  indicate dev↔test shift on the support side → widen the gold set.

## Kill criteria

- Ensemble member load failure (`load_failures` non-empty) → halt.
- `relevance_tau=0.0` selected (gate inert) with unchanged false-refute → the gate
  provides no dev signal; report as a null gate result, do not claim a fix.

## Trust lifecycle (ADR-008)

`trust_level: raw` on first run; a CONFIRMED verdict needs an independent re-run +
a widened held-out test.
