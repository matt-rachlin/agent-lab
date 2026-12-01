---
doc_id: f-051-research-assistant-l2-extractor-v2-gains-not-deployable
title: "F-051: directed-kind extraction (v2) + the L2 driver deliver large measured gains over L1 (grounded accuracy 0.33→0.61, all four verifiers firing, ADR-042 contract holds at 10× volume: FP 0.0211 [0, 0.0526]) — but research_assistant is NOT deployable at L2: the ungraded citation/prose mass (0.8755) on a lookup-heavy suite is the binding constraint prompt-level direction cannot move"
zone: lab
kind: finding
status: active
owner: m
created: '2026-07-10'
last_updated: '2026-07-18'
last_verified: '2026-07-10'
trust_level: validity_passed
importance: 6
tags:
- lab
- finding
- deployable-agent
- research-assistant
- verifier-grounded
- extractor-v2
- l2-cloud
- adr-042
- adr-035
- adr-026
- adr-008
- exp-053c
depends_on:
- kind: doc
  target: exp-053c-research-assistant-extractor-v2
- kind: doc
  target: exp-053b-research-assistant-l2
- kind: doc
  target: exp-053-research-assistant-mvp
- kind: doc
  target: f-050-research-assistant-l1-not-deployable-verifier-contract-holds
- kind: doc
  target: f-049-drafter-grounding-frontier-review-gated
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
  target: scripts/exp053_research_assistant.py
- kind: code
  target: scripts/research_assistant_perturbed_twin.py
- kind: code
  target: docs/exp/_data/research-assistant-labself-v0.1.yaml
---

> ⚠️ **DO-NOT-CITE (pre-0ff9790 retrieval path)** — retrieval numbers in this document predate the lancedb 10-row BM25 fix (commit `0ff9790`, 2026-07-14); the BM25/sparse half of `hybrid_query` scored against ≤10 rows. The L2 extractor-v2 grounded-accuracy gains were measured over the pre-fix retrieval path. Re-run required. Disposition ledger: [`analysis/retrieval-evidence-audit-2026-07-16.md`](../../analysis/retrieval-evidence-audit-2026-07-16.md).


# F-051: research_assistant at L2 with extractor v2 — large measured gains, verified-claim contract holds at 10× volume, still not deployable

trust_level: raw (single N=8 sweep; cloud driver AND cloud judge — see Limitations. The
campaign's replication of the mechanism across two tiers strengthens the mechanism
claims, but does not substitute for an independent re-run.)

Date: 2026-07-10
Source: EXP-053c (pre-registered extractor-v2 branch of the EXP-053 → EXP-053b
campaign), run of record ExpRun `010235cf26ce` (pueue 161)

## TL;DR

This closes a three-attempt campaign (L1 v1 → L2 v1 gate-blocked → L2 v2). The
claim is two-sided, and both sides are load-bearing:

**Directed-kind extraction (prompt v2) + the L2 driver deliver large measured
gains over the L1 baseline.** On the 400-cell run of record (1 arm × 50
questions × 8 seeds, 400/400 cells, zero errors, 17.4 s mean wall — the
cleanest run of the campaign):

| metric | L1 v1 (EXP-053) | L2 v2 (EXP-053c) | movement |
|---|---|---|---|
| verifier-grounded accuracy | 0.3276 | **0.6098** | +28pp |
| extraction recall | 0.4687 | **0.5725** | +10pp |
| judge answer accuracy | 0.4762 | **0.5875** | +11pp |
| gradable claim share | ~0.10 | **0.1913** | ~2×, from a directed prompt alone |
| verifier FP-rate | 0.0 (n=9, sympy only) | **0.0211 (n=95, all four tools)** | contract holds at 10× volume |

**ALL FOUR verifier tools fired** for the first time: 113 `sympy_eval` / 110
`z3_solve` / 25 `lean_check` / 4 `hypothesis_check` (252 graded-applicable
claims of 1,317 extracted). The **ADR-042 verified-claim contract held at 10×
the graded volume**: FP rate **0.0211** (2 FP / 95 `verified`), CI95
[0, 0.0526] — the point estimate clears the <5% gate; the CI upper bound
grazes 5.26%. Report both readings; see Limitations.

**But the body is NOT deployable at L2 with extractor v2.** At N=8:

- H1.a grounded accuracy **0.6098** CI95 [0.5366, 0.6829] vs ≥0.70 — FAIL (both legs)
- H1.b ungraded rate **0.8755** CI95 [0.8573, 0.8922] vs ≤0.30 — FAIL
- H5 extraction recall **0.5725** CI95 [0.5225, 0.6200] vs ≥0.80 — FAIL
- H7 gradable share **0.1913** CI95 [0.1701, 0.2141] vs ≥0.40 — FAIL

**The binding constraint is the ungraded citation/prose mass on a lookup-heavy
suite.** Ungraded rate barely moved (0.9173 → 0.8755) while every quality
metric jumped: prompt-level direction lifts quality but cannot move that mass.
Structurally, the suite's 20/50 lookup stratum bounds H1.b from below at
≈0.40 — above the ≤0.30 gate — even under perfect verifier-kind labeling of
everything else. Per the pre-reg's own followup branches, the successors are
**schema-constrained decoding** (structured outputs — kind distribution
enforced at the decoder, not by instruction) and/or a **suite-composition
rebalance**.

**Consequences:** ADR-042 stays `proposed`. `lab ask` remains an experimental
(non-certified) surface — at L2 it is a genuinely useful research tool (0.59
judge answer accuracy with a ~0.98-precision `verified`-claim channel: 93/95)
that does not meet the lab's deployable bar.

## Source & method

- **Source EXP**: `docs/exp/EXP-053c-research-assistant-extractor-v2.md` —
  Results section "2026-07-10 — run of record, N=8, run `010235cf26ce`,
  pueue 161". Pre-registered at commit `6c1d90f` (one SHA seals pre-reg +
  the `EXTRACT_SYSTEM_V2` prompt text + `extractor_prompt_version: "v2"`
  config); results committed at `d4505c1`.
- **Campaign arc** (documented across EXP-053 / EXP-053b / EXP-053c + F-050):
  L1 v1 (EXP-053, `8d2183e9a101`) failed H1/H5 with eager-noisy kind labels;
  L2 v1 (EXP-053b) was smoke-gate-blocked three times — kimi under the
  byte-identical v1 prompt labeled ~100% of claims citation/prose, zero
  gradable surface; EXP-053c changes exactly one variable vs EXP-053b:
  extractor prompt v1 → v2 (decision-rule-directed kind assignment + one
  worked payload example per verifier-backed kind).
- **Run of record**: ExpRun `010235cf26ce` (pueue 161), 1 arm × 50 questions
  × 8 seeds = 400/400 cells, zero errors, no kills, mean wall 17.4 s/cell.
  1,317 claims extracted; 252 verifier-applicable (1 unavailable); 164 graded
  (93 TP / 2 FP / 7 TN / 62 FN); 95 `verified` / 69 `refuted` / 1,153
  `unverified`.
- **Models**: driver `kimi-k2.6-cloud` (L2 / Tier 1, litellm → Ollama Cloud;
  held fixed from EXP-053b); judge `glm-5.2-cloud`, temperature 0. Both cloud
  actors → all axes capped below `verified` per ADR-008.
- **Tier (ADR-035)**: this is a **`tier=cloud` (L2)** verdict. It makes no
  claim about local (L1) deployability — F-050 carries the separate measured
  L1 verdict (also NOT deployable).
- **Held fixed vs EXP-053b**: suite `research-assistant-labself-v0.1` (frozen
  2026-07-10T04:24:40Z), body pipeline, retrieval (`kb_query` lab-self k=8
  RRF), verifier stack in the Lean-equipped container spec (commits `c1d705d`
  + `875b6d9`), judge, rubric, container spec per ADR-039, `--draft-timeout
  110`, N=8 seed discipline (variance via temperature; body API exposes no
  seed field — same written justification as the parents).
- **Pre-dispatch amendment** (declared before any sweep cell ran):
  `extract_think=false` on the extract turn only (kimi's reasoning burn
  recurs at wall-clock level; live A/B: identical v2 labels in 3.7 s vs
  timeout). Draft turn's reasoning surface untouched (F-037 discipline).
- **F-037 calibration**: inherited from EXP-053b (driver unchanged; PASS,
  `analysis/exp-053b/calibration.json`). Not re-run, per pre-reg.
- **Contamination (H6, amended metric — pre-registered in EXP-053c)**: paired
  orig/perturbed probe, n=100 stratified, ran pre-dispatch as a hard gate.
  Amended full-denominator judge-answer-accuracy metric: **|Δ| = 0.04**
  (orig 0.60 vs perturbed 0.56, n=50/100 judged), `judge_pass: true` —
  **PASS**. Artifact `analysis/exp-053c/contamination.json`. (The artifact's
  legacy `pass: false` field is the parents' denominator-collapsed
  verifier-grounded-accuracy metric — 4 vs 5 graded cells — which is exactly
  the metric the EXP-053c pre-reg amended away, with the amendment declared
  in EXP-053's own correction. The pre-registered gate for this EXP is the
  amended metric.)
- **ADR-026 cost governance (provenance)**: the first record attempt (run
  `a0a944a9d8f3`, pueue 151) was truncated at 50/400 cells by
  `SpendCapExceeded` on actor `research_assistant` — the lab's own spend cap
  working as designed. The run of record dispatched after a human cap raise:
  research_assistant tier-1 → $20/day, ledger entry
  `ep4-20260710T194254Z-ae55` (matching the bakeoff precedent rows). The
  truncated run's seed-0 preview (judge-acc 0.840) turned out to be a
  favorable seed — at N=8 judge accuracy is 0.5875 CI [0.5375, 0.6350] — a
  concrete demonstration of why N=1 previews don't ground verdicts (ADR-004).

## Gates & verdicts (run of record, 400 cells, N=8)

| H | Gate | Result | Verdict |
|---|---|---|---|
| H1.a grounded accuracy | ≥0.70, CI-lower ≥0.60 | **0.6098**, CI95 [0.5366, 0.6829] | **FAIL** (both legs) |
| H1.b ungraded rate | ≤0.30, CI-upper ≤0.40 | **0.8755**, CI95 [0.8573, 0.8922] | **FAIL** |
| H2 verifier FP-rate | <5% | **0.0211**, CI95 [0.0, 0.0526] (2 FP / 95 verified) | **PASS on point; CI-upper grazes 5.26%** — both readings reported |
| H5 extraction recall | ≥0.80, CI-lower ≥0.70 | **0.5725**, CI95 [0.5225, 0.6200] | **FAIL** |
| H7 gradable share (mechanism) | ≥0.40, CI-lower ≥0.30 | **0.1913**, CI95 [0.1701, 0.2141] | **FAIL** |
| H6 contamination (amended metric) | \|Δ\| < 0.10 | **0.04** (judge_pass true; pre-dispatch hard gate) | **PASS** |

**DEPLOYABLE = H1 ∧ H2 ∧ H5 ∧ H6 = NO at L2 (kimi-k2.6-cloud, extractor v2).**

Against the pre-registered outcome branches this is closest to REFUTED on the
directed-prompt mechanism (H7 < 0.40) — but not cleanly: H7 doubled from ~0.10
and its failure is partly structural (suite composition), not purely
prompt-inefficacy. The pre-reg's H7-fail successor (schema-constrained
decoding) and the suite-composition observation both apply.

## Headline numbers & what the failure actually is

- **The ungraded mass is the whole story of the FAIL side.** 1,153 of 1,317
  claims (0.8755) land `unverified` — overwhelmingly citation/prose labels on
  a suite where 20/50 questions are lookup (`category: lookup` in the frozen
  suite). Those claims are *correctly* labeled citation — directed rules
  can't make a lookup answer algebraic. Even at perfect verifier-kind
  labeling of the other 30 questions' claims, H1.b floors at ≈0.40 > the 0.30
  gate. The gate as written is unreachable on this suite composition — a
  suite-design result, pre-named in the truncated-run Results as "a
  suite-composition interaction worth naming in the eventual finding".
- **Prompt-level direction moved every quality metric but not the mass.**
  Grounded accuracy +28pp, recall +10pp, judge accuracy +11pp, gradable share
  ~2× — while ungraded moved 0.9173 → 0.8755 (−4pp). The v2 decision rules
  work *on the claims where a verifier-backed kind is available*; they cannot
  manufacture gradable structure that the question doesn't contain.
- **The verified channel is now substantively validated.** F-050's contract
  pillar rested on n=9, one tool. This run: 95 `verified` verdicts across all
  four tools, 2 FP → precision 0.9789. The two-sided honest read: point FP
  0.0211 clears the <5% gate; the bootstrap CI upper bound (0.0526) does not
  — at this volume the gate holds on point estimate but is not established
  with CI margin. Both readings are the finding.
- **The refuted channel improved but remains the accuracy drag.** 62 FN of 69
  `refuted` (parents: 39/49). FN share of graded claims fell (0.67 → 0.38)
  and grounded accuracy nearly doubled, but mis-formalization-then-honest-
  refutation is still the dominant graded-error mode. The F-050
  recommendation (treat `refuted` as "formalization failed" in emission
  policy) stands, now with 10× the evidence.
- **All four verifiers firing is a campaign first.** L1 run: sympy only (9
  verified). This run: 113 sympy / 110 z3 / 25 lean / 4 hypothesis graded-
  applicable claims — the c1d705d Lean-toolchain fix and the v2 kind
  direction jointly turned on the other three tools. Per the verifier-tier
  discipline (ADR-036/037/038): the graded evidence is predominantly
  `symbolic_correctness`-tier (sympy/z3), with a real `math_correctness`
  (Lean-kernel) stratum for the first time; the hypothesis stratum is 4
  claims with no per-check `n_examples` recorded in the trace, so **no
  `property_correctness`-tier claim is made on it** (see Limitations).
- **The mechanism ledger across the campaign** (the real scientific output):
  free-choice kind assignment is model-temperament-dependent (deepseek
  eager/noisy, kimi all-citation/zero-gradable — F-050 Amendment); directed
  rules recover a gradable surface at L2 (~0 → 0.1913 under the same driver)
  but plateau far below the 0.40 target. Instruction gets you a surface;
  it does not get you a distribution. Hence schema-constrained decoding as
  the pre-named next mechanism.

## Relationship to prior findings

- **Extends F-050** (L1 not deployable, contract holds n=9) with the L2 +
  directed-extractor data point: NOT a reversal — F-050's verdict was
  tier-scoped to L1 and stands. The campaign now has measured NOT-DEPLOYABLE
  at both tiers, with the constraint identified as (extractor kind policy →
  fixed by v2 at the quality level) + (suite/emission composition → still
  open).
- **F-048 / F-049 frontier ordering unchanged**: tool-transcription (steward,
  L1 pass) < dense-summary grounding (drafter, review-gated) <
  draft-and-formalize (research_assistant, fails at L1 and L2). The new
  information: at L2 the gap is no longer drafting quality (0.84 seed-0 /
  0.59 N=8 judge accuracy vs 0.48 at L1) but the gradable-claim distribution.
- **First finding grounded on the amended H6 metric** — the
  full-denominator judge-answer-accuracy probe pre-registered in EXP-053c per
  EXP-053's correction, retiring the denominator-collapsed metric that left
  F-050's H6 UNRESOLVED.

## Evidence links

- **EXP pre-reg + results**:
  `docs/exp/EXP-053c-research-assistant-extractor-v2.md` (pre-reg commit
  `6c1d90f`; pre-dispatch amendment `c5f1d11`; truncated-run results
  `be2297f`; run-of-record results `d4505c1`).
- **Run of record**: ExpRun `010235cf26ce` (pueue 161); trace
  `analysis/exp-053c/trace-010235cf26ce.jsonl`; checkpoint
  `analysis/exp-053c/checkpoint-010235cf26ce.json` (started
  2026-07-10T19:43:06Z, 400 cells, wall 9,745 s).
- **Gates + bootstrap CIs**: `analysis/exp-053c/results-r2.json` (per-arm
  block `arm-research-assistant`; H7 + per-tool counts computed from the
  trace — verified against it for this finding: 252 applicable = 113 sympy +
  110 z3 + 25 lean + 4 hypothesis; 1,317 claims; 95/69/1,153
  verified/refuted/unverified; rubric 93/2/7/62).
- **Contamination probe (amended metric)**:
  `analysis/exp-053c/contamination.json` — `judge_abs_delta: 0.04`,
  `judge_pass: true`, n=100 pairs stratified.
- **Truncated first attempt + cap raise**: ExpRun `a0a944a9d8f3` (pueue 151),
  `analysis/exp-053c/results.json` (seed-0 subset); ADR-026 ledger
  `ep4-20260710T194254Z-ae55` (research_assistant tier-1 → $20/day).
- **The single variable**: `EXTRACT_SYSTEM_V2` in
  `packages/lab-bodies/src/lab/bodies/research_assistant/prompts.py`;
  `extractor_prompt_version: Literal["v1","v2"] = "v2"` in
  `packages/lab-bodies/src/lab/bodies/research_assistant/body.py` (both
  sealed at `6c1d90f`).
- **Suite**: `docs/exp/_data/research-assistant-labself-v0.1.yaml` (frozen
  2026-07-10T04:24:40Z; 20 lookup / 10 math / 10 logic / 5 lean / 5 code).
- **Parents**: `docs/exp/EXP-053-research-assistant-mvp.md`,
  `docs/exp/EXP-053b-research-assistant-l2.md`, F-050.

## Limitations & honest framing

- **`trust_level: raw`.** Single sweep; driver AND judge are cloud actors
  with no independent re-run/re-grade, so even a passing result would cap at
  `validity_passed` per ADR-008 — and this finding is a single run of record,
  so it stays `raw`. The campaign's cross-tier replication (the mechanism
  reproduced under two drivers and two prompts in pre-registered
  single-variable steps) strengthens the *mechanism* claims specifically, but
  is not an independent re-run of this measurement.
- **H2 is a point-estimate pass, not a CI-established pass.** FP 2/95 =
  0.0211 with CI95 [0, 0.0526]: the upper bound sits above the 5% gate. The
  honest statement is "no evidence the contract is broken at 10× volume;
  precision 0.9789 observed" — not "FP <5% established". (Exact binomial
  upper bound at 2/95 is ≈7% at 97.5% one-sided; more graded volume is the
  only cure.)
- **Judge-dependent axes** (answer accuracy, H6 amended metric, extraction-
  recall annotation alignment) rest on glm-5.2-cloud with no re-judge.
- **Hypothesis stratum: 4 graded claims, no `n_examples` recorded in the
  trace.** Per the verifier-tier convention, probabilistic verdicts at
  unstated N don't qualify for `property_correctness`-tier claims — none is
  made here; the 4 claims are counted in the surface/volume numbers only.
- **The L1→L2v2 deltas conflate driver and prompt.** The campaign's
  single-variable discipline localizes each step (EXP-053b isolates the
  driver at v1: zero gradable surface; EXP-053c isolates the prompt at L2:
  surface recovered), but the headline L1-to-L2v2 row spans BOTH changes plus
  the extract_think amendment. The table is a campaign ledger, not a
  single-variable attribution.
- **H6 artifact carries a legacy `pass: false` field** on the retired
  denominator-collapsed metric (4 vs 5 graded cells, CIs [0, 0.75] vs
  [0, 0.8]). The pre-registered gate for EXP-053c is the amended judge
  metric, which passes at |Δ|=0.04 with full denominators (50/100). Stated
  here so no future reader reads the artifact's legacy field as an
  unreported failure — this is the same two-metric situation F-050 flagged,
  now with the amended metric pre-registered and passing.
- **The NOT-DEPLOYABLE verdict is robust to all caveats above**: H1.a, H1.b,
  H5, H7 fail with CI bounds 6–58pp away from their gates; no judge
  correction or H2 reading flips any of them.

## Recommendations

- **Keep `lab ask` available as an experimental surface at L2, labeled.**
  0.59 answer accuracy with a ~0.98-precision `verified` channel is genuinely
  useful for lab self-query — present `verified`-tagged claims as trustworthy,
  everything else as draft-grade. No deployable tag at either tier.
- **ADR-042 stays `proposed`.** The contract has now survived 10× volume
  across all four tools; what's missing is coverage (H1.b/H7), not contract
  integrity. Fold the `refuted`-semantics amendment (F-050 recommendation,
  re-confirmed at 62/69 FN) into the next ADR-042 revision.
- **Next mechanism EXP: schema-constrained decoding** (structured outputs —
  grammar/JSON-schema enforcement of the kind distribution at the decoder),
  as its own single-variable pre-reg per the EXP-053c H7-fail branch.
- **Suite-composition rebalance as a parallel (or prior) fix**: with 20/50
  lookup questions, H1.b ≤0.30 is structurally unreachable. Either rebalance
  the suite toward verifier-gradable strata, or re-scope the H1.b gate as
  conditional-on-gradable-stratum — a pre-registered gate amendment, not a
  post-hoc one.
- **Do NOT open the L3 branch on this evidence.** The pre-reg's PARTIAL
  branch (H7 pass + H1 fail → driver ceiling → L3) did not obtain: H7 failed,
  so the named constraint is extraction/suite, not driver capability. L3
  spend would buy nothing the mechanism analysis says is missing.
- **Independent re-grade** of the 95 verified / 164 graded claims (local
  re-run of the verifier layer on the frozen trace) is cheap and would move
  the contract numbers past the cloud cap toward `validity_passed`.

## Followups (none committed yet)

- Schema-constrained decoding EXP (single-variable pre-reg; H7-fail successor).
- Suite-composition rebalance or pre-registered H1.b gate re-scope
  (lookup-stratum bound).
- ADR-042 amendment: `refuted`-verdict semantics (62/69 FN at 10× volume).
- Independent verifier-layer re-grade of the frozen trace (trust promotion
  path past the cloud cap).
- Per-tool FP characterization now that all four tools grade (2 FP: which
  tool(s)?).
- `hypothesis_check` `n_examples` recording in the trace (required before any
  `property_correctness`-tier citation).

## Source artifacts

- EXP: `docs/exp/EXP-053c-research-assistant-extractor-v2.md` (commits
  `6c1d90f` / `c5f1d11` / `be2297f` / `d4505c1`)
- Run of record: ExpRun `010235cf26ce`, pueue 161; trace + checkpoint under
  `analysis/exp-053c/`
- Results: `analysis/exp-053c/results-r2.json`; truncated attempt
  `analysis/exp-053c/results.json` (ExpRun `a0a944a9d8f3`, pueue 151)
- Probe: `analysis/exp-053c/contamination.json` (amended metric PASS,
  |Δ|=0.04)
- Smokes: `analysis/exp-053c/smoke.json`, `smoke-v2.json`
- Calibration (inherited): `analysis/exp-053b/calibration.json`
- Body: `packages/lab-bodies/src/lab/bodies/research_assistant/`; spec
  `conf/agents/research-assistant.yaml`
- Suite: `docs/exp/_data/research-assistant-labself-v0.1.yaml`
- Cost governance: ADR-026 ledger `ep4-20260710T194254Z-ae55`
- Prior findings: F-050 (L1 verdict + campaign amendment), F-049 / F-048
  (deployable-frontier contrast)

## Promotion history
- 2026-07-18: raw -> validity_passed (by Matt Rachlin)
