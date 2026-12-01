---
doc_id: exp-034-ft-dpo-01
title: 'EXP-034: FT-DPO-01 — pre-registered DPO fine-tune of a local 7B base on preference pairs vs SFT baseline'
zone: lab
kind: exp
status: planned
owner: m
created: '2026-06-17'
last_updated: '2026-06-17'
last_verified: '2026-06-17'
tags:
- lab
- exp
- fine-tuning
- dpo
- preference-alignment
- pre-registered
- adr-004
depends_on:
- kind: doc
  target: adr-004-reliability-discipline
- kind: doc
  target: adr-009-scoreboard-objective
- kind: doc
  target: f-022-bfcl-n8-ft-confirms-h1
- kind: code
  target: packages/lab-eval/src/lab/eval/builtin/
- kind: code
  target: scripts/train_dpo.py
- kind: doc
  target: exp-013-r3-hard-n8
- kind: doc
  target: f-015-judge-calibration
- kind: doc
  target: f-023-brutal-n8-ft-confirms-h2
- kind: doc
  target: f-024-hard-n8-ft-confirms-h3-mem
- kind: doc
  target: exp-013
- kind: doc
  target: exp-035-stats-consultant-vs-baseline
- kind: code
  target: packages/lab-eval/src/lab/eval/builtin
watchdog_ack: 'parked pending L-1 FT-flywheel resurrect/kill decision; DPO/GRPO preference-pair data unfunded (audit B1) — un-ack when the flywheel EXP dispatches (audit X-4, 2026-07-11)'
---

# EXP-034: FT-DPO-01 — DPO over the EXP-013 SFT baseline

Date created: 2026-06-17
Pre-registered: this commit
Status: planned

## Background

EXP-013 (and its N≥8 re-runs R1/R2/R3, F-022/F-023/F-024) confirmed
that QLoRA SFT on lab-curated agentic trajectories produces a
held-out lift on BFCL and the brutal/hard suites for Qwen3-4B. The
recipe is now well-characterized.

The finetuning survey (`docs/research/finetuning-survey-2026-06-17/preference_alignment.md`)
documents that DPO and its variants have become the default
post-SFT preference-alignment step at the 7B class, with three
caveats: (a) likelihood-displacement pathologies (Razin et al. 2024),
(b) off-policy degradation as the policy drifts from the SFT
reference, and (c) length bias gaming reward proxies. None of these
have been measured on the lab's own SFT models.

EXP-034 is the lab's first DPO experiment. It does NOT chase a
benchmark headline — it answers whether the standard SFT-then-DPO
recipe produces a measurable *agentic* lift over SFT alone on the
lab's existing eval suites, and whether it does so without
regressing the BFCL non-regression gate that ADR-009 cares about.

## Implementation prerequisites

The lab does not yet ship a DPO training script. Wiring gaps:

- [ ] `scripts/train_dpo.py` — wrapper around TRL's `DPOTrainer`
      that consumes the same QLoRA adapter format EXP-013's SFT
      script emits. Honors the same MLflow logging conventions.
- [ ] Preference dataset frozen at this pre-reg commit at
      `data/datasets/dpo-agentic-v0.1/` — see Method §Preference set
      for source mix.
- [ ] LiteLLM lane for the DPO-finetuned adapter
      (`qwen2.5-7b-dpo-v01`) so the existing eval harness can score
      it without bespoke wiring.
- [ ] Smoke test: 100-step DPO run, confirm loss decreases on
      train-set held-out 200 pairs, confirm produced adapter loads
      and answers a sample BFCL row through the LiteLLM lane.

Until those four boxes are done, treat EXP-034 as
scheduled-but-not-runnable.

## Hypothesis

- **H1 (quality lift over SFT base)**: DPO model pass@1 on the lab's
  `pbs-agent-brutal-v0.1` suite is ≥ SFT-base + 0.05 (absolute
  pass-rate). The SFT base is the EXP-013-R2 checkpoint
  (Qwen3-4B-QLoRA-SFT). The +0.05 threshold matches the EXP-013 H2
  pre-reg gate; this is the bar for "DPO earned its compute."
- **H2 (BFCL non-regression)**: DPO model BFCL v3 AST overall is
  within −0.02 of SFT-base. ADR-009 treats BFCL regression as a
  scoreboard-gate failure; we pre-register that any regression
  beyond −0.02 (twice the typical seed noise on EXP-013-R1) refutes
  H2 regardless of H1.
- **H3 (cost-to-train vs lift)**: DPO wall-clock training cost is
  ≤ 2.5× SFT wall-clock for the same hardware, and the BFCL+brutal
  combined lift is ≥ 0.03 per GPU-hour spent on DPO. This is a
  trade-off check, not a hard gate — it informs whether DPO becomes
  a default step in the lab's FT recipe.

## Method

### Base model

`Qwen2.5-7B-Instruct` (the workhorse local 7B; fits Q4 inference and
the QLoRA-DPO adapter trains in <12 GB VRAM with bf16). Justification
for choosing Qwen2.5-7B over Qwen3-4B (EXP-013's base): the
preference-alignment survey reports DPO gains are more pronounced at
7B than at smaller scales, and the lab needs a 7B-class DPO recipe
on the shelf for downstream stats_consultant and supervisor work.

### SFT baseline

Same EXP-013 SFT recipe, applied to Qwen2.5-7B with the same
60/40 mix of agentic trajectories. This baseline is the comparison
point for H1 and H2 — the DPO arm trains *from* this SFT checkpoint,
not from the raw base. We call this checkpoint `qwen2.5-7b-sft-v01`.

### Preference set

Target: 6k preference pairs, drawn from three sources:

1. **UltraFeedback-binarized** (Tunstall et al., HuggingFaceH4) —
   3k pairs sampled to match the lab's agentic distribution. This
   anchors against the published DPO recipe.
2. **Lab-internal AI-judged pairs** — 2k pairs generated by running
   the SFT checkpoint twice on `pbs-agent-brutal-v0.1` and
   `pbs-comp-research-v0.1` tasks with two different temperatures
   (T=0.3 vs T=0.9), then having `glm-5.1-cloud` (the F-015 alt-family
   judge) score-rank the pairs against the existing rubrics. This
   probes whether *in-distribution* lab preferences buy anything
   beyond UltraFeedback's general signal.
3. **Held-out trajectory pairs** — 1k pairs from the EXP-013
   trajectory-success dataset: successful trajectory chosen over a
   matched-prompt failed trajectory (real failure, not synthetic).
   This is the agentic signal the lab uniquely owns.

The mix and exact row count are frozen at this pre-reg commit.

### Training framework

TRL `DPOTrainer` + Hugging Face PEFT (QLoRA adapter on top of the
SFT QLoRA adapter, merging at end of training so the deployable
artefact is a single Qwen2.5-7B-DPO adapter). Hyperparameters frozen
here: `beta=0.1`, `lr=5e-7`, `batch_size=4`, `grad_accum=8`,
`epochs=1`, `max_length=2048`, `loss_type="sigmoid"` (standard DPO).
Reference model = the SFT checkpoint, kept on CPU and swapped in
per batch (avoids second-model VRAM pressure on the 3080 Ti).

### Seeds and N

- **Training seeds**: N=3 independent DPO runs over the same
  preference set with seeds {41, 42, 43}. Single-seed deviation
  from ADR-004's N≥8 default is **justified** here on cost grounds:
  one DPO run is ~10 GPU-hours; N=8 is ~80 GPU-hours, prohibitive
  for a first-pass recipe characterization. The N=3 spread gives a
  bootstrap CI on the train-side metric; the **eval-side** N≥8
  discipline is preserved (see below).
- **Eval seeds**: N=8 per checkpoint per suite, matching EXP-013-R1/R2/R3.
  Each of the 3 trained DPO checkpoints is evaluated at N=8 against
  BFCL v3 (1000 tasks) and `pbs-agent-brutal-v0.1` (24 tasks). Same
  for the SFT baseline checkpoint as comparison.
- Total: 3 (DPO) + 1 (SFT) checkpoints × 2 suites × 8 seeds =
  64 eval cells on brutal + 32 BFCL runs (BFCL is its own 1000-task
  eval — 8 runs).

### Eval suite

Same suite EXP-013 used so the results are directly comparable to
F-022/F-023/F-024:

- BFCL v3 AST overall (1000 tasks) — H2 non-regression gate
- `pbs-agent-brutal-v0.1` (24 tasks) — H1 lift gate

Family-diverse judge per F-015: `glm-5.1-cloud` for brutal-suite
rubric scoring (deterministic axes — pass/fail). No additional
judges layered.

### Statistical analysis

Per ADR-004: pass^k with bootstrap CI. H1 confirms if the
paired-bootstrap CI for `pass_DPO_mean − pass_SFT_baseline` excludes
0 and the point estimate is ≥ +0.05. H2 refutes if the BFCL CI for
`pass_DPO − pass_SFT_baseline` reaches below −0.02. Reporting per
ADR-009 scoreboard discipline: report per-checkpoint mean +
bootstrap CI, then aggregate across the 3 DPO seeds.

## Success / failure criteria

- **CONFIRMED**: H1 + H2 pass. H3 is informational. → DPO becomes
  a default recipe step; `qwen2.5-7b-dpo-v01` joins the deployable
  model registry. F-NNN documents the recipe + headline numbers.
- **PARTIAL via H1 fail**: brutal lift < +0.05 but BFCL holds. →
  DPO doesn't earn its compute on this preference mix; finding
  documents the negative result and motivates EXP-034b with a
  different mix (likely heavier on lab-internal pairs, or KTO over
  DPO per the survey's unpaired-data finding).
- **REFUTED via H2 fail**: BFCL regresses > −0.02. → the
  preference set is contaminated with response shapes that conflict
  with BFCL's strict tool-call format. F-NNN documents the
  catastrophic-forgetting-style failure mode; EXP-034b applies
  Wang/Tulu-style "BFCL-replay" mixed back into the DPO data.
- **MIXED**: H1 and H2 both confirm directionally but at < +0.03 /
  > −0.01 noise margins. Finding documents the inconclusive result.

## Kill criteria

- Training loss diverges (>2× the first-step value) at any point in
  the DPO run for any seed. Halt the run, do not re-run with the
  same hyperparameters.
- Eval lift < 0 (DPO worse than SFT) on the *brutal suite* after
  50% of the planned eval cells (32/64) — kill the remaining cells,
  publish the negative result with the partial data.
- Wall-clock > 24 hours total across the 3 training runs (2× the
  expected 30 GPU-hours assuming serial execution on the 3080 Ti).
- Any DPO checkpoint fails to load through the LiteLLM lane after
  training — adapter-merge failure; halt the experiment, fix
  tooling, restart.

## Out of scope

- **PPO / GRPO**. The DPO-vs-PPO debate from Xu et al. 2024 is
  noted; a single 3080 Ti cannot host PPO's 4-model setup. Future
  EXP-035 if a remote GPU becomes available.
- **KTO / IPO / SimPO / ORPO**. Documented in the survey; if H1
  fails, EXP-034b picks the survey-recommended next variant.
- **Iterative DPO**. Single-round DPO only. Iterative requires
  preference-regeneration tooling not yet in tree.
- **Length bias correction**. Standard DPO; no length normalization.
  If the DPO model wins H1 but is suspiciously verbose, a follow-up
  ablation gates a SimPO retry.
- **Cross-suite generalization beyond BFCL + brutal**. The
  `pbs-comp-research-v0.1` and `pbs-stats-v0.1` suites are
  out-of-distribution for the SFT base and are not the gate here.

## Followups gated on this result

- **CONFIRMED** → F-NNN headline + `qwen2.5-7b-dpo-v01` enters the
  model registry as `tier-0-deployable`. EXP-035 runs the same recipe
  on Qwen2.5-3B for the lightweight lane.
- **REFUTED via H2** → BFCL-replay amendment; EXP-034b.
- **PARTIAL via H1** → EXP-034b swaps preference mix toward
  lab-internal pairs; if still null, drop DPO as a default and
  document the negative finding.

## Files

- `scripts/train_dpo.py` — DPO trainer (to be authored)
- `data/datasets/dpo-agentic-v0.1/` — frozen preference set
  (to be authored)
- `conf/sweep/ft-dpo-01-eval.yaml` — eval sweep config
  (to be authored)
- `packages/lab-eval/src/lab/eval/builtin/` — existing scorers
- `docs/research/finetuning-survey-2026-06-17/preference_alignment.md`
  — context document
