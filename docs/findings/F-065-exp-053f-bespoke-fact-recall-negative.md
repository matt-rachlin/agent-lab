---
doc_id: f-065-exp-053f-bespoke-fact-recall-negative
title: >-
  F-065: EXP-053f's Bespoke verifier missed the <5% FP contract and fact-level
  scoring did not rescue recall — negative readout from 363 persisted cells;
  ACCEPT-KILL, no rerun
zone: lab
kind: finding
status: active
owner: m
created: '2026-07-15'
last_updated: '2026-07-15'
last_verified: '2026-07-15'
trust_level: raw
importance: 6
confidence: medium
experiment_slug: EXP-053f
run_ids:
- 63098744d7234fb4ac078931abb1f9c4
tags:
- lab
- finding
- research-assistant
- verifier-grounded
- bespoke-minicheck
- fact-level-recall
- negative-result
- kill
- no-rerun
- l2-cloud
- adr-008
- exp-053f
depends_on:
- kind: doc
  target: exp-053f-research-assistant-fact-recall-bespoke
- kind: doc
  target: f-052-research-assistant-citation-trust-guard-fired-reverted
- kind: doc
  target: adr-004-reliability-discipline
- kind: doc
  target: adr-008-result-trust-lifecycle
- kind: code
  target: scripts/exp053_research_assistant.py
- kind: code
  target: scripts/research_assistant_cell.py
- kind: artifact
  target: analysis/exp-053f/results.json
---

# F-065: EXP-053f — Bespoke missed the FP contract and fact-level scoring did not rescue recall

trust_level: **raw** — one partial N=8 run, with cloud driver and cloud judge,
without a held-out reproduction or independent refutation battery. ADR-008
defines completed numbers as `raw` and requires held-out reproduction before
`reliability_confirmed` (`docs/adr/ADR-008-result-trust-lifecycle.md:54-67`).

Date: 2026-07-15

Source: EXP-053f, pre-registered at commit `7aac490b4bf96aef061f56e96c38f606ed4d5d05`;
MLflow run `63098744d7234fb4ac078931abb1f9c4`, ExpRun `93b5498c6b7d`.

## Result

EXP-053f tested two proposed escapes from the EXP-053e walls: whether a
fact-level recall instrument would reveal coverage hidden by compound gold
claims, and whether Bespoke-MiniCheck-7B could widen citation verification while
retaining ADR-042's <5% false-positive contract. The pre-registered design and
gates are recorded in
`docs/exp/EXP-053f-research-assistant-fact-recall-bespoke.md:82-129,301-382`.

The answer is negative on both mechanisms:

- **Fact-level scoring did not rescue recall.** H5b fact recall is **0.4766**,
  CI95 **[0.4306, 0.5223]**, below both the ≥0.80 mean gate and ≥0.70 CI-lower
  gate. Claim-level H5 is **0.5967** [0.5442, 0.6492], so H5b is 12.0pp lower,
  not ≥10pp higher. The pre-registered granularity-rescue hypothesis is refuted
  (`analysis/exp-053f/results.json:33-41`;
  `docs/exp/EXP-053f-research-assistant-fact-recall-bespoke.md:329-341`).
- **The verified channel missed its precision contract.** Pooled H2 FP is
  **0.0709**, CI95 **[0.0570, 0.0848]**, so even the CI lower bound is above the
  <0.05 gate (`analysis/exp-053f/results.json:50-71`). A path-specific trace
  audit finds Bespoke retrieval-trust at **93 / 1,088 = 0.0855 FP** among
  assessable verified claims (995 supported, 93 context-wrong; 278 additional
  verified claims unassessable and excluded per the pre-reg). Source: ExpRun
  `93b5498c6b7d`, paired using the emitted ordering documented at
  `scripts/research_assistant_cell.py:202-225,266-281`.
- **H1.a passed but the deployable conjunction did not.** Verifier-grounded
  accuracy is **0.8161** [0.7963, 0.8340], while H1.b ungraded rate is **0.3876**
  [0.3709, 0.4046] and fails both its mean and CI legs. H2 and H5b also fail, so
  the pre-registered conjunction cannot pass
  (`analysis/exp-053f/results.json:9-17,57-71`;
  `docs/exp/EXP-053f-research-assistant-fact-recall-bespoke.md:387-411`).

H3 and H4 were not measured in this run: their aggregate values are null and
their false flags must not be read as empirical failures
(`analysis/exp-053f/results.json:2-7,14-15`). H6 was carried from EXP-053c rather
than freshly probed (`docs/exp/EXP-053f-research-assistant-fact-recall-bespoke.md:342-355`).

## Persistence and operational gate

The usable run contains **363 real, error-free cell records**, not 400 and not a
summary-only estimate. Three independent surfaces agree:

1. `/data/lab/code/analysis/exp-053f/trace-93b5498c6b7d.jsonl` has 365 records:
   one `run_start`, 363 cells, one `run_end`; SHA-256
   `8526a83ebe684d2b27590ce16bbeb0f306d7a0f7f1a8eb4302f72b395eedf7ba`.
2. `checkpoint-93b5498c6b7d.json` records `n_cells=363` and contains 363 cell
   summaries; SHA-256
   `9935028f3fb0ac24deb3f7f8ed67c0a7b7805f31ac50929389f58f8627a27da6`.
3. MLflow run `63098744d7234fb4ac078931abb1f9c4` records `n_cells=363`; the
   committed aggregate independently reports 363/400 and zero errors
   (`analysis/exp-053f/results.json:25-32,48`).

The run stopped because mean wall time reached **147.57 s/cell**, exceeding the
pre-registered 120 s/cell kill after 363 cells. This was not a poisoned
infrastructure result: all 363 cells have no cell error, and only 2 of 2,576
applicable claims were unavailable (`analysis/exp-053f/results.json:20-32`).

The earlier MLflow runs in experiment 142 are excluded: run
`e59e7a00bbe24078a3860300df080cd9` persisted 400 rows with 248 errors, and run
`d683ae3b377042659346652719c3f439` persisted 50/50 errors. Their committed
diagnostic artifacts are
`analysis/exp-053f/results-run1-poisoned-pooltimeout.json:25-32` and
`analysis/exp-053f/results-run2-poisoned-pghba.json:25-32`; neither contributes
a cell to this finding.

## Gate outcome and decision

| gate | threshold | result | verdict |
|---|---|---|---|
| H1.a grounded accuracy | mean ≥0.70; CI-lower ≥0.60 | 0.8161 [0.7963, 0.8340] | PASS |
| H1.b ungraded rate | mean ≤0.30; CI-upper ≤0.40 | 0.3876 [0.3709, 0.4046] | FAIL |
| H2 pooled verifier FP | <0.05 | 0.0709 [0.0570, 0.0848] | FAIL |
| H5 claim recall | mean ≥0.80 | 0.5967 [0.5442, 0.6492] | FAIL |
| H5b fact recall | mean ≥0.80; CI-lower ≥0.70 | 0.4766 [0.4306, 0.5223] | FAIL |
| wall-clock kill | mean >120 s after ≥30 cells | 147.57 s after 363 | FIRED |

Thresholds are from the pre-registration
(`docs/exp/EXP-053f-research-assistant-fact-recall-bespoke.md:298-381,449-467`);
results are from `analysis/exp-053f/results.json:9-29,33-71`.

**Decision: ACCEPT-KILL. Spend no further compute on EXP-053f.** Even assigning
every unobserved H5b value a perfect 1.0 would yield a full-400 mean of only
0.525, below the 0.80 gate (computed directly from the 363 H5b values in ExpRun
`93b5498c6b7d`). The remaining cells therefore cannot reverse the
deployable-conjunction verdict, and the wall-clock guard already performed its
intended cost-control role. This executes the recorded 2026-07-15 user decision
(`analysis/campaign-2026-07-14/campaign3-assessment-2026-07-15.md:701-708`).

## Trust and human-only boundary

`trust_level` stays **`raw`**. The run is pre-registered and contains N=8-style
sampling across most of the matrix, but it is partial, cloud-driver/cloud-judge,
and lacks the held-out reproduction and independent refutation battery required
for higher ADR-008 rungs
(`docs/adr/ADR-008-result-trust-lifecycle.md:54-76`). The negative result is
operationally decisive under its pre-registered gates; that does not inflate its
epistemic certification.

No backward trust transition was executed. A 2026-07-15 query of Postgres `lab`
found experiment 156 (`EXP-053f`) still marked `planned` and found zero
`experiment_runs` rows for it, so no existing run-level trust row needs a
downgrade. The exact audit query was `SELECT e.experiment_id, e.slug, e.status,
count(r.run_id) FROM experiments e LEFT JOIN experiment_runs r USING
(experiment_id) WHERE e.experiment_id=156 GROUP BY e.experiment_id, e.slug,
e.status;`; it returned `156 | EXP-053f | planned | 0`. If a later
mirror/backfill labels this run above `raw`, the human must record the backward
transition and downstream-consumer quarantine under ADR-008; an agent must not
perform it
(`docs/adr/ADR-008-result-trust-lifecycle.md:94-102`). The EXP document metadata
is reconciled to `complete` in this change; the registry row remains an external
metadata-sync item, not evidence of a pending run.

## What this result does not establish

- It does not establish H3 or H4; those arms were intentionally omitted and the
  aggregate values are null (`analysis/exp-053f/results.json:2-7`).
- It does not independently re-establish H6; that verdict is carried from
  EXP-053c under the pre-registered post-draft justification
  (`docs/exp/EXP-053f-research-assistant-fact-recall-bespoke.md:342-355`).
- It does not certify a general verdict on Bespoke-MiniCheck-7B; the measured
  scope is this frozen lab-self suite, retrieval context, claim distribution,
  and three-way judge instrument, with internal-research license posture
  (`docs/exp/EXP-053f-research-assistant-fact-recall-bespoke.md:228-255`).
