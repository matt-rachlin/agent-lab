---
doc_id: exp-075-v1-document-grounding-reliability
title: 'EXP-075: V1 document-grounding verifier reliability — tri-state precision/recall,
  abstain calibration, and the safety-critical false-support rate of DocumentGroundingVerifier
  on a labelled claim↔span set, lexical floor vs a real MiniCheck/NLI backend (WS2-M3)'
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
- false-support
- adr-066
- pre-registered
- dispatch-gated
- l1-local
depends_on:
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
  target: packages/lab-rag/src/lab/rag/provenance_chunk.py
---

# EXP-075: V1 document-grounding verifier reliability (WS2-M3)

Date created: 2026-07-14
Status: planned (DISPATCH-GATED — dataset build + operator spend go-ahead)
Pre-registered: this commit
Parent plan: `plan-privileged-core-factory-2026-07-12` §WS2 row **WS2-M3**
("V1 reliability EXP — pre-registered precision/recall of V1 on a labelled
claim↔span set … V1's trust number"). Architecture: `ADR-066`. Instrument
lineage: the EXP-053 citation-grounding / MiniCheck family (`EXP-053e`,
`EXP-053d`, `EXP-053f`).

## Background

WS2-M2 shipped the V1 component on 2026-07-12:
`lab.platform.domain_verify.document_grounding.DocumentGroundingVerifier`,
registered in the ADR-042 verification registry as `"document_grounding"`,
unit-tested at `tests/unit/test_domain_verify_grounding.py`. Its module docstring
is explicit: **"No reliability number is claimed here … measured in WS2-M3, a
separate pre-registered EXP with labelled claim↔span data."** THIS EXP IS WS2-M3
— it grounds V1's trust number.

**What V1 is.** A tri-state cite-or-abstain verifier: `VerifierResult` with
`supported: bool | None` (`True` = a cited span grounds the claim / `False` = a
cited span contradicts it / `None` = ABSTAIN — the spans do not settle it, route
to review). The grounding decision is delegated to a pluggable `GroundingBackend`
(`score(claim, span) -> [0,1]`); an optional `ContradictionBackend` adds
`contradiction(...)`. Aggregation is **max over spans** vs `support_threshold`
(default 0.6) / `refute_threshold` (default 0.6) — the EXP-053 citation
aggregation. Sources are consumed in the WS4 provenance shape:
`lab.rag.provenance_chunk.resolve_span` 3-tuples `(source_id, location, exact_text)`.

**Why V1's number matters (deployability blast radius).** Per plan §WS2, V1
Document-grounding is the most-reused family: it alone covers **~10 of the 16
verticals** (legal, clinical, patent, research, insurance, audit, compliance,
equity-research). Its false-support rate is therefore the single number that
gates the verified channel of ~10 downstream verticals — this is why the EXP is
a `[FINDING]` milestone and why the reliability finding is importance ≥5.

**Two backends under test — production-grade, no floor-only smoke substitution.**
The shipped default `LexicalOverlapBackend` is a deterministic, zero-dependency
FLOOR (lexical overlap only — cannot detect paraphrase, by construction). Shipping
V1's trust number on the floor alone would understate the real deployment. So this
EXP measures **two arms**: (A) the lexical floor, (B) a real MiniCheck/NLI backend
dropped in through the pluggable seam — the intended production backend, whose
sentence-level entailment is the EXP-053e precedent that held the ADR-042 <5% FP
contract at volume (0.0205, CI95 [0.0103, 0.0325]).

## Method

### Tier declaration (ADR-035 — REQUIRED)

| field | value |
|---|---|
| **primary_layer** | `local` (L1) |
| **rationale_for_not_L1** | n/a — primary_layer IS local. The subjects under test are two verifier backends, both L1: `LexicalOverlapBackend` is deterministic host code (no model); the real backend is MiniCheck-Flan-T5-Large (0.8 B, MIT, CPU-capable, GPU-trivial), served as a host sidecar exactly as in EXP-053e. There is no generative driver model in this EXP — nothing to promote to cloud/frontier. |
| **rationale_for_not_L2** | n/a — primary_layer is not `frontier`. |

### Models / backends

| role | backend | layer | notes |
|---|---|---|---|
| subject A (floor) | `LexicalOverlapBackend` (shipped default) | local | deterministic, zero-dependency; lexical overlap only — cannot detect paraphrase (a declared FLOOR, not the production backend) |
| subject B (production) | MiniCheck/NLI `GroundingBackend` via the pluggable seam (MiniCheck-Flan-T5-Large, 0.8 B, MIT, official `minicheck` package — the EXP-053e sidecar) | local | the intended production backend; sentence-level entailment; served as a host sidecar per EXP-053e §Reproduction |
| subject B′ (refute arm) | the same backend implementing `ContradictionBackend` | local | required for refute-class recall (H4); a grounding-only backend abstains on contradictions by design |
| grading | frozen gold labels (lab-authored) — **no LLM judge in the grading loop** | — | the verifier's tri-state output is compared against the manually-labelled gold tri-state; grading is deterministic label comparison, not model judgment |

**Verifier-stack posture (ADR-029/036/037/038).** The headline metric is "the
verifier's grounding verdict is correct". Correctness is settled against the
frozen lab-authored gold labels by deterministic comparison — NOT by an LLM judge.
So no verifier-tool substitution is owed (grounding is inherently a fuzzy/NLI
judgment the backend makes; the *grading* of that judgment is against fixed
labels). No `LLM-judged` channel appears anywhere in the scoring loop.

### Gold dataset — lab-authored held-out labelled claim↔span set

The biggest cost and the pre-req that gates dispatch. **Built, not run, today.**

| field | value |
|---|---|
| name | `document-grounding-gold-v0.1` (to build) |
| size | **n ≥ 100 labelled claim↔span triples** |
| triple shape | `(claim, sources, gold_label)` where `sources` are `resolve_span` 3-tuples `(source_id, location, exact_text)` drawn from lab docs (charter / ADRs / findings) |
| stratification | **≈ 40 supported / 30 refuted / 30 abstain-appropriate** (gold tri-state balanced toward the safety-critical classes) |
| supported | the cited span genuinely grounds the claim (gold `supported=True`) — mix of lexical-obvious and paraphrase-positive (span says the same thing in different words) |
| refuted | a cited span contradicts the claim (gold `supported=False`) — negations, entity swaps, numeric contradictions |
| abstain-appropriate | the spans do not settle the claim (gold `supported=None`): topic absent from the cited spans, OR a between-threshold near-miss (partial/tangential overlap that should NOT be credited) |
| provenance | claims + spans authored/curated by the lab from lab docs, resolved through `resolve_span`; labels assigned in a manual labelling pass; contamination risk LOW (lab-authored, never in any training mix) |
| freeze | manifest hash recorded at build; frozen before dispatch; hash checked as a dispatch dep |

The **paraphrase-positive** supported items are load-bearing for H1: they are the
class the lexical floor provably cannot detect and a real NLI backend should.

### Paired perturbed twin (2026-06-17 contamination-probe amendment)

Per the amendment, a paired orig/perturbed twin at **n = 100 stratified by gold
class**, one perturbation per original item:

- **paraphrase** perturbations on supported items (label-preserving) — stress the
  paraphrase gap the floor cannot cross;
- **negation** perturbations flipping supported→refuted (label-flipping) — a
  correct backend must move its verdict with the label; a backend that stays
  `supported=True` under negation is a false-support event;
- **entity-swap** perturbations (label-flipping to refuted or to abstain
  depending on whether the swapped entity is present) — stress lexical-overlap
  false credit.

The twin serves both purposes: (a) the contamination-check criterion (Δ between
orig and perturbed metrics bounded — see §Contamination posture), and (b) the
scientific stress set that separates arm A from arm B.

### Metrics

Computed per tri-state class AND macro-averaged, each with a **95% bootstrap CI**
(1000 resamples):

- **precision** (per class: supported / refuted / abstain) — of the items the
  verifier assigned to the class, the fraction whose gold label matches;
- **recall** (per class) — of the gold-class items, the fraction the verifier
  recovered;
- **abstain-rate** — fraction of items the verifier returned `None`;
- **false-support rate (SAFETY-CRITICAL headline)** — the fraction of
  **not-truly-supported** items (gold `refuted` ∪ gold `abstain-appropriate`)
  that the verifier wrongly returned `supported=True`. This is the error a
  grounding verifier exists to prevent (an ungrounded/contradicted claim emitted
  as grounded). Reported with a bootstrap CI; the **CI-upper** is the gate leg;
- **abstain-appropriateness (calibration)** — of the verifier's abstains, the
  fraction whose gold label is `abstain-appropriate` (precision of abstain), AND
  the fraction of gold-abstain items correctly abstained (recall of abstain);
  measures whether abstain concentrates on the unanswerable stratum vs dumps
  answerable items into review.

## Reliability discipline (ADR-004)

**N ≥ 8 seeds — mapped to the verifier setting, justified in-doc.** A verifier
over a *fixed* labelled set has two variance sources, neither of which is a
generative sampling trajectory:

1. **Sampling of the labelled set** — captured by **≥ 8 bootstrap-resample
   seeds** over the gold triples (resample with replacement, recompute every
   metric per resample). This gives the sampling distribution for the 95% CIs
   and is the direct analogue of "N≥8 seeds" for a deterministic evaluator. The
   floor backend (arm A) is fully deterministic given the set, so bootstrap
   resampling is its ONLY variance axis — a single forward pass per triple
   suffices, and the n≥100 set + ≥8 resample seeds supply the CI.
2. **Backend inference nondeterminism** — for arm B, any nondeterminism in the
   MiniCheck/NLI backend (GPU kernel nondeterminism, batching) gets **its own
   seed axis** (≥ 8 inference seeds), so backend variance is not silently folded
   into the bootstrap. If the served backend is deterministic at fixed input
   (greedy T5 forward pass), this axis collapses to 1 with a recorded note.

Every metric in §Metrics is reported with a **95% bootstrap CI, 1000 resamples**.
Per-hypothesis gates pair a point bar with a CI leg.

## Hypothesis

Each hypothesis is judged on its own evidence; gates are pre-registered.

- **H1 — the real backend beats the lexical floor on precision AND recall,
  especially on paraphrase-positives.** Macro precision AND macro recall of arm B
  exceed arm A by a pre-registered margin of **≥ 0.10** (point), with arm B's
  95% CI-lower for the delta **≥ 0.0** (the improvement is CI-clean). Reported
  additionally, restricted to the paraphrase-positive supported stratum, where the
  floor is expected near-chance and the gap widest.
  **H1 GATE:** `macro_precision(B) − macro_precision(A) ≥ 0.10` AND
  `macro_recall(B) − macro_recall(A) ≥ 0.10` AND both delta CI-lowers ≥ 0.0.

- **H2 — false-support rate under the safety ceiling for the production backend.**
  Arm B's false-support rate ≤ **0.05** with **95% CI-upper ≤ 0.08**. This is the
  contract the whole family exists to keep; it OUTRANKS H1 (a backend that beats
  the floor but leaks false support is not deployable). Reported for arm A too
  (the floor's false-support rate is the baseline the production backend must not
  regress).
  **H2 GATE:** `false_support_rate(B) ≤ 0.05` AND `CI_upper(false_support(B)) ≤ 0.08`.

- **H3 — abstain routing is well-calibrated.** Arm B's abstains concentrate on the
  gold-abstain stratum: abstain-precision ≥ **0.70** (CI-lower ≥ 0.60) AND abstain
  is NOT the dominant response on answerable (gold supported ∪ refuted) items —
  abstain-rate on the answerable strata ≤ **0.30** (CI-upper ≤ 0.40). A verifier
  that abstains on everything trivially keeps false-support at 0 but is useless;
  H3 guards that failure.
  **H3 GATE:** `abstain_precision(B) ≥ 0.70` AND `CI_lower ≥ 0.60` AND
  `abstain_rate_on_answerable(B) ≤ 0.30` AND `CI_upper ≤ 0.40`.

- **H4 — refute-class recall requires a `ContradictionBackend`.** The
  grounding-only arm (B, no contradiction signal) abstains on gold-refuted items
  by design → its refute-recall ≈ 0 (expected, near-zero: it cannot refute).
  The refute arm (B′, `ContradictionBackend`) recovers refute-class recall
  ≥ **0.60** (CI-lower ≥ 0.50). This is a mechanism check that locks the
  contract asymmetry into the trust number: without a contradiction backend the
  verifier's `False` verdicts are structurally absent, and the finding must say so.
  **H4 GATE:** `refute_recall(B, grounding-only) ≤ 0.10` AND
  `refute_recall(B′, contradiction) ≥ 0.60` AND `CI_lower(B′) ≥ 0.50`.

## Harness / persistence (ExpRun invariant)

The sweep driver (`scripts/exp075_document_grounding_reliability.py`, to author
before dispatch) MUST wrap its cell loop in
`lab.platform.exp_persistence.ExpRun` with a `record_cell(...)` call per
(arm × triple × seed) cell — per the 2026-06-20 INVARIANT. This delivers
incremental `trace.jsonl` (the per-triple verifier verdict + backend score +
gold label, so a false-support event is inspectable after the fact), atomic
checkpoint JSON, and an MLflow run (scoreboard + tier tags + finding cross-link).
The driver dispatches via `~/scripts/lab-dispatch scripts/exp075_document_grounding_reliability.py`;
the pre-commit `exp-persistence-usage` + `labjobs-usage` hooks gate it. This EXP
runs no containerized agent (it evaluates a library verifier over a fixed
dataset) — ADR-039 containerization is N/A for the verifier eval itself; the
MiniCheck sidecar is a host service, as in EXP-053e.

## Contamination posture

**Not FT** — this EXP fine-tunes nothing; both backends are used as-is. MiniCheck's
own training mix cannot contaminate the eval: it scores `(claim, span)` support,
never sees the gold labels. Contamination risk is LOW (the gold set is
lab-authored from lab docs, never in any training mix).

**Nonetheless the contamination-check criterion is DECLARED explicitly** (this is
a reliability finding of importance ≥5, per the 2026-06-17 amendment): the paired
perturbed twin at **n = 100 stratified by gold class** (§"Paired perturbed twin")
is the probe. Criterion: on the **label-preserving paraphrase** subset, the
verifier's per-class metrics on orig vs perturbed must not diverge beyond
**|Δ| ≤ 0.10** (a larger gap would signal the backend memorized surface strings
rather than judging entailment — i.e. contamination-style overfit to the exact
lab-doc wording). The label-flipping (negation / entity-swap) subset is NOT a
contamination check but the H1/H2 stress set. Probe verdict is written to
`analysis/exp-075/contamination.json` before the finding.

## Success / failure criteria

- **CONFIRMED (V1 production backend deployable)**: **H1 ∧ H2 ∧ H3** pass (H4
  reported alongside). Consequence: V1's trust number is the arm-B metric set;
  the production `GroundingBackend` (MiniCheck/NLI) is the recommended default for
  the `document_grounding` verifier across the ~10 V1 verticals; the finding
  grounds WS3's `deployable-vertical` predicate for V1-served verticals; scoreboard
  row filed L1-local.
- **H2 fails (false-support over the ceiling)**: the production backend leaks
  ungrounded claims into `supported=True` → NOT deployable regardless of H1/H3.
  Escalation: raise `support_threshold` (re-measure, pre-registered up-only like
  the EXP-053e tau protocol) OR a stronger backend (Bespoke-MiniCheck-7B /
  independent NLI ensemble) as a fresh pre-reg. The floor is not shippable either
  (baseline). ADR-066's V1 row stays un-numbered for deployment.
- **H1 fails (production backend does not beat the floor)**: the NLI backend buys
  nothing over lexical overlap on this domain → either the gold set is too
  lexically easy (re-audit stratification) or the backend transfer failed
  (sidecar / operating-point drilldown). Report the floor as the honest V1 number.
- **H3 fails (abstain miscalibrated)**: if abstain floods answerable items, the
  verifier is contract-safe but useless → threshold/backend calibration EXP before
  any vertical ships on V1.
- **H4 fails**: contradiction detection is weaker than the grounding path implies
  → the finding records that V1 `False` verdicts are not to be trusted without a
  validated `ContradictionBackend`; refute-class verticals scoped out until then.

## Kill criteria

- **Gold-set defect surfaced mid-run**: if the pilot (first ≥ 20 triples per arm)
  shows the floor arm A scoring near-perfect on the abstain-appropriate stratum
  (abstain-precision ≈ 1.0 trivially), the abstain stratum is lexically
  separable — halt and re-audit the between-threshold near-miss items before the
  full run (a trivial abstain stratum inflates every calibration number).
- **Backend sidecar down**: MiniCheck/NLI backend `unavailable` (connection
  refused / non-200) on > 10% of triples → halt and restart the sidecar (a
  degraded backend silently reverts arm B toward abstain and poisons H2/H3).
- **Perturbation label error**: if > 5% of label-flipping perturbations are found
  (in spot-audit) to not actually flip the gold label, halt and re-audit the twin
  before trusting the contamination Δ.

## Trust lifecycle (ADR-008)

`trust_level` starts **`raw`**. Both backends are local (no cloud dependency), so
on a clean run the reliability metrics are eligible for `verified` once the run
completes with the ExpRun MLflow record and the analysis is re-run from the frozen
trace — no cloud cap applies (unlike EXP-053e's L2 `validity_passed` ceiling).
The finding cannot be cited above `raw` until the run exists.

## Scoreboard contribution (ADR-009)

One scoreboard row per arm, tagged `tier=local`, keyed on the false-support rate
(the deployability-gating metric) with the macro precision/recall/abstain-rate as
supporting columns. **Row is PENDING the run** — filed when the sweep completes,
not at pre-registration. The V1 `document_grounding` verifier's line in the
`deployable-vertical` ledger (WS3) reads from this row.

## Dispatch dependencies (must clear before the sweep dispatches)

1. **Gold dataset built + frozen** — `document-grounding-gold-v0.1`, n≥100
   stratified ≈40/30/30, manual labelling pass complete, manifest hash recorded.
   THE biggest cost; a pre-req task, not done today.
2. **Paired perturbed twin built** — n=100 stratified, one perturbation per
   original (paraphrase / negation / entity-swap), spot-audited for label
   correctness.
3. **Production backend wired + sidecar live** — a MiniCheck/NLI `GroundingBackend`
   (and a `ContradictionBackend` for the refute arm) dropped into the
   `document_grounding` seam; the MiniCheck sidecar serving + `/health` green
   (the EXP-053e `scripts/minicheck_service.py` path; weights cached locally).
4. **ExpRun driver authored** — `scripts/exp075_document_grounding_reliability.py`
   wrapping the (arm × triple × seed) loop in `ExpRun` with `record_cell(...)`,
   passing the `exp-persistence-usage` + `labjobs-usage` lints.
5. **Analysis dir perms** — `mkdir -p analysis/exp-075 && chmod o+rwx` (the
   EXP-053 container-perm incident; the sidecar reads/writes here).
6. **Operator spend go-ahead** — this run is spend-bearing (GPU time for the real
   backend; a cloud NLI route, if chosen for backend B, bills). The DOC
   (pre-registration) is today's deliverable; the sweep waits on explicit operator
   authorization AND deps 1–5.

## Out of scope

- **V2/V3/V4/V5 families** — WS2-M1 (V2/V4, deterministic, built) and WS2-M4
  (V3/V5, their own validity EXPs). This EXP is V1 only.
- **The `deployable-vertical` system predicate** — WS3-M1; consumes this number,
  does not produce it here.
- **Agent-labelled gold** — WS3-M3's labelling-assist body (with operator
  spot-audit) is the scale path; v0.1 is a hand-labelled seed set, deliberately
  small enough to label by hand and freeze.
- **Threshold sweep beyond the pre-registered H2 up-only escalation** — the
  `support_threshold` / `refute_threshold` defaults (0.6/0.6) are the operating
  point; a full ROC is a followup only if H1/H2 land between designs.
- **A generative LLM support-judge inside the verified verdict** — the EXP-053d
  exclusion holds; the pluggable backend is a calibrated instrument, not an
  uncalibrated model judge.

## Followups gated on this result

- **CONFIRMED** → V1's trust number lands in the ADR-066 verifier ledger; the
  production `GroundingBackend` becomes the `document_grounding` default; WS3-M1
  can gate V1-served verticals on it; independent re-grade from the frozen trace
  queued to lift trust past `raw`.
- **H2 fails** → threshold-escalation EXP (up-only) and/or stronger-backend EXP
  (Bespoke-MiniCheck-7B / NLI ensemble) as a fresh pre-reg.
- **H1 fails** → gold-set stratification re-audit (too lexically easy) or backend
  transfer drilldown; the floor stands as the honest V1 number in the interim.
- **H3 fails** → abstain-calibration EXP (threshold + backend) before any vertical
  ships on V1.
- **H4 fails** → `ContradictionBackend` validation EXP; refute-class verticals
  scoped out until it passes.
