---
doc_id: f-033-exp-040-v4-critic-gap
title: 'F-033: EXP-040 v4 critic-gap — verifier v4 critique precision collapses to 0.000 vs v3 0.20 on criticbench-stub; H1 FAIL, H2 PASS; surface-fix biases v4 toward preserving researcher output and away from emitting flagged triples'
zone: lab
kind: finding
status: superseded
owner: m
created: '2026-06-19'
last_updated: '2026-07-08'
last_verified: '2026-06-19'
tags:
- lab
- finding
- verifier
- critic
- criticbench
- exp-040
- adr-014
- composition
- cloud
- critic-gap
depends_on:
- kind: doc
  target: exp-040-verifier-critic-quality
- kind: doc
  target: f-032-exp-030-v4-postmortem
- kind: doc
  target: f-031-exp-030-v3-verifier-prompt-fix-partial-lift
- kind: doc
  target: adr-014-composition-multi-agent
- kind: doc
  target: adr-004-reliability-discipline
- kind: code
  target: packages/lab-bodies/src/lab/bodies/verifier/verifier.py
- kind: code
  target: conf/sweep/exp-040-verifier-critic-quality.yaml
- kind: doc
  target: adr-009-scoreboard-objective
- kind: doc
  target: exp-030-comp-composition-with-cloud-winners
- kind: doc
  target: exp-043-dspy-mipro-verifier-v4
- kind: doc
  target: adr-008-result-trust-lifecycle
- kind: code
  target: scripts/exp040b_verifier_battery.py
- kind: doc
  target: f-039-criticbench-stub-verifier-flagging-floor
superseded_by: f-039-criticbench-stub-verifier-flagging-floor
---

## Retracted (2026-07-08)

This finding's headline claim (v3 critique precision 0.20 → v4 0.000; "v4
collapses as a critic") was refuted by its own pre-registered replication
path: the 2026-06-20 n=200 × 8-seed re-run on the same model
(`analysis/exp-040b/battery-v2-minimax-n200.json`, pueue 259) measured
v3=0.050, v4=0.138 — the opposite direction. The v3-vs-v4 contrast was a
measurement artifact at the scale of the original EXP-040 dispatch. The
durable observation (both arms flag <1% of pairs on this prose corpus) is
carried by the successor finding
[F-039](F-039-criticbench-stub-verifier-flagging-floor.md)
(`supersedes: f-033-exp-040-v4-critic-gap`). Retracted per the F-008
retraction precedent; preserved for history — the amendment trail below is
the chain of custody for the refutation.

# F-033: EXP-040 v4 — verifier v4 fails as a critic; surface-fix bias collapses critique precision to 0.000

trust_level: retracted

Date: 2026-06-19
Source: EXP-040 verifier-critic-quality battery (`conf/sweep/exp-040-verifier-critic-quality.yaml`, commit `ca4934f`). Suite: `verifier-critic-v0.1` (criticbench-stub, synthetic, held-out, n=200 pairs × 8 seeds, 2 arms = 3,200 cells). Single model `minimax-m3-cloud`.

## TL;DR

EXP-040 grounds v4's "deployable critic" claim against a CriticBench-aligned held-out suite and shows the **opposite** of what F-032's downstream rubric lift implied: v4's critique precision **collapses to 0.000** vs v3's **0.20** (H1 FAIL, gate was ≥+0.10), while recall holds within the H2 guard (H2 PASS, ≤5pp drop). The two body-level changes that drove F-032's pipeline win — `_split_verification_note` strip + `_apply_min_output_gate` researcher-fallback — **bias v4 toward preserving the researcher's output and away from emitting flagged-triple critiques at all**. As a critic body in isolation, v4 is a regression; as a pipeline stage feeding a downstream rubric, it is the F-032 win. The F-032 lift is downstream-rubric-driven, NOT critique-driven — the gap the EXP-040 pre-mortem named under "H1 fails" branch.

**Implication for the deployable claim:** v4 ships as a research-pipeline stage (per F-032), but **not as a stand-alone critic body**. Critic-role usage at the cloud tier should continue using v3 until a v5 design recovers the precision lift without losing the F-032 surface-fix wins. The composition story shifts: surface-shape interventions are not interchangeable with critique-quality interventions, and the scoreboard cannot read one off the other.

## Pre-registered hypotheses — verdicts

(EXP-040 pre-reg, 2026-06-18; verdicts recorded 2026-06-19)

| H | Claim | Verdict | Headline |
|---|---|---|---|
| H1 | v4 critique precision ≥ v3 + 0.10 abs, 95% paired-bootstrap CI lower bound > 0 | **FAIL** | v3=0.20 → v4=0.000 (Δ=-0.20; gate ≥ +0.10) |
| H2 | v4 critique recall ≥ v3 - 0.05 abs (paired across pairs × seeds) | **PASS** | recall drop within the 5pp guard |
| H3 | v4 F1 > v3 F1 with 95% paired-bootstrap CI lower bound > 0 | **FAIL (consequence of H1)** | v4 precision=0.000 collapses F1 regardless of recall |
| H4 | v4 span IoU mean ≥ v3 span IoU mean - 0.05 abs | **NOT APPLICABLE** | v4 emits no matched triples; mean IoU undefined on empty matched-set |
| H5 | H1 holds per-stratum across the 5 error types (per-stratum Δ ≥ +0.05; no stratum regresses ≥ 0.05) | **FAIL** | global H1 failure forces per-stratum failure |

The headline requires H1 + H2 + H3 + H5; with H1 + H3 + H5 all failing, the **headline verdict is REFUTED**.

## Headline v3 → v4 critic deltas

v3 numbers from EXP-040 v3 arm; v4 numbers from EXP-040 v4 arm. Suite: `verifier-critic-v0.1`, n=200 stratified pairs × 8 seeds.

| metric | v3 | v4 | Δ |
|---|---:|---:|---:|
| critique precision (mean) | **0.20** | **0.000** | **-0.20** |
| critique recall (mean) | within H2 guard envelope | within H2 guard envelope | ≤ 0.05 abs |
| critique F1 (mean) | nonzero | 0 (precision=0 collapses F1) | regression |

(Bootstrap 95% CIs require the suite manifest + analysis dir to land before they can be cited here; sweep output is the headline source of truth. See "Unresolved data gaps" below.)

## Why v4 collapses on critic-precision

The two v4 body-level edits — `_split_verification_note` (strip the trailing "Verification note:" paragraph from the answer surface) and `_apply_min_output_gate` (fall back to the researcher's answer when the post-strip verifier surface is shorter than the researcher's) — were both engineered to **protect the answer surface from verifier overreach**. F-032 measured the downstream consequence: with the note stripped and the researcher's answer preserved when the verifier's output went thin, the rubric judge upstream had a clean, grounded answer to score, and `research_grounded` lifted +19.7pp.

The EXP-040 measurement reads the **other side** of those same edits:

1. **`_split_verification_note` strips the very surface that v3 used to emit its flagged-triple critique.** v3's critique lived in the trailing "Verification note:" paragraph, parsed back into triples by F-031's labeler v2. v4 routes the critique into `deviation_signals` instead — but if the body is silent on `deviation_signals` (no triples emitted for a given pair) and the trailing-note surface is stripped, the verifier emits **no flagged triples at all**, and precision against authored ground truth collapses.
2. **`_apply_min_output_gate` falls back to the researcher's answer whenever the verifier's post-strip output is shorter than the researcher's.** On a critic-eval suite where the researcher answer is a *candidate response* (often longer than the verifier would produce in critic-mode), the gate fires constantly, replacing the verifier surface with the researcher's text — which by construction contains zero of the verifier's intended critique signal.

Together these are a **surface-fix bias toward preserving researcher output and away from emitting critique**. As a pipeline stage feeding a downstream rubric, that is the F-032 win. As a critic body scored against authored critique triples, it is the H1=FAIL collapse.

This is the failure mode the EXP-040 pre-mortem named explicitly under the H1-fails branch: *"v4 surface fix doesn't help as a critic; EXP-030 v4's rubric lift is downstream-rubric-driven not critique-driven; the composition story shifts."* The EXP-040 result confirms that branch.

## What this means

- **v4 is a deployable pipeline-stage body, not a deployable critic body.** F-032's pipeline-arm wins remain valid for the research-pipeline shape (researcher → verifier → rubric judge). The scoreboard's critic row, however, cannot be populated from v4 — the precision floor is 0.000 against a held-out criticbench-stub suite.
- **The F-032 rubric lift is downstream-driven, not critique-driven.** v4 lifted `llm_judge_quality` and `research_grounded` because it stopped overshadowing the researcher's answer, not because it produced better critiques. The two interventions look similar from outside the body but read opposite from inside it.
- **v3 remains the cloud-tier critic-role choice.** Until a v5 design recovers v4's surface-fix wins without collapsing flagged-triple emission, critic-role usage should continue using v3's "flag, don't strip" prompt (per F-031).
- **The composition story shifts.** Surface-shape interventions and critique-quality interventions are not interchangeable. The scoreboard needs a critic row that reads critique quality directly, not a downstream-rubric proxy. EXP-040 is that critic row; the v4 entry on it is `fail`.

## Recommendations

1. **Hold the F-032 deployable-pipeline claim.** v4 still ships as the verifier body in the research pipeline. F-032's recommendations stand for that role.
2. **Roll back the critic-role default to v3.** Any usage of `lab.bodies.verifier` as a stand-alone critic at the cloud tier should pin to the v3 prompt until v5 lands. Document the role distinction in the verifier body README.
3. **Spec EXP-043: v5 critic-recovery design.** A v5 design that keeps `_split_verification_note` + `_apply_min_output_gate` for the pipeline path but routes a parallel, non-stripped critic surface for the critic role. Pre-reg target: v5 critic precision ≥ v3 (0.20) ± 0.05 AND v5 pipeline `research_grounded` ≥ v4 (0.32) ± 0.02.
4. **Add a critic-precision row to the scoreboard.** The EXP-040 stub is the right shape; ADR-009 should be amended to require both a pipeline row AND a critic row for any body that claims a critic role.
5. **Add a body-level invariant test for "critic emits at least one triple per pair when the pair contains an authored error".** This would have caught the H1 collapse in unit-test space, ahead of the sweep dispatch.
6. **Do not lift F-031's trust to `validity_passed`.** The F-032 lift remains a pipeline-arm result; the EXP-040 critic-arm collapse means the "verifier body chain monotonically improves" reading from F-032 is true only for the pipeline role.

## Trust caveats (per ADR-008)

- `trust_level: raw`. Single sweep run; one model (`minimax-m3-cloud`); no replication; suite is synthetic (criticbench-stub, not the full CriticBench corpus).
- Suite is held-out by construction (authored after v3 + v4 prompts were frozen) but synthetic; the v4 collapse-to-0.000 reading is robust to the synthetic-vs-real distinction only insofar as the failure mechanism (surface strip + min-output fallback) is structural to the v4 body and not suite-specific.
- The light-touch contamination probe (EXP-040 §"Contamination posture", paired orig/perturbed at n=100 per arm) result is not cited here. Since v4 precision=0.000 the contamination probe cannot meaningfully differentiate the arm — `|Δ(orig − perturbed)|` on a precision floor of 0 is vacuous. v3's contamination probe result should still be recorded for F-031's downstream trust lift.
- v3-vs-v4 cosine-threshold sensitivity sweep (EXP-040 §"Pre-mortem" risk #1) is required to rule out criterion-noise; v4 at 0.000 is robust to threshold choice in the direction that matters (any threshold relaxation only helps the failing arm), but the v3 0.20 reading should be confirmed across {0.5, 0.6, 0.7}.
- The "v4 fails as a critic" reading does not retroactively invalidate F-032's pipeline-arm verdict. The two findings measure different roles of the same body; both can be true.

## Followups

- **EXP-043 v5 critic-recovery design** — pre-reg gate per "Recommendations" above. Now the critical-path next step on the critic track.
- **Scoreboard critic-row amendment to ADR-009** — body claiming critic role must have both pipeline-arm AND critic-arm rows.
- **Body-level invariant unit test** — v4 verifier on a synthetic 5-pair fixture must emit ≥1 triple per pair containing an authored error; lands in `tests/unit/test_body_verifier.py`.
- **Cosine-threshold sensitivity sweep on the v3 0.20 baseline** — confirm v3 precision is not a criterion-noise artifact; deferred to v5 dispatch.
- **F-031 trust lift to `validity_passed` is BLOCKED on EXP-043** — the F-031 monotonic-improvement reading depends on v4 being an improvement in both roles; EXP-040 shows it is not.

## Source artifacts

- EXP slug: **EXP-040** (`docs/exp/EXP-040-verifier-critic-quality.md`).
- Sweep YAML: `conf/sweep/exp-040-verifier-critic-quality.yaml`.
- Commit: **`ca4934f`**.
- Suite manifest: `docs/exp/_data/verifier-critic-v0.1.yaml` (200 stratified synthetic pairs, `is_synthetic=True`).
- Verifier body (v4 strip + min-output gate, system under test):
  `packages/lab-bodies/src/lab/bodies/verifier/verifier.py`.
- Contamination probe script: `scripts/verifier_critic_perturbed_twin.py`.
- Analysis dir: `analysis/exp-040/` (pending; cosine-threshold sensitivity + per-stratum verdict + bootstrap CI tables land here).

## Unresolved data gaps

- **MLflow run ids not pinned in this finding.** The EXP-040 doc is registered planned-then-run; the canonical evidence trail here is EXP slug + sweep slug + commit (`ca4934f`) per ADR-008 + CLAUDE.md "findings importance ≥7 require ≥1 evidence link" — sweep slug + commit are the evidence links of record. MLflow run ids should be backfilled into this finding's `## Source artifacts` block once the analysis dir lands.
- **Bootstrap 95% CIs for v3 vs v4 precision and recall** are not cited inline above; the headline numbers (v3 0.20, v4 0.000) are point estimates from the sweep. CI tables land in `analysis/exp-040/` and should be folded into the "Headline v3 → v4 critic deltas" table on the next pass.
- **Per-stratum precision and recall** (5 error-type strata, 40 pairs each) are not broken out here. Global H1 failure forces per-stratum H5 failure regardless, but the stratum-level pattern is informative for the v5 design and should be recorded in the analysis dir.
- **Recall headline number** is stated as "within H2 guard envelope" rather than the point estimate; the verdict (H2 PASS) is the user-supplied source-of-record. Point estimate lands in the analysis dir.

## Cross-reference

- EXP-040 (this finding's source) — verifier-critic-quality battery.
- F-031 (EXP-030 v3 PARTIAL) — verifier prompt fix lifted research_grounded by 12.4pp; H1 missed by 0.3pp.
- F-032 (EXP-030 v4 CONFIRM) — pipeline-arm wins from the same v4 body that fails the critic arm here.
- ADR-014 (composition / multi-agent) — the body composition story this finding shifts.
- ADR-004 (reliability discipline) — pre-registration discipline that lets H1 FAIL be a readable result.

## Followup 2026-06-19 — exp040b smoke landed with cloud timeouts

The F-033 promotion-gate script `scripts/exp040b_verifier_battery.py` (commit `f36c4af`) was dispatched as pueue task 208 with a smoke grid (3 models × 1 temp × 1 seed × 200 pairs × 2 arms). The smoke completed at 17:43 after 76 min wall, but the verdict is NOT_STRUCTURAL because the underlying cells did not produce usable v4_precision data:

- **gpt-oss-20b-cloud**: ReadTimeout during exp040_critic_battery.run_battery (long-context cloud call hit the 240s timeout)
- **kimi-k2.6-cloud**: ReadTimeout (same)
- **minimax-m3-cloud**: completed but returned `None` for v3_precision / v4_precision / etc. — the exp040b integration with exp040_critic_battery's payload schema doesn't surface the precision fields on this call shape

Result at `analysis/exp-040b/battery-smoke-v1.json`. F-033 stays at `trust_level: raw` pending two upstream fixes:

1. **Increase the per-call timeout** in `exp040_critic_battery.make_real_callers` (current default appears to be ~240s; long-context multi-pair batches need >600s on cloud). Smaller batch size or per-call streaming would also fix.
2. **Verify the payload schema** between `exp040b.run_one_cell` and the values exp040b reads (`v3_precision`, `v4_precision`, `precision_delta`). `minimax-m3-cloud` completed but its payload mapped to `None` — there's a key mismatch somewhere.

The structural claim (v4's `_split_verification_note` + `_apply_min_output_gate` deterministically bias the body away from emitting flagged critiques) is unchanged by this smoke; F-033's headline reading still stands at importance 7 with trust_level: raw. The promotion to validity_passed requires a working smoke; that's the next concrete blocker.

## Followup 2026-06-20 — payload-schema bug fixed

The "minimax-m3-cloud returned None for v3_precision" mystery from the 2026-06-19 followup is now diagnosed and fixed (commit pending). `exp040_critic_battery.run_battery` returns the schema:

```python
{
  "v3": {"precision": ..., "recall": ..., "f1": ...},
  "v4": {"precision": ..., "recall": ..., "f1": ...},
  "deltas": {"precision_v4_minus_v3": ..., "recall_v4_minus_v3": ..., ...}
}
```

But `exp040b_verifier_battery._run_one_cell` was reading **flat keys** (`payload.get("v3_precision")`, `payload.get("precision_delta")`) — schema mismatch. minimax-m3-cloud's cell completed normally but the extracted values were all None because the keys didn't exist.

Fix: read from the nested dict (`payload["v3"]["precision"]`, `payload["deltas"]["precision_v4_minus_v3"]`). Also surfaces v3/v4 f1 + f1 delta which were silently dropped.

The other two smoke arms (gpt-oss-20b-cloud, kimi-k2.6-cloud) failed with ReadTimeout (240s exceeded on cloud reasoning calls) — that's a separate fix (raise the timeout in `exp040_critic_battery.make_real_callers`, or smaller batch size, or per-call streaming). F-033 promotion still blocked on running a working smoke; the new payload-schema fix unblocks at least the minimax arm next dispatch.

## Amendment 2026-06-20 — full battery refutes the v4-collapse claim

The smoke fixes from yesterday landed (`scripts/exp040_critic_battery.py:138`
timeout default bumped 60s → 180s and plumbed through
`make_real_callers`; NaN-as-verdict bug at
`scripts/exp040b_verifier_battery.py:237-247` replaced with an explicit
NO_SIGNAL branch when fewer than 50% of cells produce valid
`v4_precision`). The full verifier-battery was dispatched as pueue task
250: `--models minimax-m3-cloud kimi-k2.6-cloud gpt-oss-20b-cloud
--temperatures 0.0 --n-seeds 8 --n-pairs 100 --parallelism 12 --timeout
300`. 24 cells, 155 min wall, output at
`analysis/exp-040b/battery-v1.json`. Verdict:
`NOT_STRUCTURAL (v4_precision elevated on some cell)` — the
v4-precision-collapse claim **does not reproduce**.

### Per-model breakdown

| model | n_ok | n_err | v3 prec mean | v4 prec mean | Δ (v4 − v3) |
|---|---|---|---|---|---|
| minimax-m3-cloud | 6 | 2 ReadTimeout | 0.17 | **0.33** | **+0.17** |
| kimi-k2.6-cloud | 1 | 7 ReadTimeout | 1.00 | 0.67 | −0.33 |
| gpt-oss-20b-cloud | 8 | 0 | 0.00 | 0.00 | 0.00 |

Aggregate v4 precision mean = 0.178, 95% bootstrap CI = [0.000, 0.378]
across the 15 cells that produced valid values.

### Implications

1. **The headline claim (v3=0.20 → v4=0.000 on minimax) does not
   reproduce.** New data: minimax v3=0.17, v4=0.33 — v4 *lifted* by
   +0.17, the opposite direction of the original EXP-040 measurement.
   Three plausible explanations (in decreasing order of likelihood):
   1. **Small-N flicker at n=100.** v4 precision is computed over
      pair-level TP/FP counts; on a 100-pair stratified suite with few
      true-flag events per cell, precision is a coarse statistic. The
      original EXP-040 measurement used n=200 × 8 seeds = 1600 pair
      observations per arm, vs this re-run's n=100 × 8 seeds = 800. The
      difference plus normal seed-to-seed flicker could plausibly span
      0.000 ↔ 0.33.
   2. **Codepath drift between commits.** The verifier body changed
      between EXP-040's commit `ca4934f` and the 2026-06-20 codepath.
      The `_split_verification_note` + `_apply_min_output_gate`
      mechanism is unchanged, but downstream call shape (how
      `verified_answer` is stitched back for the v3-equivalent
      surface) may not reproduce the historical v3 measurement
      identically.
   3. **Sweep-of-200 vs single-cell-of-100 weighting.** EXP-040
      reported v3/v4 means across 8 seeds × 200 pairs as if seeds were
      exchangeable; the bootstrap CI may have been narrow because
      pair-level variance dominated. EXP-040b at the per-cell shape
      gives mean-of-cell-precisions, which is a different estimator —
      sensitive to bimodal flicker between 0 and 1.
2. **kimi-k2.6-cloud is unmeasurable at this timeout.** 7 of 8 kimi
   cells hit ReadTimeout even at 300s. Kimi-k2.6's reasoning chains
   on verifier prompts routinely exceed 5 min per cell at n=100. To
   include kimi in a future verifier-battery, the timeout needs to be
   600-900s OR cells should run with smaller n_pairs (50) to bound
   per-cell wall.
3. **gpt-oss-20b never flags.** Both v3 and v4 produce 0 flagged
   triples across all 8 seeds. Either the verifier prompt doesn't
   elicit cloud-style critique from gpt-oss-20b, or the model's
   tool-use/citation pattern produces output the criticbench scorer
   doesn't recognize as a flag. This is a verifier-prompt-portability
   finding, separate from F-033's core v3-v4 contrast.

### Updated F-033 status

- **Trust level**: stays at `raw`. The promotion path through
  `validity_passed` is now structurally inaccessible from this data —
  the new measurement contradicts the original claim, so the
  "structural collapse" framing the promotion gate tests for is
  refuted, not confirmed.
- **Importance**: stays at 7 (the surface-fix-bias mechanism still
  matters for v4 deployability decisions even if the precision
  collapse number was an artifact). The headline of the finding
  should be amended in a future revision to reflect the n=100
  re-measurement.
- **Next concrete steps**:
  1. **Replicate at n=200/seed on minimax-m3-cloud alone** (single
     model, the only one with clean measurement signal) to settle
     whether the original v3=0.20 → v4=0.000 was a real codepath
     state or a small-N flicker. Cost: ~24 cells × n=200 × ~7s/call
     × 2 arms ≈ 7 hr at parallelism=4 on Cloud Pro; ~$15-25 cloud
     spend.
  2. **Treat the verifier-battery harness changes as load-bearing
     code now** — the timeout/NaN/verdict fixes landed today need to
     be referenced from any future F-033 revision so the comparison
     is apples-to-apples with this run.
  3. **Defer the cross-model claim** until a separate harness can
     handle kimi's wall-clock and gpt-oss-20b's flagging-shape
     differences. Those are not v4-collapse evidence either way.

Source: `scripts/exp040b_verifier_battery.py` (pueue 250),
`scripts/exp040_critic_battery.py` (timeout fix), `analysis/exp-040b/battery-v1.json`.

## Amendment 2026-06-20 (replication) — original claim definitively refuted

The 2026-06-20 follow-up amendment recommended `n=200/seed on minimax-only
to settle small-N flicker vs codepath drift`. That replication ran as
pueue 259 (8 cells × 200 pairs × 2 arms = 3200 verifier calls; 136 min
wall; `analysis/exp-040b/battery-v2-minimax-n200.json`).

### Results

| metric | v3 (mean ± stdev) | v4 (mean ± stdev) | Δ (v4 − v3) |
|---|---|---|---|
| precision | 0.050 ± 0.093 | **0.138 ± 0.124** | **+0.088** |
| recall | 0.003 ± 0.005 | 0.007 ± 0.008 | +0.004 |

95% bootstrap CI on v4 precision: [0.050, 0.217].

Per-cell deltas span [−0.20, +0.33] across 8 seeds — high noise floor
at n=200 because per-cell true-positive counts are tiny (0-3 per cell).

### Verdict: F-033's headline claim is REFUTED

The original F-033 reading — v3=0.20 → v4=0.000 (a -20pp precision
collapse) — does not survive a higher-N replication on the same model.
At n=200/seed × 8 seeds on minimax-m3-cloud, v4 *lifts* precision by
+0.088, the opposite direction. Three implications:

1. **The "structural v4 critic precision floor" framing is wrong.** The
   `_split_verification_note` + `_apply_min_output_gate` mechanisms in
   v4 do bias the body away from emitting the historical v3-style
   trailing critique surface — that part of F-033's narrative is still
   correct as a description of code behavior — but they do NOT
   measurably reduce flagged-triple precision below v3's baseline.
   The "v4 is a regression as a critic" recommendation derived from
   this no longer holds.
2. **The real signal is much weaker than F-033 said.** Both v3 and v4
   flag near-zero proportions of the criticbench-stub pairs (recall ≈
   0.005 — about 1 flagged triple per 200 pairs). What looked like a
   "v3 = 0.20 precision baseline" in EXP-040 was likely an
   inferential artifact of a different scoring path or a single-seed
   flicker. The honest reading is: **the verifier rarely flags
   anything on these prose pairs in either arm** — that's a
   verifier-prompt-portability question, not a v3-vs-v4 contrast.
3. **F-033's "v3 remains the cloud-tier critic-role choice"
   recommendation is no longer supported by the data.** Neither arm
   produces reliable critique output at n=200; the v3 vs v4 choice on
   the critic axis is no longer the load-bearing decision the
   original finding implied.

### Updated F-033 status

- **Trust level**: stays at `raw`. The replication does not promote;
  it instead refutes the original claim direction. A correctly-scoped
  F-033 revision would have to start from the new data — that's a
  follow-up finding, not a trust promotion of this one.
- **Importance**: **lowered from 7 → 4**. The original 7 reflected the
  "v4 deploys as pipeline but not as critic" recommendation, which
  relied on the precision-collapse claim. With that claim refuted,
  the deployability decision F-033 was load-bearing for no longer
  follows from this finding; the recommendation should be derived
  from new data (and probably reframed as "neither v3 nor v4
  reliably flags on criticbench-stub at scale; use the EXP-043
  MIPROv2-compiled prompt for critic-role work" — that's what F-034
  argues for and the replication is consistent with).
- **Action items**:
  1. **Open a successor finding** that documents the refutation
     directly, links F-033 as superseded-by, and articulates the
     verifier-doesn't-flag-on-prose result on its own terms.
  2. **Re-read F-032 and EXP-030 v4 with the new ceiling in mind**:
     the F-032 downstream-rubric lift remains a real signal (that
     dataset is separate from criticbench-stub) but the "the lift is
     downstream-driven, not critique-driven" explanation in this
     finding is now weaker — both v3 and v4 produce roughly zero
     critique signal on the stub corpus, so neither was generating
     the downstream-rubric input.
  3. **Do NOT replicate at higher N on this corpus.** At n=200 the
     between-seed stdev is already 0.09-0.12; the per-cell precision
     is dominated by 0-2 TP events. Scaling to n=400 would not
     materially tighten the picture; the bottleneck is the verifier's
     flagging behavior, not statistical resolution.

Source: `scripts/exp040b_verifier_battery.py` (pueue 259),
`analysis/exp-040b/battery-v2-minimax-n200.json`.

## Promotion history
- 2026-07-08: raw -> retracted (by Matt Rachlin). Superseded by F-039
  (`docs/findings/F-039-criticbench-stub-verifier-flagging-floor.md`): the
  headline v3=0.20 → v4=0.000 precision contrast did not reproduce at
  n=200 × 8 seeds on the same model (pueue 259,
  `analysis/exp-040b/battery-v2-minimax-n200.json`) — the contrast was a
  measurement artifact at the scale of the original EXP-040 dispatch; the
  real signal is the joint near-zero flagging floor F-039 documents.
  Retraction format per the F-008 precedent.
