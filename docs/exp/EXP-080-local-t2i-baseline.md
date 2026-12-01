---
doc_id: exp-080-local-t2i-baseline
title: 'EXP-080: local text-to-image baseline — Z-Image-Turbo vs SDXL-base vs FLUX.1-dev-GGUF-Q5
  vs Sana-Sprint-1.6B on quality × latency × VRAM at 1024² (the lab''s first measured
  on-box s/image + peak-VRAM table; plan EXP-D1). FLUX arm substituted from the
  pre-registered nunchaku svdq-int4 — see §Deviation 2026-07-15'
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
- t2i
- baseline
- pareto
- vram
- latency
- two-axis
- adr-004
- adr-035
- l1-local
- dispatch-gated
- campaign-diffusion-2026-07-15
- deviation-2026-07-15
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
  target: adr-076-diffusion-gpu-sharing-placement
- kind: doc
  target: diffusion-domain-survey-2026-07-15-t2i-models
- kind: doc
  target: diffusion-domain-survey-2026-07-15-evaluation
- kind: doc
  target: diffusion-domain-survey-2026-07-15-acceleration
- kind: doc
  target: diffusion-domain-survey-2026-07-15-onbox-inventory
- kind: code
  target: packages/lab-eval/src/lab/eval/scorers/diffusion/suite.py
- kind: code
  target: packages/lab-eval/src/lab/tasks/diffusion.py
- kind: code
  target: scripts/exp080_t2i_baseline.py
- kind: code
  target: conf/sweep/exp-080-t2i-baseline.yaml
---

# EXP-080: local text-to-image baseline — quality × latency × VRAM

Date created: 2026-07-15
Status: planned (DISPATCH-GATED — Phase 3 of `plan-diffusion-domain-expansion-2026-07-15`;
blocked on the Phase 2 image-core e2e gate landing the four `diffusers_local` model
families under `gpu_lease`, and on the eval scorer weights being cached. Runs SECOND in
the GPU e2e batch order, after the cheap EXP-082 reliability run establishes the power
floor.)
Pre-registered: this commit.

## Question

Of the four adopt-now local text-to-image families that fit the RTX 3080 Ti (12 GB) at
1024² — **Z-Image-Turbo 6B**, **SDXL-base**, **FLUX.1-dev nunchaku INT4**, and
**Sana-Sprint 1.6B** — which sits on the on-box quality × latency × VRAM Pareto frontier,
and does the plan's nominated daily driver (Z-Image-Turbo) actually dominate the field?
This is the **first measured** answer: every s/image and peak-VRAM number in the survey is
extrapolated from 3090/4090 reports and flagged medium-confidence (plan §7, second risk),
and this EXP replaces those priors with values measured on this exact card.

## Method

### Tier declaration (ADR-035 — REQUIRED)

| field | value |
|---|---|
| **primary_layer** | `local` (L1) |
| **rationale_for_not_L1** | n/a — primary_layer IS local. The entire question is on-box behaviour on the 12 GB 3080 Ti; every subject is a local diffusers pipeline under `gpu_lease` (ADR-076). There is no cloud/frontier arm — a cloud T2I comparison is explicitly out of scope (plan §2.3 places cloud only for what won't fit 12 GB). |
| **rationale_for_not_L2** | n/a — primary_layer is not `frontier`/`cloud`. |

### Models (all local L1)

| model | layer | quant / dtype | fixed scheduler + steps (frozen at dispatch) | license | role |
|---|---|---|---|---|---|
| Z-Image-Turbo 6B | local | fp8 / GGUF | native turbo few-step (~8 steps), FlowMatch | Apache-2.0 | **subject / nominated daily driver** |
| SDXL-base 1.0 | local | fp16 (bf16) | DPM++ 2M Karras, ~25 steps | OpenRAIL++ | incumbent local workhorse baseline |
| ~~FLUX.1-dev (nunchaku svdq-int4)~~ → **FLUX.1-dev GGUF Q5_K_S** (see §Deviation 2026-07-15) | local | ~~svdq-int4 (~8.7 GB, sm_86)~~ → gguf-q5_k_s (8.29 GB) | FlowMatchEuler, ~24 steps | FLUX.1-dev NC (internal-only, `intent=internal`) | hero-image quality anchor — **appended arm**; INT4 unrunnable (no sm_86 wheel), Q5-GGUF is a DIFFERENT quantization, not a like-for-like substitute |
| Sana-Sprint 1.6B | local | bf16 | Sprint/TrigFlow few-step (**exactly 2** — SCMScheduler rejects any other value: "Intermediate timesteps for SCM is not supported when num_inference_steps != 2", verified on-box 2026-07-15; within this row's pre-registered ~2–4 range, so no amendment) | NVIDIA research (internal-only) | sub-second draft/preview tier |

**Per-model decode surface is FROZEN, not swept.** Each model runs at exactly one
scheduler + step-count, taken from the `schedulers.py` policy table (Phase-2 deliverable;
the acceleration survey note is the source: DPM++ 2M Karras for the SDXL UNet, FlowMatch
for the flow/turbo models, few-step samplers for the distilled tiers). Step-count / speed
trade-offs are a **separate** EXP (plan EXP-D5, distillation quality tax) — mixing them in
here would confound the model comparison. The exact frozen config per model is pinned in
`conf/sweep/exp-080-t2i-baseline.yaml` at dispatch and echoed into the trace.

**No LLM judge anywhere.** Grading is by the learned diffusion scorers (`vqascore`,
`hpsv2`) — deterministic given pinned weights. These are perceptual metrics (image-text
alignment, human-preference), not math/logic/algebra/code claims, so **no ADR-029/036/037/038
verifier-tool substitution is owed** and there is no free-text `LLM-judged` channel in this
EXP.

### Suite / tasks

- Suite: **`lab-internal-100-v1`** (`INTERNAL_SUITE`, `lab.tasks.diffusion`) — the
  lab-authored 100-prompt internal set spanning the six GenEval skills plus attribute
  binding, scenes, and style. Chosen over `geneval-compositional-v1` (48 prompts) because
  the baseline wants breadth across everyday prompt styles, not only the compositional
  stress cases; the compositional 48-set is EXP-081's surface.
- Prompt ids are deterministic and content-stable (`{category}-{sha1(prompt)[:8]}`), so the
  seed×prompt matrix and `gen_scores` rows are reproducible across machines.
- Resolution: **1024×1024** for every model (the comparison size; FLUX/Z-Image native,
  SDXL native, Sana upscaled-native).

### Metrics + exact scorers (two-axis, ADR-enforced)

The scorer suite is built through `lab.eval.scorers.diffusion.suite.TwoAxisSuite`, which
raises `TwoAxisViolation` unless ≥1 alignment AND ≥1 preference metric are present — the
two-axis rule is enforced by construction, not convention.

| metric | scorer / version | axis | backbone |
|---|---|---|---|
| `vqascore` | `VQAScoreScorer` v`1.0-qwen2.5-vl-3b` | **alignment** | Qwen2.5-VL-3B-Instruct (`~/.cache/huggingface-diffusion`) |
| `hpsv2` | `HPSv2Scorer` v`2.1` | **preference** | `xswu/HPSv2` |
| `s/image` | wall-clock generation latency (ExpRun cell timing) | latency | — |
| `peak_vram_mb` | peak VRAM during generation (`nvidia-smi` snapshot per ADR-076 rule 4) | resource | — |

`imagereward` / `pickscore` / `aesthetic_v2_5` are computed and **reported as secondary
preference readouts** (they cost near-nothing once the image exists) but are NOT gating
axes — the headline preference axis is `hpsv2`, fixed in advance to avoid metric-shopping.

### Matrix

- 4 models × **100 prompts** × **N=8 seeds** = **3,200 generations**, each scored by the
  full per-image suite → 3,200 `(vqascore, hpsv2, s/image, peak_vram_mb)` rows.
- Seeds are the diffusion initial-latent seeds `{0..7}` (fixed set, shared across models so
  the same noise is compared), giving 800 images per model.
- One config file per model (`conf/sweep/exp-080-t2i-baseline-{zimage,sdxl,flux-int4,sana}.yaml`),
  all sharing `experiment.slug: EXP-080-LOCAL-T2I-BASELINE` so arms coalesce — the
  single-model-per-file rule keeps each pipeline load process-per-job (ADR-076 rule 4) and
  single-model-resident (rule 2).

### Reliability discipline (ADR-004)

- **N = 8 seeds** per (model, prompt) cell — the ADR-004 floor. Seeds are independent
  initial-noise draws; the per-model headline is the **mean over the 800-image
  (100 prompt × 8 seed) distribution**.
- **95% bootstrap CI** (1000 resamples over the prompt×seed matrix, resampling prompts as
  the primary cluster) on every headline axis, per model.
- **pass^k note.** `vqascore`/`hpsv2` are continuous perceptual metrics, so the natural
  ADR-004 statistic is the bootstrapped mean + CI, not pass^k. Where a binary derived rate
  is useful — an "aligned" rate = fraction of images with `vqascore ≥ 0.5` — **pass^k
  (k=1,4,8)** over the 8 seeds is additionally reported per model, so the reliability floor
  is expressed both continuously (CI) and as a binary success rate. This is the written
  justification for where bare pass^k does not apply.

## Hypothesis

- **H1 — Z-Image-Turbo Pareto-dominates the field (HEADLINE).** On the three primary axes
  (`vqascore` ↑, `hpsv2` ↑, `s/image` ↓), Z-Image-Turbo **Pareto-dominates** each of
  SDXL-base, FLUX.1-dev-INT4, and Sana-Sprint on **≥ 2 of the 3 axes** with
  **non-overlapping 95% bootstrap CIs** on those axes, and is not strictly worse (CI-
  separated) on the third.
  **H1 GATE:** for each of the 3 rival models, Z-Image-Turbo wins ≥2 axes with
  non-overlapping 95% CIs AND loses 0 axes with non-overlapping 95% CIs. (Ties — overlapping
  CIs — count as neither win nor loss.)
- **H2 — quality floor.** Z-Image-Turbo overall `vqascore` mean ≥ **0.60** with 95% CI
  lower bound ≥ **0.55**, AND `hpsv2` mean not CI-separated below SDXL-base's `hpsv2` mean
  (i.e. the turbo model is not buying speed with a preference collapse). Judged
  independently of H1.
- **H3 — latency tiering holds as measured.** The measured `s/image` ordering is
  Sana-Sprint < Z-Image-Turbo < {SDXL-base, FLUX.1-dev-INT4} with non-overlapping CIs on
  the Sana and Z-Image positions (the sub-second draft tier and the fast daily tier are
  genuinely distinct, justifying the two-tier interactive economy in plan §6.3).
  **H3 GATE:** Sana-Sprint and Z-Image-Turbo `s/image` CIs both fall below both SDXL and
  FLUX CIs, non-overlapping.
- **H4 — VRAM fit (measured, not gated on a threshold beyond fit).** Every model's
  `peak_vram_mb` stays under **12,288 MB** (fits the card) with an LLM *unloaded*; reported
  per model as the first measured peak-VRAM table. FLUX.1-dev-INT4's peak is the load-bearing
  number (the nunchaku sm_86 fit is verified-by-documentation only, ADR-076 §Neutral) —
  **H4 GATE:** FLUX.1-dev-INT4 peak_vram_mb < 12,288 on ≥1 clean generation, else the INT4
  path is falsified on this card and GGUF Q5 is the fallback (plan §7).

4 hypotheses — well under the >10 house threshold, so no BH-FDR/multiplicity control owed.

### Byproduct artifact (registered deliverable, not a hypothesis)

The measured **s/image and peak-VRAM table** for the four families at 1024² on this 3080 Ti.
The survey's extrapolated numbers (t2i-models / acceleration notes) are hereby flagged
**medium-confidence priors to be superseded** by this table on completion; the finding that
files EXP-080 carries the measured table as its primary artifact and updates the plan §3 /
survey notes' confidence labels.

## Contamination posture

**Not FT — contamination probe N/A** (no model is trained or fine-tuned in this EXP; the
2026-06-17 FT contamination amendment does not bind — this is generation-eval only). Named
caveat: `lab-internal-100-v1` is lab-authored and unpublished, so prompt-set leakage into
model pretraining is LOW by construction; the cross-model comparison (same prompts, same
scorers, same seeds across all four models) is contamination-comparable to first order
regardless.

## Success / failure criteria

- **CONFIRMED (Z-Image is the daily driver):** H1 ∧ H2 pass. Z-Image-Turbo becomes the
  plan's default local T2I substrate on measured evidence; the Pareto table + s/image table
  file as the EXP-080 finding.
- **PARTIAL (Z-Image strong but not dominant):** H2 passes, H1 fails (a rival wins an axis
  with CI separation). The finding files the honest Pareto frontier — likely FLUX-INT4 on
  quality, Sana on speed, Z-Image on the knee — and the "daily driver" pick becomes
  workload-conditional, not universal.
- **H3 fails:** the latency tiers are not CI-separated → the two-tier interactive economy
  (draft vs final, plan §6.3) rests on a distinction the card doesn't actually provide;
  named as a plan correction.
- **H4 fails (FLUX-INT4 over 12 GB):** the nunchaku sm_86 fit claim is falsified on this
  card; FLUX drops to GGUF Q5 and the finding records the INT4-on-Ampere negative result
  (a genuinely useful hardware finding).

## Deviation 2026-07-15: the FLUX arm is GGUF Q5_K_S, not nunchaku svdq-int4

**Recorded before the FLUX arm runs. This is a pre-registration deviation, logged
per ADR-004 rather than silently swapped.**

**What was pre-registered.** The Method table's hero-image quality anchor is
"FLUX.1-dev (nunchaku svdq-int4), svdq-int4 (~8.7 GB, sm_86)", and dispatch dependency
#5 gates on a nunchaku INT4 preflight generation.

**What is unavailable, and how that was established.** nunchaku publishes **no wheel this
box can install** — checked 2026-07-15 across PyPI (no distribution) and the GitHub release
assets of **both** `nunchaku-tech/nunchaku` and `mit-han-lab/nunchaku` (no asset matching
sm_86 / py3.12 / torch 2.9). The INT4 weights are cached at
`mit-han-lab/nunchaku-flux.1-dev` but there is **no runtime that can load them**. Note the
survey rated sm_86 support "medium confidence" from the start, so this is a foreseen risk
resolving to the pessimistic branch, not a surprise. The backend refuses the INT4 entries
explicitly (`diffusers_local.py::_load_pipeline`) rather than failing obscurely.

**What was substituted.** `flux1-dev-gguf-q5` — FLUX.1-dev 12B as **GGUF Q5_K_S**
(`city96/FLUX.1-dev-gguf`, pinned `3c60ac65`), transformer streamed under the flux family's
`offload="group"` posture with the T5-XXL/CLIP-L/VAE from `black-forest-labs/FLUX.1-dev`
(pinned `3de623fc`). This is the fallback the pre-registration itself names — H4's failure
branch already said "FLUX drops to GGUF Q5" (plan §7) — so the substitute was chosen at
pre-registration time, not invented after seeing results.

*Note on the quant label:* `Q5_K_M` **does not exist** in `city96/FLUX.1-dev-gguf` (the repo
ships Q5_0 / Q5_1 / **Q5_K_S** / Q6_K / Q8_0; verified against the live file list). Q5_K_S
@ 8.29 GB is the closest K-quant Q5. Any reference to "Q5_K_M" for this arm is a naming
error; the arm is **Q5_K_S**.

**This is an APPENDED arm, not a re-run.** The 3-arm sweep (Z-Image / SDXL / Sana)
dispatches without FLUX; this arm lands after, re-using the **identical prompt × seed
matrix**, so the FLUX column is comparable to the other three cell-for-cell. The design's
seed/prompt structure is untouched.

**What this deviation costs — stated plainly.**

- **Q5-GGUF ≠ INT4-SVDQuant. It is a DIFFERENT datapoint, not a like-for-like substitute.**
  Different quantization algorithm (k-quant weight-only blocks vs SVDQuant's low-rank
  outlier absorption), different bit width (5 vs 4), different kernels
  (dequantize-to-bf16-on-the-fly vs fused INT4). Expect different quality *and* different
  speed. A Q5-GGUF result must never be reported as, or compared against literature for,
  FLUX-INT4.
- **H1's FLUX comparison is therefore against Q5-GGUF.** Wherever H1/H2/H3 say
  "FLUX.1-dev-INT4", read "FLUX.1-dev-GGUF-Q5_K_S". The hypotheses' *structure* is
  unaffected (FLUX is still the hero-image quality anchor and the slow end of the latency
  axis) but their subject changed, and the finding must say so.
- **Any FLUX-INT4 claim remains UNTESTED.** H4's load-bearing purpose was to verify the
  nunchaku sm_86 fit claim on this card. That verification **did not happen and cannot
  happen here** — H4 is *not* falsified for INT4, it is **unresolved** for INT4: we never
  reached the fit question because there is no runtime. The honest negative result this arm
  grounds is "**nunchaku INT4 is not deployable on this box for lack of a wheel**" — a
  packaging/availability finding, *not* the VRAM-fit finding H4 was written to produce. The
  §"Success / failure criteria" H4-fails branch ("the nunchaku sm_86 fit claim is falsified
  on this card") therefore **does not apply as written** — nothing was measured to falsify
  it. Dispatch dependency #5 (nunchaku INT4 preflight) is **waived as unsatisfiable**, and
  H4's measured peak-VRAM table is reported for the GGUF arm instead.
- `flux1-dev-int4` stays in the registry as the pre-registered-but-unloadable arm, so the
  deviation stays visible in the data rather than being erased.

**Measured on the substituted arm (2026-07-15, live single-seed verify, not the sweep):**
89.2 s/image @ 1024², 24 steps, seed 42; **peak VRAM 4,740 MiB** (39% of the card) — H4's
under-12,288 MB bar cleared with wide margin for the GGUF path. Slow, as expected for a
12B DiT streamed layer-by-layer off a 12 GB card; correctness was the bar here, not speed.

**Registry + gate changes this required** (landed in the same pass): ADR-074 rule 2 was
amended from safetensors-only to safe-container-only (`safetensors` + `gguf`) — the format
gate, not any license/provenance judgment, was what refused GGUF. See
`docs/adr/ADR-074-diffusion-model-registry-licensing.md` §"Amendment 2026-07-15".

## Kill criteria

- **Scorer weights absent / VQAScore load failure:** the Qwen2.5-VL-3B or HPSv2 weights
  are not cached and cannot be fetched at dispatch → halt before burning GPU time; scorer
  availability is a hard dispatch dependency, not a runtime discovery.
- **Two-axis contract violation at build:** if the sweep driver constructs a suite missing
  the alignment or preference axis, `TwoAxisSuite` raises `TwoAxisViolation` before any
  generation — this is a hard stop by design, not a kill decision.
- **VRAM OOM / box-crash risk:** any generation cell OOMs or a foreground load is detected
  → halt immediately; ADR-076 rule 3 (detached + mem-capped `systemd-run`) was breached and
  must be fixed before re-dispatch (the twice-seen box-killer).
- **Wall-clock > 2× estimate** (estimate: ~4–8 h of *card-time* for 3,200 generations +
  scoring, but WALL-CLOCK is unbounded under contention — see GPU budget) → diagnose the
  serving/scheduler path, not a blind re-run.
- **Determinism failure:** the Phase-2 gate's byte-identical fixed-seed SDXL check must
  hold; if a fixed-seed generation is not reproducible in-run, the seed axis is meaningless
  → halt and fix determinism first.

## GPU budget + queueing honesty (ADR-076)

- Card-time estimate: ~4–8 h (3,200 generations at mixed few-step/25-step + per-image
  scoring; Sana ≈sub-second, SDXL/FLUX ≈5–8 s, plus ~0.5–1 s/image scoring on the shared
  VLM). **This is card-time, not wall-clock.**
- **Diffusion is a yielding tenant (ADR-076 rule 1 + 5):** this EXP holds priority tier (3)
  "phase-gate e2e batch" — it yields to any incumbent EXP campaign and runs only in agreed
  windows. Realistic wall-clock is therefore **unbounded and expected to span multiple
  windows**; the EXP does not assume a free card and must not preempt.
- Every load path takes `lab.core.gpu_lease` + `wait_for_gpu_free()`; single-model-resident;
  detached under `systemd-run --user -p MemoryMax=40G -p MemorySwapMax=0 --collect`;
  process-per-job so VRAM release is provable and peak-VRAM is captured per job. Orphan
  `podman ps` check after any `pueue kill`.

## Trust lifecycle (ADR-008)

Runs enter at `raw`; eligible for `validity_passed` on clean completion + an analysis re-run
from the frozen `trace.jsonl`. There is **no battery driver for diffusion perceptual
metrics**, so this EXP's trust ceiling is `validity_passed` — its numbers are honest
measured baselines, not `verified`-tier claims, and cannot alone ground a finding above
importance 5 without corroboration. EXP-082 (metric reliability) supplies the power analysis
that tells us which of these CI-separations are real.

## Scoreboard contribution (ADR-009)

Four `local`-tier T2I rows (one per model), keyed on `(vqascore, hpsv2, s/image,
peak_vram_mb)` with 95% CIs, PENDING the run — a **new perceptual-generation axis** on the
board, labelled with its honest `validity_passed` trust ceiling. This is the board's first
diffusion entry; it does not enter any verified-only view.

## Persistence + dispatch invariants

- Sweep runs under `lab.platform.exp_persistence.ExpRun` (incremental `trace.jsonl` per
  generation cell, atomic checkpoint, MLflow run) — the EXP-persistence invariant. Driver:
  `scripts/exp080_t2i_baseline.py` (Phase-3b deliverable, NOT authored here), dispatched via
  `systemd-run` under `.venv-diffusion` (torch/diffusers; never `.venv` / lab-dispatch,
  which hardcodes the torch-less venv).
- **No agent tool surface** → ADR-039 containerization N/A for these cells (pure inference +
  scoring, no model-driven tools; confirmed against ADR-039's operative definition and the
  plan §2.2 note that pure inference scripts do not bind the invariant).

## Dispatch dependencies (must clear before sweep dispatch)

1. Pre-reg committed + registered (`lab exp register`, slug `EXP-080-LOCAL-T2I-BASELINE`) —
   the orchestrator owns this step.
2. **Phase 2 image-core e2e GREEN** — all four families generate through
   `backends/diffusers_local.py` under `gpu_lease`, fixed-seed SDXL byte-identical check
   passes, artifacts land in Postgres + C2PA-signed.
3. **Scorer weights cached**: Qwen2.5-VL-3B-Instruct (`vqascore`) + `xswu/HPSv2` (`hpsv2`)
   present in `~/.cache/huggingface-diffusion`; secondary scorers optional.
4. **`schedulers.py` policy table** frozen so per-model scheduler+steps are pinned into the
   sweep YAML (not ad-hoc).
5. **nunchaku INT4 sm_86 preflight**: 1 FLUX.1-dev-INT4 generation completes under 12 GB on
   this card (H4's load-bearing verify; GGUF Q5 fallback wired if it fails).
6. Driver `scripts/exp080_t2i_baseline.py` + sweep YAMLs authored (Phase-3b) and gate-green
   on CPU (mocked backend) before any GPU submit (ADR-076 CPU-first gate).
7. GPU e2e batch-window slot behind EXP-082 (EXP-082 runs first — it is cheap and grounds
   this EXP's CI interpretation).

## Out of scope

- Step-count / distillation speed-quality trade-offs (**EXP-D5** territory) — decode surface
  is frozen per model here.
- Cloud T2I comparison (FLUX.2, Qwen-Image-20B full precision) — plan routes those to the
  cloud tier; not a local-baseline arm.
- ControlNet / IP-Adapter / editing pipelines — this is unconditioned t2i only.
- The compositional stress set (`geneval-compositional-v1`) — that is EXP-081's surface.
- Any `verified`-tier promotion — no diffusion perceptual battery exists.

## Reproduction

```bash
lab exp register docs/exp/EXP-080-local-t2i-baseline.md --slug EXP-080-LOCAL-T2I-BASELINE
# Phase-3b drivers (NOT in this commit), dispatched detached under .venv-diffusion:
systemd-run --user -p MemoryMax=40G -p MemorySwapMax=0 --collect --unit exp080-zimage \
  /data/lab/code/.venv-diffusion/bin/python scripts/exp080_t2i_baseline.py \
  --config conf/sweep/exp-080-t2i-baseline-zimage.yaml
# ... one unit per model (sdxl / flux-int4 / sana); all share slug EXP-080-LOCAL-T2I-BASELINE
lab analyze report EXP-080-LOCAL-T2I-BASELINE
```

## Followups gated on this result

- H1 pass → Z-Image-Turbo wired as the default `diffusers_local` model for interactive/agent
  loops; the brand-kit + illustrated-doc pipelines (plan §6.1/§6.3) default to it.
- H4 fail (FLUX-INT4 over 12 GB) → FLUX GGUF Q5 onboarding + a hardware-negative finding on
  nunchaku sm_86.
- Measured s/image table → update plan §3 and the survey t2i-models/acceleration notes'
  confidence labels from "extrapolated / medium" to "measured".
- Feeds EXP-081 (which fixes SDXL-base as its generator) and EXP-D5 (distillation tax) with
  the frozen per-model baseline numbers.
