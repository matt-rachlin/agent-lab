---
doc_id: diffusion-domain-survey-2026-07-15-adaptation-training
title: 'Adaptation: LoRA, DreamBooth, trainers on 12 GB'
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

# Diffusion Model Adaptation & Training — Landscape Survey (July 2026)

Scope: LoRA & variants, textual inversion, DreamBooth, full fine-tune; the trainer ecosystem
(kohya sd-scripts, OneTrainer, ai-toolkit, SimpleTuner, diffusers scripts); 12 GB VRAM feasibility
per base model; dataset prep / auto-captioning; LoRA metadata/merging; typical training times on a
3080-class GPU. Target hardware: **one RTX 3080 Ti — 12 GB VRAM, Ampere SM86 (bf16 yes, no FP8
compute)**, 64 GB RAM, ~235 GB free disk.

> Ampere caveat that colors everything below: the 3080 Ti has **no hardware FP8**. "fp8 base"
> tricks used by Flux trainers store weights in `float8_e4m3` and up-cast for matmul; on Ampere you
> get the VRAM saving but **not** the Ada/Blackwell FP8 tensor-core speedup. bf16 is the native fast
> path. NF4/GGUF quant-base paths work but add dequant overhead.

## 1. Adaptation methods (what each is, and when it matters)

| Method | What it touches | Adapter size (SDXL) | Use case |
|---|---|---|---|
| **Textual Inversion** | Learns new embedding vector(s); base weights frozen | 4–100 KB | Single concept, tiny, portable; weakest expressivity |
| **LoRA** | Low-rank A·B on cross-attention (and optionally more) | ~10–200 MB | Default for characters/styles; the workhorse |
| **LoCon** (LyCORIS) | LoRA extended to the conv layers of the UNet | ~larger than LoRA | Styles that need texture/structure, not just attention |
| **LoHa** (LyCORIS) | Hadamard product of two low-rank pairs (4 matrices) | small, more expressive/param | "Generalizes" a subject vs replicating; flexible edits |
| **LoKr** (LyCORIS) | Kronecker-product factorization | very small | Compact adapters, style transfer |
| **DoRA** | Decomposes weight into **magnitude + direction**, trains both | ~LoRA + magnitude vec | NVIDIA method; beats LoRA at low rank; still "experimental" for diffusion |
| **DreamBooth** | Fine-tunes the whole UNet (optionally text encoder) with a class-preservation prior | full checkpoint | Highest subject fidelity; heavy; usually LoRA-DreamBooth hybrid now |
| **Full fine-tune** | All weights | full checkpoint | Base-model surgery; needs 24 GB+ (offload for 12 GB) |

- **LyCORIS** (KohakuBlueleaf) is the umbrella package implementing LoCon/LoHa/LoKr/(IA)³/DyLoRA/native
  FT; consumed by kohya, OneTrainer, and diffusers. LyCORIS variants are generally **more expressive**
  than plain LoRA (they touch conv layers and/or use richer factorizations) at similar or smaller size.
- **DoRA** (ICML 2024 Oral, NVLabs): magnitude+direction split; consistently ≥ LoRA especially at low
  rank. Supported in **OneTrainer** ("Decomposed Weights (DoRA)" toggle) and HF **PEFT/diffusers**
  (flagged experimental for diffusion; wants different HPs than LoRA). Known bug: OneTrainer SDXL DoRA
  fails to start with an fp8 base model.
- Modern practice: "DreamBooth" almost always means **LoRA-DreamBooth** (LoRA rank on top of a
  DreamBooth-style regularized objective), not full-UNet DreamBooth.

## 2. Base models — size, VRAM, and 12 GB trainability

Param counts and inference VRAM (relevant because trainer VRAM ≈ base weights + optimizer states +
activations; the base-weight number sets the floor):

| Model | Params (denoiser) | Native inference VRAM | Quant inference | 12 GB **training** verdict |
|---|---|---|---|---|
| **SD 1.5** | 0.86B UNet | ~4 GB fp16 | — | Trivial. Full FT + LoRA all fit. |
| **SDXL** | 2.6B UNet (~3.5B total) | ~7–8 GB fp16 | — | **Comfortable.** LoRA/LyCORIS/DoRA + even DreamBooth fit with 8-bit Adam / Adafactor + grad checkpointing. |
| **SD 3.5 Large** | 8B MMDiT | ~18 GB bf16 | ~8 GB fp8/GGUF | LoRA feasible on 12 GB with fp8/quantized base + offload; tight. |
| **FLUX.1 [dev]** | 12B rectified-flow transformer | ~24 GB fp16 / ~12 GB fp8 | ~6–8 GB GGUF Q4 | **LoRA only, quantized-base + offload.** 24 GB is the "comfortable" number; 12 GB works via fp8/NF4 base + block-swap (ai-toolkit low-VRAM, FluxGym, OneTrainer offload). Slow. |
| **FLUX.2 [dev]** | 32B | needs 24–48 GB / fp4 tricks | fp4/GGUF | **Cloud.** Not a 12 GB local trainer target. |
| **FLUX.2 [klein] 4B** | 4B (Apache-2.0) | ~ single consumer GPU | fp8/GGUF | **Best new local FT target.** ai-toolkit is the reference trainer. |
| **FLUX.2 [klein] 9B** | 9B (FLUX.2-dev non-commercial license) | ~16 GB class | fp8 | Feasible on 12 GB with low-VRAM/offload, tight. |
| **Qwen-Image** | 20B MMDiT | 32 GB-class | 3-bit ARA / GGUF | LoRA only via aggressive offload: ostris pushes Qwen-Image-Edit-2509 to **~8–9 GB VRAM** but at **60 GB+ CPU RAM** and much slower (~5k steps ≈ a day on a 4090). Painful on 12 GB. |
| **Z-Image (Turbo) 6B** | 6B (Alibaba) | ~14–16 GB bf16 / ~8 GB fp8 / 6 GB GGUF | fp8/GGUF | **Sweet spot.** LoRA training confirmed on **12 GB** (ai-toolkit low-VRAM, 6–10 images → good LoRA). |
| **Chroma** | ~8.9B (Flux-Schnell-derived, Apache-2.0) | ~fp8 on 12–16 GB | GGUF | LoRA trainable in ai-toolkit; community favorite for uncensored/open base. |
| **HiDream** | 17B MoE | 24 GB-class | GGUF | Cloud/offload only for training. |

Rough disk (fp16 full pipeline on HF): SDXL ~6.9 GB, SD3.5 Large ~16 GB, FLUX.1-dev ~24 GB (+ T5/CLIP),
Qwen-Image ~40 GB, Z-Image ~12 GB, FLUX.2-dev ~64 GB. **At 235 GB free, budget for the base weights of
2–3 large models max plus caches; prefer fp8/GGUF single-file bases.**

## 3. Trainer ecosystem (maturity, coverage, 12 GB story)

### kohya sd-scripts (kohya-ss/sd-scripts) — the reference backend
- **Most widely used** LoRA framework; CLI scripts per family: `sdxl_train_network.py`,
  `flux_train_network.py`, SD3/3.5 scripts, plus newer Anima / HunyuanImage-2.1 / Lumina 2.0 paths.
  A `--qwen_image_vae_2d` flag was added to speed latent pre-caching for Qwen-Image.
- **Key VRAM feature:** the **fused backward pass** (v0.9+, Jan 2025) merges optimizer backward+step —
  the single biggest consumer-GPU win; makes 12 GB Flux LoRA + 12 GB SDXL DreamBooth realistic.
  Recent `torch.compile` support for Anima gives ~20% speedup.
- **GUI:** bmaltais/kohya_ss wraps it; **FluxGym** wraps kohya's Flux backend with an ai-toolkit-style
  frontend and explicit **12/16/20 GB** low-VRAM presets.
- Coverage: SD1.5/2.x, SDXL, SD3/3.5, FLUX.1, Lumina2, Anima, HunyuanImage-2.1. **Flux.2 / Z-Image /
  Qwen not the primary path** — that's ai-toolkit's turf.
- Maturity: highest. Most tutorials, most stable. Steepest CLI learning curve (GUI/FluxGym soften it).

### OneTrainer (Nerogar/OneTrainer) — one GUI, all methods
- Single GUI for **full FT, LoRA, LyCORIS, DreamBooth, textual inversion, DoRA, EMA**, tensorboard,
  sample images. Coverage: SD1.5/2.x/3.0/3.5, SDXL, FLUX.1, FLUX.2 dev+klein, PixArt-α/Σ, Sana,
  Würstchen-v2, Stable Cascade, Hunyuan Video, inpainting.
- **Aggressive offload:** RAM-offload + 8-bit optimizers claim **Flux LoRA on as little as 6–8 GB at
  512px**, SDXL comfortably at 12 GB. Best "one tool, low VRAM, GUI" pick for this box.
- Caveat: SDXL **DoRA + fp8 base** currently broken (issue #442).

### ai-toolkit (ostris/ai-toolkit) — the cutting-edge / new-model trainer, **MIT**
- **The reference trainer for the newest models:** FLUX.2 (dev + klein 4B/9B), Z-Image, Qwen-Image /
  Qwen-Image-Edit, Chroma, HiDream, OmniGen2, Lumina2, plus SDXL/SD1.5. Also **video** (Wan 2.1/2.2,
  LTX-2, Krea 2) and **audio** (ACE-Step 1.5 / XL).
- **Low-VRAM stack:** `low_vram` mode + layer offloading (RAMTorch) + quantized base (fp8, and 3-bit
  "ARA" for Qwen). Confirmed: **Z-Image LoRA on 12 GB**; Qwen-Image-Edit down to ~8–9 GB VRAM (+60 GB
  CPU RAM). Config-file driven (YAML), also has a web UI.
- Maturity: rising fast, "probably the most popular LoRA trainer as of early 2026," MIT-licensed.
  Config surface changes quickly (less stable than kohya, but where new bases land first).

### SimpleTuner (bghira/SimpleTuner) — multi-modal, research-grade
- General fine-tuning kit for **image/video/audio** diffusion. Quickstart docs for SDXL, SD3(.5),
  FLUX, FLUX.2, Qwen-Image, Flux Kontext (reference/edit training), Slider-LoRA targeting.
- Notable: it **filled the SD3.5 training gap** (Stability shipped SD3.5 without training code) —
  fixed the loss to match upstream, exposed `--flow_schedule_shift` (default 3 for SD3.5; **1.73**
  recommended for Qwen-Image). Flow-matching-aware timestep scheduling is its strength.
- Maturity: strong for multi-GPU/large-scale and flow-matching correctness; heavier setup than GUIs.

### diffusers training scripts (huggingface/diffusers)
- Canonical, minimal reference scripts (`train_dreambooth_lora_*.py`, textual inversion, etc.) per
  model. Best for **understanding the objective / hacking custom research loops** and PEFT/DoRA
  integration; not the most VRAM-optimized out of the box. Good glue for programmatic pipelines.

## 4. Dataset prep & auto-captioning (VLM captioners)

- **JoyCaption** (fpgaminer) — purpose-built, **free/open/uncensored**, explicitly for building
  diffusion training captions. Architecture: CLIP vision encoder + image adapter + Llama-3.1-8B.
  Current release **Beta One** (April 2026): adds "Straightforward" mode, first RL-tuned release,
  booru-tag grounding (feed a tag list to force-mention concepts), trained on 2.4M samples. **The
  default recommendation** for LoRA dataset captioning. ~8B LLM → runs on 12 GB (quantized/GGUF nodes
  exist). Progression: Pre-Alpha → Alpha One → Alpha Two → Beta One.
- **Florence-2** (Microsoft, 0.23B/0.77B) — tiny, fast, MIT; great for bulk tag/short-caption passes
  and grounding/detection. Not as rich as JoyCaption for long natural-language captions.
- **Qwen2.5-VL** (7B, Jan 2025) — strong general VLM; batch captioner GUIs exist; can itself be
  LoRA+4-bit fine-tuned on a 12 GB card. Heavier but higher-quality long captions than Florence-2.
- Also in the wild: WD-tagger (booru tags), Janus-Pro, CogVLM. Common pattern = **VLM natural-language
  caption + WD booru tags concatenated**, one `.txt` per image; trainers read the sidecar files.

## 5. LoRA metadata, merging, stacking

- **Format:** `.safetensors` (preferred over `.ckpt`/pickle). kohya embeds training **metadata**
  (base model hash, resolution, dataset tags, network dim/alpha) in the file header — the Civitai
  convention surfaces these as "trained words / base model / strength" fields.
- **Stacking at inference:** load N LoRAs with per-adapter weights (A1111 `<lora:name:0.7>`;
  diffusers `set_adapters([...], adapter_weights=[...])`). Cheap, reversible, no re-save.
- **Merging into one adapter:** `sdxl_merge_lora.py --ratios 0.5 0.5 ...` (kohya) or diffusers
  `set_adapters` + save; Civitai's "4-step" merge workflow is the popular GUI route.
- **Baking into a checkpoint:** merge LoRA weights into base UNet and re-save full model (A1111 merge
  tab / kohya). Trades portability + disk for one-file convenience.
- **LoRA extraction:** diff two full checkpoints → recover a LoRA (kohya `extract_lora`), useful to
  turn a full fine-tune into a distributable adapter.

## 6. Typical training times on 3080-class hardware

- **SDXL LoRA/DreamBooth-LoRA (12 GB, batch 1, 1024px, grad-checkpoint, 8-bit Adam/Adafactor):**
  ~**3–5 hours** for a typical character/style set (~1.5–3k steps) on a 3060/3080-class card. Roughly
  1.5–4 it/s depending on settings; misconfig (no xformers/fused pass, wrong dtype) can blow this to
  100+ s/it — a common "why is my 3080 so slow" pitfall.
- **FLUX.1 LoRA (12 GB, fp8/NF4 base + block-swap, 512px):** feasible but **slow** — think
  overnight-to-a-day for a few thousand steps; 512px strongly recommended over 1024 to fit and keep
  step time sane. 24 GB is 2–3× more comfortable.
- **Z-Image / FLUX.2-klein-4B LoRA (12 GB, ai-toolkit low-VRAM):** the practical modern local targets;
  small datasets (6–10 imgs) train in a few hours.
- **Qwen-Image LoRA:** ~5k steps ≈ ~a day even on a 4090 with full offload; on 12 GB it's an
  endurance/cloud task, not a daily driver.

Constants that dominate wall-clock: base-model size, resolution (512 vs 1024 ≈ 4× activation cost),
batch size (keep at 1–2 on 12 GB), and whether the fused backward pass / offload path is actually on.

## Sources
- kohya-ss/sd-scripts (repo, model coverage, Qwen VAE flag, torch.compile) — primary/authoritative:
  https://github.com/kohya-ss/sd-scripts
- LoRA-for-FLUX docs (kohya) — primary: https://mintlify.wiki/kohya-ss/sd-scripts/training/lora-flux
- bmaltais/kohya_ss GUI — primary: https://github.com/bmaltais/kohya_ss
- ostris/ai-toolkit (supported models incl. Flux.2/Z-Image/Qwen/video/audio; MIT) — primary:
  https://github.com/ostris/ai-toolkit
- ai-toolkit Z-Image 12 GB report (issue #550) — primary/community:
  https://github.com/ostris/ai-toolkit/issues/550
- RunComfy ai-toolkit trainer guides (FLUX.2 klein/dev, Qwen-Image-Edit-2509 32 GB config, low-VRAM) — secondary:
  https://www.runcomfy.com/trainer/ai-toolkit/getting-started
- Nerogar/OneTrainer (methods, model list, 6–8 GB offload) — primary:
  https://github.com/nerogar/OneTrainer ; https://onetrainer.org/
- OneTrainer DoRA+fp8 SDXL bug (issue #442) — primary: https://github.com/Nerogar/OneTrainer/issues/442
- bghira/SimpleTuner + quickstarts (SD3.5 loss fix, Qwen flow_schedule_shift 1.73, Flux.2, video/audio) — primary:
  https://github.com/bghira/SimpleTuner ; http://docs.simpletuner.io/
- diffusers Merge-LoRAs + training docs — primary:
  https://huggingface.co/docs/diffusers/main/en/using-diffusers/merge_loras
- KohakuBlueleaf/LyCORIS (LoCon/LoHa/LoKr/DyLoRA/IA³) — primary: https://github.com/KohakuBlueleaf/LyCORIS
- LyCORIS variant explainer — secondary: https://stable-diffusion-art.com/lycoris/
- DoRA (ICML'24 Oral, NVLabs) + NVIDIA blog — primary: https://github.com/NVlabs/DoRA ;
  https://developer.nvidia.com/blog/introducing-dora-a-high-performing-alternative-to-lora-for-fine-tuning/
- fpgaminer/joycaption + Beta One release notes — primary/community:
  https://github.com/fpgaminer/joycaption ; https://civitai.com/articles/14672/joycaption-beta-one-release
- FluxGym low-VRAM (12/16/20 GB) — secondary: https://ageofllms.com/ai-tools/ai-fun/flux-gym-train-lora-on-low-vram-locally
- FLUX VRAM-by-GPU guide (fp8 ~12 GB, GGUF ~6–8 GB) — secondary: https://localaimaster.com/blog/flux-vram-requirements-by-gpu
- FLUX.2 variants/params/licenses (32B dev; klein 4B Apache-2.0, 9B non-commercial) — secondary:
  https://deepwiki.com/black-forest-labs/flux2/2.2-model-variants ; https://github.com/black-forest-labs/flux2
- Z-Image (6B, VRAM tiers) — secondary: https://willitrunai.com/image-models/z-image ; https://www.rundiffusion.com/z-image
- Qwen-Image-Edit local VRAM (RTX 3060 12 GB min, BF16 24 GB) — secondary:
  https://lilting.ch/en/articles/qwen-image-edit-2511-local-specs
- Puget Systems / RTX 3080 kohya slow-training issues (time references) — secondary:
  https://www.pugetsystems.com/labs/articles/stable-diffusion-lora-training-consumer-gpu-analysis/ ;
  https://github.com/bmaltais/kohya_ss/issues/1837

## Confidence & gaps
- **High confidence:** trainer coverage/maturity, method taxonomy, JoyCaption Beta One status, FLUX.2
  param/license split, that ai-toolkit is the new-model reference and kohya the stable workhorse.
- **Medium:** exact 12 GB step times (community anecdotes, config-sensitive; the 3080 Ti's no-FP8 makes
  fp8-base paths save memory but not compute — few benches isolate this). Qwen/Flux 12 GB numbers come
  from 4090/RunPod reports scaled down, not measured on a 3080 Ti.
- **Gaps to verify empirically on this box:** actual it/s for SDXL LoRA and Z-Image LoRA under
  ai-toolkit low-VRAM on the 3080 Ti; whether NF4-base Flux.1 LoRA is tolerable vs cloud; Ampere fp8
  dequant overhead in practice.
