---
doc_id: exp-085-video-local-fit-smoke
title: 'EXP-085: video local-fit smoke — does Wan-2.2-TI2V-5B produce a 5s 480p clip
  under 12 GB peak with the LLM unloaded in <10 min wall-clock, and does the RIFE +
  upscale post-pass measurably lift VBench imaging-quality dims? (plan EXP-D7, Phase 5)'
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
- video
- t2v
- i2v
- wan
- ltx
- vbench
- adr-004
- adr-035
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
  target: diffusion-domain-survey-2026-07-15-video-diffusion
- kind: doc
  target: diffusion-domain-survey-2026-07-15-evaluation
- kind: doc
  target: exp-080-local-t2i-baseline
- kind: doc
  target: exp-082-diffusion-metric-reliability
- kind: code
  target: packages/lab-diffusion/src/lab/diffusion/pipelines/t2v.py
- kind: code
  target: packages/lab-diffusion/src/lab/diffusion/pipelines/i2v.py
- kind: code
  target: packages/lab-diffusion/src/lab/diffusion/pipelines/video_post.py
- kind: code
  target: packages/lab-diffusion/src/lab/diffusion/models/wan22-ti2v-5b.yaml
- kind: code
  target: packages/lab-diffusion/src/lab/diffusion/models/wan21-1.3b.yaml
- kind: code
  target: packages/lab-diffusion/src/lab/diffusion/models/ltx-video-2b.yaml
- kind: code
  target: scripts/exp085_video_local_fit_smoke.py
- kind: code
  target: conf/sweep/exp-085-video-local-fit-smoke.yaml
---

# EXP-085: video local-fit smoke — does Wan-2.2-5B fit 12 GB, and does post-processing pay?

Date created: 2026-07-15
Status: planned (DISPATCH-GATED — Phase 5 of `plan-diffusion-domain-expansion-2026-07-15`;
blocked on the Phase 5 video pipelines (`pipelines/t2v.py`, `pipelines/i2v.py`,
`pipelines/video_post.py` — this commit) landing gate-green on CPU, on the model weights
being cached (Wan-2.2-TI2V-5B, Wan-2.1-1.3B, LTX-Video-2B, RIFE + Real-ESRGAN), and on a
VBench imaging-quality scorer being wired in `lab.eval.scorers.diffusion`. Runs behind
EXP-080/EXP-081/EXP-082's image-tier GPU e2e batch window in the phase-gate priority order
(ADR-076 rule "GPU priority order").
Pre-registered: this commit.

## Question

Of the three adopt-now local video families on the RTX 3080 Ti (12 GB) — **Wan-2.2-TI2V-5B**
(quality tier), **Wan-2.1-1.3B** (safe baseline), and **LTX-Video-2B** (fast tier) — does the
plan's nominated quality-tier default, Wan-2.2-TI2V-5B, actually fit under 12 GB peak VRAM
with an LLM unloaded and complete a 5 s 480p clip in under 10 minutes wall-clock (the
survey's medium-confidence extrapolated claim, video-diffusion.md: "community reports it
runs cleanly at 480p on any 12 GB card without heavy optimization")? And separately: does
the RIFE-interpolate + Real-ESRGAN/SeedVR2-upscale post-pass chain (`pipelines/video_post.py`)
measurably lift VBench imaging-quality dimensions over the raw generated clip — the "biggest
cheap quality lever" claim the survey makes for 12 GB output? This is the **first measured**
answer for the video tier, exactly as EXP-080 was the first measured answer for the image
tier: every timing/VRAM number in the survey is extrapolated from 3090/4090-class reports and
flagged medium-confidence (video-diffusion.md, Confidence & gaps: "Medium on exact 12 GB
generation *times*").

## Method

### Tier declaration (ADR-035 — REQUIRED)

| field | value |
|---|---|
| **primary_layer** | `local` (L1) |
| **rationale_for_not_L1** | n/a — primary_layer IS local. The entire question is on-box behaviour on the 12 GB 3080 Ti; every subject is a local diffusers video pipeline (`WanPipeline` / `LTXPipeline`) under `gpu_lease` (ADR-076). There is no cloud/frontier arm — plan §2.3 routes 14B+/720p+ video and LTX-2 to the cloud tier explicitly out of scope here. |
| **rationale_for_not_L2** | n/a — primary_layer is not `frontier`/`cloud`. |

### Models (all local L1)

| model | registry id | layer | quant / dtype | decode surface (frozen at dispatch) | license | role |
|---|---|---|---|---|---|---|
| Wan-2.2-TI2V-5B | `wan22-ti2v-5b` | local | fp16/bf16 | `WanPipeline`, FlowMatchEuler, policy-default steps, 832×480, 81 frames (~5s @16fps) | Apache-2.0 | **subject / nominated quality-tier default** |
| Wan-2.1-1.3B | `wan21-1.3b` | local | fp16/bf16 | `WanPipeline`, FlowMatchEuler, policy-default steps, 832×480, 81 frames | Apache-2.0 | safe baseline ("just runs") |
| LTX-Video-2B | `ltx-video-2b` | local | fp16/bf16 | `LTXPipeline`, FlowMatchEuler, **8-step frozen override** (`t2v.DEFAULT_STEPS_OVERRIDE`), 704×512, 81 frames | LTXV Open Weights License (`commercial_ok: conditional`, $10M/yr revenue gate — internal R&D use here, no revenue implication) | fast tier |
| Wan-2.2-TI2V-5B (i2v mode) | `wan22-ti2v-5b` | local | fp16/bf16 | `WanImageToVideoPipeline`, same frame/size decode surface, source stills from the EXP-080 SDXL-base cell | Apache-2.0 | i2v arm (H2) |

**Per-model decode surface is FROZEN, not swept**, exactly per EXP-080's convention: each
model runs at one scheduler + step-count + resolution + frame-count, taken from
`schedulers.py`'s family policy table plus `pipelines/t2v.py`'s per-model
`DEFAULT_STEPS_OVERRIDE`/`VIDEO_DEFAULT_DIMS`/`FAMILY_TEMPORAL_DOWNSAMPLE` tables (Phase-5
deliverables, this commit). The exact frozen config per model is pinned in
`conf/sweep/exp-085-video-local-fit-smoke.yaml` at dispatch and echoed into the trace.

**No LLM judge.** Grading is by VBench's specialist-backbone imaging-quality dimensions
(DINO/CLIP/MUSIQ-class, per `evaluation.md`) plus wall-clock and peak-VRAM instrumentation —
deterministic given pinned weights, not a free-text judged channel, so no ADR-029/036/037/038
verifier-tool substitution is owed.

### Suite / tasks

- **12 prompts**, hand-authored for this EXP: a mix of simple-subject-in-motion prompts
  (the shape VBench's dynamic-degree/motion-smoothness/subject-consistency dims are designed
  to grade) spanning outdoor/indoor, single/multi-subject, and slow/fast implied motion —
  deliberately not a compositional stress set (that is EXP-081's surface for images; there is
  no video-compositional EXP yet).
- Prompt ids are deterministic and content-stable (`vid-{sha1(prompt)[:8]}`).
- **i2v arm (H2):** the same 12 prompts' matching still images are drawn from EXP-080's
  SDXL-base cell (fixed seed 0), so the i2v source is a real, already-produced local artifact
  rather than a hand-picked photo — ties this EXP to EXP-080's artifact store via a natural
  `i2v` lineage edge.

### Metrics + exact scorers

| metric | scorer / version | axis | backbone |
|---|---|---|---|
| `peak_vram_mb` | peak VRAM during generation (`nvidia-smi` snapshot per ADR-076 rule 4) | resource | — |
| `wall_clock_sec` | end-to-end generation latency per clip (ExpRun cell timing) | latency | — |
| `vbench_imaging_quality` | VBench `imaging_quality` dimension (`pip install vbench`) | preference/quality | MUSIQ-class aesthetic-quality predictor |
| `vbench_subject_consistency` | VBench `subject_consistency` dimension | alignment (temporal identity) | DINO |
| `vbench_motion_smoothness` | VBench `motion_smoothness` dimension | quality | RAFT optical flow / AMT |

`vbench_imaging_quality` is the primary preference axis for H3 (the post-pass lift claim);
`vbench_subject_consistency` + `vbench_motion_smoothness` are reported as secondary readouts
so a RIFE/upscale regression on temporal coherence (not just per-frame sharpness) would be
visible, not hidden by only grading static-frame quality. This is a **quality-only** axis set
(no alignment-to-prompt scorer, e.g. no video VQAScore) — named explicitly as an out-of-scope
gap below, not silently dropped.

### Matrix

- **3 t2v models × 12 prompts × N=8 seeds = 288 raw clips**, each with peak-VRAM + wall-clock
  captured, plus the same 288 clips re-scored after the RIFE+upscale post-pass (576 total
  scored artifacts: 288 raw + 288 post-processed, paired by `(model, prompt, seed)`).
- **i2v arm: 1 model (wan22-ti2v-5b) × 12 prompts × N=8 seeds = 96 clips**, sourced from the
  matching EXP-080 SDXL-base stills, scored the same way (raw only — H2 does not repeat the
  post-pass claim, which is tested on the t2v arm to avoid a 2× confound).
- Seeds are the diffusion initial-latent seeds `{0..7}` (fixed set, shared across models and
  matching EXP-080's seed convention).
- One config file per model (`conf/sweep/exp-085-video-local-fit-smoke-{ltx,wan22,wan21,
  wan22-i2v}.yaml`), all sharing `experiment.slug: EXP-085-VIDEO-LOCAL-FIT-SMOKE` so arms
  coalesce — single-model-per-file keeps each pipeline load process-per-job (ADR-076 rule 4)
  and single-model-resident (rule 2).

### Reliability discipline (ADR-004)

- **N = 8 seeds** per (model, prompt) cell — the ADR-004 floor, matching EXP-080/EXP-081's
  convention for this campaign.
- **95% bootstrap CI** (1000 resamples over the prompt×seed matrix, resampling prompts as the
  primary cluster) on every headline axis (`peak_vram_mb`, `wall_clock_sec`,
  `vbench_imaging_quality`), per model and per raw-vs-post-pass condition.
- **pass^k note.** `peak_vram_mb < 12288` and `wall_clock_sec < 600` are the two binary gate
  conditions (H1); reported as pass^k (k=1,4,8) over the 8 seeds per model, alongside the
  continuous CI on the raw values — the same dual continuous+binary reporting convention
  EXP-080 established for its perceptual metrics, applied here to resource/latency metrics
  instead (a genuinely different metric class, so this is the written justification for using
  pass^k on a resource gate rather than a perceptual score).

## Hypothesis

- **H1 — Wan-2.2-TI2V-5B fits 12 GB in <10 min (HEADLINE).** Wan-2.2-TI2V-5B produces a 5 s
  480p clip with `peak_vram_mb < 12,288` AND `wall_clock_sec < 600` on **≥ 6 of 8 seeds**
  averaged across the 12 prompts (pass^6-of-8 per prompt, aggregated), with the 95% bootstrap
  CI on `peak_vram_mb` entirely below 12,288.
  **H1 GATE:** both conditions (VRAM fit AND wall-clock) hold at the ≥6-of-8 pass rate with a
  sub-12,288 CI on `peak_vram_mb`. This is the load-bearing verify for the plan's Phase-5
  quality-tier default (plan §1.2: "Wan 2.2 TI2V-5B ... ADOPT-NOW"), analogous to EXP-080 H4's
  FLUX-INT4 12 GB verify.
- **H2 — i2v mode does not regress the fit.** Wan-2.2-TI2V-5B's **i2v** arm meets the same
  `peak_vram_mb < 12,288` bound at the same ≥6-of-8 pass rate as its t2v arm (i2v carries an
  extra image-encoder pass, so this checks it doesn't blow the budget). Judged independently
  of H1.
  **H2 GATE:** i2v peak_vram_mb 95% CI upper bound ≤ t2v's 95% CI upper bound + 10% (i.e. i2v
  is not meaningfully heavier), AND i2v's own CI stays below 12,288.
- **H3 — RIFE + upscale measurably lifts imaging quality (HEADLINE).** The post-pass chain
  (`pipelines/video_post.py`: RIFE 2x-interpolate → Real-ESRGAN 2x-upscale) raises
  `vbench_imaging_quality` on the Wan-2.2-TI2V-5B raw clips by a **non-overlapping 95%
  bootstrap CI** margin over the matched raw clips (paired by seed×prompt), **without** a
  CI-separated regression on `vbench_subject_consistency` or `vbench_motion_smoothness` (i.e.
  the lift isn't bought by breaking temporal coherence).
  **H3 GATE:** post-pass `vbench_imaging_quality` CI is entirely above raw's CI, AND neither
  `vbench_subject_consistency` nor `vbench_motion_smoothness` CI is entirely below raw's CI.
- **H4 — latency tiering holds as measured.** LTX-Video-2B's `wall_clock_sec` is
  CI-separated below both Wan variants' (the "fastest thing that fits on 12 GB" claim,
  video-diffusion.md), replicating EXP-080 H3's two-tier-economy logic for the video modality.
  **H4 GATE:** LTX's `wall_clock_sec` 95% CI falls entirely below both Wan-2.2 and Wan-2.1's
  CIs.

4 hypotheses — well under the >10 house threshold, so no BH-FDR/multiplicity control owed.

### Byproduct artifact (registered deliverable, not a hypothesis)

The measured **wall-clock and peak-VRAM table** for the three t2v families + the i2v arm at
480p/5s on this 3080 Ti, plus the first `gen_scores` rows carrying VBench dimensions. The
survey's extrapolated video-timing numbers (video-diffusion.md's practical-verdict table) are
hereby flagged **medium-confidence priors to be superseded** by this table on completion,
exactly as EXP-080 did for the image tier.

## Contamination posture

**Not FT — contamination probe N/A** (no model is trained or fine-tuned in this EXP; the
2026-06-17 FT contamination amendment does not bind — this is generation-eval only, same
posture as EXP-080/EXP-081). Named caveat: the 12-prompt set is lab-authored and unpublished,
so prompt-set leakage into model pretraining is LOW by construction; the i2v arm's source
stills are themselves lab-generated (EXP-080), not scraped, so there is no external-image
provenance question either. Cross-model comparison (same prompts, same scorers, same seeds
across all three t2v models) is contamination-comparable to first order regardless.

## Success / failure criteria

- **CONFIRMED (Wan-2.2-5B is the deployable quality-tier default):** H1 ∧ H3 pass. The plan's
  Phase-5 quality-tier nomination is measured, not extrapolated; the post-pass chain is wired
  as the default recommended step for any generate-then-ship video workflow (plan §6.4,
  narrated-short pipeline).
- **PARTIAL (fits but post-pass doesn't clearly pay):** H1 passes, H3 fails (CIs overlap or
  the post-pass regresses consistency/smoothness). The finding files an honest "generation
  fits, post-processing needs re-tuning" result — RIFE/Real-ESRGAN parameters (interpolation
  factor, upscale factor) become a follow-up sweep rather than a fixed default.
- **H1 fails (Wan-2.2-5B over budget or over time):** the "runs cleanly at 480p on any 12 GB
  card" community claim is falsified on this specific card; the finding records this as a
  genuine hardware negative result (mirroring EXP-080 H4's FLUX-INT4 framing) and the plan's
  quality-tier default falls back to Wan-2.1-1.3B pending a GGUF-quant retry.
- **H4 fails:** the fast/quality two-tier economy is not CI-separated for video the way it is
  for images (EXP-080 H3); named as a plan correction — LTX's speed advantage may be smaller
  on this card than the survey's 3090/4090-sourced numbers suggest.

## Kill criteria

- **Weights absent / load failure:** Wan-2.2-TI2V-5B, Wan-2.1-1.3B, or LTX-Video-2B weights
  are not cached and cannot be fetched at dispatch → halt before burning GPU time (mirrors
  EXP-080's scorer-availability kill criterion, applied to the model weights here since this
  EXP tests the weights themselves, not a downstream scorer).
- **VBench import/backbone failure:** `vbench`'s specialist backbones (DINO/CLIP/MUSIQ/RAFT)
  are not installed/cached in `.venv-diffusion` → halt before dispatch; VBench availability is
  a hard dependency, not a runtime discovery.
- **VRAM OOM / box-crash risk:** any generation cell OOMs or a foreground (non-`systemd-run`)
  load is detected → halt immediately; ADR-076 rule 3 (detached + mem-capped `systemd-run`)
  was breached and must be fixed before re-dispatch (the twice-seen box-killer, per
  `feedback_gpu_loads_detached_memcapped.md`).
- **Wall-clock > 3× the H1 budget** (H1 itself claims <10 min/clip; 288 t2v clips + 96 i2v
  clips at ≤10 min each is a ~64 h **card-time** ceiling before this kill fires — WALL-CLOCK is
  unbounded under contention, see GPU budget below) → diagnose the serving/scheduler path, not
  a blind re-run.
- **Determinism failure:** a fixed-seed video generation must be reproducible in-run (same
  seed → same frame sequence) before the seed axis means anything; if the Phase-5 pipeline's
  own byte-identical check (analogous to Phase 2's SDXL check) fails, halt and fix determinism
  first.
- **Frame-count snap producing a degenerate clip:** `pipelines.t2v.frames_for_duration`'s
  snap must yield ≥1 full downsample step (already enforced in code — `max(1, ...)`); a config
  that requests a shorter clip than one VAE downsample step is a dispatch-time config error,
  not a runtime discovery.

## GPU budget + queueing honesty (ADR-076)

- Card-time estimate: **~48-64 h of card-time** — 288 t2v clips + 96 i2v clips at the H1
  budget's own <10 min/clip ceiling (worse case), plus VBench scoring (specialist-backbone
  inference, roughly comparable to a few seconds/clip on GPU or minutes/clip on CPU) over 576
  scored artifacts (288 raw + 288 post-processed). LTX's 8-step recipe is expected to be much
  faster than its Wan-model budget share, so the realistic card-time is likely well under the
  worst-case ceiling — but the pre-registration budgets the ceiling, not the optimistic
  number, per the delivery-standard "don't shortcut a phase" convention. **This is card-time,
  not wall-clock.**
- **Diffusion is a yielding tenant (ADR-076 rule 1 + 5):** this EXP holds priority tier (3)
  "phase-gate e2e batch," behind the incumbent EXP campaign and behind EXP-080/081/082's image
  tier in this campaign's own ordering (image tier lands first, per the plan's Phase 2→5
  dependency). Realistic wall-clock is therefore **unbounded and expected to span multiple
  overnight pueue-batch windows**; the EXP does not assume a free card and must not preempt.
- Every load path takes `lab.core.gpu_lease` + `wait_for_gpu_free()`; single-model-resident;
  detached under `systemd-run --user -p MemoryMax=40G -p MemorySwapMax=0 --collect`;
  process-per-job so VRAM release is provable and peak-VRAM is captured per job (the `_run_t2v`
  / `_run_i2v` per-seed loop in `pipelines/t2v.py` / `pipelines/i2v.py` is the unit the driver
  wraps one process per cell around). Orphan `podman ps` check after any `pueue kill`, per the
  standing gotcha (`feedback_pueue_kill_doesnt_kill_container.md`).

## Trust lifecycle (ADR-008)

Runs enter at `raw`; eligible for `validity_passed` on clean completion + an analysis re-run
from the frozen `trace.jsonl`. There is **no battery driver for diffusion video-perceptual
metrics** (VBench is a new scorer wiring, not yet battery-verified against this lab's harness),
so this EXP's trust ceiling is `validity_passed` — its numbers are honest measured baselines,
not `verified`-tier claims, and cannot alone ground a finding above importance 5 without
corroboration. EXP-082 (image-tier metric reliability) does not directly cover video metrics;
a video-analogue metric-reliability EXP is a named follow-up gap, not silently assumed.

## Scoreboard contribution (ADR-009)

Four `local`-tier video rows (t2v ×3 models + i2v ×1) keyed on `(peak_vram_mb,
wall_clock_sec, vbench_imaging_quality)` with 95% CIs, PENDING the run — the board's first
video-generation axis, labelled with its honest `validity_passed` trust ceiling. Paired
raw-vs-post-pass rows for the Wan-2.2-TI2V-5B t2v arm carry the H3 lift as a delta metric.

## Persistence + dispatch invariants

- Sweep runs under `lab.platform.exp_persistence.ExpRun` (incremental `trace.jsonl` per
  generation cell, atomic checkpoint, MLflow run) — the EXP-persistence invariant. Driver:
  `scripts/exp085_video_local_fit_smoke.py` (Phase-5b deliverable, NOT authored in this
  commit), dispatched via `systemd-run` under `.venv-diffusion` (torch/diffusers; never
  `.venv` / lab-dispatch, which hardcodes the torch-less venv — see
  `feedback_torch_exp_dispatch_systemd_run.md`).
- **No agent tool surface** → ADR-039 containerization N/A for these cells (pure inference +
  scoring, no model-driven tools; same posture as EXP-080/EXP-081, confirmed against ADR-039's
  operative definition and plan §2.2's note that pure inference scripts do not bind the
  invariant).

## Dispatch dependencies (must clear before sweep dispatch)

1. Pre-reg committed + registered (`lab exp register`, slug `EXP-085-VIDEO-LOCAL-FIT-SMOKE`)
   — the orchestrator owns this step.
2. **Phase 5 video pipelines gate-green on CPU** (this commit: `pipelines/t2v.py`,
   `pipelines/i2v.py`, `pipelines/video_post.py` + `tests/test_pipelines_video.py` —
   ruff/mypy/pyright clean, mocked-backend tests green — the ADR-076 CPU-first gate).
3. **Model weights cached**: `Wan-AI/Wan2.2-TI2V-5B-Diffusers`, `Wan-AI/Wan2.1-T2V-1.3B-
   Diffusers`, `Lightricks/LTX-Video` present in `~/.cache/huggingface-diffusion`; RIFE
   (`rife-ncnn-vulkan-python`) + Real-ESRGAN weights present for the post-pass arm.
4. **VBench scorer wired**: `lab.eval.scorers.diffusion` exposes `imaging_quality` /
   `subject_consistency` / `motion_smoothness` dimensions backed by `pip install vbench`'s
   specialist backbones, cached in `~/.cache/huggingface-diffusion` (not authored in this
   commit — a lab-eval-side deliverable this EXP depends on).
5. **EXP-080 SDXL-base cell complete**: the i2v arm's 12 source stills (fixed seed 0) must
   exist as real `gen_artifacts` rows before the i2v sweep can resolve them by SHA.
6. Driver `scripts/exp085_video_local_fit_smoke.py` + sweep YAMLs authored (Phase-5b) and
   gate-green on CPU (mocked backend) before any GPU submit (ADR-076 CPU-first gate).
7. GPU e2e batch-window slot behind EXP-080/081/082 (the image tier runs first in this
   campaign's ordering) and behind the incumbent EXP campaign generally.

## Out of scope

- **VACE 1.3B control (pose/depth/canny/reference/inpaint/outpaint)** — plan §1.2 ADOPT-NOW
  but a separate "video ControlNet" pipeline (`controlled_video.py`, not built in this commit
  — file ownership for this build lane was scoped to t2v/i2v/video_post only); VACE's own
  local-fit question is a follow-up EXP.
- **Wan-2.2-A14B GGUF Q4/Q5 (18-22 min/clip, batch-only tier)** — plan §1.2 ADOPT-LATER; out
  of scope for this smoke, which covers the ADOPT-NOW dense-model tier only.
- **No prompt-alignment scorer** (e.g. a video-VQAScore or text-video CLIP-score) — this EXP
  is a quality/fit smoke, not a compositional-alignment EXP; a video alignment axis is a named
  gap for a future EXP (the two-axis rule that gates image EXPs does not yet have a wired
  video-alignment scorer to satisfy it — noted honestly rather than silently substituting a
  proxy).
- **SeedVR2 upscale arm** — `pipelines/video_post.py` supports a `upscaler="seedvr2"` code
  path, but SeedVR2 has no PyPI wheel today (verified 2026-07-15); the post-pass arm in this
  EXP runs Real-ESRGAN only until a SeedVR2 runtime is vendored into `.venv-diffusion`.
- **Cloud video comparison** (LTX-2/2.3, Mochi 1, HunyuanVideo 13B) — plan routes these to the
  cloud/batch tier; not a local-fit-smoke arm.
- **Any `verified`-tier promotion** — no diffusion video-perceptual battery exists yet.

## Reproduction

```bash
lab exp register docs/exp/EXP-085-video-local-fit-smoke.md --slug EXP-085-VIDEO-LOCAL-FIT-SMOKE
# Phase-5b drivers (NOT in this commit), dispatched detached under .venv-diffusion:
systemd-run --user -p MemoryMax=40G -p MemorySwapMax=0 --collect --unit exp085-wan22-ti2v \
  /data/lab/code/.venv-diffusion/bin/python scripts/exp085_video_local_fit_smoke.py \
  --config conf/sweep/exp-085-video-local-fit-smoke-wan22.yaml
# ... one unit per arm (ltx / wan22 / wan21 / wan22-i2v); all share slug
# EXP-085-VIDEO-LOCAL-FIT-SMOKE
lab analyze report EXP-085-VIDEO-LOCAL-FIT-SMOKE
```

## Followups gated on this result

- H1 pass → Wan-2.2-TI2V-5B ships as the plan's default video quality tier; the narrated-short
  pipeline (plan §6.4) defaults to it for i2v shot generation.
- H1 fail → GGUF-quant Wan-2.2 retry + a hardware-negative finding on the "runs cleanly at
  480p" community claim, mirroring EXP-080 H4's FLUX-INT4-on-Ampere framing.
- H3 pass → `pipelines/video_post.py`'s RIFE+Real-ESRGAN chain becomes the default post-pass
  step for any shipped video artifact (plan §6.4); H3 fail → a follow-up post-pass parameter
  sweep (interpolation/upscale factor) before making it a default.
- Measured wall-clock/VRAM table → update plan §3 and the video-diffusion survey note's
  confidence labels from "extrapolated / medium" to "measured."
- Feeds a future VACE-control local-fit EXP and a video-alignment-scorer wiring EXP (the named
  out-of-scope gaps above).
