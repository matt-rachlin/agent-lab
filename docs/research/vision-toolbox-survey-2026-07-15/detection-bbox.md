---
doc_id: vision-toolbox-survey-2026-07-15-detection-bbox
title: 'Detection + open-vocab grounding (the honest counting instrument)'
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

# Object Detection / Grounding for agent-lab — 2026-07-15

Scope: bbox detection as (a) a ControlNet-adjacent perception primitive, (b) the agent's
*eyes* for spatial reasoning + honest counting. Hardware frame: 1× RTX 3080 Ti (12 GB,
sm_86, bf16 yes / FP8 no), torch 2.9.1+cu128, transformers 5.13.1, diffusers 0.39.0.
Adoption axes: license (gated on `commercial_ok`), safetensors-only (ADR-074 refuses
pickle), pip/transformers-native over native-CUDA-compile repos.

## Bottom line

Adopt **two** models, not one. They answer different questions and both are Apache-2.0 +
safetensors + transformers-native:

1. **`IDEA-Research/grounding-dino-tiny` (or `-base`)** — open-vocabulary, text-prompted.
   This is the agent's eyes: "find the red mug", arbitrary nouns, no retraining.
2. **`ustc-community/dfine-small-coco` (or `-medium`)** — closed-set COCO-80, ~10M params,
   near-free to run. This is the honest **counting instrument** and the fast path.

Deliberately **reject** the entire Ultralytics YOLO line on license grounds, and reject
Grounding DINO 1.5/1.6 because the weights don't exist publicly.

## The license map (this is the deciding axis)

| Family | License | Verdict |
|---|---|---|
| Grounding DINO (1.0, IDEA-Research) | **Apache-2.0** | ADOPT |
| MM Grounding DINO (openmmlab-community) | Apache-2.0 (mmdet lineage) | Adopt-adjacent, better LVIS |
| OWL-ViT / **OWLv2** (google) | **Apache-2.0** | Adopt-adjacent |
| **D-FINE** (ustc-community ports) | **Apache-2.0** | ADOPT |
| **RT-DETR / RT-DETRv2** | **Apache-2.0** | Viable, transformers-native |
| **DEIM / DEIMv2** (repo + weights) | **Apache-2.0** | Viable — *but see DINOv3 trap* |
| **RF-DETR** Nano/Small/Medium/Large | **Apache-2.0** | Viable — *but see pickle trap* |
| RF-DETR **XL / 2XL** (`rfdetr_plus`) | **PML 1.0** (custom) | Gate off `commercial_ok` |
| **Ultralytics** YOLOv8 / YOLO11 / **YOLO26** | **AGPL-3.0** | **REJECT** |
| YOLOv10, YOLOv12 | **AGPL-3.0** | **REJECT** |
| YOLOv9 | GPL-3.0 | Reject (copyleft) |
| **YOLO-World** (Tencent AILab) | **GPL-3.0** | Reject (copyleft, despite "open-vocab") |
| Grounding DINO **1.5 / 1.6 Pro/Edge** | code Apache-2.0, **weights proprietary/API-only** | **BLOCKER** |
| SAM 3 (Meta, 2025-11-20) | custom **SAM 3 License** | Case-by-case |

### Three traps worth naming explicitly

**1. The Ultralytics AGPL trap.** AGPL-3.0 is not "GPL but for servers you can ignore." If
media_generator is ever reachable over a network, AGPL §13 obliges publishing the
*complete corresponding source of the entire derivative work* — Ultralytics' own guidance
reads this to include the larger application and, where applicable, **model weights**. The
escape is a paid Enterprise License. Note YOLO26 (Sept 2025 preview, Jan 2026 release; NMS-free,
DFL-removed, MuSGD optimizer) is *also* AGPL — newness doesn't fix the license. Given
D-FINE/DEIMv2/RF-DETR match or beat YOLO at Apache-2.0, there is **no technical reason to
take the AGPL risk**. Gate the whole `ultralytics` pip package out at the registry level.

**2. The "Apache repo, non-Apache weights" trap — Grounding DINO 1.5/1.6.** Search results
will confidently tell you "Grounding DINO 1.5 is released under Apache 2.0." That statement
is in the README of the **API client repo**. The README requires an `API_TOKEN`, and sells
additional API calls. The *weights are never distributed*. 1.6 Pro's headline numbers
(55.4 COCO / 57.7 LVIS-minival zero-shot AP) are **unreachable locally at any price**. Same
story for DINO-X. Treat every "1.5/1.6/X" number as vendor API marketing, not a local option.

**3. The backbone-license trap — DEIMv2.** DEIMv2's repo and weights are Apache-2.0, and its
numbers are the best per-param in the field. But the **S/M/L/X variants use DINOv3-pretrained
/ distilled backbones**, and Meta shipped DINOv3 under a *custom DINOv3 License* (not Apache
like DINOv2) — commercial use permitted but redistribution must carry the license, and access
requires an approval/DOB gate. The DEIMv2 repo itself tells you to review DINOv3's terms. So:
**DEIMv2 Nano/Pico/Femto/Atto (HGNetv2 backbones) are clean Apache**; **S/M/L/X are
license-contaminated** and must not land in a `commercial_ok` pool without legal review.
RF-DETR is safe here by contrast — it builds on **DINOv2** (Apache-2.0).

## Format gate (ADR-074: safetensors/GGUF only, pickle REFUSED)

- **Clean (safetensors)**: Grounding DINO (`IDEA-Research/*`), MM Grounding DINO
  (`openmmlab-community/*`), OWLv2 (`google/owlv2-*`), D-FINE (`ustc-community/*`, e.g.
  `dfine-small-coco` at 41.5 MB), RT-DETRv2, DEIMv2 HF ports.
- **PICKLE BLOCKER — RF-DETR.** The `rfdetr` package's whole checkpoint lifecycle is `.pth`:
  pretrained weights auto-download as `rf-detr-base.pth` into `~/.roboflow/models`,
  training emits `checkpoint_best_ema.pth`, and `RFDETR.from_checkpoint()` eats `.pth`.
  There is no transformers integration. RF-DETR is **refused by our registry as-is** —
  adopting it means an ONNX-export path or a conversion step, i.e. real work. Given D-FINE
  is transformers-native and Apache, RF-DETR is not worth it *unless* we need >56 AP.

## Transformers-native vs custom repo

Native (`pip install transformers`, no CUDA compile — this is the whole ballgame for us):
- `AutoModelForZeroShotObjectDetection` — Grounding DINO, MM Grounding DINO, OWL-ViT, OWLv2.
  Text-prompted. Post-process via `processor.post_process_grounded_object_detection(...)`.
- `AutoModelForObjectDetection` — DETR, D-FINE (`Deimv2`/`DFine...ForObjectDetection`),
  RT-DETR, RT-DETRv2, DEIMv2. Closed-set, `post_process_object_detection(...)`.

**Version caveat, verify locally**: DEIMv2 landed in **transformers v5.7.0**; we run
**5.13.1**, so DEIMv2 *should* be present — but the doc pages render against v5.14.0 and the
example checkpoints are community ports (`harshaljanjani/DEIMv2_HGNetv2_N_COCO_Transformers`,
`Intellindust/DEIMv2_HGNetv2_N_COCO`), not first-party. Confirm import before registering.
D-FINE is older/steadier (present by v5.10.2) — prefer it for the first landing.

Custom repo (avoid): YOLO-World (mmyolo/mmdet stack), RF-DETR (`rfdetr` pip pkg — pip-installable
but pickle), original GroundingDINO repo (needs a `_C` CUDA extension compile — **use the HF
port instead, it has no such requirement**).

## VRAM + latency on a 12 GB 3080 Ti

Honest caveat: I found **no measured 3080-Ti-class benchmarks** for these at 1024px. Published
figures are on other silicon; the numbers below marked *(est.)* are param-derived and must be
measured before any claim lands in a finding.

- Published anchors: Grounding DINO-Tiny at 800×1333 = **112 ms on an A100-80GB, FP16**
  (NVIDIA TAO). DEIMv2 latencies (Atto 1.10 ms → X 13.75 ms) and RF-DETR's (Nano 2.3 ms →
  2XL 17.2 ms) are vendor-reported on unstated/T4-class GPUs with TensorRT — **not
  comparable to our eager-PyTorch path**. Expect eager torch on a 3080 Ti to be several×
  slower than these.
- **D-FINE-S** (~10M params, 41.5 MB): *(est.)* <0.5 GB total at 1024px. Effectively free.
- **DEIMv2-N** (3.6M) / Pico (1.5M): *(est.)* trivial, <300 MB.
- **Grounding DINO-tiny** (Swin-T, ~172M): *(est.)* ~1.5–2.5 GB at 1024px fp32; ~1–1.5 GB bf16.
- **grounding-dino-base** (Swin-B, **0.2B params**, safetensors F32): *(est.)* ~2–3 GB fp32.
- **OWLv2-base-patch16-ensemble**: *(est.)* ~1–2 GB; note OWLv2 pads to a large square
  (960×960) so its cost is resolution-insensitive but never cheap.

**Precision gotcha**: transformers issue #32672 ("mat1 and mat2 must have the same dtype,
Float vs Half") for Grounding DINO fp16 was opened 2024-08 and **is still open**. We're on
Ampere → **prefer bf16, or just run fp32** (tiny/base are small enough that fp32 is fine).
Don't assume `.half()` works.

**Co-residency verdict**: D-FINE/DEIMv2 co-reside with SDXL trivially — sub-GB, load once,
leave resident. Grounding DINO-tiny/base at 1–3 GB co-resides with an SDXL UNet (~5–7 GB with
`--lowvram`/tiled VAE) but is **tight alongside a video or Flux-class model** — make it
swappable (load → detect → `del` + `torch.cuda.empty_cache()`), since detection is a
milliseconds-to-seconds op between generation steps, not a hot loop.

## ONNX / TensorRT

- Grounding DINO exports to ONNX only with `disable_custom_kernels=True` — the config flag
  exists precisely because the multi-scale deformable-attention custom kernel is not
  ONNX-exportable. Costs speed; enables portability.
- RT-DETRv2 deliberately added a **discrete sampling operator** to widen deployment
  compatibility (i.e. dodge the deformable-attn export problem) — the most export-friendly
  DETR of the family.
- NVIDIA TAO ships a TensorRT Grounding DINO path (trtexec, FP16, Jetson/T4/Ampere).
- **Recommendation: don't.** At sub-GB and seconds-per-call, eager PyTorch is fine. TensorRT
  is a containerized native-compile cost with no payoff at our call volume.

## Composition: detection → segmentation

Box→mask is the standard bridge and it's cheap: **Grounded-SAM / Grounded-SAM-2** runs
Grounding DINO to get text-conditioned boxes, then feeds those boxes to SAM as *geometric box
prompts*; SAM returns a precise mask per box. This directly fills two of our gaps at once —
it's the honest implementation of `cutout` (replacing the uninstalled rembg), and it produces
the `segment` ControlNet input.

**SAM 3 (Meta, 2025-11-20) changes the calculus.** It does *promptable concept segmentation* —
takes an open-vocabulary noun phrase or image exemplar directly and detects+segments+tracks all
instances, collapsing the two-stage Grounding-DINO→SAM pipeline into one model. Tempting, but
it ships under a **custom SAM 3 License** (broad research+commercial use, with military/ITAR/
nuclear/weapons carve-outs) — not Apache. That means a `commercial_ok` review, not an
auto-adopt. The two-stage Apache path (Grounding DINO → SAM) remains the license-clean option
and is why Grounded-SAM "still matters in the SAM 3 era."

## Why the agent needs bboxes

- **Counting is the load-bearing one.** Our VLM critic cannot count reliably — this is a
  well-known VLM failure mode, and a VLM's "there are 4 people" is a guess dressed as an
  observation. A detector returns *N discrete instances above a score threshold*: an
  auditable integer with per-instance confidence. **Detection is the honest counting
  instrument; the VLM is not.** Any eval gating on object count should call the detector.
- **Spatial reasoning**: boxes give coordinates → left/right/above, overlap, relative size.
  Text-only VLM critique can't ground these.
- **Crop / region-edit**: box → crop for a zoomed critic pass; box → mask (via SAM) →
  inpaint region for `repaint`.
- **Verification loop**: prompt says "two cats" → generate → detect("cat") → count==2? This
  closes the generate→verify loop with a measurement rather than a vibe.

## Shortlist (adopt now)

1. `IDEA-Research/grounding-dino-tiny` — ~172M, Apache-2.0, safetensors, transformers-native.
   Open-vocab eyes. Start here.
2. `IDEA-Research/grounding-dino-base` — 0.2B, Apache-2.0. 52.5 COCO zero-shot. Upgrade when
   tiny's recall disappoints.
3. `ustc-community/dfine-small-coco` — ~10M / 41.5 MB, Apache-2.0. Closed-set COCO-80 counting.
4. `openmmlab-community/mm_grounding_dino_tiny_o365v1_goldg_v3det` — Apache-2.0, 50.6 COCO
   (+2.2 over GDINO) and **40.5 LVIS-minival AP (+11.7)**. The LVIS jump is the real story:
   far better on long-tail/rare nouns, which is exactly what an agent prompts with.
5. `google/owlv2-base-patch16-ensemble` — Apache-2.0. Second opinion / ensemble disagreement.

Defer: DEIMv2 S/M/L/X (DINOv3 license), RF-DETR (pickle), SAM 3 (custom license).
Reject: everything Ultralytics, YOLO-World, GDINO 1.5/1.6.

## Sources

- https://huggingface.co/IDEA-Research/grounding-dino-base — model card: Apache-2.0, 0.2B params, safetensors (fetched).
- https://huggingface.co/docs/transformers/en/model_doc/grounding-dino — HF docs: `AutoModelForZeroShotObjectDetection`, 52.5 COCO zero-shot.
- https://huggingface.co/docs/transformers/main/model_doc/mm-grounding-dino — HF docs: MM-GDINO COCO/LVIS tables, checkpoint ids (fetched).
- https://huggingface.co/docs/transformers/model_doc/deimv2 — HF docs: DEIMv2 native support, config, example checkpoints (fetched).
- https://github.com/huggingface/transformers/releases/tag/v5.7.0 — release notes: DEIMv2 added in v5.7.0 (fetched).
- https://github.com/Intellindust-AI-Lab/DEIMv2 — official repo: Apache-2.0, DINOv3 backbones on S/M/L/X, param/AP/latency table (fetched).
- https://github.com/IDEA-Research/Grounding-DINO-1.5-API/blob/master/README.md — **primary evidence weights are API-only**, API_TOKEN required (fetched).
- https://ai.meta.com/resources/models-and-libraries/dinov3-license/ — custom DINOv3 License (not Apache).
- https://github.com/facebookresearch/dinov3/issues/31 — community request for Apache; confirms license is custom/contested.
- https://github.com/roboflow/rf-detr — RF-DETR sizes/AP/latency, Apache vs PML 1.0 split (fetched).
- https://rfdetr.roboflow.com/latest/learn/train/ — **primary evidence RF-DETR checkpoints are `.pth`** (`rf-detr-base.pth`, `checkpoint_best_ema.pth`).
- https://www.ultralytics.com/license — Enterprise License required to escape AGPL-3.0.
- https://github.com/ultralytics/ultralytics/blob/main/LICENSE — AGPL-3.0 text; repo covers YOLO26/YOLO11/YOLOv8.
- https://www.libreyolo.com/articles/yolo-commercial-license — secondary; YOLO26 not free for closed-source commercial use.
- https://arxiv.org/abs/2510.09653 — YOLO26 overview paper (NMS-free, DFL removal, MuSGD, ProgLoss, STAL).
- https://github.com/AILab-CVC/YOLO-World — official repo: GPL-3.0.
- https://roboflow.com/model-licenses/yolov9 , https://playground.roboflow.com/models/thu-mig/yolov12 — secondary; YOLOv9 GPL-3.0, YOLOv10/v12 AGPL-3.0.
- https://huggingface.co/google/owlv2-base-patch16-ensemble — Apache-2.0, safetensors.
- https://huggingface.co/docs/transformers/model_doc/rt_detr_v2 — RT-DETRv2 discrete sampling op for deployment compat; added to HF 2025-02-06.
- https://github.com/IDEA-Research/Grounded-SAM-2 — box→SAM prompt composition.
- https://ai.meta.com/research/sam3/ + https://blog.roboflow.com/what-is-sam3/ — SAM 3, released 2025-11-20, custom SAM 3 License, text/exemplar concept prompts.
- https://catalog.ngc.nvidia.com/orgs/nvidia/teams/tao/models/grounding_dino — GDINO-Tiny 112 ms @800×1333 FP16 on A100-80GB; TensorRT path.
- https://github.com/huggingface/transformers/issues/32672 — GDINO fp16 dtype bug, **still open** (fetched).
