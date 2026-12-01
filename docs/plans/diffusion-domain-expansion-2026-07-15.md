---
doc_id: plan-diffusion-domain-expansion-2026-07-15
title: 'Diffusion/Flow-Matching Generative Domain Expansion for agent-lab'
zone: lab
kind: plan
status: active
owner: m
created: '2026-07-15'
last_updated: '2026-07-15'
last_verified: '2026-07-15'
tags: [lab, plan, diffusion, flow-matching, generative, image, video, audio, 3d, dllm, heddle]
related: [diffusion-domain-survey-2026-07-15-index, plan-heddle-hardening-2026-07-14, adr-071-heddle-absorbs-loom]
---

# Diffusion/Flow-Matching Generative Domain Expansion

**Status: ACTIVE — proceed with everything.** Synthesized from the 15-agent research
sweep now durable at `docs/research/diffusion-domain-survey-2026-07-15/` (every
hardware/VRAM/license claim below traces to a note there; the notes carry primary
sources). Orchestration strategy reviewed with kimi-k2.6 via ollama
(`docs/research/diffusion-domain-survey-2026-07-15/kimi-orchestration-advice.md`) and
folded into §4. Heddle hardening landed 2026-07-15, so Phase 8 is **unblocked** and runs
as its own lane. The former §8 open questions are now adopted defaults (flag any to
override); nothing has been built yet — Phase 0 is the next action.

**One-sentence thesis:** add generative diffusion/flow-matching (image, video, audio, 3D,
and diffusion-LLMs) to agent-lab as a new `lab-diffusion` workspace package with a
diffusers-first hybrid backbone, an on-box SDXL/Z-Image/FLUX-INT4 core that respects the
shared 12 GB GPU via `gpu_lease`, a license-aware model registry with safety + C2PA
provenance gates as default-on lab code, and the LLM-drives-diffusion composition loop
(generate → VLM-critique → regenerate) as the lab's first pre-registered experiment
family — because the measured, model-agnostic +12–17% compositional win from that loop is
exactly the "agents driving real workflows" capability this lab exists to build.

---

## 1. Taxonomy — the diffusion domain, tree form, with adoption verdicts

Verdict legend: **ADOPT-NOW** (Phases 1–4), **ADOPT-LATER** (Phase 5–7, planned),
**RESEARCH-TRACK** (EXP-gated, no production commitment), **OUT-OF-SCOPE** (named so we
stop re-litigating it).

### 1.1 Image
- **Text-to-image**
  - SDXL + photoreal fine-tunes (Juggernaut, RealVisXL, DreamShaper) — **ADOPT-NOW**. Already cached on /home (~80 GB of it), fits 12 GB natively at bf16, ~5.6 s/20-step measured on this exact card class; ~1 s with 4-step distills. The local workhorse. (onbox-inventory, acceleration)
  - Z-Image-Turbo 6B (Apache-2.0) — **ADOPT-NOW**. Best speed × quality × license fit for 12 GB of any 2025–26 release; primary daily driver. (t2i-models)
  - FLUX.1-dev / schnell 12B via nunchaku SVDQuant INT4 (~8.7 GB, sm_86 verified) or GGUF Q4/Q5 — **ADOPT-NOW** for hero images; dev is non-commercial (internal use only), schnell is the Apache fast path. NVFP4 builds are Blackwell-only — never download `svdq-fp4-*`. (t2i-models, acceleration)
  - Sana-Sprint 0.6B/1.6B — **ADOPT-NOW** as the sub-second draft/preview tier for agent loops (NVIDIA research license — internal only). (t2i-models, acceleration)
  - Qwen-Image 20B (Apache-2.0, best open text rendering) GGUF Q4 — **ADOPT-LATER** (Phase 5); quality/typography anchor, heavier and slower.
  - HiDream-O1-Image 8B (MIT, best open arena Elo) — **ADOPT-LATER**; the "best quality you can legally ship" pick, quantized VRAM unverified on 12 GB.
  - FLUX.2-dev 32B, SD3.5-Large, Qwen-Image full-precision — **OUT-OF-SCOPE locally** → cloud adapter tier.
- **Controllable generation**
  - SDXL ControlNet-Union/Promax (one ~2.5 GB model, 12 conditions + 5 edit modes) — **ADOPT-NOW**; the single most useful control asset for this card. (image-control-editing)
  - IP-Adapter (+FaceID), InstantID — **ADOPT-NOW** (subject/identity consistency); PuLID — **ADOPT-LATER** (best ID fidelity, most VRAM).
  - Flux ControlNet-Union-Pro — **ADOPT-LATER** (needs quantized base + quantized CN; tight).
  - Regional prompting / Attention Couple / differential diffusion — **ADOPT-NOW** (≈0 VRAM, algorithmic).
  - T2I-Adapter — **OUT-OF-SCOPE** (superseded).
- **Editing**
  - Inpaint via differential diffusion + cached SDXL-inpainting — **ADOPT-NOW**.
  - Qwen-Image-Edit (Apache-2.0, 20B, GGUF) — **ADOPT-LATER** (Phase 5); the permissive instruction editor.
  - FLUX.1 Kontext-dev — **ADOPT-LATER**, non-commercial flag; Z-Image-Edit — **watch** (unreleased, would fit natively).
- **Utilities** — BiRefNet matting, IC-Light relighting, RealESRGAN upscale, Depth-Anything, Florence-2 caption — **ADOPT-NOW** (all small, mostly already cached). SUPIR diffusion restoration — **ADOPT-LATER**.
- **Acceleration** — 4-step distills (DMD2/Hyper/Lightning), TeaCache + torch.compile (2.5–3× on DiT), nunchaku INT4, GGUF, tiled VAE + block-swap offload — **ADOPT-NOW**. SageAttention (~10–15% only on Ampere), TensorRT (INT8-only, high friction) — **DEFER**. stable-fast, NF4-as-primary — **OUT-OF-SCOPE**. (acceleration)
- **Adaptation/training**
  - SDXL LoRA/LyCORIS/DoRA and Z-Image LoRA on 12 GB (ai-toolkit low-VRAM; confirmed) — **ADOPT-LATER** (Phase 6, EXP-gated).
  - FLUX.1 LoRA (quantized base + block-swap, overnight-class) — **RESEARCH-TRACK**.
  - Qwen-Image LoRA, any full fine-tune/DreamBooth-XL, FLUX.2 training — **OUT-OF-SCOPE locally** → cloud.
  - Captioning: JoyCaption Beta One (default), Florence-2 (bulk) — **ADOPT-LATER** with Phase 6.

### 1.2 Video
- LTX-Video 2B-distilled (fast, 8-step, fits comfortably) — **ADOPT-NOW** at Phase 5; the iteration engine.
- Wan 2.2 TI2V-5B (Apache-2.0, best native 12 GB fit, 480p clean) — **ADOPT-NOW** at Phase 5; the quality engine.
- VACE 1.3B (pose/depth/canny/reference/inpaint control on Wan) — **ADOPT-NOW** at Phase 5; the "video ControlNet."
- Wan 2.1 1.3B — **ADOPT-NOW** (safe baseline). Post-processing RIFE interpolation + Real-ESRGAN/SeedVR2 upscale — **ADOPT-NOW** (the biggest cheap quality lever).
- Wan 2.2 A14B GGUF Q4/Q5 (18–22 min per 5 s @480p) — **ADOPT-LATER**, batch-only.
- HunyuanVideo 1.5 / FramePack I2V — **RESEARCH-TRACK** (borderline fit; FramePack weights are stubs on disk today).
- LTX-2/2.3, Mochi 1, 14B-class at 720p+, world models (Genie 3, Oasis) — **OUT-OF-SCOPE locally** → cloud tier / defer entirely. (video-diffusion, 3d-motion-other)

### 1.3 Audio
- ACE-Step v1.5 (Apache-2.0, <4 GB, LoRA-trainable, full songs) — **ADOPT-NOW** at Phase 5; music workhorse.
- Stable Audio Open Small (341M, near-real-time SFX) — **ADOPT-NOW**; MMAudio 157M (SOTA video→foley, MIT) — **ADOPT-NOW**.
- F5-TTS (flow-matching TTS, 2–3 GB, complements XTTS-v2; CC-BY-NC weights) — **ADOPT-NOW** research/internal; Chatterbox (MIT) / CosyVoice 3 (Apache) — **ADOPT-LATER** where license cleanliness matters.
- Seed-VC (zero-shot voice/singing conversion) — **ADOPT-LATER**. DiffRhythm — **ADOPT-LATER**. TangoFlux — **RESEARCH-TRACK** (license unverified). YuE, DiffSinger — **RESEARCH-TRACK**. MusicGen — **OUT-OF-SCOPE** (superseded, NC). (audio-generation)

### 1.4 3D / motion / long tail
- TRELLIS-image-large (MIT, fp16 ~8 GB, mesh/GS/NeRF outputs) + TripoSR/SF3D (sub-second preview) — **ADOPT-LATER** (Phase 5, one pipeline only); TripoSG — **ADOPT-LATER** complement.
- Hunyuan3D-2.1 — **RESEARCH-TRACK** (shape fits, texture pass doesn't; Tencent license has EU/UK/KR carve-outs). TRELLIS.2-4B — **cloud/24 GB, defer**.
- Human motion (MDM/MoMask) — **RESEARCH-TRACK** bookmark (one-day spike iff an animation use case appears).
- 4D, scene generation, world models — **OUT-OF-SCOPE**. Molecule/protein diffusion — **OUT-OF-SCOPE** (orthogonal to mission). (3d-motion-other)

### 1.5 Language diffusion (dLLMs)
- LLaDA-8B (MIT) / Dream-7B + Dream-Coder (Apache) via llama.cpp GGUF `llama-diffusion-cli` — **RESEARCH-TRACK** (Phase 7). Positioning per the "Bitter Lesson" preprint: draft/infill sub-engines inside AR agent loops, **not** agent drivers. (language-diffusion)
- BD3-LM/MDLM small checkpoints trained from scratch on the 3080 Ti — **RESEARCH-TRACK**, mech-interp substrate (decoding order as an observable) — a genuine lab-differentiated angle feeding lab-interp.
- Mercury/Gemini Diffusion — **OUT-OF-SCOPE** (closed).

---

## 2. Target architecture

### 2.1 Package: `lab-diffusion` (decided)

**Name: `packages/lab-diffusion/`, namespace `lab.diffusion.*`.** Not `lab-gen`: the
integration-map survey already grounded `lab-diffusion` against ADR-017's add-a-package
test, "diffusion" is the family name practitioners use for the whole flow-matching class,
and `lab-gen` collides semantically with everything else the lab generates (text, code,
findings). The package slots as a **leaf sibling of `lab-interp`**: depends on `lab-core`
(settings, `gpu_lease`) and `lab-platform` (ExpRun, labjobs), imports nothing above it;
torch/diffusers live behind an optional extra `[diffusion]` exactly like lab-interp's
pattern, so `import lab.diffusion.registry` is safe in the torch-less `.venv` and the
mypy/pyright gate stays green. A dedicated **`.venv-diffusion`** (diffusers + accelerate +
bitsandbytes + gguf + nunchaku; torch cu128) is the runtime venv — never grow `.venv` or
`.venv-interp` (known mypy-gate landmine). Heavy loads dispatch detached + memory-capped
via `systemd-run --user -p MemoryMax=40G -p MemorySwapMax=0 --collect`, never foreground,
never via lab-dispatch (which hardcodes the torch-less `.venv`).

### 2.2 Module layout

```
packages/lab-diffusion/src/lab/diffusion/
├── registry.py        # model registry: id, family, params, quant, disk path, VRAM class,
│                      #   license_id, commercial_ok, revenue_or_mau_gate, output_rights,
│                      #   derivative_inherits, jurisdiction_exclusions, provenance_source,
│                      #   format (safetensors-only gate), scanned  ← safety-licensing note
├── request.py         # GenerationRequest / GenerationResult dataclasses: modality, prompt,
│                      #   negatives, refs (images/audio), control signals, seed(s), steps,
│                      #   size, backend hint, intent (internal|commercial) → license gate
├── artifacts.py       # artifact store client: content-addressed files on /home
│                      #   (~/lab-diffusion-store or settings-driven), rows in Postgres
├── backends/
│   ├── base.py        # Backend protocol: submit() -> job handle, poll(), fetch()  (async
│   │                  #   job-handle shape so local and cloud are interchangeable — §5 of
│   │                  #   agentic-workflows: design local like the cloud MCPs)
│   ├── diffusers_local.py  # DEFAULT. lazy pipeline loader keyed on registry; offload
│   │                  #   policy (enable_model_cpu_offload default, vae_tiling, group
│   │                  #   offload, layerwise fp8-storage cast); from_pipe LRU; gpu_lease
│   │                  #   acquisition around every load; single-model-resident
│   ├── comfyui_api.py # OPTIONAL second backend: POST API-format JSON to a sandboxed
│   │                  #   headless ComfyUI container; spun up per job, releases lease
│   └── cloud.py       # OpenArt MCP / fal / Replicate / RunPod adapters; every call
│                      #   approval-gated (require_approval + HEDDLE_APPROVALS=1)
├── safety.py          # illegal-content guard only (absolute-refuse list + real-person
│                      #   consent gate); NO adult-content filtering (user decision
│                      #   2026-07-15); refuse-list refusals logged via record_action
├── provenance.py      # C2PA signing via c2patool/c2pa-python + invisible-watermark on
│                      #   every persisted asset (EU AI Act Art. 50, in force 2026-08-02)
├── pipelines/         # composed recipes: t2i, controlled_t2i, edit, upscale, cutout,
│                      #   relight, i2v, t2v, foley, tts, song, mesh — module-level typed
│                      #   functions (the ComfyMind SWI lesson: module API beats raw graphs)
├── refine.py          # generate → VLM-critique → regenerate loop (budget 2–4 iters),
│                      #   critic = local Qwen2.5-VL via litellm; the +12–17% lever
├── schedulers.py      # sampler policy table: DPM++ 2M Karras for UNet, FlowMatchEuler
│                      #   for flow models, LCM/TCD for distills (acceleration §2)
└── accel.py           # TeaCache/compile/attention-backend policy per model family
```

**CLI:** `packages/lab-cli/src/lab/cli/diffusion.py` → `lab diffusion generate|edit|
video|audio|mesh|models|jobs|refine|bench`. Registered on the root Typer app (one edit to
a shared file — `crew claim` it).

**Eval extensions (in `lab-eval`, not lab-diffusion, respecting the DAG):**
`lab.eval.scorers.diffusion` — VQAScore (Qwen-VL 3B backbone), GenEval harness, HPSv2 +
ImageReward + PickScore (already cached), Aesthetic v2.5, CMMD (never bare FID <10k
samples), CLAP-score/FAD-with-CLAP-backbone, UTMOSv2, ECAPA speaker-sim, WER-independent-
ASR; VBench deferred to the video phase. Task sets under `lab.tasks.diffusion`. The
two-axis rule (one alignment + one preference metric, both reported) is encoded as a
scorer-suite contract, not a convention.

**Artifact store schema (Postgres db `lab`, new migration):**

```
gen_artifacts(id, sha256, modality, path, thumb_path, bytes, width/height/duration,
              created_at, run_ref, exp_slug)
gen_jobs(id, request_json, backend, model_id, seed, status, started/finished,
         gpu_lease_held_ms, error, cost_usd NULL)          -- cloud jobs carry cost
gen_scores(artifact_id, metric, value, metric_version, judge_model, prompt_hash)
gen_lineage(artifact_id, parent_artifact_id, edge_kind)     -- refine loops, i2v chains
gen_models(registry mirror: license fields above, so Heddle + SQL can read it)
```

Files live on **/home** (555 GB free), never on /data RAID0 (88% full). Rows are what
Heddle's `labdiffusion.py` helper will later read.

**Agent tool surface (Phase 4, in `lab-bodies`):** a `media_generator` body — thin
`run_agent` caller exposing typed tools `generate_image`, `edit_image`, `critique_image`
(VLM), `score_image`, `generate_video`, `generate_audio`, `upscale`, `cutout` — each tool
a wrapper over `lab.diffusion.pipelines`. **The moment this exists, ADR-039 binds**: the
body runs under a container spec (`conf/agents/diffusion-tools.yaml`, `with-lean.yaml`
pattern + GPU via the existing CDI spec `--device nvidia.com/gpu=0`; note gVisor GPU
passthrough is an unsolved pattern in this repo — the spec will likely need `runtime: runc`
or a host-side generation service the container calls over the internal bridge, which is
the cleaner answer: **the container gets the HTTP tool surface, not the GPU**). Body gets a
`BODY_VERIFICATION` entry: `NONE` for raw pixel emission, `REQUIRED` if it emits graded
claims. Pure inference scripts (no model-driven tools) do **not** bind ADR-039 — confirmed
against the ADR's operative definition in the integration map — containment for them stays
optional defense-in-depth.

### 2.3 Execution backbone — DECIDED: diffusers-first hybrid

Adopting the serving-infra note's recommendation verbatim, as a decision not an option
list:

1. **Default substrate: pure `diffusers`** in the uv workspace — deterministic, `uv.lock`-
   pinned, unit-testable, precise VRAM control (`enable_model_cpu_offload` default posture,
   vae_tiling, group offload with CUDA-stream prefetch — we have the 64 GB RAM it wants),
   nunchaku INT4 / GGUF for 12B-class, `from_pipe()` + LRU for swapping. Exposed as a small
   `handler.py`-contract HTTP/UDS service behind labjobs + pueue, so bursting a job to HF
   Endpoints later is a config change.
2. **ComfyUI: optional, sandboxed, second backend — never a trusted library.** Custom nodes
   are a documented in-the-wild RCE surface (Akira infostealer packs; 1,000+ instance
   cryptomining botnet Mar–Apr 2026; no first-party Linux sandbox). Containment rules, non-
   negotiable: rootless podman + CDI GPU, **pinned hand-vetted node set by commit** (no
   ComfyUI-Manager installs in any agent-driven run), bound to localhost/UDS only, on an
   **internal-only egress-denied podman network** (ADR-052 pattern — and remember
   `services_default` does NOT enforce egress-deny; use a real `--internal` network),
   sharing the model store read-only via `--base-directory`, spun up per job and releasing
   the GPU lease on exit. Agents submit parameterized API-format JSON only. The on-box
   ComfyUI-SDStackPro repo (36 nodes, 92 tests, targets this exact card) is the first
   vetted-node candidate set — audit before trusting; it is our own code but gets the same
   review bar.
3. **Cloud tier:** anything whose minimum offloaded footprint or latency blows 12 GB —
   FLUX.2, Qwen-20B full-precision, Wan-14B at 720p+, LTX-2 full quality, TRELLIS.2, big
   LoRA training. OpenArt MCP (already authenticated) + `sdstack-flash`'s scaffolded RunPod
   endpoints are the first adapters. **Every cloud call goes through `require_approval`**
   so spend is a human decision (heddle-map: the broker needs zero new UI).

**GPU co-scheduling is the crux and is non-optional:** every backend load path takes
`lab.core.gpu_lease` and calls `wait_for_gpu_free()` first; diffusion is a *yielding*
tenant (EXPs and the XTTS voice daemon share the card); single-model-resident; loads
detached + mem-capped. This gets its own ADR (§5) because it is the failure mode that has
OOM-killed the box twice.

---

## 3. Model shortlist + disk budget

Routing rule (onbox-inventory): **all diffusion weights go to `~/.cache/huggingface` on
/home (555 GB free), never /data RAID0 (235 GB free, 88%, no redundancy).** The ~150 GB
budget below is *new downloads*; ~130 GB of SDXL-stack assets are already cached and cost
nothing.

| Tier | Model / asset | Quant | New disk | Phase |
|---|---|---|---|---|
| Image core | Z-Image-Turbo | fp8 + GGUF | 9 GB | 2 |
| Image core | FLUX.1-dev nunchaku INT4 | svdq-int4 | 9 GB | 2 |
| Image core | FLUX.1-schnell nunchaku INT4 (Apache fast path) | svdq-int4 | 9 GB | 2 |
| Image core | Sana-Sprint 1.6B + 0.6B | bf16 | 5 GB | 2 |
| Image core | SDXL 4-step distill LoRAs (DMD2 + Hyper) + ControlNet-Union-Promax | fp16 | 4 GB | 2 |
| Image later | Qwen-Image GGUF Q4_K_M + text encoder | Q4 | 16 GB | 5 |
| Image later | Qwen-Image-Edit GGUF Q4 | Q4 | 14 GB | 5 |
| Video | Wan 2.2 TI2V-5B | fp16 | 11 GB | 5 |
| Video | Wan 2.1 1.3B + VACE 1.3B | fp16 | 7 GB | 5 |
| Video | LTX-Video 2B distilled | 8/4-bit | 7 GB | 5 |
| Video post | RIFE + Real-ESRGAN + SeedVR2 | — | 4 GB | 5 |
| Audio | ACE-Step v1.5 + Stable Audio Open Small + MMAudio + F5-TTS + Chatterbox | fp16 | 12 GB | 5 |
| 3D | TRELLIS-image-large + TripoSR | fp16 | 5 GB | 5 |
| Eval | VQAScore backbone (Qwen2.5-VL-3B) + HPSv2 + ImageReward + Aesthetic v2.5 (PickScore already cached) | fp16/4-bit | 9 GB | 3 |
| dLLM | LLaDA-8B-Instruct GGUF Q4 + Dream-Coder-7B GGUF Q4 | Q4 | 11 GB | 7 |
| Training | ai-toolkit + JoyCaption Beta One (8B, quant) | Q4 | 7 GB | 6 |
| **Total new** | | | **≈139 GB** | |

Contingency to 150 GB: ~11 GB (Wan-14B GGUF Q4 or HiDream-O1 quant are the first claims on
it). **Reclaim candidate:** the cached full-bf16 FLUX.1-dev (32 GB) is unrunnable on this
card; keep only if we later train Flux LoRAs against a quantized copy of it — otherwise
delete after the INT4 checkpoint is verified (user decision, §8). Video stubs
(HunyuanVideo, FramePack 4 KB metadata dirs) are dead weight to clean.

---

## 4. Phased build plan

Cross-cutting rules for every phase, from lab invariants + the collision-surface analysis:

- **Worktrees + single-committer.** Each phase's build team works in one isolated worktree
  (`git worktree` under `.claude/worktrees/`), commits by a single designated committer
  agent, `UV_PROJECT_ENVIRONMENT=/data/lab/code/.venv` on worktree commits. `crew claim` on
  every shared registration point before touching it: root `pyproject.toml`, `uv.lock`,
  `cli/__init__.py`, `_verification_registry.py`, `docs/exp/` number allocation (use
  `new-exp`), migrations dir.
- **Gates per phase:** `just check` (ruff+format+mypy+pyright+pytest+pre-commit) green;
  plus the phase's named e2e verification run on the real code path (no smoke-test
  substitutions, per delivery standard).
- **labjobs** on every driver >2 s; **ExpRun** on every pre-registered sweep (one-off
  smoke scripts take `# EXP_PERSISTENCE_EXEMPT`); **gpu_lease + wait_for_gpu_free** around
  every model load; **no phase before Phase 8 assumes exclusive GPU** — all generation jobs
  yield to the running EXP campaign and are expected to queue.
- **Agent mix convention:** Fable = architecture, ADRs, anything touching invariants or
  shared files; Opus = complex module implementation (backends, safety, refine loop);
  Sonnet = mechanical breadth (registry entries, scorer wrappers, tests, download scripts,
  CLI plumbing). Parallel agents only where files are disjoint; `lab-parallel-orchestrator`
  consulted before any >2-agent dispatch.

### Orchestration schedule (kimi-k2.6-reviewed)

Lane/barrier map — hard serialization only where shared state forces it:

- **Barrier A (0→1):** ADR pack lands before any code. Serialize.
- **Barrier B (1→2,3,4,8):** Phase 1 owns the shared registration files (root
  `pyproject.toml`, `uv.lock`, CLI table). Nothing else touches them until Phase 1 is
  merged and gate-green.
- **Barrier C (2→3,8-views):** the image-backend GPU e2e must pass before Phase 3 (eval
  consumes it) and before Heddle views render artifacts.
- **Barrier D (Phase 4):** second registry-touching phase (`_verification_registry.py`,
  `conf/agents/`) — single-worktree pipeline, no overlapping registry writers.
- **Safe overlaps:** Phase 5's three modality lanes overlap each other and Phases 6+7
  (disjoint files, crew-claimed worktrees) — GPU jobs queue, never run concurrently.
  Phase 8 backend/frontend fan out once B+C clear (gallery + model views after Phase 2;
  queue/workflow/approval views after Phase 4). Phase 7 floats anywhere after Phase 3.
  The ~139 GB model downloads run unattended from Phase 1 onward and overlap everything —
  serialized per-repo hf pulls into the shared cache (parallel partial-write corruption is
  a named risk), each verified by checksum before first load.
- **Topology per phase:** solo (0, 7); pipeline Fable→Opus→Sonnet in one worktree (1, 4);
  pair Opus-builds/Sonnet-backfills (2, 3, 6); fan-out with per-lane worktrees (5, 8).
- **Steward-lane commit rule (extends single-committer):** exactly one designated agent
  edits/commits the shared registration files and is the only regenerator of `uv.lock`
  (batched dep changes, one `uv lock` run). Where possible, new registration surfaces in
  lab-diffusion are **append-only / directory-discovered** (e.g. per-model registry YAMLs,
  per-pipeline modules) so parallel lanes only add files and central-index merges never
  happen.
- **CPU-first gate + GPU executor lane:** a lane's work must be gate-green on CPU
  (lint/type/unit + mocked-backend tests) before it may submit anything to GPU time. One
  agent owns the GPU queue per build window; other lanes submit immutable job specs (no
  live edits after submission). Every GPU job runs **process-per-job** (fresh process,
  exits after run) so VRAM is provably released and CUDA-cache fragmentation can't
  masquerade as a code defect in the next lane's e2e; each run captures peak-VRAM +
  `nvidia-smi` snapshot + artifact checksums for offline debugging.
- **GPU priority order:** (1) the incumbent EXP campaign — protected, we always yield;
  (2) fast smoke verifications (<5 min); (3) phase-gate e2e batches in agreed windows;
  (4) long training/EXP runs — overnight pueue batches only. Orphan-container check
  (`podman ps`) after any kill, per the standing gotcha.

### Phase 0 — Charter + ADR pack (docs only)
- **Goal:** lock the decisions this plan makes, in reviewable ADR form, before code.
- **Deliverables (5 ADRs, Nygard template, frontmatter per convention):**
  1. **ADR-D1 Diffusion domain charter** — scope = the §1 taxonomy with verdicts; unit of
     success = agent-driven generation pipelines, not image quality leaderboards; mission
     tie-in (deployable local agents that *use* generation as a tool).
  2. **ADR-D2 Execution backbone** — diffusers-first hybrid; ComfyUI sandbox rules as
     INVARIANT-grade consequences; handler.py service contract.
  3. **ADR-D3 Model registry + licensing policy** — the license-metadata field set (§2.2),
     safetensors-only format gate, Civitai-is-untrusted rule, intent-gating (agent model
     selection filtered on `commercial_ok` vs run intent), Flux-dev LoRA inheritance trap.
  4. **ADR-D4 Safety + provenance policy** — prompt-side + output-side classifiers as
     default-on, absolute-refuse list, refusal logging through `record_action`; C2PA +
     invisible-watermark on every persisted asset; EU AI Act Art. 50 (applicable
     2026-08-02 — **17 days from now**; this ADR is genuinely time-sensitive).
  5. **ADR-D5 GPU-sharing + placement policy** — lease discipline, yielding-tenant rule,
     single-model-resident, detached mem-capped loads, the local-vs-cloud routing table
     (what runs where), cloud spend approval-gated.
- **Also:** add a `## Track: Generative diffusion` section to `docs/domains.md`
  (maturity rung 0, per the ADR-053 track structure) + a roadmap pointer — small edits to
  shared docs, `crew claim` first.
- **Team:** one Fable session, no worktree needed (new files only under `docs/adr/` +
  `docs/plans/`), `crew claim docs/adr` for number allocation. `m docs scan` + touch after.
- **Gate:** docs-lint pre-commit; user review of the ADR pack (this is the real gate).
- **Dependencies:** user answers to §8 open questions (license posture and NSFW policy
  shape ADR-D3/D4).

### Phase 1 — Package skeleton, registry, safety/provenance gates
- **Goal:** `lab-diffusion` exists, imports clean in the torch-less gate, registry loaded
  with license metadata for every §3 model, safety + provenance modules working, zero
  models required yet.
- **Deliverables:** package scaffold (pyproject, PEP-420 layout, optional `[diffusion]`
  extra); `registry.py` + YAML/py data for the shortlist; `request.py`/`artifacts.py`;
  Postgres migration for the §2.2 schema; `safety.py` (prompt blocklist + NSFW classifier
  wrapper) with tests; `provenance.py` (c2patool integration + lab signing cert setup)
  with tests; `.venv-diffusion` bootstrap script; `lab diffusion models` CLI verb; workspace
  registration (root pyproject, uv.lock, cli — the collision files, single-committer).
- **Team:** Fable (package boundaries + migration + shared-file edits, the committer) +
  1 Opus (safety/provenance modules) + 1 Sonnet (registry data entry, tests). One worktree.
  Collision domain: root pyproject/uv.lock/cli — Fable-only.
- **Gate:** `just check`; e2e: `lab diffusion models --json` lists the registry with
  license fields from a fresh shell; safety classifier round-trips a benign/blocked pair;
  c2patool signs and verifies a test PNG.
- **Dependencies:** Phase 0 ADRs accepted (registry fields come from ADR-D3).

### Phase 2 — Image core online (the first pixels)
- **Goal:** SDXL (+distills, +ControlNet-Union), Z-Image-Turbo, FLUX INT4, Sana-Sprint all
  generating through `backends/diffusers_local.py` under gpu_lease, on the real shared GPU.
- **Deliverables:** `diffusers_local` backend (offload posture, from_pipe LRU, lease
  acquisition, seed-deterministic generation); `schedulers.py` + `accel.py` policy tables;
  download scripts (labjobs-wrapped, /home-targeted); `pipelines/t2i.py`,
  `controlled_t2i.py`, `upscale.py`, `cutout.py`; `lab diffusion generate` CLI; the
  handler.py-contract UDS service; nunchaku INT4 verified on sm_86 (this is a
  medium-confidence claim in the notes — verify empirically, it's load-bearing for Flux).
- **Team:** 1 Opus (backend + service) + 1 Sonnet (pipelines, downloads, CLI) in one
  worktree, Fable reviews + commits. Collision domain: none outside the package after
  Phase 1.
- **Gate:** `just check`; e2e: generate a fixed-seed SDXL image twice → byte-identical
  latents; generate via each of the 4 model families while `vram` shows an LLM resident
  before/after (lease round-trip proven); every artifact lands in Postgres + C2PA-signed +
  safety-scanned. **Explicitly verify: generation queues politely behind a running EXP.**
- **Dependencies:** Phase 1. GPU time: contended — all runs queue.

### Phase 3 — Eval harness, artifact store wiring, first pre-registered EXPs
- **Goal:** measurement before expansion. The lab discipline (two-axis metrics, CMMD-not-
  FID, seed-sensitivity) is running code, and the first EXPs are dispatched.
- **Deliverables:** `lab.eval.scorers.diffusion` + `lab.tasks.diffusion` (prompt sets:
  GenEval-style compositional + a lab-authored 100-prompt internal set); `refine.py`
  (VLM-critique loop); `gen_scores`/`gen_lineage` wiring; EXP docs + sweep drivers
  (ExpRun + labjobs, dispatched via systemd-run under `.venv-diffusion`) for **EXP-D1,
  EXP-D2, EXP-D6** (below).
- **Team:** 1 Opus (refine loop + scorer correctness) + 1 Sonnet (task sets, drivers);
  Fable authors the EXP pre-registrations (they're findings-adjacent — record-claim binds
  on load-bearing claims before `git add` on the EXP docs).
- **Gate:** `just check`; e2e: EXP-D1 completes ≥1 full seed on the real card with trace +
  checkpoint + MLflow run visible; scorer suite reproduces published HPSv2/VQAScore values
  on 5 reference images within tolerance.
- **Dependencies:** Phase 2.

### Phase 4 — Agent tool surface + ComfyUI sandbox + cloud adapter
- **Goal:** an LLM can drive generation as tools — the point of the whole domain.
- **Deliverables:** `lab.bodies.media_generator` (+ `BODY_VERIFICATION` entry — registry
  file is a collision point, crew-claim it); `conf/agents/diffusion-tools.yaml` container
  spec (decision baked in: **container gets the UDS/HTTP tool surface, not the GPU device**
  — sidesteps the unsolved gVisor-GPU problem and keeps ADR-039 satisfied with the
  standard runsc spec); `backends/comfyui_api.py` + the sandboxed ComfyUI image
  (Containerfile, pinned core + vetted SDStackPro nodes, internal-only network, per-job
  lifecycle); `backends/cloud.py` OpenArt-MCP + RunPod adapters with `require_approval`
  on every submit; `lab diffusion refine` agentic loop CLI.
- **Team:** Fable (container spec + ADR-039 compliance + body registration — the
  invariant-touching work) + 1 Opus (ComfyUI sandbox image + API client) + 1 Sonnet (cloud
  adapters, tests). Worktree; `_verification_registry.py` and `conf/agents/` are the
  collision files.
- **Gate:** `just check` + ADR-039 compliance test passes; e2e: a containerized
  media_generator body, given "make a picture of X and improve it until the critic scores
  ≥0.8", completes a full generate→critique→regenerate loop; a cloud submit blocks pending
  approval and proceeds on approve (broker row visible in db `lab`); ComfyUI container
  demonstrates **no egress** (probe from inside fails) and dies after job completion.
- **Dependencies:** Phases 2–3. The approval *inbox UI* is Heddle's (already built —
  zero new UI needed); only the FE2 run_ref caveat applies, noted for Phase 8.

### Phase 5 — Modality expansion: video, audio, 3D
- **Goal:** the adopt-now non-image tiers online behind the same request/backend/safety/
  provenance spine.
- **Deliverables:** video pipelines (LTX-2B fast tier; Wan-5B quality tier; VACE control;
  i2v from image-core stills; RIFE+upscale post-pass chain); audio pipelines (ACE-Step
  song, SAO-Small SFX, MMAudio foley-from-video, F5-TTS narration); 3D pipeline (TRELLIS →
  GLB, TripoSR preview); Qwen-Image + Qwen-Image-Edit onboarding; registry + eval
  extensions (VBench-core dims for video, CLAP/FAD for audio); **EXP-D7** video-fit smoke.
- **Team:** 3 parallel Sonnet lanes (video / audio / 3D — fully disjoint file sets, the
  good kind of parallelism) + 1 Opus on shared pipeline plumbing; Fable commits.
  lab-parallel-orchestrator check before dispatch.
- **Gate:** `just check`; e2e per modality: 5 s Wan-5B 480p clip; ACE-Step 60 s track;
  MMAudio foley over the Wan clip; TRELLIS GLB opens in Blender. All queued politely on
  the shared GPU (these are long jobs — pueue batch discipline, podman-orphan check after
  any kill).
- **Dependencies:** Phase 2 spine; Phase 4 for agent-driven use. Disk: the +76 GB tranche.

### Phase 6 — Adaptation: LoRA training track
- **Goal:** local style/subject LoRA capability, EXP-gated before it becomes a promised
  pipeline stage.
- **Deliverables:** ai-toolkit integration (containerized runner or dedicated venv —
  decide in-phase; it is third-party training code, not agent-tool code, so ADR-039
  doesn't bind, but sandbox anyway); JoyCaption captioning pipeline; dataset-prep helpers;
  LoRA registry entries with `derivative_inherits` enforcement (a Flux-dev LoRA is
  non-commercial, full stop); **EXP-D3** dispatched; kohya deferred unless ai-toolkit
  fails (SKIP A1111/InvokeAI per inventory note).
- **Team:** 1 Opus + 1 Sonnet, one worktree; Fable pre-registers EXP-D3.
- **Gate:** e2e: one SDXL character LoRA and one Z-Image LoRA trained on-box from a 10-image
  set, loadable via the registry, identity-similarity scored vs base.
- **Dependencies:** Phases 2–3 (needs eval to judge adapters). GPU: training runs are
  multi-hour lease holds → schedule as overnight pueue batches, yielding config documented
  in ADR-D5.

### Phase 7 — Language-diffusion research track
- **Goal:** dLLMs evaluated honestly for the lab's actual mission (draft/infill
  sub-engines), plus the interp angle.
- **Deliverables:** llama.cpp `llama-diffusion-cli` integration (llama-swap alias, note
  the `-local` suffix gotcha); LLaDA + Dream-Coder GGUF onboarding; infilling/FIM task set
  in lab-eval; **EXP-D4** dispatched; a one-page finding either way (negative results are
  findings); optional BD3-LM from-scratch training spike feeding lab-interp.
- **Team:** 1 Opus solo (research-shaped, low collision).
- **Gate:** EXP-D4 completes with pass^k + CIs; finding drafted with evidence links
  (record-claim on load-bearing claims).
- **Dependencies:** none on Phases 4–6 (can float earlier if GPU windows allow; it shares
  llama.cpp with the existing LLM stack rather than the diffusion venv).

### Phase 8 — Heddle GUI integration — **UNBLOCKED (hardening landed 2026-07-15)**
Fully planned in §5; runs as its own lane rather than strictly last: the **Gallery** and
**Model/LoRA registry** views (pure reads over `gen_*` tables) start as soon as Phase 2
produces artifacts (barrier C); **GenQueue / Workflow runs / Cloud-spend approvals** views
start after Phase 4. None of Phases 0–7 depend on it (the approval *broker* backend is
already usable headless from Phase 4).
- **Team:** 1 Opus backend (`labdiffusion.py` helper + adapters) + 1 Opus frontend
  (views per the §5 table), own worktree, single committer; the §5 table + the Phase 1
  schema doc are the contract between them.
- **Gate:** `just check` + `pnpm build`; per-view contract tests in `test_server.py`
  style; e2e: gallery renders a real Phase-2 artifact; a cloud job's approval round-trips
  from `ApprovalInbox`.

### ADR + EXP index (for the tracker)

**ADRs:** D1 charter · D2 backbone · D3 registry/licensing · D4 safety/provenance ·
D5 GPU-sharing/placement. (Artifact-store schema rides in D3; a sixth ADR only if the
schema review turns contentious.)

**Pre-registered EXP candidates** (all: ExpRun, labjobs, N≥8 seeds, bootstrap CIs, two-axis
metrics where imagery is scored; judge model+version+prompt pinned in the pre-reg):

1. **EXP-D1 — Local T2I baseline (quality × latency × VRAM).** H: Z-Image-Turbo
   Pareto-dominates SDXL-base, FLUX-dev-INT4, and Sana-Sprint on (VQAScore, HPSv2,
   s/image) at 1024² on this 3080 Ti. Metrics: VQAScore(Qwen-VL-3B) + HPSv2 + wall-clock +
   peak VRAM. N: 8 seeds × 100-prompt set × 4 models. Also produces the lab's first real
   s/image table (the notes' numbers are extrapolated, flagged medium-confidence).
2. **EXP-D2 — Does the VLM-critique refinement loop pay?** H: generate→critique→regenerate
   (≤3 iters, local Qwen2.5-VL critic) improves compositional all-correct rate ≥10 pts
   over compute-matched best-of-N with SDXL, replicating arXiv 2601.15286 locally.
   Metrics: GenEval-style all-correct + VQAScore, preference guard-metric HPSv2 (reward-
   hacking signature check). N: 8 seeds × 60 compositional prompts × {loop, BoN}.
3. **EXP-D3 — 12 GB LoRA feasibility.** H: ai-toolkit low-VRAM trains a usable SDXL and
   Z-Image character LoRA on-box in <6 h each (usable = identity-sim ≥ threshold vs
   reference set, aesthetic non-regression). Metrics: it/s, wall-clock, peak VRAM,
   ArcFace identity similarity, Aesthetic v2.5 delta. N: 8 seeds eval-side per adapter;
   2 training reruns for stability.
4. **EXP-D4 — dLLM as draft/infill sub-engine.** H: Dream-Coder-7B Q4 beats a same-size AR
   coder (qwen-class Q4) on FIM/infilling pass^1 at ≤2× latency, but loses on tool-calling
   tasks (testing the Bitter-Lesson boundary). Metrics: pass^k on FIM suite + tok/s +
   step-count Pareto sweep. N: ≥8 seeds/temperature resamples per task, ~100 tasks.
5. **EXP-D5 — Distillation quality tax.** H: 4-step DMD2/Hyper SDXL retains ≥95% of
   20-step HPSv2 and ≥90% of VQAScore at 5× speedup. Two-axis metrics. N: 8 × 100 × {4-step,
   20-step}.
6. **EXP-D6 — Metric reliability on-box (grounds everything else).** H: between-seed
   variance of per-image scores exceeds typical model-vs-model gaps at N<8, and CMMD is
   stable at n=800 where FID rank-reverses. Metrics: variance decomposition + bootstrap CI
   widths; FID-vs-CMMD ranking stability across subsamples. N: 16 seeds × 100 prompts × 2
   models. This EXP is cheap and de-risks every later finding.
7. **EXP-D7 — Video local-fit smoke (Phase 5).** H: Wan-2.2-5B produces a 5 s 480p clip
   under 12 GB peak with an LLM unloaded, in <10 min wall-clock, and the RIFE+upscale
   post-pass lifts VBench imaging-quality dims measurably. N: 8 seeds × 12 prompts.

---

## 5. Heddle integration phase (unblocked 2026-07-15 — hardening landed)

Everything below follows the heddle-map extension recipe exactly; the only shared-file
edits are the documented registration points. Backend reads go in a **new**
`packages/lab-heddle/src/lab/heddle/server/labdiffusion.py` helper (defensive, degraded-
shape-on-missing-table — the `gen_*` tables from Phase 1 are its contract); do not grow
the five existing helpers.

| View | Backend | Frontend | Notes / risks |
|---|---|---|---|
| **Gallery** | `GET /api/diffusion/gallery` → `labdiffusion.list_artifacts()` over `gen_artifacts` (+thumbnails served static) | `Gallery.tsx` off the GpuModels poll skeleton; `RAILS`+`Stage`+import edits | Lowest risk, pure read. Ship first. |
| **Model/LoRA registry** | `GET /api/diffusion/models` → registry mirror in `gen_models` incl. license fields | `DiffModels.tsx`; license badge column (commercial_ok / NC / gated) | Read-only; surfaces ADR-D3 policy visibly. |
| **Eval scoreboard** | reuse `labknow.scoreboard()` — diffusion EXPs write findings the existing scoreboard reads | none (existing view) | Free. |
| **Generation queue** | `GET /api/diffusion/jobs` over `gen_jobs` + control-gated `POST /api/diffusion/jobs` routed through the command bus | `GenQueue.tsx` | **Inherits the F3 spawn→visible 404 race** — build 202-queued + client retry from the start. Highest care. |
| **Workflow runs** | model a refine-loop / pipeline run as a substrate run → free diff/fork/trajectory | reuse `TrajectoryViewer` | Most machinery reused. |
| **Cloud-spend approvals** | none — broker rows already flow via `ApprovalsAdapter` | none — `ApprovalInbox` renders them today | **Fix FE2 first** (run_ref is a bare actor name → 404 deep-link); pass a real run id from `backends/cloud.py`. |
| (optional) live events | `adapters/diffusion.py` PollingAdapter over `gen_jobs`; new `Source` enum value is the one shared-file edit in `envelope.py` | store topic `gallery` | Keep minimal. |

Gate: `just check` + `pnpm build`; per-view contract tests in `test_server.py` style.
Team: whoever owns Heddle then; hand them this table + the Phase 1 schema doc.

---

## 6. Use-case pipelines (LLM + diffusion + agent composition)

Worked compositions the tool surface must make expressible. Each is a `pipelines/` recipe
plus an agent script; each is also a demo gate for its phase.

1. **Brand-kit pipeline (Phase 4).** Input: product name + palette + one reference logo.
   Agent: prompt-rewriter (Promptist-style front stage) → Z-Image-Turbo (Apache — intent
   gate: commercial-clean models only) batch with IP-Adapter style ref + fixed seeds →
   VLM critique loop for on-brief compliance → BiRefNet cutouts → RealESRGAN 4× → C2PA
   stamp → artifact set (hero, icon, banner sizes) with lineage rows. Demonstrates:
   license-intent gating, refine loop, utility chain.
2. **Game-asset pipeline with style LoRA (Phase 6).** Input: 10–20 concept images of a
   style. Agent: JoyCaption captions → ai-toolkit SDXL style-LoRA (overnight pueue batch,
   lease-yielding) → registry entry with inheritance metadata → batch prop generation
   (SDXL+LoRA+ControlNet-depth for silhouette control) → BiRefNet cutout → TRELLIS
   image-to-3D → GLB into a game-ready dir. Demonstrates: training track, 3D handoff,
   derivative-license enforcement.
3. **Illustrated-doc agent (Phase 4).** Input: a lab markdown doc. Agent: reads doc,
   proposes N figure specs (diagram-vs-photo routing: mermaid stays mermaid — only
   photographic/artistic figures go to diffusion) → Sana-Sprint drafts for layout approval
   (sub-second tier) → Z-Image final renders → critique loop on caption-image alignment
   (VQAScore gate ≥ threshold) → images embedded, C2PA-stamped, "AI-generated" alt-text
   per Art. 50 disclosure. Demonstrates: draft/final two-tier economy on a contended GPU.
4. **Narrated short (storyboard → i2v → audio) (Phase 5).** Input: a 6-beat story prompt.
   Agent: LLM writes storyboard + shot list → character sheet with fixed seed + IP-Adapter
   identity refs (AutoStudio lesson: identity lives in agent-managed memory keyed per
   subject, not in the prompt) → SDXL keyframes per beat → Wan-2.2-5B i2v per shot (480p,
   queued serially) → RIFE interpolate + SeedVR2 upscale to 720p → MMAudio foley per shot
   → F5-TTS narration (voice cloned from consented ref) → ACE-Step underscore → ffmpeg
   assemble. The flagship multi-modality composition; long-running, fully queued, every
   asset lineage-linked.
5. **Dataset-generation loop (Phase 5–6).** Agent generates paired/perturbed image sets
   for lab evals (e.g., GUI-screenshot perturbations for the grounding work, or
   caption-image pairs for VLM contamination probes): prompt matrix → controlled
   generation (ControlNet keeps structure constant while varying surface) → auto-caption
   → safety scan → dataset card with per-image provenance. Ties the domain back to the
   lab's eval discipline; contamination-probe-friendly by construction.
6. **Code-infill drafting with a dLLM (Phase 7, research).** AR agent (existing coder
   body) plans an edit; Dream-Coder-7B fills masked regions (native FIM); AR model
   reviews/repairs. The EXP-D4 boundary test as a living pipeline.

---

## 7. Risks

- **GPU contention is structural, not incidental.** Every latency number in this plan
  assumes a free card; the card is usually not free. Mitigation: yielding-tenant policy
  (ADR-D5), Sana-Sprint/SDXL-distill fast tiers for interactive work, cloud tier for
  urgent+heavy. Residual risk: user-perceived slowness gets blamed on the domain.
- **Note-to-box calibration gap.** s/image, VRAM-at-quant, and trainer it/s figures are
  extrapolated from 3090/4090 reports (flagged medium-confidence in the notes). EXP-D1/D6
  exist to replace them with measured values before anything is promised.
- **nunchaku INT4 on sm_86** is verified-by-documentation, not by us; if it fails on this
  card, Flux falls back to GGUF Q5 (slower but proven path). Budgeted as a Phase 2 verify.
- **ComfyUI security.** In-the-wild RCE/botnet history; our mitigation is the sandbox
  ruleset in ADR-D2. Residual: any vetted-node update re-opens review. Alternative
  accepted: stay diffusers-only until a concrete pipeline needs Comfy.
- **License contamination.** Flux-dev-derived LoRAs inherit non-commercial terms; Civitai
  labels lie; a merge of incompatible licenses is unshippable. Mitigation: registry
  `derivative_inherits` + intent gating + safetensors-only. Residual: enforcement is only
  as good as registry data entry.
- **EU AI Act Art. 50 lands 2026-08-02.** If any generated asset leaves the box for an
  audience, marking duties apply. C2PA + watermark from Phase 1 pre-satisfies; the open
  question is the signing-cert story (§8).
- **Disk creep.** 139 GB planned, 555 GB free on /home — comfortable, but video/LoRA
  outputs grow unbounded. Mitigation: artifact store on /home with a retention policy row
  (`gen_artifacts.bytes` makes `lab diffusion gc` trivial); /data stays untouched.
- **Wan 2.7 open-weight status unresolved** (sources conflict) — verify on HF at Phase 5;
  plan assumes Wan 2.2.
- **Scope gravity.** This domain can eat the lab. The taxonomy's OUT-OF-SCOPE lines and
  the EXP-gated phase ordering are the defense; anything not in §1 requires a charter
  amendment, not a side quest.

## 8. Defaults adopted to proceed (2026-07-15 — flag any to override)

The user directed "proceed with everything"; these are the defaults the build runs on.
Each is revisitable — the ADR that encodes it is the place to overturn it.

1. **License posture (ADR-D3):** treat outputs as internal R&D today but keep a
   commercial-clean bias: agent-selectable model pools default to Apache/MIT-only
   (Z-Image, Qwen, schnell, HiDream, Wan, ACE-Step, MMAudio, Chatterbox, TRELLIS);
   Flux-dev / Sana / F5-TTS carry `internal_only=true` and require an explicit
   `intent=internal` request flag to select.
2. **Content policy (ADR-D4, revised per user 2026-07-15):** adult/sexual content is
   **not filtered, blocked, or logged** — user decision, do not re-raise. The safety
   module keeps only: the absolute-refuse list (CSAM, non-consensual sexual deepfakes of
   real people) hard-blocked, and photoreal identifiable real people gated on a consent
   flag. Violence/gore: log-only, no block. Refusals (refuse-list only) logged via
   `record_action`.
3. **Cloud spend:** $25/mo cap, every cloud job approval-gated through the Heddle broker
   initially; revisit after a month of spend data. First adapter: **OpenArt MCP**
   (already authenticated); RunPod (`sdstack-flash` scaffolding) second.
4. **Disk:** ~139 GB /home download budget approved; all weights to `~/.cache/huggingface`
   on /home, never /data. **Exception — user decision retained:** deleting the 32 GB
   FLUX.1-dev bf16 cache is destructive and stays a per-ask; keep it until the INT4
   checkpoint is verified, then ask once. Dead HunyuanVideo/FramePack stub dirs (KB-scale
   metadata) get the same one-ask treatment, batched with it.
5. **C2PA signing:** self-signed lab cert now; upgrade to a real Content Credentials
   issuer only if assets start leaving the box for an audience.
6. **Scope:** all three Phase-5 lanes (video / audio / 3D) proceed.
7. **ComfyUI:** stays in — optional, sandboxed, second backend per ADR-D2; diffusers
   remains the default substrate. SDStackPro nodes get the vetting pass before trust.
8. **XTTS coexistence:** F5-TTS/Chatterbox are lab-diffusion pipeline options only;
   m-xtts keeps ownership of daily voice.
9. **dLLM track:** Phase 7 floats early — slot it opportunistically any time after
   Phase 3 (it is cheap, llama.cpp-based, and GPU-light).

---

*Plan active. Next action: Phase 0 ADR pack (one Fable session, docs-only), with the
~139 GB download queue starting unattended alongside it.*
