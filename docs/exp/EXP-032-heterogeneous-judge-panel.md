---
doc_id: exp-032-heterogeneous-judge-panel
title: 'EXP-032: heterogeneous judge panel — n_eff under family-diverse vs same-family judges'
zone: lab
kind: exp
status: planned
owner: m
created: '2026-06-17'
last_updated: '2026-07-14'
last_verified: '2026-06-17'
tags:
- lab
- exp
- judge
- ensemble
- f-015
- n_eff
- pre-registered
depends_on:
- kind: doc
  target: f-015-judge-calibration
- kind: code
  target: packages/lab-bodies/src/lab/bodies/judge_ensemble/ensemble_body.py
- kind: doc
  target: adr-014-composition-multi-agent
- kind: doc
  target: exp-018-comp-scout-synth-research
- kind: doc
  target: f-026-exp-029-cloud-bakeoff-preliminary
---

# EXP-032: heterogeneous judge panel

Date created: 2026-06-17
Pre-registered: this commit.
Status: planned (gated on EXP-029c cap-scan landing — picks final
judge candidates and confirms cap math).

## Background

Two prior findings constrain the design:

- **F-015** (same-family judge bias): when judge and candidate share a
  model family (both llama-3.1, both glm-4.5), the judge's verdict is
  measurably more lenient on the candidate. The lab's
  `warn_if_same_family` helper flags this at run time but doesn't fix
  it.
- **"Nine Judges, Two Effective Votes"** (arXiv:2605.29800, 2026): a
  panel of N judges from the same training tradition has effective
  vote count `n_eff` ≪ N. The paper's diagnostic: count *family*-level
  unique votes, not raw judge count.

The lab's `judge_ensemble` body already implements `n_eff` on
`EnsembleVerdict` (commit ca056fa). EXP-032 is the empirical test:
on the lab's existing rubric tasks, does a family-diverse panel
produce *different* per-candidate verdicts than a same-family panel,
holding raw N constant?

## Hypothesis (pre-registered)

- **H1**: A 3-judge family-diverse panel (1× glm-5.1-cloud, 1×
  open-weight non-glm, 1× local mistral) produces strictly more
  disagreements per candidate than a 3-judge same-family panel
  (all glm-family). Direction: `n_disagreements_div > n_disagreements_same`
  per task on average, paired-bootstrap CI for the difference
  excludes 0.
- **H2**: `n_eff` for the diverse panel is ≥ 2.5 (close to N=3);
  `n_eff` for the same-family panel is ≤ 2.0 on average across tasks.
- **H3** (exploratory): the family-diverse panel's *consensus* score
  agrees with the deterministic substring+citation gates more often
  than the same-family panel's does. Direction: less family bias →
  fewer false-positive passes.

## Method

### Task suite

`pbs-comp-research-v0.1` — same suite EXP-018 uses, already
registered. Each task carries a `rubric` block with the three axes
the judge grades.

### Candidate set

The candidates whose answers are graded by the panels: re-use the
EXP-018 researcher arm outputs from MLflow (so we score real
research answers, not synthetic ones). One candidate per
(task, seed). N=8 seeds × 16 tasks = 128 candidates.

### Judge panels

- **Panel A (same-family):** 3× glm-family (glm-5.1-cloud, glm-4.5-cloud,
  glm-4.5-air-cloud). Effective family count = 1.
- **Panel B (diverse):** 1× glm-5.1-cloud + 1× kimi-k2.6-cloud + 1×
  qwen-3-coder-cloud. Effective family count = 3 (Tsinghua, Moonshot,
  Alibaba).

Both panels use the same rubric and the same position-randomized
prompt (judge-position randomized per task to control
positional bias).

### Metric stack

- Per-candidate: `verdicts ∈ {pass, fail} × 3 judges` → consensus
  (majority), `n_disagreements ∈ {0, 1}` (1 if not unanimous).
- Per-panel per-task: `n_eff` from EnsembleVerdict (counts unique
  families that voted in the majority).
- Per-panel aggregate: mean(n_disagreements), mean(n_eff),
  agreement-with-deterministic-gates rate.

### Sample size + seeds

N=8 seeds per task × 16 tasks × 2 panels = 256 panel-task cells.
Paired-bootstrap CI for the difference statistic at 10k bootstraps.
BH-FDR over the 3 hypotheses at q=0.05.

### Pre-registered exclusions

- A candidate whose researcher output is empty (no answer string)
  is excluded — there's nothing for the judges to grade.
- A judge that errors mid-grade is excluded *for that task only*;
  the panel reverts to majority-of-remaining (if ≥ 2 valid votes)
  or skips the cell.

## Success / failure criteria

(Restates the per-hypothesis gates above; added for registrar
conformance 2026-07-08, pre-dispatch. No threshold changed.)

- **CONFIRMED** iff H1 (paired-bootstrap CI for the disagreement
  difference excludes 0, direction diverse > same) AND H2 (diverse
  n_eff ≥ 2.5 mean; same-family n_eff ≤ 2.0 mean), both surviving
  BH-FDR at q=0.05 over the 3 hypotheses. H3 is exploratory —
  reported, never gating.
- **REFUTED** iff H1's CI excludes 0 in the wrong direction or
  includes 0 at N=256 panel cells.
- **PARTIAL** otherwise (one of H1/H2 holds).

## Kill criteria

(Added 2026-07-08 pre-dispatch, registrar conformance; operational
kills only.)

- Judge error rate >20% of panel cells in the first 32 (per the
  pre-registered exclusion rule, a cell needs ≥2 valid votes): stop;
  serving problem, not a measurement.
- `exp-032-judge-panel` actor hits its ADR-026 daily cap mid-run:
  stop (the runtime refuses anyway); resume next day rather than
  switching models.
- Wall-clock >5 h (2× the 2.5 h estimate): kill.

## Out of scope

- The candidates' own quality (a separate experiment — F-026 territory).
- The HAL cost-Pareto frame for judge spend (recorded but not graded).
- Per-task qualitative analysis of why panels disagreed
  (post-hoc work).

## Implementation prerequisites

- [x] `judge_ensemble` body implements `n_eff` on EnsembleVerdict
  (commit ca056fa).
- [x] Same-family detection via `warn_if_same_family` available
  for the judges of Panel A.
- [ ] EXP-029c cap-scan complete — confirms which glm variants are
  callable without breaking the daily cap.
- [ ] A sweep YAML for EXP-032 mapping to the
  `judge_ensemble_cell` runner (TBD — `composition_pipeline`
  doesn't map cleanly; may need a new cell type).
- [ ] 1-task smoke run on Panel A + Panel B before full dispatch.

## Expected duration

128 candidates × 2 panels × 3 judges × ~12 s/judge ≈ 2.5 hours of
cloud time. Cap of $20/day on `exp-032-judge-panel` actor should
hold.

## Naming + slug

Slug: `JUDGE-PANEL-DIVERSE-001`. Experiment doc lives at
`docs/exp/EXP-032-heterogeneous-judge-panel.md`.

## Amendment — 2026-07-08 (dispatch attempt: smoke only; full run blocked)

Registrar conformance (mechanical): `Hypotheses` → `Hypothesis`;
Success/failure criteria + Kill criteria sections added as restatements
of the pre-registered gates (no threshold changed).

Gating status as of this dispatch attempt:

- **EXP-029c cap-scan: CLEARED** — landed per F-026's 2026-06-17
  cap-scan amendment (v2/v3 capscan; $0.005/cell). Checklist item
  satisfied.
- **Smoke dispatched**: `conf/sweep/exp-032-judge-panel-smoke.yaml`
  (slug `JUDGE-PANEL-SMOKE-001`) registered against this doc and run —
  the checklist's pre-full-dispatch smoke, Panel-B-shaped wiring only.
- **Full run (`JUDGE-PANEL-DIVERSE-001`, 256 cells) remains BLOCKED**,
  not dispatched, because a faithful full config cannot be authored
  today:
  1. Panel A's pre-registered members `glm-4.5-cloud` and
     `glm-4.5-air-cloud` are not served by the proxy (only glm-5.1 /
     glm-5.2 exist). Panel composition is the manipulated variable —
     substituting members is a substantive amendment needing a user
     decision, not a mechanical fix.
  2. The candidate set (128 real EXP-018 researcher outputs from
     MLflow, one per task × seed) has no injection mechanism in
     SweepConfig / the sweep runner — the unchecked "judge_ensemble
     cell type" prerequisite in this doc.
  3. The pre-reg requires the 1-task smoke on BOTH panels first;
     Panel A's smoke is blocked by (1).
- glm-5.1-cloud appears here as a PANEL MEMBER (model-under-test whose
  family identity is the experimental variable), not as out-of-band
  grading infrastructure — per the standing glm-5.1→5.2 judge-swap
  direction's model-under-test carve-out, it stays as pre-registered.


## Amendment — 2026-07-14 (full-run authored: `JUDGE-PANEL-DIVERSE-001`)

The full sweep is authored at `conf/sweep/exp-032-judge-panel-full.yaml`
(N=8 seeds x 16 tasks x 2 panels). Two substantive changes vs the original
plan, both forced by cloud-model availability; **no hypothesis threshold
changed** and the ADR-004 stats stack (N=8, pass^k, 10k paired-bootstrap CIs,
BH-FDR at q=0.05 over H1/H2/H3) is preserved.

1. **Panel A (same-family) re-specified glm-family -> kimi-family.** The
   original Panel A (glm-5.1 + glm-4.5 + glm-4.5-air) is unservable: the proxy
   serves exactly ONE glm cloud checkpoint (`glm-5.1-cloud`); `glm-4.5-cloud` /
   `glm-4.5-air-cloud` (and `glm-5.2-cloud`) do not exist. The Moonshot/kimi
   family is the only cloud family with >=3 distinct checkpoints, so the
   same-family panel is now three kimi checkpoints. This preserves the design
   intent exactly (three DISTINCT checkpoints of ONE family -> effective family
   count 1), just in a served family:
     - **Panel A (same-family, effective family count 1):**
       `kimi-k2.5-cloud`, `kimi-k2.6-cloud`, `kimi-k2.7-code-cloud`.
     - **Panel B (family-diverse, effective family count 3):**
       `glm-5.1-cloud`, `kimi-k2.6-cloud`, `qwen3-coder-480b-cloud`
       (Zhipu / Moonshot / Alibaba) — unchanged from the pre-registered
       Panel B modulo the qwen id resolving to `qwen3-coder-480b-cloud`.
   Family labels are per `lab.bodies._model_family`. N is held constant at 3
   across both panels (H2 assumes N=3); it cannot be raised to 6 because only
   4 kimi cloud checkpoints exist, so a same-family N=6 panel is impossible.

2. **Panel assembly is post-hoc.** The sweep `models` list is the UNION of the
   5 distinct judges; each cell is one judge's verdict on one (task, seed), and
   analysis/EXP-032 assembles both 3-judge panels (kimi-k2.6 is shared),
   yielding the pre-registered 2 panels x 16 tasks x 8 seeds = 256 panel-task
   cells.

**Prerequisite still open (blocks a faithful n_eff measurement).** The sweep
runner has no judge-panel / n_eff cell type — `single_turn` cells do not inject
a fixed candidate + rubric and do not compute `EnsembleVerdict.n_eff`. This is
the doc's still-unchecked "judge_ensemble cell type (TBD)" item. Before this
sweep can measure H1/H2 it needs EITHER (A) a judge-panel cell type (inject
candidate+rubric, compute n_eff per panel/task/seed), OR (B) a post-hoc
analysis/EXP-032 script that grades the EXP-018 researcher outputs with each
panel member and computes n_eff + disagreement + BH-FDR. As authored the config
generates per-judge verdict cells; it does not itself run the panel math.

**Sweep slug / ADR-026 actor.** The full-run sweep slug is
`JUDGE-PANEL-DIVERSE-001` (the slug named under "Naming + slug" above). The
runner derives the ADR-026 actor from the slug (`judge-panel-diverse-001`);
there is no separate actor field. All five judges are `-cloud` (tier 1). At
central dispatch this must either run under a tier-1 budget bucket with
headroom (e.g. `bakeoff-tier1`, $100/day) or have a tier-1 cap provisioned for
`judge-panel-diverse-001` (est spend <$2 flat-rate, so it also clears the
default `*` $2/day cap). Registration under this slug (`lab exp register ...
--slug JUDGE-PANEL-DIVERSE-001`) is required before `--enforce-pre-registration`
will accept it — the smoke registered `JUDGE-PANEL-SMOKE-001`, not this slug.
