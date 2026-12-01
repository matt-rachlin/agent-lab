---
doc_id: vision-toolbox-survey-2026-07-15-relight-colorize-inpaint-aux
title: 'Relight, colorize, inpaint helpers, image-ops'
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

# Image-Op Utilities for 2026: Relight / Colorize / Inpaint-Aux / Harmonize / Score

Research date: 2026-07-15. Target: RTX 3080 Ti (12 GB, sm_86), torch 2.9.1+cu128, diffusers 0.39.0, transformers 5.13.1.
Gates assumed: ADR-074 (safetensors/GGUF only — pickle `.pt`/`.pth`/`.ckpt` REFUSED), `commercial_ok` pool gating, prefer pip/diffusers-native over native CUDA compiles.

## Headline

This layer splits cleanly into three buckets, and the split is **not** what the "still SOTA?" framing suggests:

1. **Small deterministic CNNs that aged well** (LaMa, MI-GAN, DDColor, PCT-Net). These are 2022–2023 papers and still the right tool, because their job is a *narrow regression*, not generation. Nobody has beaten LaMa/MI-GAN on cost-per-erase. Their problem is **packaging** (pickle `.pth`, Google Drive, no pip), not quality.
2. **Genuinely superseded 2023-era relics**: DeOldify, CLIP-interrogator, neural style transfer, ColorizeNet. Do not adopt.
3. **Diffusion-native ops where the license is the blocker, not the tech**: IC-Light (OpenRAIL-M weights), IC-Light v2 (non-commercial, hard stop).

The single biggest surprise for this registry: **the pickle gate bites hardest exactly where the models are cheapest.** LaMa, DDColor, MI-GAN, ShadowFormer, and every academic shadow repo ship pickle. Two have clean escape hatches (below); the rest are real blockers.

---

## 1. Relighting

**IC-Light v1 — adoptable, with a license asterisk.** Code is Apache-2.0, but the *weights* on `lllyasviel/ic-light` are declared **creativeml-openrail-m** — a use-restricted license, not permissive. OpenRAIL-M does permit commercial use (subject to behavioral restrictions in Attachment A), so it's not a `commercial_ok=false` hard stop the way v2 is, but it is **not** Apache/MIT and should be tagged as its own license class rather than lumped into the permissive pool. Three models, all safetensors (passes ADR-074): `iclight_sd15_fc` (text+foreground), `iclight_sd15_fcon` (offset-noise variant), `iclight_sd15_fbc` (text+foreground+background).

Diffusers integration is **partial, not native**: there is no `ICLightPipeline` in diffusers 0.39.0. IC-Light is a *patch* on SD1.5 — it widens the UNet input conv from 4 to 8 channels (4 noisy latents + 4 encoded foreground latents) and loads the offset weights, then reuses stock `AutoencoderKL` / `UNet2DConditionModel` / diffusers schedulers. The upstream `gradio_demo.py` does this surgery in ~20 lines. So: **diffusers-compatible, requires our own pipeline wrapper.** No native compile. That's a cheap adoption.

Upstream gotcha worth inheriting: IC-Light's own README warns that the bundled **BRIA RMBG 1.4 background remover is non-commercial** and says to swap in BiRefNet for commercial use. Our cutout layer should not reintroduce RMBG 1.4.

**IC-Light v2 — REJECT for the agent-selectable pool.** Flux-based, 16-channel VAE, native high-res, and it scored a rare 10/10/10/10 at ICLR 2025 — but it is released **non-commercial only**, with commercial licensing routed through fal.ai. Fails `commercial_ok`. Also Flux-sized, so it would evict a diffusion model from VRAM anyway.

**The others in the brief are dead ends for us.** SwitchLight (CVPR'24) is a Beeble commercial product — no open weights. DiLightNet and Relightful Harmonization released code but are research-grade with no packaging story and no license clarity I could verify. The 2025–2026 field has **diversified rather than produced an IC-Light successor**: DreamLight, LightSwitch (multi-view, material-guided), RelightVid (video), and physically-grounded hybrids (PI-Light, LightCrafter, PIXLRelight) that pair a PBR proxy with video diffusion. None is a drop-in single-image relighter that beats IC-Light on cost. **IC-Light v1 remains the pragmatic 2026 choice** — that's a real finding, not staleness.

**LBM (Latent Bridge Matching)** is the interesting new entrant: fast image-to-image translation that does relighting *and* harmonization, and it's already wired into libcom (below). Worth a spike.

## 2. Colorization

**DDColor (ICCV 2023) is still the reference model** and has no 2026 successor with comparable packaging. Variants: `piddnad/ddcolor_paper_tiny`, `ddcolor_paper`, `ddcolor_modelscope` (best general), `ddcolor_artistic`. Loads via `PyTorchModelHubMixin` from HF Hub — **not** transformers/diffusers-native, no pip package (conda + requirements.txt).

**ADR-074 blocker: DDColor ships `.pth` pickle.** The README's own distribution is PyTorch checkpoints. Two escape hatches, both real:
- **ONNX export is supported upstream** — exports cleanly and dodges the pickle gate entirely (and torch isn't needed at inference).
- **`qualcomm/DDColor`** exists on HF (Qualcomm AI Hub publishes ONNX/TFLite variants) — worth checking for a pre-converted artifact before doing our own export.

License is **unresolved** — not stated in the README, and I could not verify it from the model cards. Treat as a gate-blocker until confirmed. (Note the ModelScope lineage suggests Alibaba/DAMO provenance, which often means Apache-2.0, but I am not asserting that.)

**DeOldify — REJECT, 2019-era relic.** Superseded by DDColor on every axis; fastai dependency; pickle.
**ColorizeNet / MMGIC — no adoption case.** ColorizeNet is a ControlNet-on-SD15 novelty; if we want diffusion colorization we already have ControlNet infrastructure and don't need a separate model.
Live alternative if we want generative (not faithful) colorization: **`Lightricks/LTX-2.3-22b-IC-LoRA-Colorization`** — but 22B is offload-only on 12 GB. Not a utility-layer answer.

## 3. Non-diffusion inpainting (object removal) — still winning in 2026

The premise in the brief is **correct and still true**: for pure object removal against plausible background, the small CNNs beat diffusion inpainting, which "produces artifacts, hallucinates contents, alters background" (ObjectClear, 2025). Diffusion inpainters solve a *different* problem (fill with *new content per prompt*). The right architecture is **both, dispatched by intent**: LaMa/MI-GAN for erase, SDXL/Flux inpaint for replace.

**MI-GAN — the ADOPT-NOW pick, and it clears every gate.**
- License: **MIT** (verified on the repo) — fully `commercial_ok`.
- Size: **~27 MB** vs LaMa's ~200 MB (per IOPaint's model docs); one order of magnitude smaller/faster than SOTA at comparable FID (ICCV 2023 paper).
- Format: `.pt` upstream (pickle — blocked), **but an official ONNX export script exists and a pre-converted `MI-GAN-512-Places2` ONNX pipeline is published on HF.** ONNX = passes ADR-074, no torch dependency.
- At 27 MB it **co-resides with a diffusion model trivially**. This is the single best cost/benefit item in this whole survey.

**LaMa / big-lama — adopt as the quality tier.** Code Apache-2.0. Weights license is **not stated upstream** (the repo is silent; Yandex links rotted, now Google Drive) — an honest gap. `.ckpt`/`.pt` upstream (pickle → blocked), **but `michaelgold/big-lama` is a safetensors conversion, generator-weights-only, declared MIT.** Caveat: a third-party conversion's declared license is weak evidence for the upstream weights' actual terms — flag it, don't launder it. Fourier convolutions give LaMa its signature property: trained at 256×256, generalizes to ~2k resolution.
`simple-lama-inpainting` is the pip package (third-party, not official).

**MAT / ZITS — skip.** IOPaint recommends LaMa/MAT/MI-GAN, so MAT is credible, but it adds no capability over the LaMa+MI-GAN pair and carries the same packaging tax. ZITS/FcF/LDM/Manga: no case.

**2025–2026 SOTA, for awareness (not adoption):** the frontier moved to **object-*effect* removal** — deleting the object *and its shadow/reflection*, which LaMa cannot do because it only sees the mask. **ObjectClear** (object-effect attention), **Attentive Eraser** (AAAI 2025, tuning-free, self-attention redirection on a pretrained diffusion model — cheap for us since it needs no new weights), **OmniEraser**, and 2026 speed work (**FlashClear**, **OSOR** one-step). If our agent's erase tool produces "object gone, shadow remains," that is the known failure mode and Attentive Eraser is the cheapest fix — it rides our existing diffusion weights.

## 4. Outpainting

No dedicated utility model worth adopting. In 2026 outpainting is a **mask-construction + diffusion-inpaint** problem, not a separate model. `PowerPaint` (via IOPaint) explicitly covers text-guided edit / shape guidance / object removal / outpainting in one model and is the only thing here resembling a unified helper. Recommendation: build outpainting as a mask/canvas-expansion util over our existing inpaint pipeline; do not add a model.

## 5. Harmonization / compositing — the best packaged win

**`libcom` (BCMI) — ADOPT.** Apache-2.0, **on PyPI** (`pip install libcom`, v0.1.7), Python 3.10 + PyTorch ≥2.6. This is the rare case where the toolbox is *maintained and current*, not a 2023 snapshot — it now ships **LBM** and **FluxKontext** and **OSInsert** alongside the classics. Coverage:
- **Harmonization**: PCT-Net (local/pixel-wise color transform), LBM; CDTNet (global); PHDNet/PHDiffusion (painterly).
- **Shadow generation**: GPSDiffusion. **Reflection generation**: RGDiffusion.
- **Object placement assessment**: OPA/FOPA — *this is agent-relevant*: it scores whether a placement is plausible, which is a judgment our media_generator body currently cannot make.
- **Inharmonious region localization** (MadisNet), **harmony scoring**, blending/color transfer.

**PCT-Net** (CVPR 2023, rakutentech) is the standalone harmonizer if we don't want the toolbox: it runs on a *downsampled* image and emits color-transform params that are interpolated onto the full-res foreground — so it's **full-resolution harmonization at low VRAM**, and near-free to co-reside.

Caveats: libcom's model formats are almost certainly `.pth` (not stated) → per-model ADR-074 check required; there is a known CUDA error report against CDTNet; and its FluxKontext/LBM members are heavy, so adopt libcom **per-task, not wholesale**.

**Name collision to avoid:** "Harmonizer" is ambiguous. `ZHKKKe/Harmonizer` (ECCV 2022) is the white-box filter-argument image harmonizer; **`NVIDIA/harmonizer` is a completely different 2025 project** (temporally-consistent enhancement of renderings). Search conflates them. PCT-Net supersedes the ECCV'22 one anyway.

## 6. Shadow generation / removal

**Generation**: use libcom's **GPSDiffusion** — it's the only packaged option and it's the right task shape (shadow for an *inserted* object).

**Removal**: honest answer — **no clean adoption.** ShadowFormer (AAAI'23) and HomoFormer (CVPR'24) both publish code+weights, but I could **not verify a license on either**, and both are pickle-format academic repos with no pip package. That's two gate failures each. Recommended path: treat shadow removal as **object-effect removal** via Attentive Eraser / ObjectClear on our existing diffusion weights, rather than importing an unlicensed 2023 transformer. Survey/benchmark reference: `xw-hu/Unveiling-Deep-Shadows`.

## 7. Style transfer

**Neural style transfer (Gatys) — REJECT, relic.** Optimization-based, 2016.
**StyleID** — CVPR'24 training-free attention-injection; credible but no packaging.
**InstantStyle — ADOPT (zero new weights).** Tuning-free; it decomposes style from content and injects style features *only into style-specific blocks* to avoid content leakage. Crucially, **it's implemented on top of IP-Adapter and diffusers documents IP-Adapter+InstantStyle natively** — so this is a *config change on weights we likely already have*, not a new registry entry. InstantStyle-Plus adds content preservation. **IP-Adapter is the substrate; InstantStyle is the block-targeting recipe.** Best ROI in this section by far.

## 8. Image-to-prompt

**CLIP-interrogator — REJECT, 2023-era relic.** CLIP+BLIP prompt-guessing with a hardcoded modifier wordlist; it exists to reverse-engineer SD1.x prompts. In 2026 this is just **VLM captioning**, and we should use a VLM.
Current options: **Florence-2** (small, task-token-driven, transformers-native — best fit for a 12 GB box sharing VRAM), **JoyCaption** (CLIP encoder + adapter + Llama 3.1 8B — heavy, ~8B, swap-only, but purpose-built for booru/SD-style captions), **Qwen3-VL**, moondream2 (tiny). Given we run transformers 5.13.1, **Florence-2 co-resides; JoyCaption swaps.** Note: our stack likely already has a VLM — prefer reusing it over adding an interrogator.

## 9. Aesthetic / quality scoring beyond HPSv2 / ImageReward / PickScore / Aesthetic-v2.5

Our four existing scorers are **all the same axis** in disguise: Aesthetic-v2.5 is prompt-agnostic (linear head on CLIP vision); PickScore and HPSv2 are CLIP-based human-preference models; ImageReward is BLIP-based. They all inherit CLIP/BLIP's compositional blindness.

**VQAScore is the genuinely orthogonal addition — ADOPT (small variant).** It scores alignment generatively: P(VQA model answers "Yes" to *"Does this figure show {text}?"*). Verified claims: **2–3× more effective than PickScore/HPSv2/ImageReward** at improving human-alignment rankings for DALL·E 3 and SD, *especially on compositional prompts requiring visio-linguistic reasoning*; **Google's Imagen 3 report names it the strongest replacement for CLIPScore**. Package: `pip install t2v-metrics` (PyPI), `import t2v_metrics`. License **Apache-2.0** (`zhiqiulin/clip-flant5-xxl`, finetuned from `google/flan-t5-xxl`).

**VRAM reality**: `clip-flant5-xxl` is **11B, ~19 GB in fp32 — does NOT fit**, and upstream recommends 40 GB GPUs for it. Upstream explicitly directs limited-VRAM users to **`clip-flant5-xl`** (~3B) or `llava-v1.5-7b`. So: **adopt `clip-flant5-xl`, swap-only, not co-resident**; xxl is out of reach even bf16 (~22 GB) unless offloaded.

Known limitation to record: reward models including PickScore/HPSv2/ImageReward **assign unreasonably low scores to complex images paired with simple prompts** — a real bias in our current scoreboard.
Also worth noting: **Q-Align** is the IQA-specific evaluator in this space (LMM trained on discrete quality levels); less verified here.

---

## Adoption verdict

| Item | Verdict | Blocker |
|---|---|---|
| MI-GAN (ONNX) | **ADOPT NOW** | none — MIT + ONNX + 27 MB |
| libcom / PCT-Net | **ADOPT NOW** | Apache-2.0 + PyPI; per-model format check |
| InstantStyle (on IP-Adapter) | **ADOPT NOW** | none — diffusers-native, no new weights |
| big-lama (safetensors) | **ADOPT** | upstream weight license unstated |
| VQAScore `clip-flant5-xl` | **ADOPT** | swap-only |
| IC-Light v1 | **ADOPT (tagged)** | OpenRAIL-M weights; needs pipeline wrapper |
| DDColor | **CONDITIONAL** | license unknown + pickle (ONNX escape) |
| Florence-2 (i2p) | **ADOPT if no VLM already** | — |
| Attentive Eraser / ObjectClear | **SPIKE** | fixes shadow-remains failure, no new weights |
| IC-Light v2 | **REJECT** | non-commercial |
| ShadowFormer / HomoFormer | **REJECT** | no license + pickle |
| DeOldify, CLIP-interrogator, Gatys NST, ColorizeNet | **REJECT** | superseded relics |

---

## Sources

- [lllyasviel/IC-Light (GitHub)](https://github.com/lllyasviel/IC-Light) — upstream. Code Apache-2.0; safetensors model list; RMBG-1.4 non-commercial warning.
- [lllyasviel/ic-light (HF)](https://huggingface.co/lllyasviel/ic-light) — authoritative for the *weights* license: creativeml-openrail-m.
- [IC-Light Discussion #98 — V2](https://github.com/lllyasviel/IC-Light/discussions/98) — upstream v2 thread.
- [fal.ai ICLight V2](https://fal.ai/models/fal-ai/iclight-v2) / [Apatero IC-Light V2 guide](https://apatero.com/blog/ic-light-v2-flux-complete-relighting-guide-2025) — secondary, corroborate v2 non-commercial + fal commercial licensing + ICLR 2025 10/10/10/10.
- [IC-Light gradio_demo.py](https://github.com/lllyasviel/IC-Light/blob/main/gradio_demo.py) — primary evidence for the 8-channel UNet conv surgery / diffusers component reuse.
- [houyuanchen111/Awesome-Relight](https://github.com/houyuanchen111/Awesome-Relight) — curated 2025-26 relighting list; basis for the "diversified, no v1 successor" claim.
- [piddnad/DDColor](https://github.com/piddnad/DDColor) + [README](https://github.com/piddnad/DDColor/blob/master/README.md) — ICCV'23 upstream; .pth format, ONNX export, PyTorchModelHubMixin, no license stated.
- [qualcomm/DDColor (HF)](https://huggingface.co/qualcomm/DDColor) — possible pre-converted non-pickle artifact.
- [advimman/lama](https://github.com/advimman/lama) — upstream; Apache-2.0 code, weights license silent, FFC/2k generalization.
- [michaelgold/big-lama (HF)](https://huggingface.co/michaelgold/big-lama) — safetensors conversion, MIT declared, generator-only.
- [Picsart-AI-Research/MI-GAN](https://github.com/Picsart-AI-Research/MI-GAN) — authoritative: MIT license, ONNX export + pre-converted HF ONNX.
- [IOPaint Models](https://www.iopaint.com/models) — practitioner reference: LaMa/MAT/MI-GAN recommended; MI-GAN 27 MB vs LaMa 200 MB; PowerPaint outpainting.
- [ObjectClear (OpenReview, 2025)](https://openreview.net/forum?id=ZVECa939aG) — primary for the diffusion-inpainting failure modes + object-effect framing.
- [Attentive Eraser (AAAI 2025)](https://arxiv.org/html/2412.12974) — tuning-free removal on pretrained diffusion.
- [bcmi/libcom](https://github.com/bcmi/libcom) + [PyPI](https://pypi.org/project/libcom/) + [docs](https://libcom.readthedocs.io/en/latest/image_harmonization.html) — Apache-2.0, pip, model roster incl. LBM/GPSDiffusion/FluxKontext/OPA.
- [rakutentech/PCT-Net-Image-Harmonization](https://github.com/rakutentech/PCT-Net-Image-Harmonization) + [CVPR 2023 paper](https://openaccess.thecvf.com/content/CVPR2023/papers/Guerreiro_PCT-Net_Full_Resolution_Image_Harmonization_Using_Pixel-Wise_Color_Transformations_CVPR_2023_paper.pdf) — downsampled-params/full-res mechanism.
- [NVIDIA/harmonizer](https://github.com/NVIDIA/harmonizer) — evidence of the name collision (rendering enhancement, not compositing).
- [instantX-research/InstantStyle](https://github.com/instantX-research/InstantStyle) + [diffusers IP-Adapter docs](https://huggingface.co/docs/diffusers/using-diffusers/ip_adapter) — style-block injection; native diffusers support.
- [linzhiqiu/t2v_metrics](https://github.com/linzhiqiu/t2v_metrics) + [PyPI t2v-metrics](https://pypi.org/project/t2v-metrics/) + [VQAScore page](https://linzhiqiu.github.io/papers/vqascore/) — 2-3× claim, Imagen3 endorsement, 40GB/xl guidance.
- [zhiqiulin/clip-flant5-xxl (HF)](https://huggingface.co/zhiqiulin/clip-flant5-xxl) / [google/flan-t5-xxl](https://huggingface.co/google/flan-t5-xxl) — Apache-2.0, 11B.
- [Enhancing Reward Models (arXiv 2507.19002)](https://arxiv.org/html/2507.19002v1) — reward-model bias on complex-image/simple-prompt.
- [xw-hu/Unveiling-Deep-Shadows](https://github.com/xw-hu/Unveiling-Deep-Shadows) — shadow survey/benchmark.
- [HomoFormer (CVPR 2024)](https://openaccess.thecvf.com/content/CVPR2024/papers/Xiao_HomoFormer_Homogenized_Transformer_for_Image_Shadow_Removal_CVPR_2024_paper.pdf) / [ShadowFormer](https://github.com/GuoLanqing/ShadowFormer) — code+weights exist; licenses unverified.
- [DEVAIEXP/image-interrogator](https://github.com/DEVAIEXP/image-interrogator) + [SD.Next Caption wiki](https://github.com/vladmandic/sdnext/wiki/Caption) — practitioner evidence that i2p has moved to VLMs.

## Confidence + gaps

**High confidence** (primary source, verified): MI-GAN MIT + ONNX; libcom Apache-2.0 + PyPI + roster; IC-Light v1 code Apache-2.0 vs weights OpenRAIL-M (the *split* is the key fact); IC-Light has no native diffusers pipeline; VQAScore Apache-2.0 + xxl doesn't fit 12 GB; LaMa code Apache-2.0.

**Medium**: IC-Light v2 non-commercial — consistent across several *secondary* sources (fal.ai, guides) and the upstream discussion thread, but I did not read a LICENSE file for v2 weights; treat as reject-pending-verification rather than proven. MI-GAN 27 MB / LaMa 200 MB come from IOPaint's docs, not upstream measurement.

**Unverified / real gaps**:
- **DDColor's license** — genuinely not stated anywhere I could reach. Blocks adoption on its own, independent of pickle. Needs a LICENSE-file check or maintainer issue.
- **big-lama weights' true license** — upstream silent; the MIT on `michaelgold/big-lama` is a *converter's* declaration and may not bind. Don't treat as settled.
- **libcom per-model formats** — not documented; assumed `.pth`. Each member needs its own ADR-074 check before registry entry.
- **ShadowFormer/HomoFormer licenses** — unresolved; I recommend rejecting rather than resolving, since the object-effect-removal path is better anyway.
- **IC-Light model file sizes** — I did not verify byte sizes; my ~1.7 GB expectation for the SD15 variants is an inference from SD1.5 UNet size, not a measurement.
- **Q-Align** — surfaced but not properly evaluated; if we want IQA (not preference/alignment), it deserves its own pass.
- I did not attempt to verify whether our stack already has IP-Adapter weights, which determines whether InstantStyle is zero-cost or one-download.
