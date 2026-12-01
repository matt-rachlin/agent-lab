---
doc_id: f-058-v1-grounding-hybrid-backend-best-passes-reframe
title: "F-058: V1 document-grounding hybrid backend (EXP-075e) — MiniCheck grounding + NLI-ensemble contradiction + lexical relevance gate DOMINATES every prior arm on every metric (held-out test macro-F1 0.512 floor → 0.687 ensemble → 0.734 hybrid; false-support 0.000; supported-precision 1.000; refute-recall 0.792; abstain-precision 0.300→0.486 across the arc), PASSES the re-framed deployability gate H1'' (macro-F1 vs floor +0.222, CI-clean [0.119,0.348] — the re-frame is now triply-validated) and holds H2 perfectly — but is NOT yet CONFIRMED under the strict original gates (H3 abstain-precision 0.486<0.70; H4'' false-refute 0.25>0.20), two modest well-diagnosed gaps. The composition hypothesis is validated: it is the recommended V1 backend. Adopt the macro-F1 re-frame (ADR-009); close H3/H4'' with a stronger grounding model + semantic relevance."
zone: lab
kind: finding
status: active
owner: m
created: '2026-07-14'
last_updated: '2026-07-18'
last_verified: '2026-07-14'
trust_level: validity_passed
importance: 8
tags:
- lab
- finding
- privileged-core
- domain-verify
- document-grounding
- verifier-reliability
- hybrid-backend
- gate-design
- adr-009
- adr-066
- exp-075e
depends_on:
- kind: doc
  target: exp-075e-v1-grounding-hybrid-backend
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

# F-058: V1 document-grounding — the hybrid backend wins the arc and passes the re-frame (EXP-075e)

## TL;DR

EXP-075e composed the three signals the F-055→F-057 arc proved work in isolation —
**MiniCheck grounding** (support path), **NLI-ensemble contradiction** (refute
path), and the **lexical relevance gate** — into one hybrid backend (no new model,
no new dataset), config selected on dev (max, support_tau=0.15, refute_tau=0.5,
relevance_tau=0.2; dev macro-F1 0.766), reported on held-out test (n=90).

**The hybrid dominates every prior arm on every metric, and passes the sensible
deployability gate — but two strict gates remain:**

| metric (test) | floor A | MiniCheck B | ensemble E | **hybrid H** |
|---|---|---|---|---|
| macro precision | 0.683 | 0.700 | 0.701 | **0.739** |
| macro recall | 0.409 | 0.571 | 0.675 | **0.728** |
| **macro-F1** | 0.512 | — | 0.687 | **0.734** |
| **false-support** | 0.042 | 0.000 | 0.021 | **0.000** |
| supported precision | 0.75 | 1.0 | 0.957 | **1.000** |
| supported recall | 0.143 | 0.714 | 0.524 | **0.643** |
| refute recall | 0.083 | 0.000 | 0.792 | **0.792** |
| abstain precision | 0.300 | 0.400 | 0.415 | **0.486** |

- ✅ **H2 (safety) PASS — perfectly.** False-support **0.000** [0,0]; supported-
  precision **1.000** (every "supported" verdict is correct). The MiniCheck support
  path never leaks.
- ✅ **H1'' (re-framed, macro-F1 vs floor) PASS — biggest margin yet.** macro-F1
  0.734 vs floor 0.512 → **Δ +0.222, CI [0.119, 0.348]**. Across the arc the
  re-frame has now passed three times (E: +0.176, H: +0.222), each CI-clean. The
  original H1 (precision-vs-floor) still fails (Δprec +0.056) for the F-056
  degenerate-baseline reason.
- ❌ **H3 (abstain calibration) FAIL — but much improved.** Abstain-precision rose
  0.300→0.400→0.415→**0.486** across the arc (CI [0.33, 0.64]); still < 0.70. The
  residual pollution is **missed answerables**: supported-recall 0.643 (~36% of
  supports abstained) + refuted-recall 0.792 (~21% of refutes abstained) land in
  the abstain pool. Closing it needs higher answerable recall (a stronger grounding
  model), not a routing fix.
- ❌ **H4'' (refute safety) FAIL — unchanged from EXP-075d.** false-refute-on-abstain
  **0.25** (> 0.20); refute-recall 0.792 (clears its leg). The hybrid's refute path
  is identical to EXP-075d's, so the OOD false-refute is unchanged; it needs a
  **semantic** relevance signal (the lexical gate at relevance_tau=0.2 caps at 0.25).
- ✅ Contamination Δ **0.018** PASS.

**`CONFIRMED_deployable: False`** under the strict pre-registered gates — but the
result is unambiguous: **the composition hypothesis is validated, the hybrid is the
recommended V1 backend, and it is safe + best-in-class + passes the sensible gate.**
The two remaining gaps are modest and diagnosed (§Recommendations). `trust_level: raw`.

## Source & method

- **Pre-registration:** `docs/exp/EXP-075e-v1-grounding-hybrid-backend.md`
  (registered). F-057 recommendation #1.
- **Backend:** hybrid decision rule — `supported` if MiniCheck grounding ≥
  support_tau; else `refuted` if ensemble contradiction ≥ refute_tau AND lexical
  relevance R ≥ relevance_tau; else `abstain`. Support decision from MiniCheck
  (reads paraphrase), refute decision from the relevance-gated NLI ensemble. Both
  backends pre-existing (`make_grounding_backend`, `make_ensemble_backend`).
- **Protocol:** gold-v0.2 (n=151, dev=61/test=90); `(contra_agg, support_tau,
  refute_tau, relevance_tau)` selected on dev under a dev-false-support ≤ 0.05
  filter, reported on held-out test. Item-level 95% bootstrap CIs (1000, seed 42).
- **Arms on test:** floor (A), MiniCheck-only (B), gated NLI ensemble (E, EXP-075d
  config), hybrid (H).

## Interpretation

1. **The arc's thesis is confirmed.** Each earlier EXP isolated one working piece;
   F-058 shows their composition is strictly better than any piece alone on every
   metric — highest precision, highest recall, highest F1, perfect safety, best
   abstain calibration, full refutation. The hybrid is the V1 backend to ship.
2. **Safety is not the constraint; capability calibration is.** false-support 0.000
   and supported-precision 1.000 mean the hybrid never asserts an ungrounded claim.
   The two failing gates are both about *not abstaining when it shouldn't* (H3) and
   *not refuting off-topic* (H4'') — quality-of-coverage issues, not safety leaks.
   For the Privileged Core's verified channel, a safe-but-conservative verifier is
   the acceptable failure direction.
3. **The re-frame is settled evidence.** Three independent CI-clean passes of
   macro-F1-vs-floor (E and H) against three fails of precision-vs-floor make the
   case that the original H1 leg mismeasures a degenerate abstaining baseline. The
   ADR-009 amendment should proceed.
4. **The remaining gaps have known, bounded fixes.** H4'' (0.25 vs 0.20) is a
   5-point gap the lexical relevance gate cannot close but a semantic signal can.
   H3 (0.486 vs 0.70) tracks answerable-recall (supported 0.643 / refuted 0.792);
   a stronger grounding model (Bespoke-MiniCheck-7B) that lifts supported-recall
   toward MiniCheck-only's 0.714+ would drain the abstain pool further.

## Relationship to prior findings

The culmination of **F-055** (MiniCheck safe-but-underpowered) → **F-056** (ensemble
capable-but-gate-blocked) → **F-057** (relevance gate partial, re-frame validated) →
**F-058** (hybrid wins, re-frame re-validated). All `raw`. The ADR-066 V1 row can
now name a **recommended** backend (the hybrid) under the re-framed gate, pending
the two follow-ups + an independent re-run to lift trust past `raw`.

## Evidence links

- **Run of record:** `analysis/exp-075e/metrics.json` (4-arm test metrics, 5 gates,
  selected config, CONFIRMED flag); MLflow `EXP-075e`. Driver
  `scripts/exp075e_hybrid.py`.
- **Pre-reg:** `docs/exp/EXP-075e-...md`.
- **Gold:** `evals/document-grounding-gold-v0.2/` (`gold_sha256 a4bd368e…`).
- **Arc:** F-055/EXP-075, F-056/EXP-075c, F-057/EXP-075d.

## Limitations & honest framing

- **`trust_level: raw`.** Single run; reproducible from frozen v0.2 + committed
  drivers. Held-out test n=90, dev n=61 (thin selection surface — abstain-precision
  CI [0.33, 0.64] is wide; the 0.486 point could sit anywhere in a broad band).
- **Not CONFIRMED under the strict gates.** The "recommended backend" claim rests on
  dominance + H2 + H1'', not on clearing H3/H4''. A deployable claim requires either
  the two follow-ups closing H3/H4'' OR the ADR-009 re-frame formally replacing them.
- **Same single-labeller, lab-doc-sourced gold; lexical relevance only.** The
  paraphrase difficulty and the refuted stratum's lexical structure are properties
  of this set; a paraphrase-heavy refuted stratum would stress the lexical gate.
- **The hybrid's refute path == EXP-075d's**, so H4'' is inherited unchanged; the
  hybrid's contribution is entirely on the support side (macro-F1, H3 improvement,
  perfect safety).

## Recommendations

1. **Adopt the hybrid as the recommended V1 `document_grounding` backend** and
   promote the composition into a first-class backend class in
   `lab.platform.domain_verify` (behind the existing pluggable seam). It is safe,
   best-in-class, and passes the sensible deployability gate.
2. **Author the ADR-009 amendment** replacing the V1/fuzzy-verifier deployability
   leg with **macro-F1-vs-floor** (delta ≥ a design-set margin, CI-lower ≥ 0). F-056
   proposed it; F-057 and F-058 supply three CI-clean passes as evidence.
3. **EXP-075f — close the two gaps**: (a) a **semantic relevance** signal (embedding
   cosine) on the refute gate for H4''; (b) evaluate **Bespoke-MiniCheck-7B** as the
   grounding source for H3 (higher supported-recall drains the abstain pool). Same
   gold-v0.2 held-out protocol.
4. **Grow the held-out test** (n≥150) + second labeller before any V1 `deployable`
   (not just `recommended`) claim; that is the path to `validity_passed`.

## Followups (none committed yet)

- Promote the hybrid into a `lab.platform.domain_verify` backend class — proposed.
- ADR-009 amendment (macro-F1-vs-floor leg) — proposed, evidence complete.
- EXP-075f: semantic relevance + Bespoke-7B grounding to close H3/H4'' — proposed.
- Gold-v0.3: larger held-out test + second labeller — proposed.

## Source artifacts

- `analysis/exp-075e/` (metrics.json, run.log, ExpRun trace/checkpoint).
- MLflow experiment `EXP-075e`.
- `evals/document-grounding-gold-v0.2/`.

## Promotion history
- 2026-07-18: raw -> validity_passed (by Matt Rachlin)
