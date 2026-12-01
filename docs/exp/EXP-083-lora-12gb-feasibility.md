---
doc_id: exp-083-lora-12gb-feasibility
title: 'EXP-083: 12 GB LoRA feasibility — does ai-toolkit low-VRAM train a usable SDXL
  character LoRA AND a Z-Image character LoRA on-box in <6 h each (usable = ArcFace
  identity-sim >= threshold vs a reference set + Aesthetic v2.5 non-regression); the
  lab''s first measured on-box it/s + wall-clock + peak-VRAM training table (plan EXP-D3)'
zone: lab
kind: exp
status: planned
owner: m
created: '2026-07-15'
last_updated: '2026-07-15'
last_verified: '2026-07-15'
tags:
- lab
- exp
- diffusion
- lora
- training
- adaptation
- ai-toolkit
- identity-sim
- aesthetic
- vram
- two-axis
- adr-004
- adr-035
- adr-074
- adr-076
- l1-local
- dispatch-gated
- campaign-diffusion-2026-07-15
depends_on:
- kind: doc
  target: plan-diffusion-domain-expansion-2026-07-15
- kind: doc
  target: adr-004-reliability-discipline
- kind: doc
  target: adr-008-result-trust-lifecycle
- kind: doc
  target: adr-009-scoreboard-objective
- kind: doc
  target: adr-035-open-source-cloud-driven-agents
- kind: doc
  target: adr-072-diffusion-domain-charter
- kind: doc
  target: adr-073-diffusion-execution-backbone
- kind: doc
  target: adr-074-diffusion-model-registry-licensing
- kind: doc
  target: adr-076-diffusion-gpu-sharing-placement
- kind: doc
  target: diffusion-domain-survey-2026-07-15-adaptation-training
- kind: doc
  target: diffusion-domain-survey-2026-07-15-evaluation
- kind: doc
  target: exp-080-local-t2i-baseline
- kind: code
  target: packages/lab-diffusion/src/lab/diffusion/training/dataset_prep.py
- kind: code
  target: packages/lab-diffusion/src/lab/diffusion/training/lora_config.py
- kind: code
  target: packages/lab-diffusion/src/lab/diffusion/training/lora_run.py
- kind: code
  target: packages/lab-diffusion/src/lab/diffusion/training/registry_entry.py
- kind: code
  target: scripts/diffusion_lora_env_bootstrap.sh
- kind: code
  target: scripts/exp083_lora_feasibility.py
- kind: code
  target: conf/sweep/exp-083-lora-feasibility.yaml
---

# EXP-083: 12 GB LoRA feasibility — usable SDXL + Z-Image character LoRA in <6 h each

Date created: 2026-07-15
Status: planned (DISPATCH-GATED — Phase 6 of `plan-diffusion-domain-expansion-2026-07-15`;
blocked on the ai-toolkit env bootstrap landing (`scripts/diffusion_lora_env_bootstrap.sh`
run, pinned commit recorded) and on the eval scorers — ArcFace + Aesthetic v2.5 — being
cached. Runs as **two overnight `pueue` training batches** under ADR-076 priority tier (4),
yielding to any incumbent EXP campaign.)
Pre-registered: this commit.

## Question

Does the modern local-LoRA path the survey nominates — **ai-toolkit low-VRAM** on the RTX
3080 Ti (12 GB) — actually train a **usable** character LoRA on-box, for both the stable
workhorse base (**SDXL-base**) and the new sweet-spot base (**Z-Image-Turbo 6B**), each in
**under 6 h** of card-time from a small (~10-20 image) self-collected set? "Usable" is
pinned in advance: the trained adapter reproduces the subject's identity (**ArcFace
identity-similarity ≥ threshold** vs a held-out reference set of the subject) **without**
regressing image quality (**Aesthetic v2.5 non-regression** vs the base model on neutral
prompts). This is the **first measured** on-box answer: the survey's training times (§6:
"SDXL LoRA ~3-5 h"; "Z-Image … a few hours") and its "confirmed on 12 GB" claim (§2) are
community anecdotes scaled from 4090/RunPod reports and flagged medium-confidence (§Confidence
& gaps: "actual it/s for SDXL LoRA and Z-Image LoRA under ai-toolkit low-VRAM on the 3080 Ti"
is an explicit empirical gap). This EXP replaces those priors with values measured on this
exact card and decides whether the LoRA track becomes a promised pipeline stage.

## Method

### Tier declaration (ADR-035 — REQUIRED)

| field | value |
|---|---|
| **primary_layer** | `local` (L1) |
| **rationale_for_not_L1** | n/a — primary_layer IS local. The entire question is on-box trainability on the 12 GB 3080 Ti; both adapters train through ai-toolkit low-VRAM under `gpu_lease` (ADR-076) on this card. There is no cloud training arm — the plan (§1.1) routes Qwen-Image LoRA / full fine-tune / FLUX.2 training to cloud as OUT-OF-SCOPE-locally, and this EXP is precisely the local-feasibility check that decides which local trains are real. |
| **rationale_for_not_L2** | n/a — primary_layer is not `frontier`/`cloud`. Cloud LoRA training is a *different* EXP (not pre-registered here); a failure of this EXP is the trigger to consider it, not a co-arm. |

### Trainer + bases (all local L1)

| arm | base model | base license | trainer / method | 12 GB config (frozen at dispatch) |
|---|---|---|---|---|
| **SDXL character LoRA** | SDXL-base 1.0 | OpenRAIL++ (commercial-clean) | ai-toolkit `sd_trainer`, LoRA | bf16, rank 16 / alpha 16, res [768,1024], batch 1, grad-checkpoint, 8-bit AdamW, LR 1e-4, DDPM, `low_vram`, ~1800 steps |
| **Z-Image character LoRA** | Z-Image-Turbo 6B | Apache-2.0 (commercial-clean) | ai-toolkit `sd_trainer`, LoRA | bf16 compute over **fp8-quantized base** + `low_vram` offload, rank 16 / alpha 16, res [768,1024], batch 1, grad-checkpoint, LR 1e-4, FlowMatch, ~1800 steps |

**Both bases are commercial-clean** (chosen deliberately: the resulting adapters inherit a
commercial-OK effective license via ADR-074, so this feasibility run does not manufacture a
non-commercial artifact). The exact ai-toolkit YAML per arm is emitted by
`lab.diffusion.training.lora_config` and pinned into the trace at dispatch (single source of
truth — no hand-edited config). The ai-toolkit commit is pinned by the bootstrap and recorded
in `${AI_TOOLKIT_DIR}/.pinned-commit`.

**Per-arm training config is FROZEN, not swept.** Rank / resolution / optimizer / step-count
are the survey's 12 GB-safe presets, fixed at dispatch. Rank/step-count trade-offs are a
*separate* question (not this EXP) — mixing them in would confound the feasibility verdict.

### Dataset (self-collected, held-out eval split)

- **Training set:** one subject, ~10-20 self-collected images, run through
  `lab.diffusion.training.dataset_prep` (exact + near-dup dedupe, 1024-longest-side resize,
  one caption sidecar `.txt` per image). Captions by the default local captioner
  (`qwen2.5-vl-7b-local` over the LiteLLM proxy); a fixed `trigger_word` binds the identity.
- **Reference set (identity ground truth):** a **held-out** set of the same subject's images,
  never seen in training, used only to compute the ArcFace identity centroid the eval scores
  against.
- **Eval prompt set:** a fixed set of neutral + varied prompts embedding the trigger word
  (for identity) plus a matched trigger-free neutral set (for the aesthetic non-regression
  baseline). Prompt ids are deterministic and content-stable.

### Metrics + exact scorers (two-axis, ADR-enforced)

The eval-side scorer suite carries **≥1 identity/alignment axis AND ≥1 quality/preference
axis** — the two-axis rule holds for training-quality judging just as for generation.

| metric | scorer / version | axis | role |
|---|---|---|---|
| `arcface_identity_sim` | ArcFace (InsightFace `buffalo_l`) cosine vs reference centroid | **identity (alignment)** | usable-LoRA gate |
| `aesthetic_v2_5` | LAION Aesthetic Predictor v2.5 | **quality (preference)** | non-regression gate |
| `it_per_sec` | training throughput (ai-toolkit step timing, ExpRun cell) | throughput | byproduct table |
| `wall_clock_h` | end-to-end training card-time per arm | latency | <6 h gate |
| `peak_vram_mb` | peak VRAM during training (`nvidia-smi` snapshot, ADR-076 rule 4) | resource | 12 GB-fit gate |

`hpsv2` / `pickscore` are computed as **secondary** quality readouts (near-free once images
exist) but are NOT gating — the headline quality axis is `aesthetic_v2_5`, fixed in advance
to avoid metric-shopping. **No LLM judge anywhere**: ArcFace + Aesthetic are learned
perceptual scorers, deterministic given pinned weights — no ADR-029/036/037/038
verifier-tool substitution is owed and there is no free-text `LLM-judged` channel.

### Matrix

- **2 arms** (SDXL, Z-Image) × **2 training reruns** (stability) = **4 trained adapters**.
- Each adapter evaluated on the eval prompt set × **N = 8 eval seeds** → identity + aesthetic
  distributions per adapter (shared seed set across adapters so the same noise is compared).
- One ai-toolkit config file per arm (`conf/sweep/exp-083-lora-feasibility-{sdxl,zimage}.yaml`),
  each a single-arm process-per-job load (ADR-076 rule 4) so peak-VRAM is captured per job and
  VRAM release is provable.

### Reliability discipline (ADR-004)

- **2 training reruns per arm** (independent seeds / data-shuffle) — the stability check: is a
  "usable" verdict reproducible, or a lucky single train? The per-arm headline identity-sim is
  the mean over both reruns' eval distributions, with the **between-rerun** spread reported.
- **N = 8 eval seeds** per (adapter, prompt) cell — the ADR-004 seed floor on the eval side.
- **95% bootstrap CI** (1000 resamples over the prompt×seed matrix, resampling prompts as the
  primary cluster) on every headline axis, per adapter and per arm.
- **pass^k note.** `arcface_identity_sim` / `aesthetic_v2_5` are continuous perceptual metrics,
  so the natural ADR-004 statistic is the bootstrapped mean + CI, not pass^k. Where a binary
  derived rate is useful — an "identity-hit" rate = fraction of eval images with
  `arcface_identity_sim ≥ threshold` — **pass^k (k=1,4,8)** over the 8 seeds is additionally
  reported per adapter, so the reliability floor is expressed both continuously (CI) and as a
  binary success rate. This is the written justification for where bare pass^k does not apply.

## Hypothesis

- **H1 — SDXL character LoRA is usable, trained on-box in <6 h (HEADLINE).** The SDXL adapter
  reaches `arcface_identity_sim` mean ≥ **0.55** (95% CI lower bound ≥ **0.50**) vs the
  reference centroid, with `aesthetic_v2_5` **not CI-separated below** the SDXL-base aesthetic
  on the neutral set (no quality collapse), and **`wall_clock_h` < 6** with `peak_vram_mb`
  < 12,288 on the training job.
  **H1 GATE:** all four of {identity CI-lower ≥ 0.50, aesthetic non-regression (CI-overlap or
  better vs base), wall_clock_h < 6, peak_vram_mb < 12,288} hold on ≥1 of the two reruns AND
  the second rerun's identity-sim CI overlaps the first (reproducible, not a fluke).
- **H2 — Z-Image character LoRA is usable, trained on-box in <6 h.** Same gate as H1 for the
  Z-Image adapter (identity CI-lower ≥ 0.50, aesthetic non-regression vs Z-Image-Turbo,
  wall_clock_h < 6, peak_vram_mb < 12,288, rerun CIs overlap). Judged independently of H1 —
  the fp8-quantized-base + `low_vram` offload path is the load-bearing 12 GB claim (survey §2
  "confirmed on 12 GB" is medium-confidence and verified-by-anecdote only).
- **H3 — training-throughput floor.** Measured `it_per_sec` on each arm is **≥ 1.0 it/s**
  (the survey's "misconfig blows this to 100+ s/it" pitfall did NOT fire — xformers/fused
  path is actually on). Reported per arm as the first measured on-box it/s; a sub-1 it/s
  result is a config-defect signal, not a hardware verdict.
- **H4 — VRAM fit (measured, load-bearing for Z-Image).** Both arms' training `peak_vram_mb`
  stays under **12,288 MB** with an LLM *unloaded*. Z-Image's peak is the load-bearing number
  (the fp8-base + offload 12 GB fit is verified-by-anecdote only, survey §2 / §Confidence).
  **H4 GATE:** Z-Image `peak_vram_mb` < 12,288 on ≥1 clean training job, else the Z-Image
  low-VRAM path is falsified on this card and the arm drops to a smaller resolution / cloud
  (plan §1.1 Qwen-class routing precedent).

4 hypotheses — well under the >10 house threshold, so no BH-FDR/multiplicity control owed.

### Byproduct artifact (registered deliverable, not a hypothesis)

The measured **it/s + wall-clock + peak-VRAM training table** for SDXL and Z-Image LoRA at the
12 GB-safe presets on this 3080 Ti. The survey's extrapolated training times (§6) and its
"confirmed on 12 GB" label (§2) are hereby flagged **medium-confidence priors to be
superseded** by this table on completion; the finding that files EXP-083 carries the measured
table as its primary artifact and updates the survey adaptation-training note's confidence
labels from "anecdote / medium" to "measured".

## Contamination posture

**Contamination probe N/A — with justification.** The 2026-06-17 FT contamination amendment
binds an FT EXP *whose eval suite may overlap the training mix*. Here that overlap is
**structurally excluded by construction**, not merely asserted:

1. **The training images are self-collected and unpublished** — they are not in any base
   model's pretraining corpus, and (being the subject we are teaching) they are the *point* of
   the LoRA, not a leaked eval.
2. **The eval is on a held-out split** — the ArcFace reference centroid and the eval prompt set
   use images/prompts **never seen in training**; identity-sim measures generalization to
   unseen references, not memorization of the train set.
3. **The quality axis (Aesthetic v2.5) is prompt-driven** on neutral prompts the subject never
   appears in — it measures whether training *damaged* the base, orthogonal to the subject.

So there is no train/eval leakage channel to probe: the paired-orig/perturbed n≥100 protocol
answers a question (pretraining contamination of a benchmark) that does not arise for a
self-supervised character LoRA on private images. Named caveat: if the subject is a *public
figure* already in SDXL/Z-Image pretraining, the identity-sim floor is easier to clear on the
base alone — so the eval **reports the base-model (no-LoRA) identity-sim as the control**, and
"usable" requires the LoRA to beat that control with CI separation. This control is the
contamination guard the amendment's spirit asks for, expressed for the identity task.

## Success / failure criteria

- **CONFIRMED (the local LoRA track is real):** H1 ∧ H2 pass. Both bases train usable
  character LoRAs on-box in <6 h; the LoRA track becomes a promised pipeline stage (plan §6.1
  brand-kit / §6.2 game-asset style-LoRA). The it/s + peak-VRAM table + the two registry
  entries (`lab.diffusion.training.registry_entry`, base_model + inherited license) file as
  the EXP-083 finding.
- **PARTIAL (one base only):** exactly one of H1/H2 passes. The finding files the honest
  single-base capability (likely SDXL — the stable workhorse — passes while Z-Image's
  fp8-offload path is slower/tighter), and the LoRA track ships on that base with the other
  flagged research-track.
- **H3 fails (sub-1 it/s):** a config-defect signal (fused/xformers path off, wrong dtype) —
  diagnose and re-dispatch, do not file a hardware-negative on a misconfig.
- **H4 fails (Z-Image over 12 GB):** the fp8-base + `low_vram` 12 GB claim is falsified on this
  card; Z-Image LoRA drops to reduced resolution or the cloud tier, and the finding records the
  Ampere-offload negative result (a genuinely useful hardware finding).

## Kill criteria

- **Scorer weights absent / load failure:** ArcFace (`buffalo_l`) or Aesthetic v2.5 weights
  are not cached and cannot be fetched at dispatch → halt before burning GPU time; scorer
  availability is a hard dispatch dependency, not a runtime discovery.
- **ai-toolkit env not pinned / not present:** `${AI_TOOLKIT_DIR}/.pinned-commit` missing or
  the venv absent → `lora_run` fails fast with the bootstrap hint; fix the env before dispatch,
  never train against a floating HEAD.
- **VRAM OOM / box-crash risk:** any training job OOMs or a foreground/uncapped load is detected
  → halt immediately; ADR-076 rule 3 (detached + mem-capped `systemd-run`) was breached and
  must be fixed before re-dispatch (the twice-seen box-killer).
- **Wall-clock > 2× estimate** (estimate: ≤6 h card-time per arm; WALL-CLOCK unbounded under
  contention — see GPU budget) → diagnose the trainer/scheduler path, not a blind re-run.
- **Caption/dataset defect:** if dataset-prep drops the set below a viable image count
  (e.g. over-aggressive near-dup dedupe leaves <6 images) → halt and re-prep; a starved set
  falsifies nothing about the trainer.

## GPU budget + queueing honesty (ADR-076)

- Card-time estimate: **~3-6 h per arm** training (survey §6 SDXL ~3-5 h; Z-Image a few hours),
  plus ~10-20 min eval per adapter (4 adapters × 8 seeds × prompt set + scoring). **This is
  card-time, not wall-clock.**
- **Diffusion is a yielding tenant (ADR-076 rule 1 + 5):** LoRA training holds priority tier
  **(4) "long training runs — overnight `pueue` batches only"** — the lowest tier; it yields to
  any incumbent EXP campaign, the XTTS voice daemon, and every faster diffusion job. Realistic
  wall-clock is therefore **unbounded and expected to span multiple nights**; the EXP does not
  assume a free card and must not preempt.
- **GPU budget honest: 2 × <6 h overnight batches** (one per arm), each launched **detached +
  memory-capped** via `systemd-run --user -p MemoryMax=40G -p MemorySwapMax=0 --collect`,
  process-per-job so VRAM release is provable and peak-VRAM is captured per job. The training
  process itself acquires `lab.core.gpu_lease` + `wait_for_gpu_free()` before touching CUDA and
  shells out to ai-toolkit's own venv (never imports it). Orphan check: `systemctl --user
  status` after any `pueue kill` (ai-toolkit runs in a venv, not a container — no `podman ps`
  orphan class here, but a `--collect` unit is the containment).

## Trust lifecycle (ADR-008)

Runs enter at `raw`; eligible for `validity_passed` on clean completion + an analysis re-run
from the frozen `trace.jsonl` + checkpoint. There is **no battery driver for diffusion
perceptual/identity metrics**, so this EXP's trust ceiling is `validity_passed` — its numbers
are honest measured feasibility results, not `verified`-tier claims, and cannot alone ground a
finding above importance 5 without corroboration. EXP-082 (metric reliability) supplies the
power analysis that tells us which of these CI-separations (identity-sim, aesthetic delta) are
real vs between-seed noise.

## Scoreboard contribution (ADR-009)

Up to four `local`-tier LoRA-training rows (SDXL + Z-Image × 2 reruns), keyed on
`(arcface_identity_sim, aesthetic_v2_5, it_per_sec, wall_clock_h, peak_vram_mb)` with 95% CIs,
PENDING the run — a **new on-box adaptation-capability axis** on the board, labelled with its
honest `validity_passed` trust ceiling. First diffusion-*training* entry; does not enter any
verified-only view.

## Persistence + dispatch invariants

- The sweep/eval driver runs under `lab.platform.exp_persistence.ExpRun` (incremental
  `trace.jsonl` per eval cell + per training-step-checkpoint mirror, atomic checkpoint JSON,
  MLflow run) — the EXP-persistence invariant. Driver: `scripts/exp083_lora_feasibility.py`
  (NOT authored in the Phase-6 build commit), dispatched via `systemd-run` under
  `.venv-diffusion` for the eval side; the **training** side shells out to ai-toolkit's own
  venv via `lab.diffusion.training.lora_run` (never `.venv` / lab-dispatch, which hardcodes the
  torch-less venv, and never the ai-toolkit env for lab code).
- **No agent tool surface** → ADR-039 containerization N/A. ai-toolkit is third-party *training*
  code, not model-driven agent-tool code (plan §4 Phase 6 explicit note); it runs in its own
  sandboxed venv as a subprocess. There is no `run_agent` / tool surface in this EXP.
- **License inheritance (ADR-074):** each trained adapter's registry entry is emitted by
  `lab.diffusion.training.registry_entry.build_lora_entry`, which sets `base_model` and copies
  the license posture from the base so `effective_license()` re-derives the AND at read time —
  a commercial-clean base yields a commercial-OK adapter; the machinery is proven here on
  commercial bases and is the same gate that forces a future Flux-dev LoRA non-commercial.

## Dispatch dependencies (must clear before sweep dispatch)

1. Pre-reg committed + registered (`lab exp register`, slug `EXP-083-LORA-12GB-FEASIBILITY`) —
   the orchestrator owns this step.
2. **ai-toolkit env bootstrapped**: `scripts/diffusion_lora_env_bootstrap.sh` run with a pinned
   `AI_TOOLKIT_COMMIT`; `${AI_TOOLKIT_DIR}/.pinned-commit` + `.venv/bin/python` present.
3. **Scorer weights cached**: ArcFace `buffalo_l` (InsightFace) + LAION Aesthetic Predictor
   v2.5 present in `~/.cache/huggingface-diffusion`; secondary scorers optional.
4. **Dataset prepared**: training set + held-out reference set + eval prompt set built via
   `lab.diffusion.training.dataset_prep`; image count ≥ viable floor after dedupe.
5. Frozen per-arm ai-toolkit YAML emitted by `lab.diffusion.training.lora_config` and pinned
   into `conf/sweep/exp-083-lora-feasibility-*.yaml` (not ad-hoc).
6. Driver `scripts/exp083_lora_feasibility.py` + sweep YAMLs authored (Phase-6b) and gate-green
   on CPU (mocked trainer + mocked scorers) before any GPU submit (ADR-076 CPU-first gate).
7. GPU overnight-batch slot: behind any incumbent EXP campaign (tier 4, lowest — yields to all).

## Out of scope

- Rank / step-count / LyCORIS-vs-LoRA / DoRA method sweeps — training config is frozen per arm
  here; method comparison is a separate EXP.
- Style LoRA (this EXP is character/identity only — the aesthetic axis is a *non-regression*
  guard, not a style-fidelity target); style-LoRA fidelity is a followup.
- FLUX.1 LoRA (quantized base + block-swap, overnight-class) — plan §1.1 RESEARCH-TRACK, not a
  feasibility arm here.
- Qwen-Image LoRA / full fine-tune / DreamBooth-XL / FLUX.2 training — plan routes these to
  cloud; not a local arm.
- Any `verified`-tier promotion — no diffusion perceptual/identity battery exists.
- JoyCaption Beta One captioning quality vs the default VLM captioner — a tranche-2 followup;
  this EXP uses the default `qwen2.5-vl-7b-local` captioner.

## Reproduction

```bash
lab exp register docs/exp/EXP-083-lora-12gb-feasibility.md --slug EXP-083-LORA-12GB-FEASIBILITY
# One-time env bootstrap (outside the sandbox; pin the commit):
AI_TOOLKIT_COMMIT=<sha> scripts/diffusion_lora_env_bootstrap.sh
# Phase-6b drivers (NOT in this commit). Training arm — overnight, detached + mem-capped:
systemd-run --user -p MemoryMax=40G -p MemorySwapMax=0 --collect --unit exp083-sdxl \
  /data/lab/code/.venv-diffusion/bin/python scripts/exp083_lora_feasibility.py \
  --config conf/sweep/exp-083-lora-feasibility-sdxl.yaml --action train
systemd-run --user -p MemoryMax=40G -p MemorySwapMax=0 --collect --unit exp083-zimage \
  /data/lab/code/.venv-diffusion/bin/python scripts/exp083_lora_feasibility.py \
  --config conf/sweep/exp-083-lora-feasibility-zimage.yaml --action train
# Eval each trained adapter (8 seeds × prompt set; ArcFace + Aesthetic v2.5):
python scripts/exp083_lora_feasibility.py --config conf/sweep/exp-083-lora-feasibility-*.yaml \
  --action eval
lab analyze report EXP-083-LORA-12GB-FEASIBILITY
```

## Followups gated on this result

- H1 ∧ H2 pass → the LoRA track ships: brand-kit character LoRAs (plan §6.1) + game-asset
  style LoRAs (plan §6.2) default to the ai-toolkit path; the two registry entries land with
  inherited commercial-OK licenses.
- H2 fail (Z-Image over 12 GB or slow) → Z-Image LoRA to reduced-res or cloud; SDXL-only local
  track; Ampere-offload hardware-negative finding.
- Measured it/s + peak-VRAM table → update the survey adaptation-training note's confidence
  labels from "anecdote / medium" to "measured", and the plan §3 training-tier disk/VRAM line.
- A usable base-pair → unlocks EXP-D3 followups (rank/method sweeps, style-LoRA fidelity) with
  the frozen feasibility numbers as the baseline.
