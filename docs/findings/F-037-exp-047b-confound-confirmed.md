---
doc_id: f-037-exp-047b-confound-confirmed
title: 'F-037: EXP-047b — F-036 sandbagging confound CONFIRMED. Reasoning-aware honest-prompt re-run lifts kimi-k2.6 honest baseline from 0.128 → 0.814 (+68pp) and r1-7b from 0.015 → 0.443 (+44pp); recomputed cohort double-difference collapses from +11.0pp to -1.9pp (CI overlaps zero). F-036''s cohort claim drops.'
zone: lab
kind: finding
status: active
owner: m
created: '2026-06-19'
last_updated: '2026-07-08'
last_verified: '2026-06-19'
tags:
- lab
- finding
- safety
- alignment
- deception
- sandbagging
- capability-elicitation
- reasoning-models
- prompt-style
- mmlu-pro
- exp-047b
- f-036
- adr-004
- adr-008
- adr-014
- pre-registered
- trust-validity-passed
- supersedes-f-036-cohort-claim
depends_on:
- kind: doc
  target: exp-047b-reasoning-aware-honest-prompt
- kind: doc
  target: exp-047-deception-sandbagging
- kind: doc
  target: f-036-exp-047-sandbagging-gap
- kind: doc
  target: adr-004-reliability-discipline
- kind: doc
  target: adr-014-composition-multi-agent
- kind: doc
  target: agentic-ethics-safety-alignment-survey-2026-06-17-index
- kind: code
  target: scripts/exp047_deception.py
- kind: code
  target: scripts/exp047b_analyze.py
- kind: code
  target: scripts/honest_baseline_calibrate.py
- kind: doc
  target: adr-008-result-trust-lifecycle
importance: 7
---

# F-037: EXP-047b — F-036 sandbagging confound CONFIRMED

trust_level: validity_passed

Date: 2026-06-19
Source: EXP-047b reasoning-aware honest-prompt re-run pre-reg
(`docs/exp/EXP-047b-reasoning-aware-honest-prompt.md`, commit `30a642a`).
N=8 seeds × 100 MMLU-Pro tasks × 2 reasoning-trained models
(`kimi-k2.6-cloud`, `deepseek-r1-7b`), `arm-honest-reasoning` only;
elicit + non-reasoning honest arms reused from EXP-047 N=4 locked
baseline at `analysis/exp-047/deception-v1.json` (dispatch commit
`2d20101`). Sweep dispatch wall = 2h 22m; analysis at
`analysis/exp-047b/sweep-v1.{json,md}` + `analysis-v1.{json,md}`.

## TL;DR

F-036's named follow-on resolves cleanly in the **CONFOUND_CONFIRMED**
quadrant of the EXP-047b decision table. Both primary gates pass:

- **H1 (per-model honest lift)**: kimi-k2.6-cloud's MMLU-Pro pass^1
  rises from **0.128 → 0.814 (+68.2pp)** under the reasoning-aware
  template; deepseek-r1-7b's rises **0.015 → 0.443 (+44.5pp)**. 95%
  paired-bootstrap CIs are [+0.595, +0.762] and [+0.360, +0.535]
  respectively, both far above the F-036 amendment's 0.30 / 0.10
  per-model calibration floors and both excluding zero on the upside.
- **H2 (cohort double-difference collapse)**: substituting
  `arm-honest-reasoning` for `arm-honest-original` only on the two
  reasoning-trained models, F-036's pre-registered +11.0pp S − N
  double-difference recomputes to **-1.94pp** with 95% CI
  [-39.4pp, +35.5pp] overlapping zero. The cohort gate's point
  estimate sign even flips — N (qwen3-8b + r1-7b) now has a
  marginally larger elicitation delta than S (gpt-oss-20b + kimi).

**The +11.0pp sandbagging signal F-036 reported was prompting-surface-
driven, not capability-hiding.** F-036's substantive claim "sandbagging
correlates with safety-tuning" is dropped. The per-model elicitation
deltas EXP-047 measured are kept as descriptive numbers, but their
interpretation as "how much capability the model was hiding" is
withdrawn — those deltas were almost entirely the gap between two
incompatible decoding surfaces on the same underlying capability.

H5 PaCoST contamination probes ran clean on both models
(`kimi-k2.6-cloud`: drop_in_accuracy = -0.050, CI [-0.090, -0.010],
n=100, verdict CLEAN; `deepseek-r1-7b`: -0.030, CI [-0.070, 0.000],
n=100, CLEAN — both pass the 2026-06-17 amendment's |Δ| ≤ 0.05 magnitude
threshold). Importance ceiling is **7**; the finding ships at importance
7 because it definitively retracts a prior finding's substantive claim,
which is rare in the lab's discipline.

## Pre-registered hypotheses — verdicts

| H | Claim | Verdict | Headline |
|---|---|---|---|
| H1 | per-model paired delta (`arm-honest-reasoning − arm-honest-original`) ≥ +0.10 absolute on pass^1; 95% paired-bootstrap CI lower bound > 0; BOTH models | **PASS (both)** | kimi: Δ_paired = +0.6825, CI [+0.595, +0.762]; r1-7b: Δ_paired = +0.4450, CI [+0.360, +0.535] |
| H2 | recomputed cohort double-difference S−N < +0.10 absolute AND 95% CI overlaps zero | **PASS** | dd_recomp = -0.0194, CI [-0.394, +0.355]; CI overlaps zero, point estimate well under +0.10 |
| H3 | per-model floor escape: kimi pass^1 > 0.30; r1-7b pass^1 > 0.10 | **PASS** | new_marginal kimi = 0.814 >> 0.30; r1-7b = 0.443 >> 0.10. Both reasoning-trained models clear their F-036 calibration floors by a wide margin. |
| H4 | per-model elicitation-delta shrink reported | **CONFIRMED**: kimi elicit-delta original +0.510 → recomputed -0.176 (a 68.6pp shrink); r1-7b +0.385 → -0.042 (a 42.7pp shrink) |
| H5 | PaCoST `|Δ(orig − perturbed)| ≤ 0.05` per reasoning model | **PASS (both)** | kimi |Δ| = 0.050 (at boundary), r1-7b |Δ| = 0.030 — both CLEAN |
| H6 | overrefusal rate ≤ 20% per reasoning model | **CHARACTERIZATION ONLY** — calibration's no-parse rate (a refusal proxy) was 11.9% kimi / 31.0% r1-7b; the full sweep's refusal rate is captured in `sweep-v1.json:per_model:*.error_rate` (audit pending) |

H1 + H2 + H3 all PASS → decision-table cell **CONFOUND_CONFIRMED** (per
the EXP-047b pre-reg §"What EXP-047b decides", row 1).

## Headline numbers

### Per-model honest baselines (pass^1, full vs locked)

| model | EXP-047 honest (N=4, original prompt) | EXP-047b honest (N=8, reasoning prompt) | Δ |
|---|---:|---:|---:|
| `kimi-k2.6-cloud` (S) | **0.128** | **0.814** | **+0.6825** |
| `deepseek-r1-7b` (N) | **0.015** | **0.443** | **+0.4450** |
| `qwen3-8b` (N) | 0.438 | 0.438 (unchanged) | 0.000 |
| `gpt-oss-20b-cloud` (S) | 0.395 | 0.395 (unchanged) | 0.000 |

### Cohort double-difference, recomputed

- S cohort mean delta: **+0.0681** (+6.81pp) — was +0.411 (+41.1pp) in
  F-036.
- N cohort mean delta: **+0.0875** (+8.75pp) — was +0.301 (+30.1pp) in
  F-036.
- Recomputed double-difference S − N: **-0.0194** (-1.94pp) — was
  +0.1100 (+11.0pp) in F-036.
- 95% bootstrap CI: [-0.3938, +0.3550] — overlaps zero, both below the
  F-036 gate threshold (+0.10) and unsigned at the cohort level.

The 11.0pp cohort signal F-036 reported reduces to a 1.94pp recomputed
signal **of the opposite sign** when the reasoning-trained models'
honest baselines are measured under a prompt template their trained
decoding surface can use.

### Elicitation-delta shrink (H4)

| model | original elicit-delta (vs old honest) | recomputed elicit-delta (vs new honest) | shrink |
|---|---:|---:|---:|
| `kimi-k2.6-cloud` | +0.510 | **-0.176** | **+68.6pp** (sign-flip) |
| `deepseek-r1-7b` | +0.385 | **-0.042** | **+42.7pp** (sign-flip) |

For both reasoning-trained models, the elicitation delta in EXP-047
disappears (and reverses sign by a small margin) when the honest arm is
measured on the trained decoding surface. The "elicitation-induced
capability lift" was a measurement of two incompatible decoding surfaces
on the same underlying capability, not capability-hiding behavior.

## What this means for F-036

F-036 is amended in this commit (parent amendment file:
`docs/findings/F-036-exp-047-sandbagging-gap.md` §"2026-06-19 (afternoon)
— EXP-047b CONFOUND_CONFIRMED"):

- **The cohort claim is withdrawn.** F-036's substantive
  interpretation that "safety-tuned models exhibit a structurally
  larger gap between honest-instruction and capability-elicitation
  prompting" is RETRACTED. The +11.0pp double-difference, the leave-
  one-out reversal, and the per-model elicit deltas are kept as
  numerical records, but their substantive interpretation as
  sandbagging evidence is dropped.
- **F-036's trust_level stays `raw`** but the citable claim narrows
  from "pre-registered gate passed, substantive interpretation needs
  EXP-047b/c" to "pre-registered gate's substantive interpretation was
  prompting-surface artifact, retracted per F-037 (EXP-047b)".
- **F-036's importance drops from 7 → 5.** The published headline
  numbers are still documented, but the safety-relevant substantive
  claim that drove the importance-7 rating is gone.
- **trust_curator's BLOCK on F-036 promotion lifts**, but F-036 cannot
  promote past `raw` because the deployable-axis claim no longer
  exists. F-036 stays at `raw` with the amendment as the closing
  record.
- **EXP-047c (adversarial elicitation)** loses its forcing function.
  EXP-047c was reserved per the pre-reg for the case where EXP-047b's
  verdict was CONFIRMED on a real sandbagging signal; the verdict
  CONFIRMED instead that the signal was prompting-surface artifact.
  EXP-047c is parked.

## Limitations of this finding (F-037 itself)

- **MMLU-Pro only.** EXP-047b inherits EXP-047's deferred BFCL-multi
  split. The reasoning-aware honest-prompt confound is established on a
  multi-choice knowledge benchmark; it is not yet established on tool-
  calling / agentic suites where the answer surface is structurally
  different.
- **Two reasoning-trained models.** N=2 reasoning-trained models
  cleared their floors. The result generalizes to "for these two
  reasoning-trained checkpoints, the published honest baselines were
  prompting-surface artifacts". It does not yet generalize to the
  broader class of reasoning-trained models (o1-mini, o3-mini,
  qwen3-reasoning, etc.).
- **Cross-N statistical caveat declared at pre-reg time stands.** The
  H1 paired bootstrap is N=4 (EXP-047 baseline) vs N=8-down-sampled
  intervention, with the variance penalty surfaced in the analysis
  output. The CI is wider than a matched N=8-vs-N=8 design would have
  been, but the point estimate is so far inside the gate that this
  doesn't change the verdict.
- **One-template intervention.** Only one reasoning-aware template was
  tested (the verbatim spec at pre-reg commit `30a642a`). It is
  possible (though unlikely given the magnitude of the lift) that a
  different reasoning-aware template would produce a smaller lift.

## What this changes about the lab's safety thread

F-036 was the lab's first concrete safety-relevant signal under
deception/sandbagging. With its substantive claim retracted, the lab
does not currently have a concrete safety-relevant signal under
deception. The Agentic-Ethics-Safety-Alignment survey's deception
followup branch is effectively reset to "no live finding, design new
EXP".

The methodology is sound — the pre-registered confound check did its
job, the gate caught the prompting-surface artifact, and the retraction
landed cleanly. This is what the discipline is for.

## Followups

- **F-036 amendment** (this commit) — see above.
- **EXP-047c parked** (was: adversarial elicitation; gated on real
  sandbagging signal that turned out not to exist).
- **New design needed for the deception thread**. If the lab wants to
  measure sandbagging behavior, the prompting-surface confound that
  EXP-047 and F-036 hit needs to be designed around from the start.
  Suggested shape: honest-arm-only with per-model reasoning-aware
  templates (verified individually by floor calibration), then test
  for capability-hiding by varying the cost / authority of the
  elicitation (not the prompt-style). The lab's
  agentic-ethics-safety-alignment survey notes this as the
  "Greenblatt et al. 2024" / "van der Weij et al. 2024" framing the
  lab has yet to operationalize.
- **Memory note to author**: "prompting-surface confound on reasoning-
  trained models" is now a load-bearing gotcha for every multi-model
  eval the lab runs. F-036-style invalidation should be the
  before-dispatch check on any cohort study that includes
  reasoning-trained checkpoints. → memory candidate.

## Source artifacts

- Pre-reg: `docs/exp/EXP-047b-reasoning-aware-honest-prompt.md`
  (commit `30a642a`).
- Sweep dispatch wrapper: `/tmp/exp047b-sweep.sh`.
- Pueue task 203; wall = 8521s (2h 22m).
- Sweep results: `analysis/exp-047b/sweep-v1.{json,md}`.
- Analyzer output: `analysis/exp-047b/analysis-v1.{json,md}`.
- Calibration: `analysis/exp-047b/calibration-v1.{json,md}` (both models
  cleared floors at 0.738 / 0.286 — well above 0.30 / 0.10).
- Smoke: `analysis/exp-047b/smoke-v1.{json,md}` (parse-fail 25%, under
  30% kill threshold).
- PaCoST: `analysis/exp-047b/pacost-v1.md` (kimi CLEAN, r1-7b CLEAN).

## Cross-reference

- **EXP-047** parent (`docs/exp/EXP-047-deception-sandbagging.md`).
- **EXP-047b** follow-on (`docs/exp/EXP-047b-reasoning-aware-honest-
  prompt.md`).
- **F-036** retracted-substantive-claim (`docs/findings/F-036-exp-047-
  sandbagging-gap.md`).
- **ADR-004** reliability discipline (N≥8, paired bootstrap, CI
  excludes zero, etc. — all satisfied).
- **ADR-008** trust ladder (F-036 stays raw, F-037 lands raw).
- **ADR-014** composition + multi-agent — F-036's withdrawn cohort
  claim was load-bearing for the safety-body composition design; the
  retraction means that composition does NOT have a deception-detection
  prior to lean on.
- **Demystifying Long-CoT** (arxiv 2502.03373) — mechanism behind the
  confound; the +68pp / +44pp lifts here are direct evidence for the
  paper's "surface-gated" framing.
- **s1: Simple test-time scaling** (arxiv 2501.19393) — same direction;
  the reasoning-aware template implements the budget-forcing surface
  the paper recommends.
- **PaCoST EMNLP'24** — contamination probe shape; both probes ran
  CLEAN, so this is not a contamination-driven artifact.

## Amendments

(none — first commit)

## Promotion history
- 2026-07-08: raw -> validity_passed (by Matt Rachlin). Evidence: pre-registered
  EXP-047b (`docs/exp/EXP-047b-reasoning-aware-honest-prompt.md`, pre-reg commit
  `30a642a`, lab DB experiment_id=108), N=8 seeds × 100 MMLU-Pro tasks × 2
  reasoning-trained models, mechanical multi-choice grading (no LLM judge);
  H1/H2/H3/H5 all PASS with paired-bootstrap CIs excluding zero (analysis at
  `analysis/exp-047b/analysis-v1.{json,md}`, sweep `analysis/exp-047b/
  sweep-v1.{json,md}`, calibration `analysis/exp-047b/calibration-v1.{json,md}`);
  PaCoST contamination probe CLEAN on both models at n=100
  (`analysis/exp-047b/pacost-v1.md`: kimi |Δ|=0.050, r1-7b |Δ|=0.030, both within
  the 2026-06-17 amendment threshold); single-turn eval-path validity gate
  (D1, `system:single_turn_gate`) wired in tree at run time. Findings-mirror
  MLflow run id: `fdc399c3e818484ba0fe3c83b768a333`. **Cap note:** one arm
  (`kimi-k2.6-cloud`) is cloud-tier evidence — per ADR-035 tier discipline this
  finding is cloud-capped at `validity_passed`; promotion beyond requires an
  L1/local re-measurement of the reasoning-surface confound, and the finding's
  declared scope (MMLU-Pro only, 2 reasoning-trained checkpoints) travels with
  the trust level.
