---
doc_id: vision-toolbox-survey-2026-07-15-segmentation
title: 'Segmentation (SAM 2.1, BiRefNet, ControlNet-seg palettes)'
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

# Segmentation for agent-lab — 2026 landscape survey

**Date:** 2026-07-15 · **Target HW:** 1× RTX 3080 Ti (12 GB, sm_86, bf16 yes / FP8 no), 64 GB RAM
**Gates assumed:** ADR-074 registry refuses pickle (`.pt`/`.pth`/`.bin`); `commercial_ok` gates agent-selectable pools; prefer transformers/diffusers-native over native-CUDA repos.

---

## 1. Headline conclusions

1. **SAM 2.1 is the adopt-now promptable backbone, not SAM 3.** SAM 2.1 is **Apache-2.0**, ungated, safetensors, and transformers-native (`Sam2Model`). SAM 3 (shipped 2025-11-19) is technically better — it adds *text/concept* prompts — but it is **gated** (contact-info agreement) and ships under a **custom "SAM License"**, not OSI-approved. That is a `commercial_ok` question for legal, not an engineering one.
2. **The two canonical ControlNet-seg preprocessors are pickle-only — a real ADR-074 blocker.** `openmmlab/upernet-convnext-small` (the model in HF's own ControlNet-seg example) ships **only `pytorch_model.bin`**, and `shi-labs/oneformer_ade20k_swin_large` ships **only `.pth` + `.bin`**. Neither has safetensors. Workarounds in §4.
3. **The two obvious safetensors ADE20K models fail the license gate.** SegFormer is **non-commercial** (NVIDIA Source Code License); Mask2Former's *weights* are **CC-BY-NC 4.0** even though its *code* is MIT. This is the trap: "code MIT" ≠ "weights commercial".
4. **The clean ControlNet-seg answer is `smp-hub/upernet-convnext-tiny/-base`** — ADE20K 150-class, **MIT**, safetensors, pip-installable via `segmentation_models_pytorch`. It threads all three gates at once.
5. **FastSAM/MobileSAM via ultralytics are a double blocker**: AGPL-3.0 code *and* pickle `.pt` weights. Use **SlimSAM** or **SAM 2.1-tiny** instead for the "small" slot.

---

## 2. Promptable segmentation (point/box/mask) — the agent's eyes

| Model | HF repo | Size | License | Format | Integration |
|---|---|---|---|---|---|
| SAM 2.1 large | `facebook/sam2.1-hiera-large` | 224 M / 898 MB fp32 | **Apache-2.0** | safetensors | `Sam2Model` (native) |
| SAM 2.1 tiny | `facebook/sam2.1-hiera-tiny` | **39 M** | **Apache-2.0** | safetensors | `Sam2Model` (native) |
| SAM 3 | `facebook/sam3` | 0.9 B, F32 | **SAM License** (custom) | safetensors | `Sam3Model` (native) |
| SAM 3.1 | `facebook/sam3.1` | n/s | other, **gated** | ckpt only | **no transformers integration** |
| SAM-HQ base | `syscv-community/sam-hq-vit-base` | 380 MB | **Apache-2.0** | safetensors | `SamHQModel` (native) |
| SlimSAM-77 | `Zigeng/SlimSAM-uniform-77` / `nielsr/slimsam-77-uniform` | 77 % pruned SAM | Apache-2.0 | safetensors | `SamModel` drop-in |
| FastSAM / MobileSAM | ultralytics | small | **AGPL-3.0** | **`.pt` pickle** | ultralytics repo |

**SAM 2.1 variants:** small/base-plus/large = 46 M / 80.8 M / 224.4 M params; tiny = 38.9 M. All Apache-2.0, all ungated.

**SAM 3 detail (verified from the transformers docs):** performs *Promptable Concept Segmentation* — text ("yellow school bus"), boxes, or image exemplars, returning instance masks + `semantic_seg` + `presence_logits` for **every** matching instance. Native resolution is **1008 px** (custom resolutions degrade accuracy — `config.image_size=560` is supported but lossy). Prompt labels: `1` positive, `0` negative, `-10` padding. It exposes `get_vision_features()` / `get_text_features()` so you can **pre-compute the image embedding once and sweep many text prompts cheaply** — exactly the pattern a media-generator agent wants. Requires Python ≥3.12, PyTorch ≥2.7, CUDA ≥12.6 (we satisfy all three); **pip-installable, no native CUDA compile**.

**SAM 3 gotcha:** the HF-format safetensors from `facebook/sam3` have **different key names** and are **incompatible with `build_sam3_video_model()`** from the official `sam3` package. Pick one lane — transformers *or* the Meta repo — don't mix.

**SAM-HQ** is the cheapest upgrade for mask *quality* on thin structures (hair, wires) — matters directly for our cutout/rembg replacement. Apache-2.0, transformers-native, 380 MB. It is a strictly better default than the original SAM ViT-B.

---

## 3. Semantic / panoptic / instance — and the ControlNet label-space problem

Our ControlNet-Union `segment`/`seg` control type expects an **ADE20K 150-class colour-palette image**, not a binary mask. The palette convention is load-bearing: `lllyasviel/sd-controlnet-seg` was trained on **164K ADE20K segmentation-image/caption pairs**, and HF's own reference recipe is `AutoImageProcessor` + `UperNetForSemanticSegmentation` on `openmmlab/upernet-convnext-small`, then map each class id through the ADE20K palette. Feeding SAM masks into a seg-ControlNet **will not work** — SAM is class-agnostic and produces no palette.

| Model | License | Format | Verdict |
|---|---|---|---|
| `openmmlab/upernet-convnext-small` | MIT | **`pytorch_model.bin` only (328 MB)** | **pickle blocker** |
| `shi-labs/oneformer_ade20k_swin_large` | MIT (card) | **`.pth` 950 MB + `.bin` 880 MB, no safetensors** | **pickle blocker** |
| `nvidia/segformer-b0-finetuned-ade-512-512` | NVIDIA SCL | safetensors, 3.75 M | **non-commercial — fails gate** |
| `facebook/mask2former-swin-large-ade-semantic` | "other" → **CC-BY-NC 4.0 weights** | safetensors, 0.2 B | **non-commercial — fails gate** |
| **`smp-hub/upernet-convnext-tiny` / `-base`** | **MIT** | **safetensors** | **ADOPT** |

**The SegFormer license, verbatim:** *"The Work and any derivative works thereof only may be used or intended for use non-commercially. Notwithstanding the foregoing, NVIDIA and its affiliates may use the Work and any derivative works commercially."* Research/eval only for us.

**Mask2Former:** `LICENSE` in the repo is genuinely MIT (Meta, 2022) — but **MODEL_ZOO.md states all downloadable models are CC-BY-NC 4.0**. The HF card's `license: other` is that. Registerable for research pools only; must not enter the `commercial_ok` agent-selectable pool.

**OneFormer** is the strongest universal model (SOTA ADE20K panoptic 51.5 PQ, instance 37.8 AP; COCO panoptic 58.0 PQ) and is MIT-carded + transformers-native (`OneFormerForUniversalSegmentation`), so it is the one where converting past the pickle gate is clearly worth it.

### 4. Getting past the pickle gate (recommended)

For MIT-licensed pickle-only weights (UperNet, OneFormer), the license **permits re-serialization**. One-time, offline, in a throwaway container:

```python
m = UperNetForSemanticSegmentation.from_pretrained("openmmlab/upernet-convnext-small")
m.save_pretrained("/weights/upernet-convnext-small-ade", safe_serialization=True)
```

Then register *our* safetensors artifact with a provenance note (source repo + revision + conversion date). This satisfies ADR-074 in substance — the pickle is never loaded by prod, only by a sandboxed one-shot conversion. **Note the residual risk honestly:** the conversion step itself unpickles untrusted data, so it must run containerized with no network and no host mounts. Prefer `smp-hub/upernet-convnext-*` where it suffices, since it needs no conversion at all.

---

## 5. Open-vocabulary segmentation (text → mask)

- **Grounded-SAM** = `IDEA-Research/grounding-dino-base` (**Apache-2.0**, safetensors, **933 MB**, `GroundingDinoForObjectDetection`, transformers-native; 52.5 AP COCO zero-shot) → boxes → SAM 2.1 → masks. `grounding-dino-tiny` also exists for the cheap slot. Both pip-only, no native compile. **This is the adopt-now open-vocab path**: two Apache-2.0 safetensors models, both transformers-native, and it gives the agent *detect + measure + segment* in one chain.
- **SAM 3** does this in a single model with better accuracy (claimed ~2× existing systems on PCS; 75–80 % of human performance on SA-Co, 270 K concepts) — but license + gating.
- **EVF-SAM** (referring-expression segmentation, RefCOCO/+/g SOTA with fewer params) — Apache-2.0, safetensors on HF (`YxZhang/evf-sam2`), custom repo (`hustvl/EVF-SAM`), not transformers-native. Good fallback if Grounding-DINO's box-then-mask chain is too coarse for referring phrases ("the left mug").
- **SEEM** — no evidence of 2025-26 maintenance found; treat as superseded by SAM 3 / Grounded-SAM. Do not adopt.

## 6. Video segmentation / tracking

- **SAM 2.1 video** (`Sam2VideoModel`) — Apache-2.0, memory-based, single-click recovery. Default.
- **SAM 3 tracker** — `Sam3TrackerVideoModel` / `Sam3TrackerVideoProcessor`; described as an updated SAM2 with the **same API — a drop-in replacement for SAM2 workflows**. SAM 3.1 (2026-03-27) adds *Object Multiplex*: shared-memory joint multi-object tracking, **~7× faster at 128 objects on one H100**, VOS improved on 6/7 benchmarks — but **checkpoints only, no transformers integration**.
- **DEVA** (ICCV'23) — decoupled image-seg + bidirectional propagation. Superseded for our use: a decoupled SAM+tracker needs several clicks to re-acquire an object where SAM 2's memory needs one. **EfficientTAM outperforms DEVA** while being comparable to SAM 2 at ~2× lower FPS. Skip DEVA.

## 7. ONNX

`samexporter` (pip) exports SAM, MobileSAM, **SAM 2/2.1 and SAM 3** to ONNX as encoder/decoder pairs, with dynamic quantization (`--quantize-out`, QUInt8). Pre-exported: `vietanhdev/segment-anything-2-onnx-models`. The encoder-once/decoder-per-prompt split is the right shape for interactive agent use. **Not needed for adopt-now** — bf16 torch on Ampere is fine — but it's the escape hatch if we ever need SAM off-GPU while diffusion holds VRAM.

---

## 8. VRAM / co-residence

SDXL fp16 in use ≈ 7–8 GB of our 12 GB, leaving ~3.5–4 GB.

- **SAM 2.1 tiny/small (39–46 M)**: bf16 weights <0.1 GB, ~0.5–1 GB runtime. **Co-resides trivially.**
- **SAM 2.1 large (224 M)**: bf16 ≈ 0.45 GB weights, ~1.5–2 GB runtime @1024 px. **Co-resides.**
- **SAM-HQ base (380 MB fp32)**: ~0.2 GB bf16. **Co-resides.**
- **Grounding-DINO base (933 MB fp32)**: ~0.47 GB bf16, ~1.5 GB runtime. **Co-resides**; chain with SAM 2.1-large ≈ 3–3.5 GB total — fits the SDXL headroom, but it's the tightest co-resident config I'd trust.
- **SAM 3 (0.9 B)**: ~1.8 GB bf16 weights, and it runs at **1008 px**, so activations are non-trivial — budget ~3–4 GB. **Swap, don't co-reside**, unless dropping to `image_size=560` (accuracy cost).
- **UperNet-ConvNeXt-T (ADE20K)**: ~0.25 GB. **Co-resides trivially.**

**Architectural point:** ControlNet preprocessing is *sequential by nature* — produce the control image, free the model, then load diffusion. Co-residence is only required for the **agent-eyes** case (segment/detect/measure *while* generating). For that case, standardize on SAM 2.1-large + Grounding-DINO-base in bf16 and keep SAM 3 as a swap-in.

---

## Sources

- [SAM 3 GitHub (facebookresearch/sam3)](https://github.com/facebookresearch/sam3) — primary; license, prereqs, SAM 3.1 Object Multiplex (03/27/2026).
- [transformers SAM3 model doc](https://huggingface.co/docs/transformers/model_doc/sam3) — primary; API, 1008 px, prompt labels, embedding reuse, `semantic_seg`.
- [facebook/sam3](https://huggingface.co/facebook/sam3) — primary; gated, 0.9 B, safetensors, `license: other`.
- [facebook/sam3.1](https://huggingface.co/facebook/sam3.1) — primary; gated, **no transformers integration**, Object Multiplex 7×.
- [Meta AI SAM 3 / 3.1 blog](https://ai.meta.com/blog/segment-anything-model-3/) — primary vendor.
- [Meta AI SAM 2 blog](https://ai.meta.com/blog/segment-anything-2/) — primary; Apache-2.0 code+weights, BSD-3 eval, SA-V CC-BY-4.0.
- [facebook/sam2.1-hiera-large](https://huggingface.co/facebook/sam2.1-hiera-large) / [tiny](https://huggingface.co/facebook/sam2.1-hiera-tiny) — primary; Apache-2.0, safetensors 898 MB / 39 M params, ungated.
- [syscv-community/sam-hq-vit-base](https://huggingface.co/syscv-community/sam-hq-vit-base) + [transformers SAM-HQ doc](https://huggingface.co/docs/transformers/model_doc/sam_hq) — primary; Apache-2.0, 380 MB, `SamHQModel`.
- [Zigeng/SlimSAM-uniform-77](https://huggingface.co/Zigeng/SlimSAM-uniform-77) / [SlimSAM GitHub](https://github.com/czg1225/SlimSAM) — primary; NeurIPS'24, `SamModel` drop-in.
- [NVlabs/SegFormer LICENSE](https://github.com/NVlabs/SegFormer/blob/master/LICENSE) — primary; **non-commercial** clause quoted.
- [Mask2Former MODEL_ZOO.md](https://github.com/facebookresearch/Mask2Former/blob/main/MODEL_ZOO.md) — primary; **CC-BY-NC 4.0 weights**. Conflicts with [Mask2Former LICENSE (MIT)](https://github.com/facebookresearch/Mask2Former/blob/main/LICENSE) — MODEL_ZOO weighted higher for *weights*.
- [openmmlab/upernet-convnext-small tree](https://huggingface.co/openmmlab/upernet-convnext-small/tree/main) — primary; **bin-only, no safetensors**.
- [shi-labs/oneformer_ade20k_swin_large tree](https://huggingface.co/shi-labs/oneformer_ade20k_swin_large/tree/main) — primary; **.pth + .bin only**.
- [smp-hub/upernet-convnext-tiny](https://huggingface.co/smp-hub/upernet-convnext-tiny) — primary; MIT, ADE20K-150, safetensors, smp-loadable.
- [lllyasviel/sd-controlnet-seg](https://huggingface.co/lllyasviel/sd-controlnet-seg) — primary; ADE20K 164K pairs, UperNet+palette recipe.
- [IDEA-Research/grounding-dino-base](https://huggingface.co/IDEA-Research/grounding-dino-base) — primary; Apache-2.0, 933 MB safetensors, 52.5 AP COCO ZS.
- [hustvl/EVF-SAM](https://github.com/hustvl/EVF-SAM) + [YxZhang/evf-sam2](https://huggingface.co/YxZhang/evf-sam2) — primary; Apache-2.0, safetensors.
- [Tracking-Anything-with-DEVA](https://github.com/hkchengrex/Tracking-Anything-with-DEVA) + [EfficientTAM](https://arxiv.org/html/2411.18933v1) — primary; DEVA superseded.
- [samexporter](https://github.com/vietanhdev/samexporter) + [vietanhdev/segment-anything-2-onnx-models](https://huggingface.co/vietanhdev/segment-anything-2-onnx-models) — ONNX export incl. SAM 2/3, quantization.
- [Ultralytics AGPL-3.0 LICENSE](https://github.com/ultralytics/ultralytics/blob/main/LICENSE) — FastSAM/MobileSAM delivery path is AGPL + `.pt`.

## Confidence + gaps

- **High:** SAM 2.1 Apache-2.0/safetensors/ungated; SegFormer non-commercial; Mask2Former weights CC-BY-NC; UperNet + OneFormer pickle-only; Grounding-DINO Apache-2.0; SAM 3 gated + custom license + transformers-native.
- **Medium:** SAM 3 VRAM at 1008 px is **estimated from param count, not measured** — needs a real load test. SlimSAM's HF card license not fetched directly (repo is Apache-2.0). `smp-hub/upernet-convnext-tiny` exact file size unverified; its ADE20K-150 provenance is card-stated, not independently benchmarked — **verify mIoU before trusting it as the ControlNet-seg source**.
- **Conflict:** Mask2Former MIT (code) vs CC-BY-NC (weights) — I weight MODEL_ZOO higher for the weights question, which is the one our gate asks.
- **Unverified:** whether transformers **5.13.1** (our pin) exposes `Sam3Model` — docs render under v5.0.0 and v5.14.0 URLs, and there is an open HF discussion "Cannot import Sam3Processor, Sam3Model from transformers", so **check the import before planning around SAM 3**. FastSAM model-weight license (Apache-2.0 per Ultralytics docs) vs the AGPL delivery code is muddy; moot given the pickle gate.
