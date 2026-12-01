---
doc_id: f-042-ioi-name-mover-causal-validation
title: 'F-042: gpt2-small name movers causally carry the IOI logit difference (direct effect +5.61, CI [5.29, 5.93]) — and naive zero-ablation understates it ~30x because backup name movers self-repair. First interpretability-track finding; validates the lab harness + the ADR-053 scope expansion end-to-end'
zone: lab
kind: finding
status: active
owner: m
created: '2026-07-04'
last_updated: '2026-07-04'
last_verified: '2026-07-09'
trust_level: validity_passed
importance: 7
experiment_slug: EXP-064b
run_ids:
- 0a454917878c
- 64d069608a3b
tags:
- lab
- finding
- interpretability
- mechanistic
- ioi
- gpt2
- path-patching
- hydra-effect
- causal-validation
- adr-053
- adr-054
- adr-009
- adr-004
- adr-008
- exp-064
depends_on:
- kind: doc
  target: exp-064-ioi-name-mover-causal-repro
- kind: doc
  target: exp-064b-ioi-name-mover-path-patch
- kind: doc
  target: adr-054-interpretability-track-mechanistic-method
- kind: doc
  target: adr-053-scope-expansion-ai-ml-research-lab
- kind: doc
  target: adr-009-scoreboard-objective
- kind: doc
  target: adr-004-reliability-discipline
- kind: doc
  target: adr-008-result-trust-lifecycle
- kind: code
  target: scripts/exp064_ioi_name_movers.py
- kind: code
  target: scripts/exp064b_ioi_path_patch.py
- kind: code
  target: packages/lab-interp/src/lab/interp/hooks.py
- kind: artifact
  target: analysis/exp-064/ioi-result.json
- kind: artifact
  target: analysis/exp-064b/ioi-path-patch-result.json
---

## TL;DR

In gpt2-small, the canonical **name-mover heads {9.9, 9.6, 10.0} causally
carry the Indirect-Object-Identification logit difference**: with the
downstream attention frozen so backups cannot compensate, ablating them
**drops the IO−S logit diff by +5.61 (95% bootstrap CI [5.29, 5.93])** —
a full reversal of a clean +3.76 — while a matched non-circuit control does
nothing (−0.08). **Naive zero-ablation of the same heads removes only +0.18
(CI brackets 0, INCONCLUSIVE)** because backup name movers self-repair (the
"Hydra" effect): the naive intervention reveals just **~3% of the true
direct effect**. This is the **first interpretability-track finding
(ADR-054)**; it meets the ADR-009 § per-track causal-validation bar and
empirically closes the ADR-053 scope-expansion loop — the lab's full
apparatus (pre-reg → intervention → bootstrap CI → trust ladder) produced a
verified result on a **non-agent** object.

## Evidence

| EXP | intervention | Δ name-mover | verdict | MLflow run |
|---|---|---|---|---|
| **EXP-064** | naive zero-ablation | +0.18, CI [−0.01, +0.37] | H1/H2 INCONCLUSIVE → FAIL | `0a454917878c` |
| **EXP-064b** | frozen-backup path patch | **+5.61, CI [+5.29, +5.93]** | H1/H2 **PASS** | `64d069608a3b` |

Both n=96 IOI prompts, gpt2-small on CPU (deterministic — variance is the
prompt set, ADR-054 §6), B=5000 paired bootstrap. Clean logit diff +3.76,
CI [3.52, 4.02] (H0: the model does IOI). Control heads under the identical
freeze: −0.08, CI [−0.16, −0.001]. Specificity Δ_nm − Δ_ctrl = +5.69, CI
[+5.38, +6.00].

## Background

IOI (Wang et al. 2022): on *"When Mary and John went to the store, John
gave a drink to ___"* gpt2 predicts the non-repeated name (Mary). Name-mover
heads copy the indirect object to the final position. EXP-064 pre-registered
a naive zero-ablation of the canonical name movers and predicted the logit
diff would collapse. It did not — it barely moved. EXP-064b pre-registered
the fix (freeze `blocks.{9,10,11}.attn.hook_z` to their clean values so
backup heads cannot react, then ablate) and predicted a large direct effect.

## Interpretation

1. **Name movers are causally load-bearing for IOI.** With compensation
   suppressed, removing them doesn't just weaken the answer — it reverses
   the model's preference (+3.76 → ~−1.85). The effect is head-specific:
   matched non-circuit heads under the identical freeze do nothing.
2. **Backup name movers mask the effect under naive ablation.** The 30x gap
   between the naive (+0.18) and direct (+5.61) effect is the signature of
   self-repair (the "Hydra effect", McGrath et al. 2023): ablate the
   primaries and downstream backups increase their name-copying to restore
   ~97% of the logit difference. This reproduces a documented limitation of
   naive ablation and is exactly why the IOI literature uses path patching.
3. **Pre-registration earned its keep, twice.** Eyeballing EXP-064
   (Δ_nm 0.18 > Δ_ctrl 0.08) would tempt a "name movers validated" claim;
   the committed CI gate correctly returned INCONCLUSIVE and forced the
   honest conclusion. EXP-064b's committed >1.0 prediction then cleared with
   an order of magnitude to spare.

## What this means for the lab

- **Meets the ADR-009 § per-track interpretability bar** ("mechanistic claim
  causally validated — a targeted intervention changes behavior as
  predicted") and the ADR-054 §2 bar. The read-only cache (M2) and the
  intervention API + `head_ablation` (M3) are validated end-to-end on a real
  model.
- **Lifts `lab-interp` to rung 4** (a published F-doc with verdicts) and is
  the **first non-agent finding**, empirically demonstrating that the
  ADR-053 scope expansion works: the same pre-reg / trust / bootstrap
  machinery that gates agent findings produced an interpretability finding
  with no new epistemic apparatus.

## Caveats / trust

- `trust_level: validity_passed` — pre-registered, deterministic, reproduced
  identically across two runs, with a within-EXP control and non-overlapping
  bootstrap CIs. Not `verified`: the ADR-008 verifier battery is agent-suite
  machinery not yet defined for interpretability EXPs (a track-specific
  verifier is future work).
- **Contamination check N/A**: this is mechanistic analysis of gpt2's fixed
  pretrained weights, not a fine-tuning/eval-overlap claim, so the ADR-004
  contamination amendment does not apply.
- **Scope**: gpt2-small only, and the freeze is an approximation of full path
  patching (it freezes attention `hook_z`, not MLPs). It is a *reproduction
  on the reference model* — validation of the instrument, not novel science.
  The next rung is the same harness on a deployment-relevant model where the
  answer is unknown.
