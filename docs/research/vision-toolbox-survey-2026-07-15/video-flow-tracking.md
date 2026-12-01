---
doc_id: vision-toolbox-survey-2026-07-15-video-flow-tracking
title: 'Video perception — interpolation, flow, tracking'
zone: lab
kind: guide
status: active
owner: m
created: '2026-07-15'
last_updated: '2026-07-15'
last_verified: '2026-07-15'
tags:
- lab
- research
- survey
- vision
- perception
---

# Video-Specific Perception for agent-lab — 2026 Landscape

**Date:** 2026-07-15 · **Target:** RTX 3080 Ti (12 GB, sm_86, bf16 yes / FP8 no), torch 2.9.1+cu128, transformers 5.13.1
**Reference workload:** 5 s @ 480p ≈ 120–150 frames.

---

## TL;DR — the adoption verdicts

| Area | Pick | License | Gate status |
|---|---|---|---|
| Video segmentation/tracking | **SAM 2.1 (transformers-native)** | Apache-2.0 | ✅ clean |
| Frame interpolation | **RIFE v4 (safetensors re-host)** | MIT | ✅ clean (upstream is pickle) |
| Optical flow | **torchvision RAFT** → SEA-RAFT if accuracy-bound | BSD-3 | ⚠️ `.pth` conversion |
| Point tracking | **TAPIR / BootsTAPIR** (NOT CoTracker3) | Apache-2.0 | ✅ clean |
| Scene detection | **PySceneDetect 0.7** | BSD-3 | ✅ pure pip |
| Video upscale | **SeedVR2 3B** (swap-only) | Apache-2.0 | ✅ safetensors |
| Quality metrics | **VMAF** (ffmpeg/torchmetrics), VBench selectively | BSD-2+/Apache-2.0 | ⚠️ detectron2 |

---

## 1. Video object segmentation — the one unambiguous win

**SAM 2.1 is natively supported in `transformers` as `Sam2VideoModel` / `Sam2VideoProcessor`** — no vendored repo, no native compile, no custom image. The docs show the full streaming and batch-propagation API, including `processor.init_video_session(...)`, `model.propagate_in_video_iterator(session)`, and multi-object tracking with per-object IDs ([HF docs](https://huggingface.co/docs/transformers/model_doc/sam2_video)). `facebook/sam2.1-hiera-tiny` is **Apache-2.0, safetensors, 39M params, ungated** ([model card](https://huggingface.co/facebook/sam2.1-hiera-tiny)). This clears every ADR-074 gate on the first pass and is the single highest-leverage adopt in this survey: it gives the `media_generator` body an actual *eye* (segment + track), and its masks feed the ControlNet `segment`/`repaint` control types directly.

**SAM 3 / 3.1 are a trap for us.** SAM 3 shipped 2025-11-20 with promptable *concept* segmentation (text/exemplar prompts, 848M params) and SAM 3.1 Object Multiplex landed 2026-03-27 ([Meta blog](https://ai.meta.com/blog/segment-anything-model-3/), [arXiv 2511.16719](https://arxiv.org/abs/2511.16719)). Capability-wise it doubles SAM 2's accuracy on promptable concept segmentation. But the repo states it is "licensed under the **SAM License**" — a custom Meta license, *not* Apache-2.0 — and **checkpoints are gated**: "request access to the checkpoints on the SAM 3 Hugging Face repo" ([facebookresearch/sam3](https://github.com/facebookresearch/sam3)). It also demands Python ≥3.12 / torch ≥2.7 / CUDA ≥12.6 (we satisfy all three). **Verdict: license-blocked for the `commercial_ok` agent-selectable pool.** Worth a research-tier registry entry only, tagged non-commercial-pending-license-review.

**Cutie** (CVPR 2024 Highlight) is the permissive fallback: **MIT** (verified in [LICENSE](https://raw.githubusercontent.com/hkchengrex/Cutie/main/LICENSE), © 2024 Ho Kei Cheng), pip-installable via `pip install -e .`, and it improves **+8.7 J&F over XMem on MOSE at similar runtime** ([repo](https://github.com/hkchengrex/Cutie)). XMem (2022) and DEVA (2023) are its ancestors; the tradeoff framing in the literature is that "Cutie, DEVA, and XMem hold advantages in long-persistence, decoupled-task, and tight-memory regimes respectively." With SAM 2.1 available Apache under transformers, **Cutie is a second-string pick** — take it only if we hit SAM2 memory-drift on long clips.

## 2. Frame interpolation — the pickle problem is real

**Your rife-ncnn-vulkan-python diagnosis is correct and the alternatives are worse than they look.** The `-TAS` fork (NevermindNilas) is **Windows-only** by the maintainer's own admission ("Windows only cuz I cba to figure out why Mac and Linux won't build"), ships **no Linux wheels** (sdist only), is **AGPL-3.0** (license-hostile for us), and last released **2.0.6 on 2024-02-10** ([PyPI](https://pypi.org/project/rife-ncnn-vulkan-python-TAS/)). Dead end on all three axes.

**Practical-RIFE is MIT but pickle-only.** The repo is MIT-licensed and the README confirms "the content of these links is under the same MIT license as this project," with no commercial restriction ([repo](https://github.com/hzwer/Practical-RIFE)); the ECCV2022-RIFE README similarly contains **no non-commercial clause** — only "according to the open source license, we respect the commercial behavior of other developers." *(This corrects a widely-repeated claim that RIFE is non-commercial.)* **But the weights ship as `flownet.pkl`** — Google-Drive-hosted, pickle format. **That is a hard ADR-074 refusal.** Latest versions: 4.26 (2024-09-21), 4.25 (2024-09-19, the recommended default), 4.25.lite. The project is also **not on PyPI** (manual clone + `pip install -r requirements.txt`).

**The fix: `TensorForger/RIFE-safetensors`.** MIT, `flownet.safetensors` at **12.2 MB**, converted from the original `.pkl`, with `interpolation_model.py` cleaned up for `torch.compile` / TensorRT export; the card states "Original work © Megvii Inc. This re-host adds no new restrictions" ([HF](https://huggingface.co/TensorForger/RIFE-safetensors)). 12 MB is *nothing* — this co-resides with anything. Caveat: it's a **community re-host of RIFE v4**, not v4.25/4.26; pin the revision and consider doing our own `.pkl → safetensors` conversion from Practical-RIFE 4.25 under the MIT grant to get the newer arch. That conversion is a ~30-line job and is the recommended path to a first-class registry entry.

**FILM** (Google Research) handles large motion and occlusion better via multi-scale features, but the speed gap is decisive: on an RTX 4090 @1080p, **RIFE runs 50–100+ fps vs FILM's 5–15 fps** ([comparison](https://apatero.com/blog/rife-vs-film-video-frame-interpolation-comparison-2025)) — note this is a secondary source, treat as directional. FILM is a fallback for hard-motion shots, not the default.

## 3. Optical flow

**torchvision has RAFT built in** — `torchvision.models.optical_flow.raft_large` / `raft_small`, **5,257,536 params, 20.1 MB, 211 GFLOPS**, with six weight variants (C_T_V1/V2, C_T_SKHT_V1/V2 [DEFAULT], C_T_SKHT_K_V1/V2) ([docs](https://docs.pytorch.org/vision/stable/models/generated/torchvision.models.optical_flow.raft_large.html)). Zero new deps, already in our env. Weights download as `.pth` via the torch hub cache — **flag for ADR-074**: torchvision's loader does use `weights_only`-safe loading in modern versions, but the artifact on disk is still pickle, so registry ingestion needs a one-time re-serialization to safetensors.

**SEA-RAFT** (ECCV 2024, Princeton VL) is the accuracy upgrade: SOTA on Spring at **3.69 EPE / 0.36 1px — 22.9% and 17.8% error reduction** over prior best, best cross-dataset generalization on KITTI+Spring, and **≥2.3× faster** than competitors ([arXiv 2405.14793](https://arxiv.org/abs/2405.14793)). License is **BSD-3-Clause**; install is plain `pip install -r requirements.txt` (no native CUDA compile — unlike original RAFT's optional correlation extension). Checkpoints are `.pth` on Google Drive + HF (`MemorySlices/Tartan-C-T-TSKH-spring540x960-M`) ([repo](https://github.com/princeton-vl/SEA-RAFT)) → same pickle conversion tax.

**MemFlow** (CVPR 2024) adds a memory module for real-time video flow and beats VideoFlow with fewer params ([arXiv 2404.04808](https://arxiv.org/abs/2404.04808)) — but I **could not verify its license**; treat as unadoptable until checked.

## 4. Point tracking — CoTracker3 is license-blocked

**CoTracker3 is CC-BY-NC.** The repo states plainly: "The majority of CoTracker is licensed under **CC-BY-NC**, however portions of the project are available under separate license terms" ([repo](https://github.com/facebookresearch/co-tracker)). It's excellent (SOTA, trained with 1000× less data, online sliding-window + offline variants, `.pth` via torch.hub, **not** in transformers) — and it **cannot enter the `commercial_ok` pool**. This is the same failure mode as SAM 3.

**Use TAPIR/BootsTAPIR instead** — google-deepmind/tapnet is **Apache-2.0** with JAX *and* PyTorch checkpoints, plus a causal online PyTorch BootsTAPIR port with "the exact architecture & weights as the Jax model" ([tapnet](https://github.com/google-deepmind/tapnet), [Tapir-Pytorch-Inference](https://github.com/ibaiGorordo/Tapir-Pytorch-Inference)). **LocoTrack** (ECCV 2024, cvlab-kaist) ships both JAX and PyTorch and is the speed/accuracy alternative — license unverified, check before adopting.

## 5. Scene detection, stabilization, quality

**PySceneDetect** is the easiest win in the whole survey: **0.7 released 2026-05-03**, and it now ships as three packages — `scenedetect` (CLI + opencv-python), **`scenedetect-headless`** (opencv-python-headless — *this is the one for our rootless-podman containers*), and `scenedetect-core` (library-only, minimal deps, released 2026-07-06) ([PyPI](https://pypi.org/project/scenedetect/), [download page](https://www.scenedetect.com/download/)). CPU-only, no VRAM. Adopt today.

**Stabilization**: the pragmatic path is **ffmpeg's two-pass `vidstabdetect` → `vidstabtransform`** (georgmartius/vid.stab). ⚠️ **vid.stab is GPL-licensed and ffmpeg must be built `--enable-libvidstab`, which makes that ffmpeg build GPL** — I did not verify our ffmpeg's build flags, and this is a genuine license-contamination risk worth checking before wiring it into a shipped tool. Deep alternatives (DUT, TranStable 2025) are research code with no packaging story.

**Quality**: **VMAF** (Netflix, Emmy-winning) is available via `libvmaf` in ffmpeg, `ffmpeg-quality-metrics`, or `pip install torchmetrics[video]` (which needs `vmaf-torch`); Netflix released **new VMAF models (v1) in June 2026** ([repo](https://github.com/Netflix/vmaf), [torchmetrics](https://lightning.ai/docs/torchmetrics/stable/video/vmaf.html)). VMAF is *reference-based* — it scores degradation vs a source, so it's right for upscale/codec QA, **wrong** for scoring generated video. For that, **VBench** (Apache-2.0, 16 dims incl. `temporal_flickering`, `motion_smoothness`, `subject_consistency`, `dynamic_degree`) is the fit; **VBench-2.0** (March 2025) extends to 18 dims across faithfulness/physics/commonsense ([repo](https://github.com/Vchitect/VBench)). ⚠️ **VBench requires detectron2 for some dimensions**, and detectron2 "is working only with CUDA 12.1 or 11.X" — we're on cu128. **Cherry-pick the flicker/smoothness dims (which need only RAFT-style flow) and skip the detectron2-dependent ones** rather than containerizing detectron2.

## 6. Temporal consistency — which tools actually solve it

The core pitfall, stated precisely: per-frame SISR **hallucinates independent high-frequency detail each frame**, so moving subjects shimmer. Real-ESRGAN per-frame is the canonical offender. Ranked mitigations:

1. **Use a real VSR model** (spatio-temporal, not per-frame): **SeedVR2**, BasicVSR++, FlashVSR. Only this class *solves* it.
2. **Flow-guided warping** between adjacent frames (RAFT/SEA-RAFT flow + warp + blend) — reduces, doesn't eliminate.
3. **3-tap temporal smoothing** (`0.15·prev + 0.7·cur + 0.15·next`) — cheap, kills high-freq flicker, mildly smears motion.
4. **Objective check**: VBench's `temporal_flickering` + `motion_smoothness` dims give a number instead of an eyeball.

**SeedVR2 is the upscaler to adopt** — **Apache-2.0**, all-safetensors: `seedvr2_ema_3b_fp16.safetensors` **6.78 GB**, `..._3b_fp8_e4m3fn` **3.39 GB**, 7B fp16 **16.5 GB**, 7B fp8 **8.24 GB**, plus `ema_vae_fp16.safetensors` **501 MB** ([HF](https://huggingface.co/numz/SeedVR2_comfyUI/tree/main)). v2.5 (Nov 2025) claims **60% less VRAM + 2–3× faster** via torch.compile/flash-attn ([AInVFX](https://www.ainvfx.com/blog/seedvr2-v2-5-the-complete-redesign-that-makes-7b-models-run-on-8gb-gpus/)). Tiering: 8 GB → GGUF Q4_K_M + BlockSwap + VAE tiling; **12–16 GB → FP8 + BlockSwap/tiling**; 24 GB+ → FP16 raw ([ComfyUI-SeedVR2](https://github.com/numz/ComfyUI-SeedVR2_VideoUpscaler)).

> ⚠️ **Ampere/FP8 caveat — read before trusting the "12 GB → FP8" tier.** `torch._scaled_mm` needs **compute capability ≥ 8.9** (Ada/Hopper); **Ampere sm_86 has no native FP8 path** ([vLLM docs](https://docs.vllm.ai/en/v0.10.2/api/vllm/model_executor/layers/quantization/fp8.html)). The `fp8_e4m3fn` safetensors still *load* on our card — FP8 is usable as a **storage/weight-compression** format with on-the-fly upcast to bf16 — but we get **the memory win, not the speed win**, and the throughput will look nothing like an Ada card's. Prefer **3B GGUF Q4_K_M/Q8_0 or 3B fp16 with BlockSwap** and benchmark rather than assuming the published tier. *(The upcast-not-error behavior is inference from how FP8 storage works on pre-Ada + ComfyUI's casting path — verify empirically on first load.)*

---

## Sources

- [HF: transformers SAM2 Video docs](https://huggingface.co/docs/transformers/model_doc/sam2_video) — primary; authoritative for the transformers-native API.
- [HF: facebook/sam2.1-hiera-tiny](https://huggingface.co/facebook/sam2.1-hiera-tiny) — primary; Apache-2.0 + safetensors + 39M params.
- [GitHub: facebookresearch/sam3](https://github.com/facebookresearch/sam3) — primary; SAM License + gated checkpoints.
- [Meta AI blog: SAM 3 / 3.1](https://ai.meta.com/blog/segment-anything-model-3/) · [arXiv 2511.16719](https://arxiv.org/abs/2511.16719) — vendor/primary; release dates + capability.
- [GitHub: hkchengrex/Cutie](https://github.com/hkchengrex/Cutie) · [LICENSE](https://raw.githubusercontent.com/hkchengrex/Cutie/main/LICENSE) — primary; MIT verified in-file.
- [GitHub: hzwer/Practical-RIFE](https://github.com/hzwer/Practical-RIFE) · [ECCV2022-RIFE](https://github.com/hzwer/ECCV2022-RIFE) — primary; MIT, `.pkl` weights, no NC clause.
- [HF: TensorForger/RIFE-safetensors](https://huggingface.co/TensorForger/RIFE-safetensors) — community re-host; MIT, 12.2 MB safetensors.
- [PyPI: rife-ncnn-vulkan-python-TAS](https://pypi.org/project/rife-ncnn-vulkan-python-TAS/) — primary; Windows-only, AGPL, stale.
- [arXiv 2405.14793 SEA-RAFT](https://arxiv.org/abs/2405.14793) · [GitHub princeton-vl/SEA-RAFT](https://github.com/princeton-vl/SEA-RAFT) — primary; BSD-3, benchmarks.
- [torchvision raft_large docs](https://docs.pytorch.org/vision/stable/models/generated/torchvision.models.optical_flow.raft_large.html) — primary; params/size/weights.
- [GitHub: facebookresearch/co-tracker](https://github.com/facebookresearch/co-tracker) — primary; CC-BY-NC verified.
- [GitHub: google-deepmind/tapnet](https://github.com/google-deepmind/tapnet) — primary; Apache-2.0 TAPIR.
- [PyPI: scenedetect](https://pypi.org/project/scenedetect/) · [scenedetect.com/download](https://www.scenedetect.com/download/) — primary; 0.7 / 2026 dates.
- [GitHub: Vchitect/VBench](https://github.com/Vchitect/VBench) — primary; Apache-2.0, dims, detectron2 dep.
- [Netflix/vmaf](https://github.com/Netflix/vmaf) · [torchmetrics VMAF](https://lightning.ai/docs/torchmetrics/stable/video/vmaf.html) — primary.
- [HF: numz/SeedVR2_comfyUI](https://huggingface.co/numz/SeedVR2_comfyUI/tree/main) · [ComfyUI-SeedVR2_VideoUpscaler](https://github.com/numz/ComfyUI-SeedVR2_VideoUpscaler) — primary; file manifest + VRAM tiers.
- [vLLM FP8 quantization docs](https://docs.vllm.ai/en/v0.10.2/api/vllm/model_executor/layers/quantization/fp8.html) — primary; sm_89 requirement for `scaled_mm`.
- [Apatero: RIFE vs FILM 2025](https://apatero.com/blog/rife-vs-film-video-frame-interpolation-comparison-2025) — secondary/low authority; fps figures directional only.
- [AInVFX: SeedVR2 v2.5](https://www.ainvfx.com/blog/seedvr2-v2-5-the-complete-redesign-that-makes-7b-models-run-on-8gb-gpus/) — secondary; vendor-adjacent, v2.5 claims unverified independently.

## Confidence + gaps

**High confidence:** SAM 2.1 Apache/transformers-native/ungated; SAM 3 custom-license + gated; CoTracker3 CC-BY-NC; Cutie MIT; RIFE MIT + `.pkl`; RIFE-safetensors exists at 12.2 MB; SEA-RAFT BSD-3 + benchmarks; PySceneDetect 0.7 + headless package; SeedVR2 Apache + exact file manifest; FP8 needs sm_89.

**Unverified / gaps:** (1) **MemFlow license** — unknown, do not adopt yet. (2) **LocoTrack license** — unverified. (3) **torchvision RAFT *weights* license** — the docs don't state it; torchvision itself is BSD-3 but the weights were ported from Princeton RAFT, so confirm before registry ingestion. (4) **vid.stab GPL contamination** of our ffmpeg build — unchecked, real risk. (5) **RIFE-safetensors is v4, not 4.25/4.26** — arch generation not confirmed; our own conversion is safer. (6) **No source gives 12 GB × 480p × 5 s throughput numbers for SeedVR2** — the tier table is the vendor's, and the Ampere FP8 upcast behavior is my inference, not a cited fact. Benchmark before promising. (7) FILM-vs-RIFE fps rests on a single low-authority blog.
