---
doc_id: diffusion-domain-survey-2026-07-15-image-control-editing
title: 'Controllable generation + image editing'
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

# Controllable Generation & Image Editing — Landscape Survey (July 2026)

Scope: control adapters (ControlNet / T2I-Adapter / IP-Adapter / identity), inpainting/outpainting,
instruction editing, regional prompting, upscaling, background removal, relighting, subject/style
consistency. Hardware frame throughout: **one RTX 3080 Ti (12 GB, Ampere SM86 — bf16 yes, no FP8
tensor cores), 64 GB RAM**. On this card "FP8" means *storage* quantization (weights cast to fp8/int8
via bitsandbytes or GGUF, compute upcast to bf16) — you get the VRAM saving, **not** the Ada/Hopper
FP8-matmul speedup. GGUF Q4/Q5 is the workhorse format here.

---

## 1. ControlNet — by base family

ControlNet adds a trainable copy of the encoder that injects a conditioning signal (edge/depth/pose/…).
Each loaded ControlNet is a **separate model in VRAM** on top of the base.

### SD1.5 (legacy, cheapest)
The original lllyasviel v1.1 set: canny, depth, openpose, scribble, hed/softedge, mlsd, normal, seg,
lineart, tile, inpaint, shuffle, ip2p. Each ~700 MB fp16 (~1.4 GB overhead). Still the lightest way to
stack 2-3 controls on 12 GB. Largely superseded for quality but unbeatable for footprint.

### SDXL — the practical sweet spot on 12 GB
- **xinsir/controlnet-union-sdxl-1.0** and the **Promax** upgrade (`brad-twinkl/controlnet-union-sdxl-1.0-promax`)
  consolidate **10-12 control types into one ~2.5 GB model**: canny, openpose, depth, lineart, mlsd,
  scribble/hed, pidi (softedge), teed, segment, normal, tile — Promax adds **tile variation/deblur/super**
  plus inpaint/outpaint edit modes (12 conditions + 5 edit modes). One model, multi-condition fusion
  learned at train time (no per-condition hyperparameters). This is the single most useful ControlNet
  asset for this lab: load once, switch condition by index.

### SD3.5 Large — official, commercial-friendly
Stability shipped **three official ControlNets: Blur, Canny, Depth** (Nov 2024, blogged Jan 2025), under
the permissive **Stability AI Community License (commercial OK)**. Blur doubles as a high-fidelity
upscaler (8K/16K claims). Fewer types than the SDXL union; base SD3.5-Large (8B) is heavier.

### FLUX.1 dev — powerful but heavy
Two lineages, both InstantX/Shakker-Labs:
- **Shakker-Labs/FLUX.1-dev-ControlNet-Union-Pro**: 7 modes — canny(0), tile(1), depth(2), blur(3),
  pose(4), gray(5), low-quality(6).
- **…-Union-Pro-2.0**: retrained 300k steps — canny, soft-edge, depth, pose, gray (dropped tile/blur/lq,
  better quality). Recommended `controlnet_conditioning_scale` 0.3-0.8; stackable with other Flux CNs.
- Standalone InstantX/Shakker depth, canny, and BFL's own **FLUX.1-Depth-dev / -Canny-dev** (full
  fine-tunes, not adapters) plus LoRA variants.
- **Cost:** Flux ControlNets are large (~3.5-6 GB fp16). On 12 GB you must run the Flux base itself
  quantized (GGUF Q4) *and* the CN quantized to have any headroom — tight but reported working.

### T2I-Adapter (status: mostly superseded)
TencentARC's lighter-weight alternative (~300 MB, single injection vs ControlNet's per-block). SD1.5 +
SDXL adapters (canny/depth/sketch/openpose/lineart) still exist and are cheaper than ControlNet, but the
ecosystem has consolidated on ControlNet-Union; T2I-Adapter is effectively legacy for new work.

---

## 2. IP-Adapter family (image prompting) + identity preservation

**IP-Adapter** (Tencent) injects a *reference image's* features as conditioning. Variants: base, `-plus`
(stronger), `-plus-face`, and **FaceID / FaceID-Plus(v2) / FaceID-Portrait** which combine an InsightFace
ArcFace embedding with the adapter. Small footprint: adapter weights are tens-to-hundreds of MB; the
CLIP/InsightFace image encoders add ~1-2 GB. Exists for SD1.5, SDXL, and **Flux** (via
`ComfyUI-IPAdapter-Flux` / XLabs).

**Identity-preservation stack (all built on InsightFace):**
- **IP-Adapter FaceID** — first-gen, fastest, lowest VRAM, best prompt-following, weakest ID fidelity.
- **InstantID** (SDXL) — ArcFace embedding + an IdentityNet (a ControlNet-style branch), so it costs a
  ControlNet's worth of VRAM (~2-2.5 GB extra) but gives strong single-image ID + pose control. Flux
  support experimental.
- **PuLID** (Pure-and-Lightning ID) — highest ID fidelity + naturalness, heaviest. **PuLID-FLUX** exists
  and is the go-to for Flux identity work; `EcomID` is a related product-photo variant.
- Practical ranking: **FaceID = cheap/fast**, **InstantID = balanced (SDXL)**, **PuLID = best quality
  (SDXL & Flux), most VRAM.**

**FLUX Redux** — BFL's image-variation/style adapter (IP-Adapter analog for Flux). Feed a reference image
→ style/subject-preserving variations. Good for subject/style consistency across a batch; combine with a
ControlNet to pin structure.

---

## 3. Inpainting / outpainting

Two philosophies:
1. **Dedicated inpaint model** — **FLUX.1 Fill [dev]** is FLUX.1 dev fine-tuned for fill; allows
   denoise=1.0 while staying consistent outside the mask, does outpainting too. SDXL inpaint checkpoints
   and the SD1.5 inpaint model are the older analogs. Highest quality, but Fill is a full 12B Flux model
   (same VRAM profile as Flux dev).
2. **Differential Diffusion** — a *technique* (soft per-pixel denoise mask) usable with **any** base model,
   no dedicated checkpoint. Gives seamless soft blending and gradient masks. Cheaper (no extra model),
   slightly lower ceiling than a purpose-trained fill model. ComfyUI ships `DifferentialDiffusion` +
   `InpaintModelConditioning` nodes.

Rule of thumb: differential diffusion for cheap/soft edits on a model you already have loaded; Flux Fill
when quality/large-hole outpainting matters and you can spare the VRAM.

---

## 4. Instruction-based editing models (the fast-moving frontier)

Edit by natural-language instruction, no mask. Ordered roughly by release:

| Model | Params | Released | License | Notes |
|---|---|---|---|---|
| **Step1X-Edit** | ~12B (+VLM) | Apr 25 2025; v1p2/ReasonEdit Nov 2025 | Apache 2.0 | SOTA-vs-closed target; v1p2 native reasoning edit |
| **HiDream-E1 / E1.1** | 17B base | Apr 28 2025; E1.1 Jul 16 2025 | MIT | E1.1 dynamic resolution |
| **OmniGen2** | ~7B (+ separate 4B?) | Jun 16 2025 | Apache 2.0 | Unified gen+edit+understand; EditScore 7B reward model (Sep 30 2025) |
| **FLUX.1 Kontext [dev]** | **12B** | **Jun 26 2025** | **FLUX.1-dev Non-Commercial** | Rectified-flow, in-context multi-turn edit, char/style/object ref w/o finetune |
| **Qwen-Image-Edit** | **20B** (Qwen2.5-VL 7B semantic + VAE) | Aug 2025 | **Apache 2.0** | 2509 (Sep): multi-image + built-in ControlNet; 2511 (Dec): baked LoRAs, relight, multi-person consistency |
| **Z-Image-Edit** | 6B (base) | announced, **not yet released** (Turbo only) | Apache 2.0 | Watch: 6B → fits 12 GB natively |
| **FLUX.2 [dev]** | 32B | 2026 | non-commercial | Strongest open editor 2026 but 32B; **FLUX.2 [klein] 4B Apache**, Jan 15 2026 |

Cloud-only frontier: **Nano Banana Pro / Gemini 3 Pro Image** (Google, Nov 2025), FLUX.2 [pro] Edit,
GPT Image 2.

**Two clear open-weight leaders for local use:** Qwen-Image-Edit (Apache 2.0, permissive, best
multi-image/ControlNet integration, but 20B) and FLUX.1 Kontext dev (12B, non-commercial, best multi-turn
consistency). Both have GGUF quants.

---

## 5. Regional prompting / attention coupling
- **Attention Couple** (`ComfyUI-ppm`) and **Dense Diffusion** — assign different prompts to mask regions.
  Solid on **SDXL**; LoRA behavior differs between the two methods.
- **Flux**: classic Regional Prompter does **not** support Flux. Use **mask-based regional conditioning**;
  `ComfyUI-FluxRegionAttention` exists but is unoptimized (known memory leak). `comfyui-prompt-control`
  offers schedulable Attention Couple with per-encoder prompts (SDXL + Flux).
- Near-zero extra VRAM (it's an attention-mask trick), so cheap on 12 GB.

## 6. Upscaling — diffusion vs GAN
- **GAN (RealESRGAN, 4x/2x, ~64 MB)** — near-instant, low VRAM, clean 2-4× on already-decent images.
  4x can OOM on old 8 GB cards; 2x variant is the fallback. Default fast path.
- **SUPIR (diffusion, SDXL-based restoration)** — reconstructs detail on badly degraded images. Runs
  **512→1024 on a 10 GB 3080**; fp8 unet keeps 512→2048 **under 10 GB**; tile size 512 (8 GB) to 768
  (12 GB) for artifact-free stitching. Much slower than GAN. Use for restoration/max quality, not routine.
- Other: SD "ultimate upscale" tiled img2img, SD3.5 Blur ControlNet as an upscaler, 4x-UltraSharp GAN.

## 7. Background removal
- **BiRefNet (v2)** — SOTA matting; dual-pathway (global context + local detail) for hair/transparency.
  ~1 GB, runs easily on 12 GB, seconds per image. Recommended replacement for older BRIA RMBG-1.4.
- **rembg** — convenient Python/CLI wrapper (u2net, isnet, **now supports BiRefNet backends**). Use rembg
  as the interface, BiRefNet as the model.

## 8. Relighting
- **IC-Light V1/V2** (lllyasviel) — imposes consistent lighting from text or a background image; V2 uses a
  16-channel VAE, ICLR 2025 (perfect-score paper). **IC-Light V2 has a FLUX variant.** Light footprint
  (SD1.5/SDXL-class for V1). Pairs naturally with BiRefNet (cut subject → relight → composite).
- Qwen-Image-Edit-2511 also added instruction-driven relighting/shadow understanding.

## 9. Subject / style consistency across a batch
- **FLUX Redux** (style/subject variations), **IP-Adapter / IP-Adapter-Plus** (reference conditioning),
  **PuLID/InstantID** (identity lock), and **Kontext / Qwen-Edit multi-image** (in-context reference).
  For a coherent character across many frames: PuLID-FLUX or Kontext reference + fixed seed + ControlNet
  for pose. For style: Redux or IP-Adapter with structure pinned by a union ControlNet.

---

## VRAM overhead cheat-sheet (added on top of base model)
- SD1.5 ControlNet: ~1.4 GB each · SDXL Union/Promax: ~2.5 GB (one model, many types)
- Flux ControlNet: ~3.5-6 GB (fp16) — quantize base + CN on 12 GB
- IP-Adapter: adapter tens-to-hundreds MB + ~1-2 GB image encoder
- InstantID: ~2-2.5 GB (IdentityNet) · PuLID: highest · FaceID: lowest
- Attention Couple / regional / differential diffusion: ~0 (algorithmic)
- BiRefNet ~1 GB · IC-Light small · SUPIR: dominated by SDXL base + tile size

---

## Sources
- [FLUX.1-Kontext-dev (HF)](https://huggingface.co/black-forest-labs/FLUX.1-Kontext-dev) — primary model card (12B, non-commercial license).
- [FLUX.1 Kontext arXiv 2506.15742](https://arxiv.org/html/2506.15742v2) — method paper.
- [ComfyUI Wiki: Kontext release](https://comfyui-wiki.com/en/news/2025-05-30-flux-kontext-release) — release/VRAM notes.
- [BFL Non-Commercial License](https://bfl.ai/legal/non-commercial-license-terms) — license terms (outputs commercial-OK, weights not).
- [Qwen/Qwen-Image-Edit (HF)](https://huggingface.co/Qwen/Qwen-Image-Edit) + [Qwen-Image-Edit-2509](https://huggingface.co/Qwen/Qwen-Image-Edit-2509) — 20B, Apache 2.0, multi-image/ControlNet.
- [QwenLM/Qwen-Image (GitHub)](https://github.com/QwenLM/Qwen-Image) — architecture (Qwen2.5-VL + VAE).
- [Qwen-Edit-2511 guide (Apatero)](https://www.apatero.com/blog/qwen-edit-2511-complete-guide-image-editing-2025) — Dec 2025 baked-LoRA/relight update (secondary).
- [xinsir/controlnet-union-sdxl-1.0 (HF)](https://huggingface.co/xinsir/controlnet-union-sdxl-1.0) + [promax](https://huggingface.co/brad-twinkl/controlnet-union-sdxl-1.0-promax) — SDXL union control types.
- [Shakker-Labs FLUX.1-dev-ControlNet-Union-Pro](https://huggingface.co/Shakker-Labs/FLUX.1-dev-ControlNet-Union-Pro) + [Pro-2.0](https://huggingface.co/Shakker-Labs/FLUX.1-dev-ControlNet-Union-Pro-2.0) — Flux union modes.
- [ComfyUI Flux ControlNet docs](https://docs.comfy.org/tutorials/flux/flux-1-controlnet) — usage.
- [Stability SD3.5 Large ControlNets](https://stability.ai/news-updates/sd3-5-large-controlnets) + [blur model (HF)](https://huggingface.co/stabilityai/stable-diffusion-3.5-large-controlnet-blur) — official Blur/Canny/Depth, Community License.
- [Flux Fill inpaint (Stable Diffusion Art)](https://stable-diffusion-art.com/flux1-fill-inpaint/) + [Differential Diffusion (ComfyUI.org)](https://comfyui.org/en/seamless-image-inpainting-with-flux) — inpaint approaches.
- [ComfyUI-ppm Attention Couple (GitHub)](https://github.com/pamparamm/ComfyUI-ppm) + [FluxRegionAttention](https://github.com/attashe/ComfyUI-FluxRegionAttention) + [prompt-control](https://github.com/asagi4/comfyui-prompt-control) — regional prompting.
- [Fanghua-Yu/SUPIR (GitHub)](https://github.com/Fanghua-Yu/SUPIR) + [kijai/ComfyUI-SUPIR](https://github.com/kijai/ComfyUI-SUPIR) — diffusion upscaler + VRAM.
- [lllyasviel/IC-Light (GitHub)](https://github.com/lllyasviel/IC-Light) + [IC-Light V2 FLUX guide](https://apatero.com/blog/ic-light-v2-flux-complete-relighting-guide-2025) — relighting.
- [BiRefNet (fal)](https://fal.ai/models/fal-ai/birefnet) — background removal.
- [PuLID vs InstantID vs FaceID (MyAIForce)](https://myaiforce.com/pulid-vs-instantid-vs-faceid/) + [Flux PuLID/EcomID/InstantID](https://myaiforce.com/flux-pulid-vs-ecomid-vs-instantid/) — identity comparison (secondary).
- [FLUX IP-Adapter & Redux (DeepWiki)](https://deepwiki.com/mit-han-lab/ComfyUI-nunchaku/4.1.7-flux-ip-adapter-and-redux) — Redux/IP-Adapter for Flux.
- [Step1X-Edit (GitHub)](https://github.com/stepfun-ai/Step1X-Edit) · [OmniGen2 (GitHub)](https://github.com/VectorSpaceLab/OmniGen2) · [HiDream-E1 (GitHub)](https://github.com/HiDream-ai/HiDream-E1) — instruction editors.
- [Tongyi-MAI/Z-Image-Turbo (HF)](https://huggingface.co/Tongyi-MAI/Z-Image-Turbo) + [ComfyUI Wiki Z-Image](https://comfyui-wiki.com/en/news/2025-11-27-alibaba-z-image-turbo-release) — 6B Apache, low-VRAM.
- [BentoML 2026 open image models](https://www.bentoml.com/blog/a-guide-to-open-source-image-generation-models) + [fal 2026 editing tools](https://fal.ai/learn/tools/ai-image-editing-tools) — 2026 landscape (FLUX.2, Nano Banana; secondary).

**Confidence & gaps:** Model IDs, params, release dates, licenses are cross-checked against primary HF/GitHub
sources (high confidence). VRAM numbers for quantized runs and per-control overhead come partly from
community guides (ComfyUI Wiki, Apatero, MyAIForce) — directionally reliable but not benchmarked on *this*
3080 Ti; treat as estimates to verify empirically. Z-Image-Edit and exact FLUX.2 klein editing capabilities
were unreleased/unverified as of this search. No FP8-matmul speedup applies on Ampere regardless of "FP8"
labels in guides.
