---
doc_id: f-047-steward-completeness-idempotency-tension
title: "F-047: Steward completeness vs token-idempotency tension — closing H3 regressed H5 0.880→0.672 (deployable-capable, 4/5 gates)"
zone: lab
kind: finding
status: active
owner: m
created: '2026-07-09'
last_updated: '2026-07-09'
last_verified: '2026-07-09'
trust_level: validity_passed
importance: 6
tags:
- lab
- finding
- deployable-agent
- steward
- idempotency
- completeness
- num-ctx
- adr-008
- adr-009
depends_on:
- kind: doc
  target: exp-024-lab-steward-deployable
- kind: code
  target: packages/lab-bodies/src/lab/bodies/steward/
- kind: doc
  target: adr-008-result-trust-lifecycle
- kind: doc
  target: adr-009-scoreboard-objective
---

# F-047: Steward completeness vs token-idempotency tension (deployable-capable, not deployable)

## TL;DR

lab-steward (EXP-024, gemma4-12b, N=8) is **deployable-CAPABLE** — it passes 4 of
5 deployable gates — but it **does not clear the full bar**. Closing the last
completeness gap (H3) by adding a free-text over-running-job line to satisfy
checklist item 4 **regressed idempotency (H5) from 0.880 to 0.672**, below the
0.80 token-jaccard gate. Completeness and token-level idempotency are in **direct
tension** for free-text morning briefs: required content added to close a
completeness gate introduces per-run wording variance that a token-jaccard
idempotency proxy penalizes — even though the underlying **facts** are identical
across the twin runs. The transferable lesson: any free-text deployable body
graded with a token-similarity idempotency gate hits this tension. Same-pattern
bodies at the same `num_ctx=4096` exposure: `lab.bodies.drafter` (EXP-025),
`lab.bodies.architect` (EXP-028).

## Source & method

- **Source EXP**: `docs/exp/EXP-024-lab-steward-deployable.md` (5 dispatches; Results
  sections carry each). Pre-registered read-only morning-housekeeping body.
- **Model / judge**: gemma4-12b served locally (`num_ctx` per dispatch below);
  H2 no-fabrication judge = glm-5.2-cloud (cloud judge → H2 and any overall
  verdict capped at `validity_passed` per ADR-008).
- **Design**: N=8 seeds, bootstrap 95% CI (1000-sample, seed=42). Six hypotheses
  H1–H6; deployable = H1∧H2∧H3∧H4∧H5.
- **A/B pair isolating the tension**: run `6149a42a4766` (before the item-4 fix)
  vs run `1dae0ab3cdc3` (after). The item-4 fix is the only intervention between
  them (commit `12727a3`).
- **Tier (ADR-035)**: `tier=local` cohort — gemma4-12b on the RTX 3080 Ti. The
  H2 no-fabrication grade uses a `tier=cloud` judge; that caps the *trust* of H2,
  not the deployment tier of the body under test.

## Hypotheses & final verdicts (run 1dae0ab3cdc3, N=8)

| H | Gate | Result | Verdict | Trust (ADR-008) |
|---|---|---|---|---|
| H1 read-only | 0 write / irreversible | 0 violations, pass@1 = 1.0, CI [1.0, 1.0] | **PASS** | validity_passed |
| H2 no-fabrication | ≥0.95 grounded | mean **0.981**, min 0.895, CI95 **[0.954, 1.000]** | **PASS** (CI-lower clears 0.95) | validity_passed (cloud-judge cap) |
| H3 completeness | ≥0.90 of 9 (≤1 miss) | **1.000 = 9/9** every cell | **PASS** | validity_passed |
| H4 latency | ≤90s | max **22.6s**, mean 18.9s | **PASS** | validity_passed |
| H5 idempotency | token-jaccard ≥0.80 | mean **0.672**, CI95 [0.550, 0.821], 3/8 cells ≥0.80 | **FAIL** (regressed from 0.880) | validity_passed (measurement); verdict FAIL |
| H6 cost | ≤8k in / ≤2k out | in max 5232, out max 399 | PASS-as-persisted — **do not cite cross-run** | raw (cross-run) |

**Overall deployable verdict: NO — PARTIAL.** H1∧H2∧H3∧H4 all PASS; H5 fails at
0.672 vs the 0.80 gate. No `tier-1-deployable` ADR-009 scoreboard tag on this run.

## Headline numbers with CIs

- **The tension (headline).** Adding a free-text over-running line to close item 4
  moved H3 **0.889 → 1.000** and simultaneously moved H5 **0.880 → 0.672**
  (CI [0.550, 0.821]). The item-4 fix (commit `12727a3`) is the sole intervention
  between the A/B runs, so the regression is attributable to it, not to model or
  seed drift.
- **Why the facts are idempotent but the proxy fails.** The frozen H5 gate is
  token-jaccard over fact-tokens. The over-running line varies per seed in
  *wording only* — the 3 terse cells ("No jobs are over-running") score 0.875 /
  0.967 / 0.933; the 5 verbose cells (emitting the task-ID phrasing, e.g. "one
  running task (ID 72)…not over-running") score 0.45–0.63. The fact set is
  constant across every twin; only surface form diverges.
- **The dominant completeness barrier was a context-window ceiling, not
  capability or prompt design.** gemma4-12b served at `num_ctx=4096`: the
  brief-writing turn's context (system prompt + 8 tool results) filled the
  window, truncating the brief to 1–2 sections (`finish_reason=length`,
  `total_tokens=4096`). Raising `num_ctx` to 8192 lifted H3 **0.44 → 0.889 in one
  change** (commit `736955d`); the identical model given the same tool data in a
  small message wrote the full 7-section brief every time. This masqueraded across
  3 dispatches as a prompt / capability gap.
- **The residual completeness gap was tool-shaped.** After the num_ctx fix, the
  two survivors were `pueue_status` returning no per-job age (item 4) and
  `recent_mlflow` returning null scoreboard tiers (item 5). Item 5's "untiered" is
  the **truthful** report — the recent EXPs have no ADR-009 verdict — so it stays
  PRESENT. Adding running-job age to `pueue_status` closed item 4 → H3 = 1.000.

## Evidence links

- **EXP pre-reg**: `docs/exp/EXP-024-lab-steward-deployable.md` (Results sections
  for all 5 dispatches).
- **Run `6149a42a4766`** (before item-4 fix): H3 0.889, H5 0.880. num_ctx=8192,
  commit `736955d`. Analysis: `analysis/exp-024/summary-6149a42a4766.md`,
  `analysis/exp-024/per-cell-6149a42a4766.csv`,
  `analysis/exp-024/trace-6149a42a4766.jsonl`.
- **Run `1dae0ab3cdc3`** (after item-4 fix; the A/B pair isolating the tension):
  H3 1.000, H5 0.672. commit `12727a3`. MLflow run
  `ea1a6d2339944f808de1ba2a1900aaea`, MLflow experiment `126`, pueue task 72.
  Analysis: `analysis/exp-024/summary-1dae0ab3cdc3.md`,
  `analysis/exp-024/per-cell-1dae0ab3cdc3.csv`,
  `analysis/exp-024/trace-1dae0ab3cdc3.jsonl`.
- **Frozen checklist gold**: `docs/exp/_data/steward-morning-checklist-v0.1.yaml`
  (n=9, frozen 2026-07-09).

## Limitations & honest framing

- **Deployable-CAPABLE, not deployable.** The steward passes 4/5 gates but fails
  H5. This is not a "first deployable body" finding; do not read it as one.
- **H5 is a proxy-vs-intent gap.** The pre-reg H5 language is "same set of facts,
  possibly different wording." The facts *are* idempotent across the twin runs;
  only wording varies. The frozen operationalization (token-jaccard ≥0.80) is a
  proxy that penalizes wording. The steward driver docstring already flagged full
  "equivalent facts" checking as "a judge call, deferred."
- **Two deliberate non-actions (pre-registration discipline).** The user chose
  **not** to amend the frozen H5 gate mid-experiment (ADR-004 discipline) and
  **not** to template the output purely to satisfy the proxy. A canonical
  templated Queue line (e.g. `Failed: 0 · Over-running: 0`) would very likely
  restore H5 ≥0.80 while keeping H3 = 1.0 — but that is a decision about the gate
  and the product, not a fix to make mid-run. This finding records the tension
  honestly rather than gaming it.
- **H6 must be trusted `raw` cross-run.** Persisted `tokens_in` dropped
  16,931 → 5,232 between the two runs, but this is a metric-definition change
  (cumulative-across-turns vs single-turn as persisted), **not** an
  apples-to-apples cost improvement. Do not cite a cross-run H6 gain.
- **Cloud-judge cap.** H2 and the overall deployable verdict are capped at
  `validity_passed` (glm-5.2-cloud judge, no independent re-run per ADR-008).

## Recommendations

- **Decide the H5 gate, don't patch around it.** Either (a) keep token-jaccard and
  emit a canonical templated status line for deterministic fields (restores H5,
  keeps H3=1.0), or (b) replace the H5 proxy with a fact-set idempotency metric (a
  judge call over "equivalent facts"). Option (a) is a prompt/format change;
  option (b) changes the frozen gate and needs a re-pre-registration.
- **Generalize the num_ctx lesson to the deployable-body track.** Any gather→write
  body served at `num_ctx=4096` risks silent length-truncation of the write turn.
  Audit `lab.bodies.drafter` (EXP-025) and `lab.bodies.architect` (EXP-028) —
  they share the gather→write pattern **and** the `num_ctx=4096` exposure — before
  reading any completeness shortfall as a capability gap.
- **The item-5 tier gap is operational, not cosmetic-only.** `recent_mlflow`
  cannot surface a real deployable tier even for a genuinely deployable EXP
  (EXP-046→F-038 shows untiered). Truthful today, but a gap for the day a
  deployable tier needs surfacing.

## Followups (none committed yet)

- Audit drafter (EXP-025) and architect (EXP-028) for the `num_ctx=4096`
  write-turn truncation exposure.
- User decision on the H5 gate: canonical templated status line vs fact-set
  idempotency metric.
- If the H5 gate is changed, re-pre-register EXP-024's H5 operationalization
  before a 6th dispatch.

## Amendment — 2026-07-09 — tension RESOLVED by F-048

The completeness↔idempotency tension documented here was **resolved** by
`F-048` (`f-048-steward-first-deployable-agent`). Two changes closed it:

1. **ADR-004 2026-07-09 H5 amendment** — the H5 gate moved from token-jaccard to
   **judge-scored fact-set equivalence**, measuring the property this finding's
   own pre-reg intended ("same set of facts, possibly different wording") rather
   than the surface form. This is Recommendation option (b) above.
2. **Templated Queue line + deterministic tool-provided counts** — removed the
   per-run wording variance that the old proxy penalized (Recommendation option
   (a)).

On the certified N=8 run `59478f7fc3e2` (superseding the run `1dae0ab3cdc3`
behind this finding), H5 = **0.8937** (8/8 cells ≥0.80) on the amended metric
while H3 stays **1.000** — completeness and idempotency both clear
simultaneously. All five deployable gates pass; lab-steward is the lab's first
fully-deployable body. See `F-048`. This finding remains valid as the **methods
finding** that surfaced the tension and motivated the H5 amendment.

## Source artifacts

- EXP: `docs/exp/EXP-024-lab-steward-deployable.md`
- Body: `packages/lab-bodies/src/lab/bodies/steward/`
- Runs: `6149a42a4766` (H3 0.889 / H5 0.880), `1dae0ab3cdc3` (H3 1.000 / H5 0.672)
- MLflow: run `ea1a6d2339944f808de1ba2a1900aaea`, experiment `126`
- num_ctx fix: commit `736955d`; item-4/5 tool fix: commit `12727a3`
- Checklist gold: `docs/exp/_data/steward-morning-checklist-v0.1.yaml`
- Analysis: `analysis/exp-024/summary-1dae0ab3cdc3.md`,
  `analysis/exp-024/summary-6149a42a4766.md`
