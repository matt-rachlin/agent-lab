---
doc_id: f-052-research-assistant-citation-trust-guard-fired-reverted
title: "F-052: completing the pre-registered citation retrieval-trust path made the claim mass measurable (gradable share 0.19→0.7868, n=1318) and produced the campaign's first H1.a pass (grounded accuracy 0.7232 [0.6842, 0.7622], both legs) — but the pre-registered H8 contract guard FIRED (pooled verifier FP 0.0886 [0.0608, 0.1190] vs the <5% ADR-042 contract) and the path was reverted in the same commit as the Results. Campaign capstone: four same-day pre-registered runs decomposed 'not deployable' into four separable mechanisms — two solved, two open"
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
- retrieval-trust
- integrity-guard
- campaign-capstone
- l2-cloud
- adr-042
- adr-035
- adr-008
- exp-053d
depends_on:
- kind: doc
  target: exp-053d-research-assistant-citation-trust
- kind: doc
  target: exp-053c-research-assistant-extractor-v2
- kind: doc
  target: exp-053b-research-assistant-l2
- kind: doc
  target: exp-053-research-assistant-mvp
- kind: doc
  target: f-051-research-assistant-l2-extractor-v2-gains-not-deployable
- kind: doc
  target: f-050-research-assistant-l1-not-deployable-verifier-contract-holds
- kind: doc
  target: adr-042-verifier-grounded-emission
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
  target: docs/exp/_data/research-assistant-labself-v0.1.yaml
---

> ⚠️ **DO-NOT-CITE (pre-0ff9790 retrieval path)** — retrieval numbers in this document predate the lancedb 10-row BM25 fix (commit `0ff9790`, 2026-07-14); the BM25/sparse half of `hybrid_query` scored against ≤10 rows. The citation-trust readout and H8 guard-firing were measured over the pre-fix retrieval path. Re-run required. Disposition ledger: [`analysis/retrieval-evidence-audit-2026-07-16.md`](../../analysis/retrieval-evidence-audit-2026-07-16.md).


# F-052: citation retrieval-trust unlocked the claim mass and the first H1.a pass — then its own pre-registered guard fired and the path was reverted

trust_level: raw (single N=8 sweep per configuration; cloud driver AND cloud
judge — see Limitations. The guard-fired verdict is the finding; no
deployable claim survives it.)

Date: 2026-07-10
Source: EXP-053d (pre-registered completion of the ADR-042 citation
retrieval-trust path, fourth and final run of the EXP-053 campaign), run of
record ExpRun `61b7da70285e` (pueue 183)

## TL;DR

**This is an integrity-guard success story, and the campaign capstone.**
EXP-053d completed the citation → retrieval-trust grading path that had been
specified since ADR-042's claim-shape table and stubbed in the shipped body
(`citation_retrieval_trust_not_yet_wired`). On the run of record (400/400
cells, N=8, zero errors, mean wall 25.0 s/cell):

- **The claim mass became measurable.** H7 gradable share went **0.1913 →
  0.7868** (1,037 of 1,318 extracted claims reached a grading path: 768
  retrieval_trust + 269 verifier-tool-applicable) — PASS, first time in the
  campaign. Only prose (281 claims, 0.213) remains out of reach by design.
- **The campaign's FIRST H1.a pass**: verifier-grounded accuracy **0.7232**
  CI95 [0.6842, 0.7622] vs gate ≥0.70 / CI-lower ≥0.60 — **both legs**.
  When the claim mass is measurable, the L2 driver's grounded accuracy
  clears the deployable bar.
- **But the pre-registered H8 contract guard FIRED**: pooled verifier FP
  rate **0.0886** CI95 [0.0608, 0.1190] — **35 FP / 395 verified** — vs the
  ADR-042 <5% contract (EXP-053c baseline at the same verifier stack:
  0.0211). The mechanical passage-support matcher (difflib ≥0.55 /
  token-containment ≥0.7, number-gated) **over-credits ~1 in 11 citations**.
- **The pre-registered failure branch was executed, not negotiated**: the
  path was reverted (`citation_trust_enabled` default → `False`) **in the
  same commit as the Results** (`a465416`). A wide-but-wrong `verified`
  channel is strictly worse than the honest stub; the ADR-042 promise
  (verified ⇒ correct at ≥95%) outranks every headline gate by design —
  including the campaign's first H1.a pass, which was the first
  gate-passing temptation the contract guard has faced.

**Campaign decomposition (the durable scientific content — 4 same-day
pre-registered runs: EXP-053 / 053b / 053c / 053d).** "research_assistant is
not deployable" decomposed into four separable mechanisms with measured
verdicts:

| # | mechanism | verdict | evidence arc |
|---|---|---|---|
| 1 | driver capability | **SOLVED at L2** | grounded accuracy 0.3276 (L1, EXP-053) → 0.6098 (053c) → 0.7232 (053d) |
| 2 | extractor kind policy | **SOLVED by directed-kind v2** | gradable share ~0.10 → 0.1913 (053c) → 0.7868 (053d, with citation grading) |
| 3 | citation-support verification precision | **OPEN** | H8 fired: mechanical matching insufficient at 0.55/0.7; successor EXP-053e needs held-out-calibrated thresholds or an NLI-class support check — explicitly NOT tuned tonight (threshold-fishing) |
| 4 | extraction recall | **OPEN, untouched** | H5 ~0.55 vs ≥0.80 across all runs (0.4687 → 0.5725 → 0.5503) |

**Consequences:** ADR-042 stays `proposed` — its "verified ⇒ correct"
contract was defended by its own guard against the first result that would
have profited from ignoring it. `lab ask` stays experimental. No deployable
tag at any tier.

## Source & method

- **Source EXP**: `docs/exp/EXP-053d-research-assistant-citation-trust.md`
  §Results ("2026-07-10 — run of record, N=8, pueue 183: H8 GUARD FIRED —
  path REVERTED"). Pre-registered at commit `f9fb38c` — **one SHA seals the
  pre-reg + the `_grade_citation` matcher + its thresholds +
  `citation_trust_enabled: bool = True`**. Results + revert at `a465416` —
  one SHA carries the Results section AND `citation_trust_enabled: bool =
  False`, so the tree never held a Results-published state with the refuted
  path on by default.
- **The single variable vs EXP-053c**: `_grade_citation` stub → mechanical
  (no-LLM) passage-support check: sliding sentence window over the cell's
  k=8 retrieved passages; supported iff difflib `SequenceMatcher` ratio
  ≥0.55 OR content-token containment ≥0.7, AND every numeric token in the
  claim appears verbatim in the supporting passage. Supported → `verified`
  (`verifier="retrieval_trust"`, evidence carries passage id / window /
  ratio / containment / numeric-gate); unsupported → `unverified` (reason
  `no_supporting_passage`), never `refuted` (deliberate asymmetry per the
  ADR-042 citation row).
- **Held fixed** (byte-identical to the EXP-053c run-of-record
  configuration): suite `research-assistant-labself-v0.1` (frozen
  2026-07-10T04:24:40Z; 20 lookup / 10 math / 10 logic / 5 lean / 5 code),
  driver `kimi-k2.6-cloud` (L2, litellm → Ollama Cloud), judge
  `glm-5.2-cloud` temp 0, extractor prompt v2 + `extract_think=false` +
  `--extract-max-tokens 12288`, `--draft-timeout 110`, retrieval
  (`kb_query` lab-self k=8 RRF), verifier stack in the Lean-equipped
  container spec (`c1d705d` + `875b6d9`), container spec per ADR-039, N=8
  seed discipline (variance via temperature; same written justification as
  the parents).
- **Run of record**: ExpRun `61b7da70285e` (pueue 183), started
  2026-07-10T22:52:36Z, 1 arm × 50 questions × 8 seeds = 400/400 cells,
  zero errors, no kills, mean wall 25.0 s/cell. 1,318 claims extracted;
  1,037 graded-path-applicable (2 unavailable); trace verdicts 402
  `verified` / 119 `refuted` / 797 `unverified`; rubric-graded 513 (360 TP
  / 35 FP / 11 TN / 107 FN). Smoke ExpRun `4103bad6fefb` (6 cells, gate
  passed: retrieval_trust fired in both directions, no exception).
- **Tier (ADR-035)**: a **`tier=cloud` (L2)** verdict. No claim about local
  (L1) deployability — F-050 carries the separate measured L1 verdict.
- **Contamination (H6 — carried per the pre-reg's written justification)**:
  the EXP-053c amended-metric probe verdict carries: paired orig/perturbed
  n=100 stratified, full-denominator judge-answer-accuracy metric,
  **|Δ| = 0.04, judge_pass true — PASS**
  (`analysis/exp-053c/contamination.json`). No fresh probe: the probe
  metric is draft-side and this EXP changed only the grading path, which
  runs strictly after the draft; driver / suite / prompts / draft config
  byte-identical to the probed configuration (justification pre-registered
  under EXP-053d §H6; same transfer logic as the F-037 calibration
  carry-over, also inherited-PASS from EXP-053b).
- **ADR-026 cost governance**: within the standing $20/day tier-1 cap for
  actor `research_assistant` (ledger `ep4-20260710T194254Z-ae55`) — the cap
  raise and its provenance are documented in EXP-053c / F-051; no new
  authorization was needed and none was taken.

## Gates & verdicts (run of record, 400 cells, N=8)

| H | Gate | Result | Verdict |
|---|---|---|---|
| H1.a grounded accuracy | ≥0.70, CI-lower ≥0.60 | **0.7232**, CI95 [0.6842, 0.7622] | **PASS — first in the campaign, both legs** |
| H1.b ungraded rate | ≤0.30, CI-upper ≤0.40 | 0.6047, CI95 [0.5789, 0.6290] | FAIL (down from 0.8755) |
| H2 pooled verifier FP | <5% | **0.0886**, CI95 [0.0608, 0.1190] (35 FP / 395 verified) | **FAIL — CI-lower above the gate** |
| H8 retrieval-trust contract guard | <5% or REVERT | FP inflation attributable to the new path (053c pooled FP 0.0211 at the same verifier stack + thresholds) | **FIRED → path reverted at `a465416`** |
| H5 extraction recall | ≥0.80, CI-lower ≥0.70 | 0.5503, CI95 [0.5000, 0.6005] | FAIL (no regression vs 0.5725 — CIs overlap; grading-side change did not contaminate extraction) |
| H7 gradable share | ≥0.40, CI-lower ≥0.30 | **0.7868** (1,037/1,318) | **PASS** |
| H6 contamination (carried) | \|Δ\| < 0.10 | 0.04 (EXP-053c amended-metric probe; carry-over justification pre-registered) | PASS |

**Verdict: NOT CONFIRMED. The pre-registered REFUTED branch (H8 fails →
revert regardless of H1 outcomes) executed as written.**

## Headline numbers & what actually happened

- **Completing the grading path did exactly what the pre-reg predicted
  structurally.** EXP-053d §Question predicted ≈0.80 potentially gradable
  (1,049/1,317 in the 053c composition); measured: 0.7868 (1,037/1,318).
  The 797-claim citation-stub mass became addressable: 768 citations were
  actually graded by retrieval_trust, of which 263 → `verified` and 505 →
  `unverified` (`no_supporting_passage`). The residual ungraded mass
  (0.6047) is now dominated by *unsupported* citations plus prose — a
  content verdict, not a structural gap.
- **The H1.a pass is real signal about the driver, not about the shipped
  body.** On the enlarged, honestly-graded denominator the L2 driver's
  grounded accuracy clears the deployable bar for the first time
  (0.6098 → 0.7232, CI-lower 0.6842 > 0.60). Mechanism #1 (driver
  capability) is solved at L2. But the number was produced under a
  configuration whose verified channel fails its own contract — so it
  grounds the decomposition, not a deployable claim.
- **The FP anatomy.** Pooled: 35 FP / 395 rubric-matched verified = 0.0886,
  CI-lower 0.0608 — the first CI-clean contract FAIL of the campaign
  (EXP-053c: 0.0211 point-pass). The verifier-tool stack and thresholds are
  unchanged from 053c; the verified volume grew ~4× almost entirely via
  retrieval_trust (263 of the 402 trace-verified claims). H8's attribution
  — the inflation is the new path's — follows from that baseline; a
  per-path FP split was not emitted in `results.json` and is the first
  input to EXP-053e (see Limitations + Followups). At these thresholds the
  matcher over-credits roughly 1 in 11 verified citations: paraphrase-level
  similarity plus number-gating is not claim support.
- **The guard design worked end-to-end.** H8 was pre-registered
  specifically so "a matcher failure cannot hide inside the pooled H2
  number", with the revert consequence written down before dispatch —
  "regardless of H1 outcomes". The temptation case actually materialized
  (first H1.a pass in four runs) and the branch executed mechanically:
  revert in the Results commit, thresholds untouched (tuning tonight would
  be threshold-fishing; EXP-053e is a daylight design decision on this
  run's FP exemplars).
- **Draft-side metrics were statistically unchanged**, consistent with the
  single-variable claim: judge answer accuracy 0.5875 → 0.5704 (CIs
  overlap), extraction recall 0.5725 → 0.5503 (CIs overlap). The grading
  path runs after the draft; nothing upstream moved.
- **The asymmetric verdict mapping held.** Zero citations were `refuted` by
  the matcher (505 unsupported → `unverified`), as designed — absence of
  support in k=8 passages is not evidence of falsity. The FN drag persists
  (107 FN of 119 refuted) — the F-050/F-051 `refuted`-semantics
  recommendation stands unchanged.

## Relationship to prior findings

- **Extends F-051, does not reverse it.** F-051's NOT-DEPLOYABLE-at-L2
  verdict stands: the configuration that passed H1.a is reverted, and the
  shipped default reproduces the F-051 grading behavior. F-051 named the
  ungraded citation mass as the binding constraint; this finding measures
  what completing that path buys (H7 0.19 → 0.79, H1.a pass) and what it
  costs at mechanical-matcher precision (contract breach).
- **Refines F-051's suite-composition observation.** F-051 argued H1.b
  floors at ≈0.40 on the 20/50-lookup suite even under perfect kind
  labeling; with the citation path live, H1.b reached 0.6047 — the
  remaining mass is unsupported citations + prose, so the binding
  constraint moved from *structural grading gap* to *support verification
  precision + extraction recall*.
- **F-050's contract pillar gains a contrast case.** F-050/F-051: the
  verifier-tool channel holds its contract (0.0 n=9 → 0.0211 n=95). This
  run: pooling in a mechanical retrieval-trust channel breaks it (0.0886
  n=395). The contract discipline discriminates between grading mechanisms
  — which is exactly what it is for.
- **Campaign capstone**: with F-048 (steward, L1 pass) / F-049 (drafter,
  review-gated) / F-050 / F-051, the deployable-frontier picture is now a
  mechanism ledger, not a score: draft-and-formalize fails on two named,
  separable, open mechanisms (#3 precision, #4 recall), with two solved
  (#1 driver, #2 kind policy).

## Evidence links

- **EXP pre-reg + results**:
  `docs/exp/EXP-053d-research-assistant-citation-trust.md` (pre-reg commit
  `f9fb38c` — one SHA seals pre-reg + matcher + thresholds + default-True;
  Results + revert commit `a465416` — one SHA carries Results +
  default-False).
- **Run of record**: ExpRun `61b7da70285e` (pueue 183); trace
  `analysis/exp-053d/trace-61b7da70285e.jsonl`; checkpoint
  `analysis/exp-053d/checkpoint-61b7da70285e.json` (started
  2026-07-10T22:52:36Z, 400 cells).
- **Gates + bootstrap CIs**: `analysis/exp-053d/results.json` (per-arm
  block `arm-research-assistant`: H1.a 0.7232 [0.6842, 0.7622]; H1.b
  0.6047 [0.5789, 0.6290]; H2 0.0886 [0.0608, 0.1190], rubric 360/35/11/107;
  H5 0.5503 [0.5000, 0.6005]; judge accuracy 0.5704 [0.5201, 0.6206];
  applicable_claims 1,037, unavailable 2). H7 + verdict/verifier
  composition verified against the trace for this finding: 1,318 claims;
  768 retrieval_trust + 112 sympy + 131 z3 + 19 lean + 7 hypothesis
  applicable; 402/119/797 verified/refuted/unverified; retrieval_trust
  263 verified / 505 `no_supporting_passage`.
- **Smoke**: ExpRun `4103bad6fefb`, `analysis/exp-053d/smoke.json`
  (gate passed pre-dispatch).
- **The single variable + the revert**: `_grade_citation` +
  `citation_trust_enabled` in
  `packages/lab-bodies/src/lab/bodies/research_assistant/body.py`
  (`True` at `f9fb38c`; `False` at `a465416`, same file, 8-line diff).
- **Contamination (carried)**: `analysis/exp-053c/contamination.json`
  (amended metric |Δ|=0.04 PASS); carry-over justification in EXP-053d §H6.
- **Campaign parents**: `docs/exp/EXP-053-research-assistant-mvp.md`
  (`8d2183e9a101`), `docs/exp/EXP-053b-research-assistant-l2.md`,
  `docs/exp/EXP-053c-research-assistant-extractor-v2.md` (`010235cf26ce`),
  F-050, F-051.
- **Cost governance provenance**: ADR-026 ledger `ep4-20260710T194254Z-ae55`
  (documented in EXP-053c / F-051; unchanged here).

## Limitations & honest framing

- **`trust_level: raw`.** Single N=8 sweep per configuration; driver AND
  judge are cloud actors with no independent re-run/re-grade — even a
  passing result would cap at `validity_passed` per ADR-008, and this one
  did not pass. The campaign's four-run single-variable arc strengthens the
  *mechanism* decomposition, not any individual measurement.
- **The H1.a pass belongs to a reverted configuration.** It is evidence
  about driver capability under honest full-mass grading; it is NOT a
  deployable or scoreboard claim, and the shipped default cannot reproduce
  it. Any future citation of "research_assistant passed H1.a" without the
  H8 context is a misread of this finding.
- **H8's attribution is inferential at the per-path level.**
  `results.json` reports pooled FP only; the scoped-to-retrieval_trust FP
  was not separately computed in the run's analysis output. The attribution
  rests on (a) the verifier-tool stack + thresholds being byte-identical to
  053c's 0.0211 baseline and (b) retrieval_trust contributing ~65% of the
  verified volume. Extracting the 35 FP exemplars and splitting them per
  path is the first EXP-053e task; a surprising verifier-tool FP surge
  would route to the pre-registered "H2 fails with H8 passing" branch
  instead.
- **Rubric denominator vs trace**: 395 of the 402 trace-verified claims
  matched suite annotations for rubric grading (513 graded of 521
  verified+refuted); the 8 unmatched claims are outside the FP computation.
- **Judge-dependent axes** (answer accuracy, H5 annotation alignment, the
  carried H6 metric) rest on glm-5.2-cloud with no re-judge.
- **Hypothesis stratum: 7 applicable claims, no `n_examples` in the
  trace** — per the verifier-tier convention, no `property_correctness`-tier
  claim is made; counted in volume numbers only (same posture as F-051).
- **H6 is a carried verdict, not a fresh probe.** The carry-over
  justification was pre-registered (grading path runs after the draft;
  draft side byte-identical), with an explicit voiding condition that did
  not trigger. Stated so no reader mistakes this for an unprobed run.
- **The campaign-arc table conflates variables across steps** (driver,
  prompt, grading path) — it is a ledger of single-variable steps, each
  localized by its own EXP, not a single-variable attribution end-to-end.

## Recommendations

- **EXP-053e (pre-registered, daylight) is the named successor for
  mechanism #3**: held-out-calibrated matcher thresholds and/or an
  NLI-class support check, tuned on this run's 35 FP exemplars — with the
  same H8 guard. Explicitly deferred rather than tuned in-session to avoid
  threshold-fishing on the measurement that just fired the guard.
- **ADR-042 stays `proposed` — and this run is the strongest evidence yet
  for its design.** The contract guard rejected the first result that
  passed the headline gate. Record the passage-support concretization AND
  the mechanical-matcher refutation in the next ADR-042 revision; fold in
  the standing `refuted`-semantics amendment (107/119 FN).
- **`lab ask` stays experimental**, default `citation_trust_enabled=False`.
  The reverted configuration must not be re-enabled outside a pre-registered
  EXP.
- **Mechanism #4 (extraction recall ~0.55) is now co-binding** with #3:
  even a precision-fixed citation channel grades only what extraction
  surfaces. It has not moved across four runs and no run has targeted it;
  it needs its own single-variable EXP.
- **Do NOT open the L3 branch.** The pre-reg's ceiling branch (H8 pass +
  H1.a fail) did not obtain — H1.a passed. The named constraints are
  precision (#3) and recall (#4), not driver capability; L3 spend buys
  neither.
- **Independent re-grade of the frozen trace** (verifier layer + matcher,
  local re-run) remains the cheap trust-promotion path past the cloud cap,
  and doubles as the per-path FP split EXP-053e needs.

## Followups (none committed yet)

- EXP-053e pre-reg: citation-support precision — held-out-calibrated
  thresholds or NLI-class check; per-path FP split of this run's 35 FP
  exemplars as its first input.
- Extraction-recall EXP (mechanism #4, untouched at ~0.55 across four runs).
- ADR-042 revision: passage-support concretization + mechanical-matcher
  refutation + `refuted`-semantics amendment.
- Independent verifier-layer + matcher re-grade of the frozen trace (trust
  promotion; per-path FP audit).
- `hypothesis_check` `n_examples` recording (carried from F-051).
- Schema-constrained decoding EXP (EXP-053c H7-fail successor) — likely
  re-scoped now that H7 clears via the grading path; revisit against
  mechanism #4.

## Source artifacts

- EXP: `docs/exp/EXP-053d-research-assistant-citation-trust.md` (commits
  `f9fb38c` pre-reg / `a465416` Results+revert)
- Run of record: ExpRun `61b7da70285e`, pueue 183; smoke `4103bad6fefb`;
  trace + checkpoints under `analysis/exp-053d/`
- Results: `analysis/exp-053d/results.json`; smoke
  `analysis/exp-053d/smoke.json`
- Probe (carried): `analysis/exp-053c/contamination.json` (|Δ|=0.04 PASS)
- Calibration (inherited): `analysis/exp-053b/calibration.json`
- Body: `packages/lab-bodies/src/lab/bodies/research_assistant/`; spec
  `conf/agents/research-assistant.yaml`
- Suite: `docs/exp/_data/research-assistant-labself-v0.1.yaml` (frozen
  2026-07-10T04:24:40Z)
- Cost governance: ADR-026 ledger `ep4-20260710T194254Z-ae55` (provenance
  in EXP-053c / F-051)
- Campaign: EXP-053 / EXP-053b / EXP-053c; findings F-050, F-051

## Promotion history
- 2026-07-18: raw -> validity_passed (by Matt Rachlin)
