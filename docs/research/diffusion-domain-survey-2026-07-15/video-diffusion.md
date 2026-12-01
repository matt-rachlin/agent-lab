---
doc_id: diffusion-domain-survey-2026-07-15-video-diffusion
title: 'Video diffusion on constrained VRAM'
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
- diffusion
---

# Open-Weight Video Generation on a 12 GB Ampere Card — Landscape Survey (2026-07-15)

**Hardware frame:** 1× RTX 3080 Ti — 12 GB GDDR6X, Ampere SM86, ~912 GB/s bandwidth, **bf16 yes, FP8 no** (no native FP8 tensor cores; FP8 checkpoints run only via emulation/upcast, so GGUF int-quant is the real lever here). 64 GB system RAM (enough for T5/text-encoder CPU offload). Disk budget tight (~235 GB free on /data).

**Bottom line:** Video generation is the most VRAM-hungry modality the lab is adding. On 12 GB the realistic local menu is **LTX-Video (fast, fits comfortably)**, **Wan 2.2 TI2V-5B (fits cleanly at 480p)**, **Wan 2.1/2.2 14B via GGUF Q4/Q5 + block-swap + CPU text-encoder offload (fits but slow — 18-22 min per 5 s @480p)**, and legacy **AnimateDiff/SVD (6-8 GB, low quality)**. Everything at 720p+ on the 14B-class models, plus HunyuanVideo-13B, Mochi, and LTX-2, is painful-to-impossible locally and belongs in the cloud tier.

---

## The models

### Wan (Alibaba) — the open-weight center of gravity
Apache-2.0 across 2.1/2.2/2.7 open releases. The most important family for a local lab.

- **Wan 2.1 1.3B** — dense. ~8.2 GB VRAM native (no quant), 480p, ~4-6 min per 5 s clip on a 12 GB card. The one variant that "just runs." Lower quality but the safe baseline.
- **Wan 2.2 TI2V-5B** — dense, 5B, text+image-to-video, **720p @ 24 fps, 121 frames (5 s)**. Officially "runs on consumer GPUs like the 4090"; community reports it runs **cleanly at 480p on any 12 GB card without heavy optimization** (8-12 GB VRAM). This is the best quality/effort point that natively targets 12 GB. 720p is doable but tight and slow on 12 GB.
- **Wan 2.2 A14B (T2V / I2V)** — **MoE: 27B weights on disk, ~14B active per denoising step.** Official single-GPU guidance is 80 GB+ at full precision. On 12 GB it runs only via **GGUF Q4_K_S/Q5 (~8-8.5 GB weights) + block-swap + T5 text-encoder on CPU**, peaking ~8 GB VRAM with ~4 GB headroom — but needs ≥32 GB system RAM and delivers **480p in 18-22 min per 5 s clip; 720p exceeds 60 min = not practical.** Best silent-video quality that fits at all on 12 GB, at a steep time cost.
- **Wan 2.2 S2V-14B (speech-to-video), Animate-14B (character animation/replacement)** — 14B, 80 GB+ single-GPU official; GGUF-quant community paths exist but same slow regime as A14B.
- **Wan 2.5** — **closed / API-only** (Alibaba Bailian cloud; native AV sync, multi-character). Not a local option.
- **Wan 2.7** — launched API-first with a "thinking mode"; reporting indicates an **open-weight release followed (~March 2026)**. Treat open-weight status as *probable but verify at adoption time* — sources conflict (see gaps).

**GGUF ecosystem:** Q4/Q5/Q6/Q8 GGUFs for the 14B are widely mirrored (Q5_K_M/Q6 = best quality/size balance; Q4 = smallest usable). The **Wan2GP** project (deepbeepmeep) and ComfyUI-GGUF nodes are the low-VRAM enablers (memory-efficient attention + block-wise offload).

### VACE — video control for Wan (the reason to adopt Wan)
**VACE (Video All-in-One Creation and Editing)** is a ControlNet-style Wan model unifying **text-to-video, reference-to-video (R2V), video-to-video (V2V), pose/depth/canny control, inpainting and outpainting** in one framework. Available in **1.3B and 14B** variants — so the **1.3B VACE is genuinely usable on 12 GB** for pose/depth/canny-guided and reference-guided generation, motion transfer, and masked video edits. This is the lab's realistic local "video ControlNet" path. Motion LoRAs load on top of Wan checkpoints in ComfyUI.

### LTX-Video / LTXV (Lightricks) — the fast one that fits
Open weights. DiT-based, **first model to do near-real-time generation** (30 fps at 1216×704 faster than playback on strong GPUs); recommended sampling is **~8 diffusion steps**, which is why it's fast.

- **LTXV 0.9.x** in **13B** and **2B** variants; FP8 and distilled variants published (`ltxv-13b-0.9.8-fp8`, `ltxv-2b-0.9.8-distilled-fp8`, etc.).
- Storage: full precision ~26 GB, 8-bit ~13 GB, 4-bit ~6.5 GB. **8 GB VRAM runs the quantized model; the 12 GB sweet spot handles 768×768 comfortably, 512×512 with headroom.** The distilled 2B is the fastest thing that fits on 12 GB. **Best local choice when speed and iteration matter more than peak fidelity.**

### LTX-2 / LTX-2.3 (Lightricks) — flagship, mostly cloud
- **LTX-2** released **2026-01-06**: first open-weights model to generate **synchronized 4K video + audio in one pass**, up to 50 fps / 20 s. Asymmetric dual-stream DiT: **14B video stream + 5B audio stream** (~19B).
- **LTX-2.3** (2026-03-05): **22B**, with a desktop editor for local runs; `ltx-2.3-22b-distilled` = 8-step fast variant.
- **Reality on 12 GB:** marketing says 12 GB but honest floor is **16 GB (Blackwell) for audio-synced 1080p; 44 GB for 4K fp16; FP8 ~24 GB.** Community has run **Q4_K_S GGUF on a 10 GB RTX 3080 producing 960×544 clips with audio in 2-3 min** — so a *degraded* local path exists on 12 GB, but full-quality LTX-2 is a **cloud** model. Note the FP8 checkpoints don't help our Ampere card (no FP8 HW); GGUF is the only useful quant here.

### HunyuanVideo (Tencent)
- **Original HunyuanVideo — 13B** 3D DiT. **47-58 GB VRAM at fp16.** GGUF quants exist: Q3 ~6.1 GB, Q4 ~7.7-8.5 GB, Q5 ~9.3-10.1 GB, Q6 ~11 GB, Q8 ~14 GB, BF16 ~25.6 GB. On 12 GB, Q6 is the quality pick / lower quants for speed — but it's slow and 720p is a stretch. Known as the strongest *uncensored* open model.
- **HunyuanVideo 1.5 — 8.3B**, released **2025-11-21**, adds **image-to-video**. Official **14 GB VRAM minimum with offloading**; ComfyUI native support targets 24 GB. FP8 ~14-16 GB; **FP8 + CPU text-encoder offload can peak ~8-12 GB** on consumer cards (but FP8 emulation-only on Ampere → prefer GGUF). Step-distilled variant does **~75 s on a 4090**. On a 12 GB 3080 Ti this is *borderline* — feasible with GGUF + offload at 480p, not comfortable.

### CogVideoX (Zhipu/Tsinghua)
- **CogVideoX-5B** and **CogVideoX 1.5-5B**, 3D full-attention DiT. With `enable_sequential_cpu_offload()` + VAE slicing, **VRAM drops to ~5 GB**; INT8 path makes it usable on 12 GB. **Fits easily** — but it's a 2024-era model, now behind Wan/LTX on quality. License: original 5B = Tsinghua/Zhipu license (commercial-with-restrictions); **CogVideoX 1.5-5B = Apache-2.0.** Good cheap I2V/T2V baseline; superseded for quality.

### Mochi 1 (Genmo)
- **10B** Asymmetric DiT, Apache-2.0, 480p / ~5.4 s. **Requires 80 GB+ VRAM at full precision.** Community quant workflows exist but this is **not a practical 12 GB local model** — cloud-only for us.

### AnimateDiff & Stable Video Diffusion — legacy floor
- **AnimateDiff** (Apache-2.0) — SD1.5/SDXL motion module. **6-8 GB VRAM floor**, deep ComfyUI tooling, motion LoRAs. No longer competitive on quality but still the go-to for stylized/experimental short clips and the lowest-VRAM option. Runs trivially on 12 GB.
- **Stable Video Diffusion (SVD/SVD-XT)** — image-to-video, 14/25 frames, ~576×1024. Runs in the 8-12 GB range. Also a legacy floor option; eclipsed by Wan I2V and LTX for quality.

### Other 2025-2026 open releases to be aware of
SkyReels V1, MAGI-1, Waver 1.0, and Seedance-class models appear in 2026 roundups; most are 14B+ and land in the same "GGUF-or-cloud" bucket as Wan 14B. LTX and Wan remain the two families with the best *low-VRAM* stories.

---

## Post-processing (cheap quality multipliers — all local)
Generate short/low-res, then upscale + interpolate as separate passes. This is the single biggest lever for making 12 GB output look good.

- **Frame interpolation:** **RIFE** (rife47/rife49 recommended) via `ComfyUI-Frame-Interpolation` — real-time, tiny VRAM, best for 2× smoothing. **FILM** — ~7× slower than RIFE but handles large motion / big frame gaps without ghosting. Use RIFE by default, FILM for high-motion clips.
- **Spatial upscaling:** **Real-ESRGAN** (fast, cheap) for standard 2-4×; **SeedVR2** (one-step DiT video restorer, 2025, open ComfyUI node) for higher-quality generic restoration. Together they're the **open Topaz Video AI replacement** (Topaz ended perpetual licenses 2025-10-03, now $299-699/yr subscription).
- Pipeline: generate 480p @ ~16 fps → Real-ESRGAN/SeedVR2 to 720p/1080p → RIFE to 24-32 fps. All fits on 12 GB as sequential passes.

---

## t2v vs i2v vs v2v — coverage
- **t2v:** Wan (all), LTX, Hunyuan, CogVideoX, Mochi, AnimateDiff.
- **i2v:** Wan 2.2 TI2V-5B & I2V-A14B, HunyuanVideo 1.5, SVD, CogVideoX-I2V, LTX. (I2V generally gives the best coherence-per-VRAM on 12 GB — start from a strong SDXL/Flux still.)
- **v2v / control:** **VACE** (the main one — pose/depth/canny/ref/inpaint/outpaint on Wan), video ControlNets, AnimateDiff+ControlNet, motion LoRAs.

---

## Practical verdict on 12 GB (RTX 3080 Ti)

| Model | Fits on 12 GB? | How | ~5 s clip time | Verdict |
|---|---|---|---|---|
| Wan 2.1 1.3B | Yes, native | fp16, 480p | 4-6 min | Safe baseline |
| Wan 2.2 TI2V-5B | Yes | native 480p / tight 720p | ~min-scale 480p | **Best native fit** |
| Wan 2.2 14B (A14B/S2V/Animate) | Painful | GGUF Q4/Q5 + block-swap + T5-CPU, 32 GB RAM | 18-22 min @480p; 720p >60 min | Batch-only |
| VACE 1.3B | Yes | native | minutes | **Adopt for control** |
| VACE 14B | Painful | GGUF + offload | slow | Cloud/batch |
| LTX-Video 2B/13B | Yes | 8-bit/4-bit, 8 steps | seconds-min | **Best fast fit** |
| LTX-2 / 2.3 (22B) | Degraded only | Q4 GGUF, 960×544 | 2-3 min low-res | Cloud for full quality |
| HunyuanVideo 1.5 (8.3B) | Borderline | GGUF + offload, 480p | slow | Marginal |
| HunyuanVideo 13B | Painful | GGUF Q4-Q6 | slow | Batch/cloud |
| CogVideoX-5B / 1.5 | Yes, easy | seq-offload/INT8, ~5 GB | min | Cheap, dated |
| Mochi 1 (10B) | No | needs 80 GB | — | **Cloud only** |
| AnimateDiff / SVD | Yes | 6-8 GB | fast | Legacy floor |

---

## Sources
- [Wan2.2 GitHub (official specs, Apache-2.0)](https://github.com/Wan-Video/Wan2.2) — canonical variant list, MoE detail, consumer-GPU claim.
- [Wan 2.1/2.2/2.7 local GPU guide 2026 (runaihome)](https://runaihome.com/blog/wan-video-local-ai-gpu-guide-2026/) — 12 GB VRAM/GGUF/time numbers; secondary but detailed.
- [Wan 2.1/2.2 VRAM requirements (willitrunai)](https://willitrunai.com/blog/wan-2-2-vram-requirements) — per-variant 12 GB analysis; secondary.
- [Wan 2.2 GGUF low-VRAM (wan2-7.io)](https://wan2-7.io/blog/wan-2-2-gguf/) — GGUF Q4/Q5 sizes and 480p 12 GB timing; secondary.
- [Deploy Wan 2.1/2.2 (Spheron)](https://www.spheron.network/blog/deploy-wan-2-1-ai-video-generation-gpu-setup/) — Wan2GP block-offload; secondary.
- [Wan 2.7 closed weights (tellers.ai)](https://www.tellers.ai/blog/wan_2_7_thinking_mode_ai_video_generation_2026-04-15.mdx/) and [Wan 2.7 open-source status (nemovideo)](https://www.nemovideo.com/blog/wan-2-7-open-source) — conflicting open/closed reporting; secondary.
- [VACE Wan2.1 reference-to-video (stable-diffusion-art)](https://stable-diffusion-art.com/wan-vace-ref/) and [Wan2GP VACE docs](https://github.com/deepbeepmeep/Wan2GP/blob/main/docs/VACE.md) — VACE capabilities + 1.3B/14B variants.
- [LTX-Video GitHub (official)](https://github.com/Lightricks/ltx-video) and [LTX-Video-0.9.8-13B-distilled (HF)](https://huggingface.co/Lightricks/LTX-Video-0.9.8-13B-distilled) — variants, 8-step, real-time claim.
- [LTX-Video 13B low-VRAM guide (apatero)](https://apatero.com/blog/ltx-video-13b-real-time-low-vram-generation-guide-2025) — quant storage sizes, 12 GB sweet spot; secondary.
- [LTX-2 VRAM reality check (wavespeed)](https://wavespeed.ai/blog/posts/blog-ltx-2-vram-requirements/) and [LTX-2 guide (aivideobootcamp)](https://aivideobootcamp.com/blog/ltx-2-complete-guide-2026/) — release date, 22B, honest VRAM floor, RTX 3080 Q4 GGUF; secondary.
- [HunyuanVideo-1.5 (HF, official)](https://huggingface.co/tencent/HunyuanVideo-1.5) and [HunyuanVideo GitHub](https://github.com/Tencent-Hunyuan/HunyuanVideo) — 8.3B/13B params, 14 GB min, release date.
- [HunyuanVideo 1.5 VRAM (willitrunai)](https://willitrunai.com/blog/hunyuanvideo-1-5-vram-requirements) and [calcuis/hunyuan-gguf (HF)](https://huggingface.co/calcuis/hunyuan-gguf) — FP8/GGUF quant sizes; secondary/community.
- [CogVideoX-5b (HF)](https://huggingface.co/zai-org/CogVideoX-5b) and [CogVideoX1.5-5B (HF, Apache-2.0)](https://huggingface.co/zai-org/CogVideoX1.5-5B) — params, offload-to-5 GB, license.
- [Genmo Mochi 1 specs (bluelightningtv)](https://bluelightningtv.com/2025/08/24/genmo-mochi-1-open-source-10b-video-ai-model-480p-5-4s-specs-architecture-and-how-to-try-it/) — 10B, 80 GB+, Apache-2.0; secondary.
- [AnimateDiff GitHub](https://github.com/guoyww/AnimateDiff) and [AnimateDiff 2026 status (chatforest)](https://chatforest.com/reviews/animatediff-motion-module-stable-diffusion-text-to-video-comfyui/) — 6-8 GB floor, legacy role.
- [RIFE vs FILM comparison 2025 (apatero)](https://apatero.com/blog/rife-vs-film-video-frame-interpolation-comparison-2025) and [RIFE VFI node (runcomfy)](https://www.runcomfy.com/comfyui-nodes/ComfyUI-Frame-Interpolation/RIFE-VFI) — interpolation perf.
- [AI video upscaler 2026 guide (morphed)](https://morphed.app/blog/ai-video-upscaler) — SeedVR2/Real-ESRGAN, Topaz pricing change; secondary.
- [Best open-source video models 2026 (LTX blog)](https://ltx.io/blog/best-open-source-video-generation-models) and [Hyperstack roundup](https://www.hyperstack.cloud/blog/case-study/best-open-source-video-generation-models) — 2026 landscape / new-release names; vendor/secondary.

**Confidence & gaps:** High confidence on Wan and LTX-Video local feasibility (multiple independent sources + official repos). Medium on exact 12 GB generation *times* — most cited numbers are for RTX 4070 12 GB; the 3080 Ti has higher bandwidth (~912 vs 504 GB/s) so should be similar-or-faster on the memory-bound denoise, but no 3080 Ti-specific 5 s benchmark was found. **Unresolved conflict: Wan 2.7 open-weight status** — sources disagree (closed API-first vs open ~March 2026); verify on HF before planning around it. FP8 checkpoint sizes are cited but are **not directly useful on Ampere** (no FP8 HW) — GGUF int-quant is the load-bearing path for us. HunyuanVideo 1.5 on exactly 12 GB is "borderline" per official 14 GB minimum; needs a live smoke test to confirm the GGUF+offload path actually fits.
