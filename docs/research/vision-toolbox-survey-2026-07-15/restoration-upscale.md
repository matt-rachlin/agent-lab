---
doc_id: vision-toolbox-survey-2026-07-15-restoration-upscale
title: 'Restoration, super-resolution, denoise, face-restore'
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

# Restoration / Super-Resolution for agent-lab — 2026-07-15 survey

Scope: replace the silent PIL-lanczos fallback in `upscale.py` with a real, registry-legal
(ADR-074: safetensors/GGUF only), 12GB-co-resident upscale + restore + denoise tier.

---

## 1. Bottom line

The whole domain is dominated by one structural fact: **the good weights are pickle
`.pth`, and the community publishes them that way by default.** Our ADR-074 gate refuses
them. So the adoption question is not "which model is best" but "which model is best
*among those with a safetensors artifact already on HF*, and what's the conversion path
for the rest."

That path exists and is cheap: **spandrel** (MIT, `pip install spandrel`) auto-detects
architecture + hyperparameters from a bare state_dict and gives a uniform runner. It is
explicitly a *restricted* unpickler — "loading `.pth` files poses a security risk due to
python's pickle module being inherently unsafe and vulnerable to arbitrary code execution
(ACE)... Spandrel only allows deserializing certain types of data" — and its own docs
recommend `.safetensors` for "guaranteed security". Spandrel covers essentially the entire
landscape in this survey: ESRGAN, Real-ESRGAN, SwinIR, Swin2SR, HAT, DAT, SPAN, RealCUGAN,
ATD, PLKSR, RGT, DRCT, SRFormer, AuraSR + face (GFPGAN, RestoreFormer, CodeFormer) + denoise
(SCUNet, NAFNet, Restormer, Uformer) + DeJPEG (FBCNN). Its own license is MIT, with
per-architecture licenses retained under `__arch/`.

**Recommended posture:** adopt the safetensors-native models directly; use spandrel as a
one-time *offline conversion tool* (load `.pth` in a throwaway container → re-serialize
state_dict → safetensors → register), never as a runtime pickle loader inside the
registry path. That keeps ADR-074 honest.

## 2. GAN tier — the workhorse, and where you should start

**Real-ESRGAN** is still the correct default in 2026, and it is the one place the
license + format stars align. `Comfy-Org/Real-ESRGAN_repackaged` hosts
`RealESRGAN_x4plus.safetensors` at 66.9 MB with **license: bsd-3-clause** stated on the
repo — matching upstream `xinntao/Real-ESRGAN`, which is BSD 3-Clause. That is a
commercial_ok, safetensors, ~67 MB artifact: it can sit in VRAM permanently next to SDXL.
The anime variant (`RealESRGAN_x4plus_anime_6B.safetensors`, 17.9 MB) and
`realesr-general-x4v3` (runs "well under 2 GB" VRAM) round out the family.

**The community x4 models are a license trap, not just a format trap.** Verified:
`4x-UltraSharp` is **CC BY-NC-SA 4.0**, and `Kim2091/UltraSharpV2` (DAT2 arch, 4x) is
also **CC BY-NC-SA 4.0**. Same for AnimeSharp's family. These are *non-commercial* — they
must be gated out of any `commercial_ok` agent-selectable pool regardless of what we do
about pickle. Do not spend conversion effort on them first.

**The good news nobody expects: Philip Hofmann (Phips) publishes safetensors + CC-BY-4.0.**
`Phips/4xNomosWebPhoto_RealPLKSR` ships `4xNomosWebPhoto_RealPLKSR.safetensors` at **29.6 MB**
under **cc-by-4.0** — commercially usable, no pickle, trained with realistic noise, lens
blur, and JPEG/WebP recompression degradations (i.e. tuned for real photos, not just
bicubic). This is the single best "modern community upscaler we can actually adopt" in the
survey. `Phips/4xNomos8kDAT` (DAT arch) is the heavier sibling. Treat the Phips catalogue
as the primary conversion-free source of x4 variety.

**RealCUGAN**: anime-oriented, Apache-2.0 on the reimplementation side, but the *original
model weights carry their own terms* — verify before adopting; low priority for us.

## 3. Transformer tier — better quality, worse packaging

- **SwinIR** — Apache-2.0. Mature, slow, well-supported by spandrel. Swin2SR is the
  successor and is **transformers-native** (`Swin2SRForImageSuperResolution`), which is
  the least-friction path of anything here for a `transformers 5.13.1` venv.
- **HAT** (XPixelGroup) — **Apache-2.0**. HAT-S 9.6M / HAT 20.8M params. Real-world GAN
  variants `Real_HAT_GAN_SRx4.pth` / `_sharper.pth`. Repo natively supports "tile mode for
  limited GPU memory". **Blocker: weights are `.pth` on Google Drive / Baidu — no HF, no
  safetensors.** Conversion + rehost required. Quality ceiling is high; this is the best
  "worth the conversion work" candidate.
- **DAT** (Dual Aggregation Transformer) — **Apache-2.0**, variants DAT-S / DAT / DAT-2 /
  DAT-light at x2/x3/x4. Same problem: `.pth` on Google Drive/Baidu.
- **SPAN** — Apache-2.0 (BasicSR lineage). Lightweight, fast; the efficiency pick.
- **AuraSR v2** (`fal/AuraSR-v2`) — **Apache-2.0**, **`model.safetensors` present**,
  single-step GAN upscaler, open reproduction of the GigaGAN upscaler, `pip install aura-sr`.
  v2 added an "ESRGAN-like degradation process" so it handles non-generated/degraded input,
  where v1 was tuned for generated images. Apache + safetensors + pip = adopt-now tier.
  Caveat: known for hallucinating texture; it's a *generative* upscaler.

## 4. Diffusion tier — mostly doesn't fit, and mostly isn't licensed for us

- **SUPIR** — quality leader for photoreal restore, and **non-commercial**: "made available
  ... strictly for non-commercial purposes ... you agree not to use it for commercial
  purposes without obtaining prior written permission from Dr. Jinjin Gu." Also a poor
  hardware fit: 512→1024 needs ~10 GB VRAM + 32 GB RAM; fp8 unet gets 512→2048 under 10 GB
  — **but Ampere sm_86 has no FP8**, so that escape hatch is closed for us. Pruned fp16
  safetensors exist (`SUPIR-v0Q_fp16.safetensors`, 2.66 GB). Verdict: **reject** (license
  + cannot co-reside).
- **DiffBIR** (XPixelGroup) — **Apache-2.0**, v1/v2/v2.1, with explicit tiled sampling for
  stage-1, VAE encode/decode, and diffusion. This is the *licensable* diffusion restorer.
  Blocker: weights distributed as `.pt`/`.pth`. Must-swap, not co-resident.
- **SD x4 upscaler** (`stabilityai/stable-diffusion-x4-upscaler`) — **CreativeML
  OpenRAIL++-M** (behavioral use restrictions, not a clean Apache/MIT), diffusers-native
  `StableDiffusionUpscalePipeline`, `enable_attention_slicing()` for low VRAM. Trained on
  512×512 crops → practically a tile-only x4. Slow. Fits our stack but a mediocre default.
- **One-step 2025-26 family** — OSEDiff (NeurIPS'24), **InvSR** (arbitrary-steps via
  diffusion inversion, 1–5 steps; ~50% faster than OSEDiff because OSEDiff needs an extra
  captioning model), AdcSR, PiSA-SR, TSD-SR, CCSR. Research-grade packaging; licenses
  unverified per-repo. Watch, don't adopt.
- **SeedVR2** (ByteDance-Seed, **ICLR 2026**, arXiv 2506.05301) — one-step video restoration
  via diffusion adversarial post-training, adaptive window attention. **Apache-2.0**,
  `ByteDance-Seed/SeedVR2-3B` and `-7B`. Genuinely the 2026 SOTA for video. Reality check
  for us: even 3B "needs at least 18GB recommended"; 12 GB requires BlockSwap (~24 blocks
  heavy swap for 10–12 GB; 35 blocks for fp16 on 12 GB) and/or GGUF. FP8 variants exist but
  are useless on sm_86. **Verdict: swap-only, GGUF path, slow — a batch job, not a tool call.**

## 5. Face restoration

- **GFPGAN** — **Apache-2.0**, the only permissive mature option. **Two blockers**: weights
  are `.pth`, and the `gfpgan`/`basicsr` packages are unmaintained and hard-break on modern
  torchvision (`ModuleNotFoundError: torchvision.transforms.functional_tensor` — the module
  was renamed to `functional`). On torch 2.9.1 you must either monkeypatch
  `sys.modules['torchvision.transforms.functional_tensor']` or pin torchvision back. **Do
  not install `gfpgan`/`basicsr` into the main venv** — run the arch through spandrel instead.
- **CodeFormer** — **NTU S-Lab License 1.0, NON-COMMERCIAL, confirmed.** "the license
  doesn't permit redistribution and/or use for commercial purpose in source or binary forms."
  Even the Replicate API of it can't be used commercially. Better quality/fidelity dial than
  GFPGAN, but must be gated out of `commercial_ok`.
- **RestoreFormer++** (TPAMI 2023) — license not verified from primary source; treat as unknown.
- **DiffBIR** has a face-specific v1 variant (Apache-2.0) — the permissive quality play.

## 6. Denoise

Better licensing than the SR tier, worse packaging:

- **NAFNet** (megvii) — **MIT** (BasicSR component Apache-2.0); *verified from the LICENSE
  file — no non-commercial restriction*, contrary to common assumption. Strong SIDD/GoPro
  numbers, cheap.
- **SCUNet** — practical blind denoiser; spandrel-supported.
- **Restormer** — transformer denoise/deblur/derain; spandrel-supported.
- **DnCNN** — 2017-era, superseded; ignore except as a baseline.
- All are `.pth`-distributed. All need conversion. NAFNet is the pick.

## 7. Speed + VRAM on a 3080 Ti (12 GB)

- ESRGAN-family runs in **~2–4 GB VRAM**; `realesr-general-x4v3` under 2 GB. Any modern
  4 GB+ GPU does 4x on 1024×1024 in **under 5 s**; on a 3090, a 1024→4096 pass is roughly
  **1–2 s**. A 3080-class card is in the same order (a 4060 Ti 16 GB is ~36% faster than a
  3080 10 GB on a comparable 1024×1024 2x task at ~5.5 s). Expect **single-digit seconds**
  for 1024→4096 with Real-ESRGAN — cheap enough to be a synchronous agent tool.
- **The OOM is the output tensor, not the weights.** 4096×4096 held whole is what kills you.
  Tiling (512×512 tiles, stitch) is mandatory and is the standard fix. HAT and DiffBIR both
  ship tile modes; our `upscale.py` must own tiling + overlap-blend regardless of backend.
- **Co-residency verdict**: GAN/transformer tier (67 MB / 29.6 MB / <100 MB weights, 2–4 GB
  working set) **co-resides with SDXL comfortably**. Diffusion tier (SUPIR 2.66 GB fp16,
  DiffBIR, SeedVR2 3B) **must swap**. No FP8 on Ampere sm_86 means every fp8 low-VRAM recipe
  in the docs is off the table; bf16 + GGUF + tiling + BlockSwap are our levers.
- **Artifacts**: the sharpening-oriented community models (UltraSharp/AnimeSharp lineage) and
  generative upscalers (AuraSR) over-sharpen and invent texture. For measurement/perception
  use — the "agent's eyes" case — prefer the conservative Real-ESRGAN / Phips photo models;
  hallucinated detail is a correctness bug, not a style choice.

## 8. Adoption order

1. `Comfy-Org/Real-ESRGAN_repackaged` — kill the lanczos fallback today. BSD-3, safetensors.
2. `Phips/4xNomosWebPhoto_RealPLKSR` — CC-BY-4.0 safetensors, real-photo degradations.
3. `fal/AuraSR-v2` — Apache-2.0 safetensors, one-step, for generated-image upscale.
4. Swin2SR via transformers — zero-friction transformer baseline.
5. Build the spandrel→safetensors offline converter; then HAT / DAT / NAFNet / SCUNet.
6. Gate out: CodeFormer, SUPIR, UltraSharp(V2), AnimeSharp (non-commercial).

---

## Sources

- [github.com/xinntao/Real-ESRGAN LICENSE](https://github.com/xinntao/Real-ESRGAN/blob/master/LICENSE) — upstream license file; authoritative for BSD-3-Clause.
- [huggingface.co/Comfy-Org/Real-ESRGAN_repackaged](https://huggingface.co/Comfy-Org/Real-ESRGAN_repackaged/tree/main) — fetched file listing: `RealESRGAN_x4plus.safetensors` 66.9 MB, license bsd-3-clause.
- [huggingface.co/GraydientPlatformAPI/safetensor-upscalers](https://huggingface.co/GraydientPlatformAPI/safetensor-upscalers/blob/main/RealESRGAN_x4plus_anime_6B.safetensors) — secondary mirror; anime 6B safetensors 17.9 MB.
- [github.com/sczhou/CodeFormer](https://github.com/sczhou/CodeFormer) — project repo; NTU S-Lab License 1.0 non-commercial.
- [replicate.com/sczhou/codeformer](https://replicate.com/sczhou/codeformer) — independent confirmation that commercial use is not permitted.
- [github.com/TencentARC/GFPGAN](https://github.com/tencentarc/gfpgan) — Apache-2.0 declaration.
- [GFPGAN issue #602 — functional_tensor](https://github.com/TencentARC/GFPGAN/issues/602) — primary evidence of the unmaintained/torchvision break.
- [Real-ESRGAN issue #859 / PR #858](https://github.com/xinntao/Real-ESRGAN/issues/859) — same break via basicsr; corroborates.
- [github.com/chaiNNer-org/spandrel README](https://github.com/chaiNNer-org/spandrel/blob/main/README.md) — fetched: arch list, MIT license, restricted-unpickling statement.
- [pypi.org/project/spandrel](https://pypi.org/project/spandrel/) — pip-installability.
- [huggingface.co/fal/AuraSR-v2](https://huggingface.co/fal/AuraSR-v2) — Apache-2.0, model.safetensors.
- [blog.fal.ai/aurasr-v2](https://blog.fal.ai/aurasr-v2/) — vendor note on v2's ESRGAN-style degradation training.
- [huggingface.co/Phips/4xNomosWebPhoto_RealPLKSR](https://huggingface.co/Phips/4xNomosWebPhoto_RealPLKSR/tree/main) — fetched: safetensors 29.6 MB, cc-by-4.0.
- [github.com/Phhofm/models](https://github.com/Phhofm/models) — author's full catalogue.
- [openmodeldb.info/models/4x-UltraSharp](https://openmodeldb.info/models/4x-UltraSharp) — CC BY-NC-SA 4.0.
- [huggingface.co/Kim2091/UltraSharpV2](https://huggingface.co/Kim2091/UltraSharpV2) — fetched: CC BY-NC-SA 4.0, DAT2 arch.
- [github.com/XPixelGroup/HAT](https://github.com/XPixelGroup/HAT) — fetched: Apache-2.0, HAT-S 9.6M/HAT 20.8M, .pth on Google Drive, tile mode.
- [github.com/zhengchen1999/DAT](https://github.com/zhengchen1999/DAT) — fetched: Apache-2.0, DAT-S/DAT/DAT-2/DAT-light.
- [github.com/megvii-research/NAFNet LICENSE](https://github.com/megvii-research/NAFNet/blob/main/LICENSE) — fetched: MIT, no NC clause.
- [github.com/XPixelGroup/DiffBIR](https://github.com/XPixelGroup/DiffBIR) — fetched: Apache-2.0, v1/v2/v2.1, tiled sampling, .pt/.pth weights.
- [github.com/kijai/ComfyUI-SUPIR](https://github.com/kijai/ComfyUI-SUPIR) — SUPIR non-commercial terms + VRAM figures + fp16 safetensors.
- [huggingface.co/stabilityai/stable-diffusion-x4-upscaler](https://huggingface.co/stabilityai/stable-diffusion-x4-upscaler) — OpenRAIL++-M, diffusers usage, attention slicing.
- [arxiv.org/abs/2506.05301 — SeedVR2](https://arxiv.org/abs/2506.05301) — primary paper, ICLR 2026, one-step VR.
- [huggingface.co/ByteDance-Seed/SeedVR2-3B](https://huggingface.co/ByteDance-Seed/SeedVR2-3B) — fetched: Apache-2.0.
- [github.com/numz/ComfyUI-SeedVR2_VideoUpscaler](https://github.com/numz/ComfyUI-SeedVR2_VideoUpscaler) — BlockSwap/GGUF low-VRAM figures (community, secondary).
- [github.com/cswry/OSEDiff](https://github.com/cswry/OSEDiff) — NeurIPS 2024 one-step SR.
- [arxiv.org/html/2412.09013v1 — InvSR](https://arxiv.org/html/2412.09013v1) — arbitrary-steps SR, OSEDiff speed comparison.
- [github.com/hongyuanyu/SPAN LICENSE](https://github.com/hongyuanyu/SPAN/blob/main/LICENSE/README.md) — Apache-2.0 (BasicSR lineage).
- [localaimaster.com AI image upscaling (2026)](https://localaimaster.com/blog/ai-image-upscaling-local) — secondary; VRAM/speed rules of thumb + tiling rationale.
- [msi.com SDXL GPU value blog](https://www.msi.com/blog/stable-diffusion-xl-best-value-rtx-graphics-card) — secondary; 3080-class relative timing.
