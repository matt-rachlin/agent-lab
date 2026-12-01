---
doc_id: f-055-v1-document-grounding-minicheck-safe-but-underpowered
title: "F-055: V1 document-grounding reliability (EXP-075) — MiniCheck-Flan-T5-Large is SAFE (false-support 0.017, CI-upper 0.058; contamination-robust Δ=0.057) but NOT deployable as the V1 grounding backend: it fails H1 (barely beats the lexical floor) and H3 (abstain miscalibrated) at tau=0.6 AND at every threshold in a 0.05–0.90 drilldown (candidate tau = NONE). Mechanism confirmed: it crosses the paraphrase gap the floor cannot (floor recall 0.000 → 0.864@tau0.05) and a contradiction head lifts refute-recall 0.000→0.600. Verdict NEGATIVE/mixed; escalate to a stronger backend."
zone: lab
kind: finding
status: active
owner: m
created: '2026-07-14'
last_updated: '2026-07-14'
last_verified: '2026-07-14'
trust_level: raw
importance: 7
tags:
- lab
- finding
- privileged-core
- domain-verify
- document-grounding
- verifier-reliability
- false-support
- minicheck
- operating-point
- adr-066
- adr-008
- exp-075
depends_on:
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
- kind: doc
  target: exp-053e-research-assistant-atomic-extraction-minicheck
- kind: code
  target: packages/lab-platform/src/lab/platform/domain_verify/document_grounding.py
- kind: code
  target: evals/document-grounding-gold-v0.1/manifest.json
---

# F-055: V1 document-grounding — MiniCheck is safe but under-powered as the grounding backend (EXP-075)

## TL;DR

EXP-075 (WS2-M3) measured the tri-state reliability of the V1
`DocumentGroundingVerifier` on a frozen lab-authored gold set
(`document-grounding-gold-v0.1`, n=102: 42 supported / 30 refuted / 30 abstain,
22 paraphrase-positive), comparing three backends: **A** the shipped
`LexicalOverlapBackend` (deterministic floor), **B** MiniCheck-Flan-T5-Large
(grounding-only production candidate), **B′** MiniCheck + an NLI contradiction
head (`cross-encoder/nli-deberta-v3-base`).

**The production backend is safe but not deployable at V1's default operating
point, and no threshold fixes it:**

- ✅ **H2 (safety) PASS.** MiniCheck's false-support rate — an ungrounded or
  contradicted claim wrongly emitted as `supported=True`, the error the whole
  family exists to prevent — is **0.017 (95% CI-upper 0.058 ≤ 0.08)** at tau=0.6,
  and **≤ 0.017 at every tau ≥ 0.10**. It does not leak.
- ❌ **H1 (beats floor) FAIL** at tau=0.6 (macro-precision edge over the floor
  only +0.03, recall +0.02) **and at every tau in a 0.05–0.90 drilldown**
  (EXP-075b): the recall gap opens up at low tau but the **macro-precision** edge
  never reaches the +0.10 bar (peak +0.077 at tau=0.10) because the lab-doc
  grounding task carries strong lexical signal that makes the floor a
  competitive baseline on precision.
- ❌ **H3 (abstain calibration) FAIL** at **every** tau: abstain-precision tops
  out at ~0.45 (< 0.70) — MiniCheck's "score below threshold" abstains do not
  concentrate on the gold-abstain stratum; they mix in genuine supports it
  under-scores. This is not a threshold artifact.
- **Drilldown verdict: candidate tau clearing H1 ∧ H2 ∧ H3 = NONE.** MiniCheck-
  Flan-T5-Large is under-powered + miscalibrated for this task regardless of
  operating point.

**But the mechanisms V1 relies on are real** — the negative is about this
backend's strength, not the design:

- **Paraphrase gap crossed.** On paraphrase-positive supported items the lexical
  floor recovers **0.000** (it provably cannot cross paraphrase); MiniCheck
  recovers **0.864 at tau=0.05, 0.636 at tau=0.10, 0.318 at tau=0.6** — a real
  NLI backend does read entailment the floor can't.
- **Contradiction head works.** Grounding-only refute-recall is **0.000**
  (a grounding-only backend structurally cannot refute — H4's predicted asymmetry);
  adding the NLI contradiction head (B′) lifts it to **0.600** (though its
  CI-lower 0.406 misses the pre-registered 0.50 leg, weakened by telegraphic /
  code-literal refuted spans the small NLI mis-reads as neutral).
- **Contamination-robust.** Paraphrase-twin Δ = **0.057 ≤ 0.10** — the verifier
  judges entailment, not memorized surface strings.

**Consequence:** V1's deployable trust number is NOT yet established; the default
`document_grounding` backend (lexical floor) is not shippable and the
MiniCheck-Flan-T5 upgrade, while safe, does not clear the deployability bar on
any tested operating point. Per the EXP-075 pre-reg escalation, a **stronger
backend** (Bespoke-MiniCheck-7B or an NLI ensemble) is the next pre-reg. The
ADR-066 V1 row stays un-numbered for deployment. `trust_level: raw`.

## Source & method

- **Pre-registration:** `docs/exp/EXP-075-v1-document-grounding-reliability.md`
  (committed `07421e8`, sealed at that SHA). Design operator-ratified 2026-07-14.
- **Gold set:** `evals/document-grounding-gold-v0.1/` — spans carved verbatim
  from real lab docs (charter, CLAUDE.md, `document_grounding.py`,
  `provenance_chunk.py`, the factory plan) with true char offsets + a round-trip
  check, hand-authored tri-state labels. Frozen; `manifest_sha256`
  `af0850c8…`, checked at run start.
- **Grading:** deterministic comparison of the verifier's `supported: bool|None`
  verdict against frozen gold — **no LLM judge in the scoring loop**.
- **Backends:** A = `LexicalOverlapBackend`; B = MiniCheck-Flan-T5-Large
  (`lytang/MiniCheck-Flan-T5-Large`, support prob → grounding score); B′ = B +
  `cross-encoder/nli-deberta-v3-base` contradiction head. ~4 GB VRAM,
  deterministic (greedy).
- **Stats:** per-class + macro precision/recall, false-support, abstain
  calibration, each with a 95% percentile bootstrap CI (item-level resample,
  1000 resamples, seed 42) — the ADR-004 "N≥8 seeds" mapped to bootstrap
  resamples per the pre-reg §Reliability discipline.
- **Operating-point drilldown (EXP-075b):** raw grounding + contradiction scored
  once per item, re-thresholded across a **fixed, pre-declared** grid tau ∈
  {0.05…0.90}; the FULL curve is reported (no post-hoc selection). Floor held at
  tau=0.6. `analysis/exp-075/threshold_drilldown.json`.

## Gates & verdicts (gold n=102, tau=0.6)

| Gate | Verdict | Evidence |
|---|---|---|
| **H1** B beats floor by ≥0.10 on macro P AND R (both delta CI-lo ≥0) | **FAIL** | ΔmacroP +0.03, ΔmacroR +0.02 |
| **H2** B false-support ≤0.05, CI-upper ≤0.08 | **PASS** | 0.017, CI95 [0.000, 0.058] |
| **H3** abstain-precision ≥0.70 (CI-lo ≥0.60) ∧ abstain-on-answerable ≤0.30 | **FAIL** | abstain-precision 0.345 |
| **H4** grounding-only refute-recall ≤0.10 ∧ contradiction ≥0.60 (CI-lo ≥0.50) | **FAIL (CI leg)** | 0.000 → 0.600, CI-lo 0.406 |
| Contamination Δ (label-preserving paraphrase twins) ≤0.10 | **PASS** | Δ=0.057 (n=35 pairs) |

## Headline numbers

Per-arm at tau=0.6 (point, 95% bootstrap CI):

| metric | A (floor) | B (MiniCheck) | B′ (MiniCheck+NLI) |
|---|---|---|---|
| macro precision | 0.615 [0.36,0.78] | 0.645 [0.56,0.71] | 0.598 [0.51,0.67] |
| macro recall | 0.435 [0.39,0.49] | 0.457 [0.40,0.51] | 0.502 [0.41,0.60] |
| false-support ⚠ | 0.033 | **0.017 [0.00,0.058]** | 0.017 |
| abstain precision | 0.345 | 0.345 | 0.288 |
| refute recall | 0.067 | **0.000** | **0.600 [0.41,0.78]** |
| paraphrase-pos recall | **0.000** | 0.318 | 0.318 |

Operating-point drilldown (arm B, MiniCheck grounding-only) — selected rows of
the 18-point curve; `all-gates` candidate = **NONE**:

| tau | macroP | macroR | false-support | abstain-prec | paraphrase-pos recall | H1 | H2 | H3 |
|---|---|---|---|---|---|---|---|---|
| 0.05 | 0.645 | 0.583 | 0.117 | 0.448 | **0.864** | ✗ | ✗ | ✗ |
| 0.10 | 0.692 | 0.568 | 0.017 | 0.414 | 0.636 | ✗ | ✓ | ✗ |
| 0.60 | 0.645 | 0.457 | 0.017 | 0.345 | 0.318 | ✗ | ✓ | ✗ |
| 0.90 | 0.661 | 0.405 | 0.000 | 0.323 | 0.182 | ✗ | ✓ | ✗ |

The safest useful operating point is **tau≈0.10** (recall 0.568, paraphrase
recall 0.636, false-support 0.017) — but H1 and H3 still fail there.

## Interpretation

1. **Safe, not strong.** The V1 verifier contract (cite-or-abstain, max-over-
   spans, threshold) does its safety job: MiniCheck almost never emits a false
   support, at any operating point (H2 ✓ everywhere ≥0.10). That is the
   load-bearing property for the Privileged Core's verified channel.
2. **The floor is a strong precision baseline on lab docs.** Because the gold set
   is drawn from lab docs where claims often share surface tokens with their
   grounding spans, the lexical floor's macro-precision (0.615) is hard to beat
   by +0.10; MiniCheck's advantage is concentrated in **recall on paraphrase**,
   not precision. H1's "beats on BOTH" bar is therefore not cleared.
3. **Abstain is miscalibrated by construction of the score.** A single grounding
   score thresholded for support cannot separate "topic absent" (true abstain)
   from "supported but under-scored" — both fall below tau. H3 needs either a
   dedicated abstain signal or a stronger entailment model whose score
   distribution separates the strata.
4. **A stronger backend is the escalation, not a threshold tweak.** The drilldown
   forecloses the cheap fix. Per EXP-075 §"H2/H1 fails," the pre-registered next
   step is Bespoke-MiniCheck-7B or an independent NLI ensemble as a fresh pre-reg
   (measured on the same gold set + a held-out extension).

## Evidence links

- **EXP pre-reg:** `docs/exp/EXP-075-v1-document-grounding-reliability.md` (`07421e8`).
- **Run of record:** `analysis/exp-075/result.json`, `metrics.json`,
  `contamination.json`; MLflow experiment `EXP-075` (tri-state metrics, H1–H4
  tags, tier=L1-local). Driver `scripts/exp075_document_grounding_reliability.py`.
- **Drilldown:** `analysis/exp-075/threshold_drilldown.json`; MLflow `EXP-075b`;
  `scripts/exp075b_threshold_drilldown.py`.
- **Gold set:** `evals/document-grounding-gold-v0.1/{gold.jsonl,twin.jsonl,manifest.json}`
  (`gold_sha256 b0dbabca…`), builder `scripts/gold_document_grounding_v0_1.py`.
- **Instrument lineage:** `docs/exp/EXP-053e-research-assistant-atomic-extraction-minicheck.md`
  (MiniCheck held the ADR-042 <5% verifier-FP contract at 0.0205 at volume).

## Limitations & honest framing

- **`trust_level: raw`.** Single run, no independent re-run (ADR-008). Fully
  reproducible from the frozen gold set + committed drivers.
- **Small gold set (n=102) authored by one labeller (me), from lab docs.** Low
  contamination (never in any training mix) but limited domain diversity — the
  "floor is a strong precision baseline" effect may be partly a property of
  lab-doc lexical overlap and would want re-testing on a more paraphrastic corpus.
- **Twin at n=42 vs the pre-reg n=100 ideal** — the contamination Δ (0.057) rests
  on 35 label-preserving pairs; widen the twin before promoting past `raw`.
- **Drilldown tunes tau on the same gold set it measures.** The curve is
  descriptive; because NO tau clears the gates, there is no tune-and-claim
  hazard here (nothing is being claimed as deployable). Had a candidate tau
  appeared, it would require held-out confirmation.
- **H4's CI miss is partly a span-type artifact:** the NLI contradiction head
  reads prose negation well but mis-reads telegraphic / code-literal refuted
  spans (e.g. `support_threshold: float = 0.6`) as neutral, depressing
  refute-recall on the `refuted_numeric` stratum.
- **No scoreboard deployable row is claimed** — this is a negative/diagnostic
  finding; it *blocks* a V1 deployable claim on the current backends rather than
  establishing one.

## Recommendations

1. **Do not ship V1 on either current backend.** The lexical floor is
   under-powered; MiniCheck-Flan-T5 is safe but sub-threshold on H1/H3 at every
   operating point.
2. **Pre-register EXP-075c: a stronger grounding backend** (Bespoke-MiniCheck-7B
   quantized to fit 12 GB, or a DeBERTa-large NLI ensemble) on the same gold set,
   with a held-out extension, targeting H1 ∧ H3 while holding H2.
3. **Add a dedicated abstain signal** to the verifier (e.g. a topical-relevance
   gate) rather than inferring abstain from a low support score — the structural
   fix for H3.
4. **Widen the gold set** to n≥150 with more paraphrastic, less lexically-obvious
   supported items, and grow the twin to the pre-reg n=100, before any V1
   deployable claim.

## Followups (none committed yet)

- EXP-075c (stronger backend) — proposed, not pre-registered.
- Gold-set v0.2 expansion (n≥150, twin n≥100, cross-domain spans) — proposed.
- Verifier abstain-signal design note — proposed.

## Source artifacts

- `analysis/exp-075/` (result.json, metrics.json, contamination.json,
  threshold_drilldown.json, summary.md).
- MLflow experiments `EXP-075`, `EXP-075b`.
- `evals/document-grounding-gold-v0.1/`.
