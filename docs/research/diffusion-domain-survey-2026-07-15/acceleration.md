---
doc_id: diffusion-domain-survey-2026-07-15-acceleration
title: 'Inference acceleration + quantization'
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

# Diffusion Inference Acceleration on a 12 GB Ampere Card — Research Note

**Date:** 2026-07-15 · **Target hardware:** RTX 3080 Ti (12 GB, Ampere SM86, bf16 yes / FP8 no), 64 GB RAM, rootless podman, local-first. **Scope:** few-step distillation, samplers, caching, compile/TensorRT, attention backends, quantization runtimes, offload tiers — with realistic seconds/image for SDXL- and Flux-class models.

---

## TL;DR for a planner

- **SDXL fully resides in 12 GB** (bf16 UNet ~6.5 GB). Measured **~4.0 it/s → ~5.6 s** for 20 steps at 1024² on a 3080 Ti; with a 4-step distill LoRA (DMD2 / Hyper-SD / Lightning) it drops to **~1 s/image**.
- **Flux.1 [dev] (12B) does NOT fit at fp16 (~24 GB).** Two viable local paths: **nunchaku INT4 (SVDQuant, ~8.7 GB, Ampere-supported)** or **city96 GGUF Q4–Q5 (~6.8–9 GB) + ComfyUI offload**. Realistic: **~8–15 s/image** for dev at 20 steps; **schnell 4-step ≈ 3–8 s**.
- **Ampere is a second-class citizen for the newest kernels.** SageAttention on SM86 falls back to legacy kernels (~10–15% gain, not 2–5×); there is **no FP8 tensor-core path** (rules out TensorRT-FP8 and FP8-native runtimes). INT4 (nunchaku) and INT8/GGUF are the winning quant lanes.
- **Cache + compile stack** (TeaCache + torch.compile) yields **2.5–3× on Flux-class DiT** with negligible quality loss — the single biggest free win after quantization.
- **Cloud-only tier:** Flux.2 dev (~32–64 GB), Qwen-Image 20B (~42 GB fp16), Wan 2.2 14B video at high-res (~40 GB).

---

## 1. Few-step distillation (the biggest lever)

Distillation collapses the 20–50 step sampling loop into 1–8 steps. Current families:

| Method | Base | Steps | Notes | License |
|---|---|---|---|---|
| **LCM / LCM-LoRA** | SD1.5/SDXL | 4–8 | Oldest; needs ≥8 steps for quality — speed gain marginal below that | Open |
| **SDXL-Turbo** | SDXL | 1–4 | ADD distillation | SAI non-commercial (research) |
| **SDXL-Lightning** (ByteDance) | SDXL | 1/2/4/8 | 4-step is the quality sweet spot; strong prompt fidelity | OpenRAIL++ |
| **Hyper-SD / Hyper-SDXL** | SD/SDXL/Flux | 1–8 | Trajectory-segmented consistency + human-feedback; beats Lightning by +0.68 CLIP at 1-step. **Hyper-Flux** = 8-step LoRA | Open (per-model) |
| **DMD2** (Distribution Matching Distillation v2) | SDXL | 4–8 | Common research baseline; run with **LCM scheduler, 4–8 steps, CFG 1.0–1.3** | Open |
| **FLUX.1 [schnell]** | Flux 12B | 1–4 | Latent adversarial distillation; the fastest quality-Flux locally | **Apache-2.0** |
| **SANA-Sprint** (NVlabs, ICCV'25) | SANA 0.6B/1.6B | 1–4 | Continuous-time consistency (sCM) + LADD. **FID 7.59 @1 step**, beats Flux-schnell (7.94) while 10× faster; 0.31 s T2I on RTX 4090 | NVIDIA non-commercial research license — check before deploy |
| **Z-Image Turbo** (Alibaba Tongyi, 6B, 2026) | Lumina-arch | 6–11 | New SOTA-small; FP8 ~6–8 GB, int4 ~6 GB; RTX 3080-mobile int4 ~8–12 s/image | check repo license |

**Best-practice reading:** for SDXL, the 4-step **DMD2 or Hyper-SDXL** LoRA is the pragmatic default (1-step is usable but detail-poor). For Flux-class, **schnell (Apache-2.0, 4-step)** is the clean-licence fast path; SANA-Sprint 0.6B is dramatically lighter but carries an NVIDIA research licence. Sources: baseten few-step comparison, mybyways 4-step comparison, arXiv 2503.09641 (SANA-Sprint), stable-diffusion-art Hyper-SDXL.

---

## 2. Samplers / schedulers taxonomy (2025–26 best practice)

- **UNet models (SD1.5/SDXL):** `DPM++ 2M Karras` at 20–30 steps is the industry-standard quality/speed pick; `Euler`/`Euler a` at 15–20 for speed; `DPM++ SDE Karras` for premium final renders (slower).
- **Distilled models:** pair with the scheduler the distiller trained on — **LCM scheduler** for LCM/DMD2, **Euler** or **TCD** for Lightning/Hyper, `sgm_uniform`/`simple` timestep schedule.
- **Flow-matching models (Flux, SD3.x, SANA):** these are rectified-flow, not DDPM — use the **flow-matching Euler scheduler** (`FlowMatchEulerDiscrete`); Karras-noise DPM schedulers are for the UNet/eps world and are mismatched here.
- Scheduler ≠ sampler: Karras/Exponential/Beta control the sigma spacing; the sampler is the ODE/SDE solver. Sources: apatero sampler guide 2025, stable-diffusion-art samplers.

---

## 3. Cache-based speedups (train-free, stack on top of everything)

- **TeaCache** (Timestep-Embedding-Aware Cache) — skips redundant DiT blocks across adjacent timesteps. **~2–3× on Flux**, ~2.8× on Wan2.1, negligible quality loss; roughly *halves* Flux time on its own and reaches **2.5–3× combined with torch.compile**. First-class ComfyUI node (`ComfyUI-TeaCache`). This is the top DiT cache.
- **First-Block-Cache (FBCache)** — caches on first-block residual delta; similar regime to TeaCache, available via `ComfyUI_Patches_ll` and Pruna. Slightly simpler heuristic.
- **DeepCache** — the original U-Net feature cache; designed for **SD1.5/SDXL UNet**, not DiT. Still useful for SDXL but superseded by TeaCache/FBCache on Flux-class DiT.
- **Pruna** ships an "auto caching" that auto-tunes the cache schedule vs TeaCache/FBCache.

**Takeaway:** TeaCache is the default for Flux/DiT; DeepCache only for SDXL UNet. Sources: welltop-cn/ComfyUI-TeaCache, stable-diffusion-art/teacache, HF PrunaAI blog.

---

## 4. Compile & graph runtimes on Ampere

- **torch.compile** (`mode="max-autotune"`) — the primary, dependency-light win. ~20–35% on SDXL/Flux on Ampere; SDXL 20 steps in ~2 s on A100 for scale. Caveat: **max-autotune JIT warmup can add minutes** (up to ~40 min in pathological server cold-starts) — amortise across a long-lived worker, cache with `torch._inductor` artifacts. Pairs multiplicatively with TeaCache.
- **TensorRT** — 1.72×/1.95× (INT8/FP8) over torch.compile-FP16 *on Ada RTX 6000*. **On Ampere the FP8 path is unavailable (no FP8 tensor cores)**, so only the INT8 recipe applies, and the engine-build + fixed-shape friction is high. Defer unless a fixed-resolution production endpoint justifies it.
- **stable-fast** — historically faster-compiling than torch.compile/TensorRT, but **active development is paused**; treat as legacy.

Sources: pytorch.org torch.compile+diffusers blog, NVIDIA TensorRT 8-bit blog, baseten SDXL-TensorRT, chengzeyi/stable-fast.

---

## 5. Attention backends viable on Ampere SM86

- **PyTorch SDPA** (`scaled_dot_product_attention`) — default, uses the built-in FlashAttention-2/mem-efficient kernels; fully Ampere-supported. Baseline everyone should be on.
- **FlashAttention-2** — full Ampere SM80/86 support; what SDPA calls under the hood. Good.
- **xformers** — memory-efficient attention, mature Ampere support; still handy for older diffusers paths / VRAM pressure.
- **SageAttention (quantized INT8 attention, thu-ml)** — **Ampere caveat: SM86 runs only the *legacy* sm80 kernel path (~10–15% speedup), NOT the 2–5× headline.** SageAttention 2++/2.2 kernels require Ada (sm89) or Blackwell (sm120). On a 3080 Ti it's a marginal, optional gain (`--use-sage-attention` in ComfyUI), not a headline accelerator.

**Takeaway:** SDPA/FlashAttention-2 is the Ampere workhorse; SageAttention is a nice-to-have ~10–15% on this card, not the 2–5× it delivers on 40/50-series. Sources: thu-ml/SageAttention (DeepWiki + repo), smartart.live install guide, diffusion-doodles attention explainer.

---

## 6. Quantization runtimes (the make-or-break for Flux on 12 GB)

- **nunchaku / SVDQuant (MIT-Han-Lab, ICLR'25 Spotlight; repo now `nunchaku-tech/nunchaku`)** — true **4-bit (INT4 W4A4)** diffusion inference that absorbs outliers into a low-rank branch. **Ampere IS supported: SM86 (3080/3090) uses INT4 with W4A4 GEMM kernels, ~2.5× over FP16, ~3.6× memory reduction, requires `torch.bfloat16`.** (Blackwell adds NVFP4 as the preferred precision; v1.2.0 on 2026-01-12 added INT4 for Turing/20-series + ComfyUI 0.7.) Flux INT4 checkpoint ≈ **8.7 GB**; reported **<10 s/image on an RTX 3080 10 GB**. This is the highest-throughput local Flux path — unlike GGUF (file-shrink), nunchaku targets raw speed. **Verified Ampere-compatible.**
- **ComfyUI-GGUF (city96)** — GGUF weight quant for native ComfyUI. Flux.1-dev: **Q4_K_S ~6.8 GB, Q5_K_S ~95% quality, Q8_0 ~12.7 GB.** Flux is unusually quant-resistant. On a 12 GB card Q5/Q6 is the balance point. GGUF also covers T5/text-encoder quant. Broadest model coverage.
- **bitsandbytes NF4** — used by Forge; ~halves VRAM but **slower than GGUF on the same card** (measured Q4_0 3.15 s/it vs NF4 9.5 s/it on a 2080; on a 4070S 12 GB NF4 1.3 vs Q4_0 1.9 s/it — NF4 sometimes faster per-it but GGUF generally more efficient end-to-end). NF4 is a fallback, not the primary lane.

**Ranking for Flux on this card:** nunchaku INT4 (speed) > GGUF Q4–Q5 (coverage/quality-balance) > NF4 (fallback). Sources: nunchaku DeepWiki hardware-compat, nunchaku repo/HF, city96/ComfyUI-GGUF, apatero GGUF guide, forge bitsandbytes discussion.

---

## 7. Offload tiers, block-swap, tiled VAE

Ordered least→most aggressive (each trades speed for VRAM):

1. **model-level offload** (`enable_model_cpu_offload`) — whole submodels (UNet/DiT, VAE, text-encoders) swapped as units. Modest slowdown.
2. **sequential CPU offload** (`enable_sequential_cpu_offload`) — layer-by-layer; **fits Flux in 12 GB but is slow** (30+ s/image even on a 4090). Last-resort.
3. **group offloading / block-swap** (diffusers `apply_group_offloading`; ComfyUI "blocks on GPU" control) — keep N transformer blocks resident, stream the rest; tune N to fill VRAM. Best speed/VRAM knob for DiT.
4. **ComfyUI smart offload** — automatic; the runtime pages weights based on free VRAM. With 64 GB host RAM there's ample staging space, so ComfyUI comfortably runs Flux-dev GGUF/nunchaku on 12 GB.
5. **tiled VAE** — the VAE decode is the second VRAM spike; tiling it (ComfyUI `VAEDecodeTiled`, diffusers `enable_vae_tiling`) removes decode-time OOM at 1024²+ for near-zero quality cost. Always on for Flux/high-res.

Sources: huggingface/diffusers offload docs+issues, willitrunai Flux setup, nunchaku ComfyUI diffusion-model node docs.

---

## 8. Realistic seconds-per-image on a 3080 Ti (best local configs)

| Model | Config | Steps | Est. time (1024²) |
|---|---|---|---|
| SDXL | bf16, SDPA, DPM++ 2M Karras | 20 | **~5.6 s** (measured 4.0 it/s) |
| SDXL | + DMD2/Hyper 4-step LoRA | 4 | **~1.0–1.5 s** |
| SDXL | + torch.compile | 20 | ~4 s |
| Flux.1 schnell | nunchaku INT4 | 4 | **~3–6 s** |
| Flux.1 dev | nunchaku INT4 | 20 | **~8–12 s** |
| Flux.1 dev | GGUF Q5 + ComfyUI offload | 20 | **~12–20 s** (≈2–4 s/it) |
| Flux.1 dev | + TeaCache + compile | 20 | **~5–9 s** |
| SANA-Sprint 0.6B | bf16 | 1–4 | **<1–2 s** |
| Z-Image Turbo 6B | FP8/int4 | 6–11 | **~8–15 s** |

(3080 Ti sits ~10–15% ahead of a 3090 on SDXL despite less VRAM — measured 4.0 vs 3.6 it/s — but VRAM caps what fits, so Flux-class relies on quant.)

---

## Local fit vs cloud

**Runs locally on the 12 GB Ampere card:** all of **SDXL** (native bf16, plus every 4-step distill — the fast default at ~1 s/image), **SANA-Sprint 0.6B/1.6B** (trivially), **Z-Image Turbo 6B** (FP8 ~8 GB), and **Flux.1 dev/schnell 12B** via **nunchaku INT4 (~8.7 GB, verified Ampere-supported) or city96 GGUF Q4–Q5 + ComfyUI block-swap offload + tiled VAE**, landing ~8–20 s/image and dropping to ~5–9 s with TeaCache + torch.compile. The enabling strategy is: quantize the transformer to INT4/GGUF-Q5, keep text-encoders quantized too, stream non-resident blocks from the 64 GB host RAM, tile the VAE decode, and layer TeaCache+compile on top. **Needs cloud (paid tier):** **Flux.2 dev** (FP16 ~64 GB / FP8 ~32 GB / NF4 ~18–20 GB — NF4 is borderline-impossible and quality-degraded on 12 GB), **Qwen-Image 20B** (~42 GB fp16 / ~22 GB fp8; only the 4 GB layer-offload DiffSynth path fits but is punishingly slow), and **Wan 2.2 14B video** at useful resolutions (~40 GB). FP8-native runtimes and TensorRT-FP8 are hardware-unavailable on Ampere and should be treated as cloud/40-50-series features.

---

## Recommendations for the lab

- **ADOPT — nunchaku INT4** as the primary Flux runtime (Ampere SM86 verified; ~8.7 GB, <10 s). Pin `nunchaku-tech/nunchaku` ≥1.2.0 + `ComfyUI-nunchaku`.
- **ADOPT — SDXL + 4-step distill (DMD2 or Hyper-SDXL)** as the fast image default (~1 s/image, fully resident). Schnell (Apache-2.0) for clean-licence Flux-quality fast gen.
- **ADOPT — TeaCache + torch.compile** in the ComfyUI/diffusers pipeline (2.5–3× on DiT, free). Warm a long-lived compiled worker to amortise JIT.
- **ADOPT — city96 ComfyUI-GGUF (Q5)** as the coverage runtime for models nunchaku doesn't ship; **tiled VAE + block-swap offload always on** for Flux-class.
- **DEFER — SageAttention** (only ~10–15% on Ampere; revisit if the lab moves to 40/50-series). **DEFER — TensorRT** (INT8-only on Ampere, high fixed-shape friction; only for a pinned production endpoint).
- **SKIP — stable-fast** (dev paused), **NF4** as a primary path (GGUF/INT4 dominate), and **local Flux.2 / Qwen-20B / Wan-14B-HD** (route to the paid cloud tier).

---

## Sources

- [SANA-Sprint (arXiv 2503.09641)](https://arxiv.org/abs/2503.09641) — primary paper, NVlabs, ICCV'25; 1-step FID/latency claims.
- [Efficient-Large-Model/Sana_Sprint_0.6B (HF)](https://huggingface.co/Efficient-Large-Model/Sana_Sprint_0.6B_1024px_diffusers) — model card, params/steps.
- [nunchaku hardware compatibility (DeepWiki)](https://deepwiki.com/mit-han-lab/nunchaku/1.2-hardware-compatibility-and-precision-selection) — **authoritative on Ampere INT4 support, precision-by-arch**.
- [nunchaku-tech/nunchaku (GitHub)](https://github.com/nunchaku-ai/nunchaku) — SVDQuant engine, v1.2.0 release notes.
- [mit-han-lab/nunchaku-flux.1-dev (HF)](https://huggingface.co/mit-han-lab/nunchaku-flux.1-dev) — INT4 vs FP4 discussion, sizes.
- [MyAIForce nunchaku writeup](https://myaiforce.com/nunchaku/) — RTX 3080 10 GB <10 s claim (secondary).
- [thu-ml/SageAttention (DeepWiki)](https://deepwiki.com/thu-ml/SageAttention) & [repo](https://github.com/thu-ml/sageattention) — SM80/86 kernel path.
- [SmartArt SageAttention install guide (2026)](https://smartart.live/articles/machine-learning/284-install-comfyui-sageattention-22-on-windows-1011-ultimate-rtx-300040005000-guide-pytorch-cuda-triton-wheel-picker-dll-fix-2026.html) — Ampere legacy-kernel ~10–15% (secondary).
- [city96/ComfyUI-GGUF (GitHub)](https://github.com/city96/ComfyUI-GGUF) & [FLUX.1-dev-gguf (HF)](https://huggingface.co/city96/FLUX.1-dev-gguf/discussions/9) — GGUF sizes, s/it vs NF4.
- [welltop-cn/ComfyUI-TeaCache](https://github.com/welltop-cn/ComfyUI-TeaCache) & [stable-diffusion-art/teacache](https://stable-diffusion-art.com/teacache/) — 2–3× Flux caching.
- [PyTorch torch.compile + Diffusers guide](https://pytorch.org/blog/torch-compile-and-diffusers-a-hands-on-guide-to-peak-performance/) — compile best practice.
- [NVIDIA TensorRT 8-bit diffusion blog](https://developer.nvidia.com/blog/tensorrt-accelerates-stable-diffusion-nearly-2x-faster-with-8-bit-post-training-quantization/) — INT8/FP8 speedups (Ada).
- [ComfyUI GPU benchmark discussion #2970](https://github.com/Comfy-Org/ComfyUI/discussions/2970) — **measured 3080 Ti 4.01 it/s, 3090 3.61 it/s SDXL 1024**.
- [baseten few-step comparison](https://www.baseten.co/blog/comparing-few-step-image-generation-models/) & [mybyways 4-step compared](https://mybyways.com/blog/sdxl-based-4-step-models-compared) — distill quality/steps.
- [apatero sampler guide 2025](https://www.apatero.com/blog/comfyui-sampler-selection-guide-2025) — sampler best practice.
- [diffusers offload issue #10790](https://github.com/huggingface/diffusers/issues/10790) & [nunchaku ComfyUI node docs](https://nunchaku.tech/docs/ComfyUI-nunchaku/nodes/diffusion_model.html) — offload/block-swap.
- [Z-Image Turbo (Local AI Master)](https://localaimaster.com/blog/z-image-turbo-comfyui) — 6B Lumina, int4 3080-mobile 8–12 s (secondary).
- [Local models 2026 (Local AI Master)](https://localaimaster.com/blog/best-local-image-models-compared) & [Botmonster](https://botmonster.com/ai/best-local-image-generation-models-2026/) — Flux.2/Qwen-20B VRAM (secondary).
