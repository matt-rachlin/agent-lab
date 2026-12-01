---
doc_id: runbook-ft-method-selection
title: 'FT method selection — SFT, DPO, SimPO, ORPO, merging'
kind: runbook
status: active
last_verified: '2026-06-17'
zone: lab
owner: m
created: '2026-06-17'
last_updated: '2026-06-17'
tags:
- fine-tuning
- preference-alignment
- model-merging
depends_on:
- kind: doc
  target: adr-004-reliability-discipline
- kind: doc
  target: adr-008-result-trust-lifecycle
- kind: doc
  target: exp-013-r3-hard-n8
- kind: doc
  target: f-024-hard-n8-ft-confirms-h3-mem
- kind: doc
  target: adr-009-scoreboard-objective
- kind: doc
  target: adr-014-composition-multi-agent
- kind: doc
  target: exp-013
---

# FT method selection

Decision rules for what to reach for when the lab needs to improve a
local model. Master plan `docs/plans/master-2026-06-17.md` §2 row 5;
underlying evidence:
[preference_alignment.md](../research/finetuning-survey-2026-06-17/preference_alignment.md),
[sota_2026.md](../research/finetuning-survey-2026-06-17/sota_2026.md).

The lab's hardware envelope (1× RTX 3080 Ti, 12 GB VRAM, bf16, 7-13B
models) shapes every recommendation here.

## Scripts under `/data/lab/ft/`

| Stage | Script | Notes |
|---|---|---|
| SFT | `train_toolcall_qlora.py` | Unsloth QLoRA on the tool-calling mix (the lab's default base). |
| DPO | `train_dpo.py` | `trl.DPOTrainer`. β≈0.1, frozen reference via PEFT adapter-disable. |
| SimPO | `train_simpo.py` | `trl.CPOTrainer` with `loss_type='simpo'`, `cpo_alpha=0`. |
| ORPO | `train_orpo.py` | `trl.ORPOTrainer`. SFT + preference in one stage. |
| Merge | `merge_models.py` | mergekit wrapper. TIES (default) / DARE / linear / SLERP. |

Smoke tests at
[`tests/unit/ft/test_preference_scripts.py`](../../tests/unit/ft/test_preference_scripts.py).
Queue real runs via pueue (see `/data/lab/ft/QUEUE.md`); each script wires
jobs-status, so the TUI shows progress when running.

## Decision flow

```mermaid
flowchart TD
    Q[Is there a deficit in the local model?] --> A{What kind?}
    A -->|format / new capability| SFT[SFT: train_toolcall_qlora.py]
    A -->|preference / behavior choice| P{Have a preference dataset?}
    A -->|combine 2+ specialist models| MERGE[merge_models.py --strategy ties]
    P -->|yes paired chosen/rejected| D{Already SFT'd on this domain?}
    P -->|yes unpaired thumbs only| KTO[KTO — not yet in the lab; future row]
    P -->|no| GEN[Generate prefs first see below]
    D -->|yes| DPO[DPO: train_dpo.py]
    D -->|no| ORPO[ORPO: train_orpo.py — SFT+pref combined]
    DPO --> SIMPOQ{Length-bias suspected in eval?}
    SIMPOQ -->|yes ablation| SIMPO[SimPO: train_simpo.py with length-controlled judge]
    SIMPOQ -->|no| END[Eval + scoreboard]
    SIMPO --> END
    ORPO --> END
    MERGE --> END
```

## When to use each method

### SFT (`train_toolcall_qlora.py`)

Use when:

- Teaching a new **format** (the lab's Hermes-style tool-calling
  template — see EXP-013 / F-024).
- Teaching a new **capability** with clear demonstrations (math chain
  of thought, code edits with diff format).
- You have a clean SFT corpus (one good response per prompt) but no
  paired preferences yet.
- First post-pretraining stage on any new base model. **You always
  SFT before DPO** unless you reach for ORPO.

Do not use when:

- You're trying to nudge tone or harmlessness — that's a preference
  problem (use DPO / ORPO).
- The deficit is data-curation, not modeling — clean the data and
  rerun SFT before reaching for preference methods.

Pre-registration: ADR-004 N≥8 seeds + bootstrap CIs apply, contamination
probe per ADR-004 §F12 (n≥100 stratified) is mandatory for any FT
finding above importance 5.

### DPO (`train_dpo.py`)

Use when:

- You have a **paired** preference dataset (`{prompt, chosen,
  rejected}`).
- The base model is already SFT'd on the target distribution.
- You want the de-facto default for 2024-2026 open-weights
  post-training. **This is the right baseline.**

Knobs (defaults in the script):

- β = 0.1 — survey-recommended for the lab's 7-13B regime
  ("β≈0.1 is the right baseline" — `preference_alignment.md`).
- lr = 5e-7 — 1-2 OoM smaller than SFT.
- 1 epoch is usually enough; more risks likelihood displacement
  (Razin et al. 2024).

Known failure mode: **length bias** — DPO models systematically produce
longer outputs and can game length-correlated judges. Always run a
length-controlled judge on the held-out before claiming a win.

### SimPO (`train_simpo.py`)

Use when:

- You want a **reference-free** DPO variant (no frozen base needed,
  smaller VRAM footprint at training time).
- You're running an explicit ablation against DPO.

**Do not** treat a SimPO win as real until you have:

- A length-controlled judge result.
- A cross-family judge (different family from the one used to
  generate preferences).

Survey caveat (`preference_alignment.md`): much of SimPO's
mid-2024 leaderboard lift came from length normalization defeating
length bias in the judge, not from a genuinely better optimization
target. Subsequent Arena-Hard / MT-Bench / MixEval-Hard re-evals
shrank the gap.

Knobs:

- β = 2.0 — Meng et al. used 2.0-2.5. Larger than DPO because the
  reward is length-normalized.
- γ (target margin) = 1.0.

### ORPO (`train_orpo.py`)

Use when:

- You have a preference dataset but **no SFT'd base on this
  domain** — ORPO folds SFT + preference into one loss.
- Compute budget is tight (one training run, not two).
- You don't have a reference model to spare for DPO at training time.

Trade-off (survey, `preference_alignment.md`): without a reference
model, KL control is implicit. ORPO can drift further from the base
model on the same data than DPO does. Watch the original-capability
eval (catastrophic-forgetting probe).

Knobs:

- β (odds-ratio weight) = 0.1.
- lr = 8e-6 — between SFT and DPO; matches Hong et al. for 7B.

### Model merging (`merge_models.py`)

Use when:

- You have 2+ specialist adapters / models and want to **compose
  capabilities without retraining** (e.g., tool-call SFT + math FT +
  code FT into one model).
- Cheap experiment: merging is minutes, not hours. Cheaper than
  another training run.
- You want a model soup baseline.

**Do not** use as a substitute for a real ablation: a merge is a
distinct artifact and needs its own scoreboard run.

Strategy picker:

| Strategy | When |
|---|---|
| `ties` (default) | First thing to try. Resolves sign conflicts via magnitude voting (Yadav et al. 2023). Survey-recommended baseline. |
| `dare` | Adds random delta-weight drop before TIES (Yu et al. 2024). Useful when models conflict heavily on shared params. |
| `linear` | Weighted sum — the original "model soup" (Wortsman et al. 2022). Use as a no-conflict-resolution baseline. |
| `slerp` | Spherical interpolation between exactly 2 models. Use when interpolating along a single capability axis. |

Install: `uv pip install mergekit` (not in the lab venv by default —
keep the dep optional since it's a separate stage).

## When merging beats further training

- The two capabilities you want are **already in two adapters**.
  Merging is O(minutes) on CPU; training is O(hours) on the 3080 Ti.
- The training data for the combined capability would be **synthetic
  or low-quality** — the survey's "data curation matters more than
  method" point bites hardest here.
- You suspect **catastrophic forgetting** — merging trades off
  capabilities differently from fine-tuning on a combined mix; can
  preserve A while adding B.
- You want a **model-soup ensemble** baseline before reaching for
  more elaborate methods.

## When further training beats merging

- Capabilities **don't yet exist** in adapter form on a compatible
  base — you have to train them first.
- The base models have **different tokenizers** (mergekit fails or
  needs `--allow-crimes`; results are erratic).
- The merged model fails the held-out — merge can't recover.
- You need a **calibrated preference shift** (DPO / SimPO / ORPO)
  rather than a capability composition.

## Eval discipline (every method, no exceptions)

1. Pre-register the EXP doc (ADR-004; the commit creating the doc IS
   the pre-registration).
2. N≥8 seeds, pass^k with bootstrap CIs.
3. Contamination probe at n≥100 stratified (ADR-004 §F12 amendment;
   n=400 ideal).
4. Original-capability retention check (catastrophic forgetting):
   reuse the SFT or BFCL held-out, not the preference set.
5. Length-controlled judge for any DPO-family method.
6. Cross-family judge before calling any preference win real.

`ship-checklist` skill before declaring done. Trust lifecycle
(ADR-008): only verified runs can ground findings.

## Related

- ADR-004 — evaluation rigor (N≥8 seeds, pass^k, contamination
  probe).
- ADR-009 — scoreboard gates tier promotion on FT quality.
- ADR-014 — composition primitives (merged models compose as the
  same primitive kinds).
- EXP-013 — the lab's SFT baseline.
- EXP-FT-DPO-01 — pre-reg for DPO-vs-SFT on the tool-call task
  (master plan §2 row 4).
- Survey: [`finetuning-survey-2026-06-17/preference_alignment.md`](../research/finetuning-survey-2026-06-17/preference_alignment.md).
- Survey: [`finetuning-survey-2026-06-17/sota_2026.md`](../research/finetuning-survey-2026-06-17/sota_2026.md).
