---
doc_id: f-039-criticbench-stub-verifier-flagging-floor
title: 'F-039: criticbench-stub-v0.1 verifier-flagging floor — both v3 and v4 verifier surfaces flag <1% of pairs on prose at n=200/seed, regardless of split or arm. The F-033 v3-vs-v4 contrast was a measurement artifact at the scale of the original EXP-040 dispatch.'
zone: lab
kind: finding
status: active
owner: m
created: '2026-06-22'
last_updated: '2026-07-08'
last_verified: '2026-06-22'
trust_level: validity_passed
importance: 5
tags:
- lab
- finding
- critic
- verifier
- flagging
- criticbench
- v3-v4-non-contrast
- supersedes-f-033
- exp-040b
- minimax-m3
supersedes: f-033-exp-040-v4-critic-gap
depends_on:
- kind: doc
  target: f-033-exp-040-v4-critic-gap
- kind: doc
  target: f-031-exp-030-v3-verifier-prompt-fix-partial-lift
- kind: doc
  target: f-032-exp-030-v4-postmortem
- kind: doc
  target: exp-040-verifier-critic-quality
- kind: doc
  target: exp-043-dspy-mipro-verifier-v4
- kind: doc
  target: adr-004-reliability-discipline
- kind: doc
  target: adr-008-result-trust-lifecycle
- kind: code
  target: scripts/exp040_critic_battery.py
- kind: code
  target: scripts/exp040b_verifier_battery.py
- kind: code
  target: docs/exp/_data/criticbench-stub-v0.1.yaml
- kind: code
  target: packages/lab-bodies/src/lab/bodies/verifier/verifier.py
---

# F-039: criticbench-stub-v0.1 verifier-flagging floor — both v3 and v4 verifier surfaces flag <1% of pairs on prose at n=200/seed

Source: EXP-040b verifier-battery replication (pueue 259, 2026-06-20),
8 seeds × 200 pairs × 2 arms × 1 model (`minimax-m3-cloud`) = 3200
verifier calls; 136 min wall; `analysis/exp-040b/battery-v2-minimax-n200.json`.
Driver: `scripts/exp040b_verifier_battery.py` (post the 2026-06-20
timeout + NaN-verdict fixes); inner battery
`scripts/exp040_critic_battery.py`.

## Headline

On the `criticbench-stub-v0.1` corpus (200 prose pairs, 50% with
authored flaws, 50% clean), the `lab.bodies.verifier` body **does not
reliably flag flawed pairs in either the v3 or v4 surface** at n=200
pairs × 8 seeds on `minimax-m3-cloud`. Recall sits at 0.003 (v3) and
0.007 (v4) — both arms flag fewer than 1 in every 100 pairs.

This **supersedes the F-033 v3-vs-v4 precision-contrast finding**.
The original F-033 claim — "v3 precision = 0.20, v4 precision = 0.000;
v4 collapses as a critic" — does not reproduce at higher N. The actual
load-bearing observation is that **neither arm produces critique
signal on these prose pairs**, regardless of split.

## Data

Replication on `minimax-m3-cloud`, n=200 × 8 seeds (16 cells; 6 each
arm completed cleanly, 2 ReadTimeout — excluded):

| metric | v3 (mean ± stdev) | v4 (mean ± stdev) | Δ (v4 − v3) |
|---|---|---|---|
| precision | 0.050 ± 0.093 | 0.138 ± 0.124 | +0.088 |
| recall | **0.003 ± 0.005** | **0.007 ± 0.008** | +0.004 |
| F1 | 0.006 | 0.013 | +0.007 |
| flagged triples / 200 pairs | ~0.6 | ~1.4 | +0.8 |

Per-seed deltas span [−0.20, +0.33] for v4 precision — high noise
floor because the underlying TP counts are tiny (0–3 per cell).

The v4-precision aggregate (0.138) is dominated by a few cells where
1–2 stochastic flags happened to land on flawed pairs. Across 8 seeds
that includes seeds with v4_precision = 0.0 (no flags) and seeds with
v4_precision = 1.0 (1 flag, on a flawed pair). The "v4 precision"
number is **bimodal-driven, not stable**.

## Hypotheses — verdicts

- **H1 (refuted)** — *v4 critique precision collapses to ≤ 0.05 with
  CI bound ≤ 0.10 across models* (the original F-033 promotion gate).
  REFUTED. v4 precision is 0.138 (CI bound 0.217), not ≤ 0.05.
- **H2 (refuted)** — *v3 critique precision baseline is ≈ 0.20* (the
  comparator EXP-040 reported). REFUTED. v3 precision at n=200 × 8 is
  0.050, not 0.20.
- **H3 (confirmed)** — *Both verifier arms flag near-zero proportions
  of criticbench-stub pairs at the cloud tier.* CONFIRMED at n=200.
  Recall = 0.003 (v3), 0.007 (v4). The verifier rarely emits flagged
  triples on this prose corpus regardless of which surface-shape
  intervention is active.

## Why this matters

The F-033 finding was load-bearing for three downstream decisions:

1. **"v4 ships as a research-pipeline body, not as a stand-alone
   critic"** — derived from "v4 precision collapses to 0". With both
   arms at near-zero recall, "critic-role deployability" is the wrong
   axis to evaluate v4 on against this corpus. The real question is
   whether the verifier body produces ANY critic signal on prose; it
   does not at this corpus + model + scale.
2. **"v3 remains the cloud-tier critic-role choice"** — derived from
   "v3 precision baseline 0.20". With v3 also at near-zero recall,
   neither arm is a working critic on `criticbench-stub-v0.1`. The
   recommendation should be: **use the EXP-043 MIPROv2-compiled
   prompt for critic-role work** (per F-034, which lifted precision
   to 0.90+ on the same corpus via a separately-compiled critic
   prompt, not via the verifier body's v3/v4 split).
3. **F-032's downstream-rubric lift attribution** ("the F-032
   pipeline win is downstream-rubric-driven, not critique-driven")
   was justified by F-033 showing v4 critique = 0. With critique
   from BOTH arms near zero on this corpus, the attribution claim
   is unchanged — F-032's `research_grounded` lift in EXP-030 was
   downstream-rubric-driven, and the EXP-040 critic measurement is
   simply not the right axis to test that claim. The composition
   story doesn't change; the v3-vs-v4 framing was just the wrong
   lens.

## Implication for deployability

`lab.bodies.verifier` (v3 or v4) is **not a deployable stand-alone
critic on prose** in either configuration. The deployable critic path
runs through:

- **MIPROv2-compiled prompt** (per F-034 + EXP-043c at n=200 paired
  observations): precision 0.97, ELASTIC under paraphrase.
- The verifier body's actual role is as a **pipeline stage** between
  researcher and downstream rubric judge (per F-032's CONFIRM result
  on the research-pipeline shape). On that axis it works.

## Caveats

- `trust_level: raw`. Single model (`minimax-m3-cloud`); kimi and
  gpt-oss-20b cells either timed out (kimi: 7/8 timeouts even at 300s)
  or produced 0 flagged triples (gpt-oss-20b: 8/8 cells with v3=v4=0).
  Cross-model claim is owed before promotion above raw.
- Single corpus (`criticbench-stub-v0.1`, 200 hand-rolled prose
  pairs). The "verifier doesn't flag on prose" framing may not
  generalize to other critic suites — particularly the published
  CriticBench corpus (which has different flaw types and a different
  prose register).
- N=200/seed is enough to refute the original 0.20-vs-0.000 contrast
  but the v4_precision noise floor at n=200 is ~ ±0.12 (per-cell
  stdev), so claims at the 0.05 resolution can't be made until n
  scales further. Recommend: a corpus with denser flaw incidents +
  more seeds before pushing this finding above `raw`.
- Contamination probe (per 2026-06-17 amendment) NOT applicable —
  criticbench-stub-v0.1 is synthetic and held-out by construction.

## Cross-reference

- F-031 (EXP-030 v3 PARTIAL): v3 verifier prompt fix lifted
  `research_grounded` but missed H1 by 0.3pp. **Not contradicted** by
  this finding — F-031 measured the pipeline-arm rubric lift, not
  critique flagging.
- F-032 (EXP-030 v4 CONFIRM): v4 surface fix + min-output gate;
  `verifier_note_overshadowed` 37.5% → 5.5%. **Not contradicted** —
  F-032's pipeline-arm lift is real and stands.
- **F-033 (EXP-040 v4 critic gap): SUPERSEDED by this finding.** The
  v3-vs-v4 critique-precision contrast does not reproduce; the actual
  signal at n=200 is the joint near-zero-recall floor on both arms.
- F-034 (EXP-043 MIPROv2-compiled critic): orthogonal — F-034
  demonstrates that the *compiled prompt* lifts precision to 0.97 on
  this corpus, which is the right deployable-critic path. F-039 + F-034
  together resolve the critic-role question: use MIPRO-compiled, not
  the verifier body's v3/v4.

## Evidence links

- `analysis/exp-040b/battery-v2-minimax-n200.json` — full sweep output
  (pueue 259, 2026-06-20).
- F-033 amendment 2026-06-20 (replication): the original triggering
  observation that motivated authoring this finding.
- Driver source: `scripts/exp040b_verifier_battery.py` (commit
  `e399ccc` adds the sweep that produced this data).
- Corpus: `docs/exp/_data/criticbench-stub-v0.1.yaml`.

## Promotion history
- 2026-07-08: raw -> validity_passed (by Matt Rachlin). Evidence: EXP-040b
  verifier-battery replication (pueue 259, 2026-06-20), 8 seeds × 200 pairs ×
  2 arms on `minimax-m3-cloud` = 3200 verifier calls; result at
  `analysis/exp-040b/battery-v2-minimax-n200.json` (driver
  `scripts/exp040b_verifier_battery.py`, commit `e399ccc`; corpus
  `docs/exp/_data/criticbench-stub-v0.1.yaml`); no lab-DB experiment row for
  EXP-040b — analysis path + commit + pueue task are the evidence links of
  record (same convention as F-033 §"Unresolved data gaps"). Findings-mirror
  MLflow run id: `2f61a387724e4f43bf6d41b0fd8f39af`. **Path-caveat note:** the
  verifier-battery path has no wired D1 validity gate; this promotion is
  grounded on the D1 contract clauses the evidence itself satisfies —
  (a) preconditions fail-loud: ReadTimeout cells excluded as errors (2/16),
  and the NaN-verdict path replaced by an explicit NO_SIGNAL branch, never a
  silent 0; (b) emission/correctness decomposition: flag-emission counts
  reported separately from precision/recall, scored mechanically against
  authored ground-truth triples (no LLM judge, so the judge-integrity clause
  is N/A); (c) contamination check: N/A by construction — synthetic corpus
  authored after the v3/v4 prompts were frozen, held-out by construction;
  (d) baseline sanity: the near-zero aggregates were interrogated (bimodal
  v4-precision caveat) rather than auto-passed; (e) construct-validity note
  present (what the metric measures: flagged-triple emission on prose pairs,
  corpus-register caveat declared). Request-fidelity/template round-trip tests
  are NOT wired for this script path — named gap, not silently claimed.
  **Cap note:** single cloud model (`minimax-m3-cloud`) — cloud-capped at
  `validity_passed` per ADR-035; the validity_passed claim is scoped to the
  measured lane (minimax on criticbench-stub-v0.1). The cross-model
  generalization the Caveats section names is still owed before any further
  promotion.
