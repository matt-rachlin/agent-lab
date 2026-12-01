---
doc_id: diffusion-domain-survey-2026-07-15-t2i-models
title: 'Text-to-image model landscape'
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

# Open-Weight Text-to-Image Model Landscape (as of 2026-07-15)

Scope: open-weight T2I diffusion / flow-matching models, focused on what a single
**RTX 3080 Ti (12 GB, Ampere GA102, sm_86 — bf16 yes, FP8/FP4 no)** can run. Cloud
frontier models (GPT Image 2, Nano Banana 2 / Gemini 3.1 Flash Image, Reve 2.0,
MAI-Image-2.5) are named only for arena context; they are closed and out of local scope.

## Critical hardware fact for this box (drives every quantization call)

Nunchaku / SVDQuant **INT4 (W4A4) kernels run on sm_86 (Ampere): RTX 3090, A6000, and
the GA102-based 3080 Ti** — the compute capability, not the VRAM size, is what the kernel
gates on, so the 3080 Ti is supported despite some blog copy only naming the 3090.
Ampere is the first gen with full bf16 + good INT4 performance. **NVFP4 builds
(`svdq-fp4-*`) are Blackwell-only — do NOT download them for this box; always take the
`svdq-int4-*` (r32/r128/r256) variants.** Nunchaku v1.2.0 (Jan 2026) added Turing INT4.
This makes 12B–20B flow-matching models tractable at ~7 GB VRAM on this card. GGUF
(llama.cpp-style Q4_K_M etc.) and NF4/bitsandbytes are the fallback quant paths; both are
architecture-agnostic and run on Ampere without issue.

## The models

### Legacy workhorses (still the ecosystem floor)
- **SD 1.5** — 0.86B UNet, ~2–4 GB, CreativeML OpenRAIL-M (commercial OK). Runs on 4 GB.
  Largest LoRA/ControlNet ecosystem in existence; weak prompt adherence, effectively no
  text rendering. Keep only for legacy LoRA/ControlNet compatibility. (2022)
- **SDXL 1.0** — 3.5B (2.6B base UNet + refiner), ~6.9 GB fp16, CreativeML OpenRAIL++-M
  (commercial OK). Comfortable on 12 GB natively. Deepest *modern* LoRA/ControlNet/IP-Adapter
  ecosystem; weak in-image text. Still the default fine-tune/ControlNet substrate. (Jul 2023)

### Stability SD3.x (MMDiT)
- **SD 3.5 Large** — 8B MMDiT, ~16 GB bf16 / ~8 GB fp8. Stability Community License
  (free under $1M annual revenue; commercial-ish but not OSI). Decent text rendering.
  Runs quantized on 12 GB but out-classed on quality-per-VRAM by Qwen/Z-Image. (Oct 2024)
- **SD 3.5 Medium** — 2.5B, runs "out of the box" on ≥12 GB VRAM. Good permissive-ish
  option but eclipsed by Lumina-2 / Sana on the small-model axis. **Large Turbo** = 8B,
  4-step distilled.

### Black Forest Labs FLUX (rectified-flow transformers) — the quality/ecosystem anchor
- **FLUX.1 [dev]** — 12B, ~24 GB bf16 native. **FLUX.1 [dev] Non-Commercial License.**
  Best-in-class prompt adherence + in-image text of the 2024 cohort. Fits this box via
  **nunchaku INT4 (~6–7 GB VRAM, 3.6× memory cut, ~8.7× speedup vs bf16 on 16 GB by
  avoiding offload)** or GGUF Q4 (8–12 GB). Enormous LoRA/ControlNet ecosystem. (Aug 2024)
- **FLUX.1 [schnell]** — 12B, **Apache 2.0**, 1–4 step distilled. The permissive FLUX;
  nunchaku INT4 exists. Quality below dev but license is clean for commercial use.
- **FLUX.1 Krea [dev]** — 12B, Non-Commercial (w/ Krea). July 2025; tuned to kill the
  "AI look" — strongest photorealism aesthetic in the FLUX.1 line. nunchaku INT4 build
  published (`nunchaku-ai/nunchaku-flux.1-krea-dev`).
- **FLUX.1 Kontext [dev]** — 12B image-editing/context model, Non-Commercial. nunchaku
  INT4 available. (Instruction-editing, not pure T2I.)
- **FLUX.2 [dev]** — **32B** flow-matching transformer, released 25 Nov 2025.
  **FLUX.2-dev Non-Commercial License + mandatory safety filtering** (VAE is Apache 2.0).
  bf16 needs >80 GB; 4-bit/fp8 + offload target 18–24 GB, "even 8 GB with enough system
  RAM" but slowly. On a 12 GB card this is an offload-heavy, slow proposition — defer to
  cloud unless a specific job needs its multi-reference (up to 10 refs) / 4 MP capability.

### Alibaba Qwen-Image — best open text rendering
- **Qwen-Image** — 20B MMDiT. bf16 needs ~48–60 GB. **Apache 2.0.** Best-in-class complex
  text rendering (esp. Chinese) among open models; strong general quality. Fits 12 GB via
  **GGUF Q4_K_M (native 1328² res) or nunchaku INT4**; Q3_K_M for headroom. (Aug 2025)
- **Qwen-Image-2512** (weights 31 Dec 2025) and **Qwen-Image-2.0** (10 Feb 2026 — pro
  typography for infographics, native 2K, lighter/faster arch) are the current points.
  Qwen-Image-Edit-2509/2511 are the editing siblings. Deep and growing GGUF/nunchaku
  quant coverage (QuantStack, unsloth dynamic).

### Alibaba Tongyi Z-Image — the standout 12 GB fit
- **Z-Image-Turbo** — **6B** distilled, released 27 Nov 2025 by Tongyi-MAI. **Apache 2.0.**
  bf16 ~14–16 GB, **fp8 ~8 GB, GGUF onto 6 GB**, community **SVDQuant INT4 r256** on Civitai.
  8-step generation ~2–3 s for 1024² on a 4090; bilingual (EN/CN) text rendering, strong
  instruction adherence, photorealistic. Best speed × quality × permissive-license balance
  for this card of any 2025–26 release. A base (non-turbo) Z-Image also exists.

### HiDream (sparse-MoE DiT) — top open-weight on the arena
- **HiDream-I1** — **17B** sparse-MoE DiT, open-sourced 7 Apr 2025, **MIT license**
  (fully commercial). Full/Dev/Fast variants. Full bf16 ~60 GB; **NF4 quant runs <16 GB**,
  GGUF also available — tight but feasible on 12 GB with offload (Fast variant + NF4).
- **HiDream-O1-Image (Dev / 1.5)** — **8B** pixel-native unified transformer, **MIT**.
  As of mid-2026 the **best open-weight model on the Artificial Analysis arena
  (~Elo 1191, ranked above every FLUX.2 variant; O1-Image-1.5 ~Elo 1263 in the overall
  top-4)**, reportedly beating 32B FLUX.2 [dev] on five benchmarks. 8B + MIT makes this a
  strong 12 GB target quantized — the current "best quality you can legally ship" open pick.

### Efficient small DiTs (Apache-2.0 speed tier)
- **PixArt-Σ** — 0.6B DiT + T5-XXL encoder, ~11 GB fp16, permissive (OpenRAIL). Fits
  natively; superseded on quality by Sana/Lumina but historically important. (2024)
- **NVIDIA Sana 1.6B / 0.6B** — linear-attention DiT, **Apache 2.0 (code)**. 0.6B runs on
  a 16 GB laptop GPU generating 1024² in <1 s; 1.6B ~12 GB fp16, <8 GB quantized.
- **Sana-Sprint 1.6B / 0.6B** — 1–4 step continuous-time consistency distillation.
  **7.59 FID / 0.74 GenEval in 1 step, beating FLUX-schnell while ~10× faster; 0.31 s
  for 1024² on an RTX 4090.** Best real-time/interactive local T2I. ControlNet integrated. (Mar 2025)
- **Lumina-Image 2.0** — 2.6B unified Next-DiT + Gemma-2-2B text encoder, **Apache 2.0**
  (Alpha-VLLM). Beats SDXL and SD3.5-Medium in the authors' evals at 2.6B; full offload +
  on-the-fly quant support. Excellent small permissive base. (Mar 2025)

### Other notable open releases
- **Chroma / Chroma1-HD** — 8.9B, **Apache 2.0**, retrained from FLUX.1-schnell (community,
  Lodestone). Deliberately uncensored/unaligned; FP8 inference. Niche (anime/photo/uncensored).
- **CogView4-6B** — 6B DiT + GLM-4 bilingual encoder, **Apache 2.0** (zai-org/THUDM). First
  Apache-2.0 open model with native Chinese-character rendering. Native fp16 is VRAM-heavy
  (guidance cites 24–40 GB / 32 GB RAM); needs quant on 12 GB. Largely superseded for
  bilingual work by Qwen-Image and Z-Image. (Mar 2025)

## Arena / reputation context (Artificial Analysis, Jul 2026)
Closed leaders: GPT Image 2 (high) Elo ~1336 (record 241-pt lead), Reve 2.0 ~1278,
MAI-Image-2.5 ~1266, Nano Banana 2 Lite ~1258. **Best open-weight = HiDream-O1-Image
(~Elo 1191), > all FLUX.2.** For open local: quality ≈ HiDream-O1 / Qwen-Image / FLUX.1-dev
tier; text rendering champ = Qwen-Image; speed champ = Sana-Sprint / Z-Image-Turbo;
ecosystem depth champ = SDXL then FLUX.1.

## Recommended core local stable (12 GB Ampere)
1. **Z-Image-Turbo** (fp8 or SVDQuant-INT4) — fast, Apache 2.0, bilingual text, best
   all-round 12 GB fit. *Primary daily driver.*
2. **Qwen-Image** (GGUF Q4_K_M or nunchaku INT4) — quality + best-in-class text rendering,
   Apache 2.0. *Quality/typography anchor.*
3. **FLUX.1 Krea-dev** or **FLUX.1-dev** (nunchaku INT4 ~7 GB) — photorealism + the deepest
   flow-matching LoRA/ControlNet ecosystem. *Non-commercial license — internal/asset use only.*
4. **SDXL** (fp16 native) — LoRA/ControlNet/IP-Adapter substrate, OpenRAIL++ commercial.
   *Fine-tune + controllable-composition workhorse.*
5. **Sana-Sprint 1.6B** (native/quant) — sub-second Apache-2.0 real-time tier for
   agent-loop drafting/previews.

Optional 6th if a legally-shippable top-quality model is needed: **HiDream-O1-Image (8B, MIT)**
quantized — best open arena standing under a clean commercial license.

## Confidence + gaps
- High confidence: params, licenses, release dates, nunchaku sm_86 Ampere support, Apache-2.0
  status of Z-Image/Qwen/Sana/Lumina/Chroma/CogView4, FLUX non-commercial status.
- Medium: exact VRAM footprints at specific quant levels vary by resolution/encoder-offload;
  numbers above are from model cards + quant-repo guides, not measured on this box. 3080 Ti
  speeds are extrapolated from 4090/H100 figures (no direct 3080 Ti T2I benchmark found).
- Gaps: HiDream-O1 exact quantized VRAM on 12 GB unverified; Z-Image base (non-turbo) specs
  thin; Qwen-Image nunchaku-INT4 maturity vs GGUF on Ampere not directly benchmarked.
  Recommend a short empirical VRAM/latency sweep on the actual card before committing the stable.

## Sources
- Z-Image-Turbo: https://huggingface.co/Tongyi-MAI/Z-Image-Turbo ; https://www.thundercompute.com/blog/z-image-turbo-comfyui ; https://civitai.com/models/2169712/z-image-turbo-quantized-for-low-vram (official card + install guide + INT4 quant)
- Qwen-Image: https://github.com/QwenLM/Qwen-Image ; https://huggingface.co/QuantStack/Qwen-Image-GGUF ; https://huggingface.co/unsloth/Qwen-Image-2512-GGUF ; https://comfyui-wiki.com/en/tutorial/advanced/image/qwen/qwen-image (repo + GGUF quant repos + workflow)
- FLUX.1 dev/schnell/Krea/Kontext + nunchaku: https://huggingface.co/black-forest-labs/FLUX.1-Krea-dev ; https://www.krea.ai/blog/flux-krea-open-source-release ; https://huggingface.co/nunchaku-ai/nunchaku-flux.1-krea-dev ; https://en.wikipedia.org/wiki/Flux_(text-to-image_model) (official cards + license)
- FLUX.2 dev: https://github.com/black-forest-labs/flux2 ; https://bfl.ai/blog/flux-2 ; https://www.marktechpost.com/2025/11/25/black-forest-labs-releases-flux-2-a-32b-flow-matching-transformer-for-production-image-pipelines/ (official repo/blog + 32B spec)
- Nunchaku / SVDQuant Ampere sm_86: https://github.com/nunchaku-ai/nunchaku ; https://deepwiki.com/mit-han-lab/nunchaku/1.2-hardware-compatibility-and-precision-selection ; https://github.com/vladmandic/sdnext/wiki/Nunchaku (hardware compat matrix)
- Sana / Sana-Sprint: https://github.com/NVlabs/Sana ; https://nvlabs.github.io/Sana/Sprint/ ; https://replicate.com/nvidia/sana-sprint-1.6b (official repo + benchmarks)
- Lumina-Image 2.0: https://huggingface.co/Alpha-VLLM/Lumina-Image-2.0 ; https://arxiv.org/abs/2503.21758 (card + paper)
- HiDream-I1 / O1: https://github.com/HiDream-ai/HiDream-I1 ; https://huggingface.co/HiDream-ai/HiDream-O1-Image-Dev ; https://huggingface.co/azaneko/HiDream-I1-Fast-nf4 ; https://arxiv.org/html/2505.22705v1 (repo + NF4 quant + paper)
- Chroma: https://huggingface.co/lodestones/Chroma1-HD (official card, Apache 2.0)
- CogView4: https://github.com/zai-org/CogView4 ; https://huggingface.co/zai-org/CogView4-6B (repo + card)
- SD3.5: https://wiki.monai.art/en/models/SD3_5_Large_and_Medium ; https://education.civitai.com/getting-started-with-stable-diffusion-3-5/ (params + VRAM)
- Arena standings: https://artificialanalysis.ai/image/leaderboard/text-to-image ; https://wavespeed.ai/blog/posts/lm-arena-text-to-image-rankings-2026/ (Jul 2026 Elo)
