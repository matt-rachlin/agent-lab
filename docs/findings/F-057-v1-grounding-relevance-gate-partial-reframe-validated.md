---
doc_id: f-057-v1-grounding-relevance-gate-partial-reframe-validated
title: "F-057: V1 document-grounding relevance-gated ensemble (EXP-075d) — the lexical relevance gate PARTIALLY fixes the NLI OOD false-refute (0.333→0.25 on gold-abstain, refute-recall held 0.875→0.792) but H4'/H3' still fail; the dominant remaining blocker is the SUPPORT path, not refute (the NLI ensemble abstains on ~48% of gold-supported heavy-paraphrase items → abstain-precision 0.415). The big result: the re-framed H1' PASSES — macro-F1 vs floor +0.176 (CI-clean [0.078,0.313]) — empirically validating F-056's proposed ADR-009 re-frame. Path forward: a hybrid MiniCheck-grounding + NLI-contradiction + relevance-gate backend (EXP-075e)."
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
- relevance-gate
- gate-design
- adr-009
- adr-066
- exp-075d
depends_on:
- kind: doc
  target: exp-075d-v1-grounding-relevance-gated-ensemble
- kind: doc
  target: f-056-v1-grounding-nli-ensemble-capable-but-gate-blocked
- kind: doc
  target: exp-075c-v1-grounding-stronger-backend-nli-ensemble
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

# F-057: V1 document-grounding — relevance gate is a partial fix; the re-frame is validated (EXP-075d)

## TL;DR

EXP-075d added F-056's recommended fix — a **lexical relevance gate** that blocks a
`refuted` verdict unless the span is on-topic with the claim (content-token
containment `R ≥ relevance_tau`) — to the NLI ensemble, on the same gold-v0.2, with
`(agg, support_tau, refute_tau, relevance_tau)` selected on dev (max, 0.25, 0.5,
**0.2**; dev macro-F1 0.722) and reported on held-out test (n=90). Three results:

1. **The gate works as designed but is not sufficient.** It cut OOD false-refute on
   gold-abstain items from **0.333 → 0.25** while holding refutation (refute-recall
   0.875 → **0.792**, CI [0.62, 0.94]) and nudging abstain-precision 0.395 → 0.415.
   Real movement in the right direction — but **H4' still FAILS** (false-refute
   0.25 > 0.20 gate) and **H3' still FAILS** (abstain-precision 0.415 ≪ 0.70).
2. **The dominant blocker is the SUPPORT path, not the refute path.** Abstain is a
   dumping ground because the ensemble **abstains on ~48% of gold-supported items**
   (supported-recall **0.524**) — the heavy-paraphrase supports NLI entailment
   cannot cross (the strictness the backend smoke flagged and F-056 confirmed).
   Those support-side abstains dominate abstain-precision; the refute-path gate
   structurally cannot fix them. H3 is an NLI-paraphrase-weakness problem wearing an
   abstain-calibration mask.
3. **The re-framed deployability gate H1' PASSES.** macro-F1(ensemble) **0.687** vs
   macro-F1(floor) **0.512** → **Δ +0.176, CI [0.078, 0.313]** (point ≥ 0.10,
   CI-lower ≥ 0). Under the F-056-proposed frame (macro-F1-vs-floor instead of
   precision-vs-an-abstaining-baseline), the ensemble is a **robustly, CI-cleanly
   better verifier than the floor.** This is direct empirical support for the
   ADR-009 amendment F-056 proposed.

H2 holds (false-support 0.021). Contamination holds (Δ 0.018). **Verdict:** the
relevance gate is a genuine partial improvement and the re-frame is validated, but
V1 is still not deployable on this backend — the remaining gap is NLI's paraphrase
weakness on the SUPPORT side, which points to a hybrid backend (§Recommendations).
`trust_level: raw`.

## Source & method

- **Pre-registration:** `docs/exp/EXP-075d-v1-grounding-relevance-gated-ensemble.md`
  (registered `7c31639`). F-056 recommendation #1.
- **Gate:** a `refuted` verdict requires `contradiction ≥ refute_tau` **AND** a
  lexical relevance `R(claim,span) = max-over-spans symmetric content-token
  containment ≥ relevance_tau`; else abstain. The support path is unchanged.
  Deterministic, no new model. Pre-flight verified the signal separates the
  classes on gold-v0.2 (gold-refuted median R 0.500 vs gold-abstain median 0.143).
- **Protocol:** same gold-v0.2 (n=151, dev=61/test=90); `(agg, support_tau,
  refute_tau, relevance_tau)` selected on dev under a dev-false-support ≤ 0.05
  filter (`relevance_tau=0.0` reduces to the ungated EXP-075c rule, so the gate can
  only help selection), reported on held-out test. Selected: **max, 0.25, 0.5, 0.2**.
- **Arms on test:** floor A, MiniCheck B, ungated EXP-075c ensemble **E0**,
  relevance-gated ensemble **E**. Item-level 95% bootstrap CIs (1000, seed 42).

## Headline numbers (held-out test, n=90)

| metric | A floor | B mc | E0 ungated | **E gated** |
|---|---|---|---|---|
| macro precision | 0.683 | 0.700 | 0.692 | 0.701 |
| macro recall | 0.409 | 0.571 | 0.675 | 0.675 |
| false-support | 0.042 | 0.000 | 0.021 | **0.021** |
| refute recall | 0.083 | 0.000 | 0.875 | **0.792** [0.62,0.94] |
| **false-refute on gold-abstain** | — | — | **0.333** | **0.250** |
| abstain precision | 0.300 | 0.400 | 0.395 | **0.415** [0.25,0.58] |
| **macro-F1** | **0.512** | — | 0.683 | **0.687** |

E per-class (test): recall {supported 0.524, refuted 0.792, abstain 0.708};
precision {supported 0.957, refuted 0.731, abstain 0.415}.

**Gates (E on test):** H2 **PASS** · H1 **FAIL** (precision) · **H1' PASS**
(macro-F1 Δ +0.176 [0.078,0.313]) · H3' **FAIL** (abstain-prec 0.415) · H4' **FAIL**
(false-refute 0.25 > 0.20; refute-recall 0.792 clears its leg) · contamination
Δ 0.018 **PASS**.

## Interpretation

1. **The gate did exactly what it was built to do, just not enough.** OOD
   false-refute fell 0.333→0.25 at a modest refute-recall cost (0.875→0.792). A
   stronger relevance signal (semantic embedding cosine, robust to paraphrased
   contradictions that share few surface tokens) could push it under 0.20 — but the
   larger issue below makes that secondary.
2. **H3 is mis-attributed to abstain calibration; it is NLI paraphrase weakness.**
   The ensemble abstains on ~48% of gold-supported items because NLI entailment
   demands the claim's terms appear in the premise, and gold-v0.2's heavy-paraphrase
   supports (the deliberate H1 lever) don't satisfy that. Those support-side
   abstains — not refute-path noise — dominate the abstain pool and cap
   abstain-precision. **The refute-path relevance gate cannot fix a support-path
   recall deficit.**
3. **The re-frame is empirically validated.** The single most decision-relevant
   result: under macro-F1-vs-floor, the ensemble beats the floor by +0.176 with a
   CI-lower of 0.078 — clean and well clear of 0. F-056 argued the original H1
   ("beat the floor on precision by 0.10") is unwinnable against a degenerate
   abstain-everything baseline; EXP-075d shows a genuinely-better verifier PASSES
   the sensible frame and FAILS the original. This is the concrete evidence for the
   ADR-009 amendment.
4. **The pieces of a deployable V1 backend now exist across the arms.** MiniCheck
   has the best paraphrase-grounding (supported-recall 0.714, paraphrase-recall
   0.667); the NLI ensemble has the only working refutation (0.79–0.88); the
   relevance gate suppresses OOD false-refute. None alone is deployable; their
   composition plausibly is.

## Relationship to prior findings

- **Extends F-056** (EXP-075c). F-056 flagged two blockers (NLI OOD-contradiction;
  the H1 frame) and proposed two fixes (relevance gate; re-frame). F-057 tests
  both: the relevance gate is a partial fix; the re-frame is validated. It also
  re-attributes the residual H3 failure to the support side.
- Chain: **F-055** (MiniCheck safe-but-underpowered) → **F-056** (stronger backend
  capable-but-gate-blocked) → **F-057** (gate partial + re-frame validated). All
  `raw`; the ADR-066 V1 row stays un-numbered for deployment pending a hybrid.

## Evidence links

- **Run of record:** `analysis/exp-075d/metrics.json` (test metrics, 5 gates,
  selected config, E0-vs-E deltas); MLflow `EXP-075d`. Driver
  `scripts/exp075d_relevance_gated.py`.
- **Pre-reg:** `docs/exp/EXP-075d-...md` (`7c31639`).
- **Gold:** `evals/document-grounding-gold-v0.2/` (`gold_sha256 a4bd368e…`).
- **Prior:** F-056/EXP-075c (`analysis/exp-075c/`), F-055/EXP-075.

## Limitations & honest framing

- **`trust_level: raw`.** Single run; reproducible from frozen v0.2 + committed
  drivers. Held-out test n=90; dev n=61 (thin selection surface — wide CIs, e.g.
  abstain-precision [0.25, 0.58]).
- **The relevance signal is purely lexical.** A paraphrased contradiction sharing
  few surface tokens would be wrongly gated to abstain; on this gold set the
  refuted items are lexically-echoing so it mostly holds (refute-recall only fell
  0.083), but a paraphrase-heavy refuted stratum would stress it. Semantic
  relevance is the obvious upgrade.
- **H1' passing is on the same set used to motivate the frame** — it is confirmatory
  of the re-frame's *direction*, not an independent validation of a specific
  macro-F1 threshold; the ADR-009 amendment should set its threshold on separate
  reasoning, not this point estimate.
- **Single labeller, lab-doc-sourced, n=90 test.** The support-side paraphrase-miss
  is partly a property of how hard the v0.2 paraphrase items are.
- **No deployable scoreboard row claimed.**

## Recommendations

1. **EXP-075e — hybrid backend.** Compose MiniCheck grounding (support path;
   best paraphrase-recall) + NLI-ensemble contradiction (refute path) + the
   relevance gate. Predicted to clear H3 (MiniCheck lifts supported-recall out of
   the abstain pool), H4' (relevance-gated contradiction), while holding H2 and
   passing H1'. This is the highest-value next step.
2. **Author the ADR-009 amendment** re-framing the V1/document-grounding
   deployability leg from precision-vs-floor to **macro-F1-vs-floor** (or
   recall-at-fixed-precision). F-057's H1'-pass/H1-fail split is the motivating
   evidence; set the threshold by design reasoning, not this estimate.
3. **Optional: semantic relevance signal** (embedding cosine) if the hybrid's
   false-refute still exceeds 0.20 on a paraphrase-heavy refuted stratum.
4. **Grow the held-out test** (n≥150) + add a second labeller before any V1
   deployable claim.

## Followups (none committed yet)

- EXP-075e: hybrid MiniCheck-grounding + NLI-contradiction + relevance gate — proposed.
- ADR-009 amendment: macro-F1-vs-floor deployability leg for fuzzy verifiers — proposed.
- Gold-v0.3: larger held-out test, second labeller, paraphrase-heavy refuted stratum — proposed.

## Source artifacts

- `analysis/exp-075d/` (metrics.json, run.log, ExpRun trace/checkpoint).
- MLflow experiment `EXP-075d`.
- `evals/document-grounding-gold-v0.2/`.

## Promotion history
- 2026-07-18: raw -> validity_passed (by Matt Rachlin)
