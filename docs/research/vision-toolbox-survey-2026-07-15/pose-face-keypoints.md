---
doc_id: vision-toolbox-survey-2026-07-15-pose-face-keypoints
title: 'Pose, face, keypoints'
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

# Pose / Face / Keypoints — 2026 landscape for agent-lab

Research date: 2026-07-15. Target: RTX 3080 Ti (12 GB, sm_86), torch 2.9.1+cu128,
transformers 5.13.1, diffusers 0.39.0. Gates: ADR-074 (no pickle), license tracked
per model, `commercial_ok` gates the agent-selectable pool.

## Bottom line

The pose layer splits into **two tiers that cannot be collapsed into one model**:

1. **ViTPose++ (transformers-native, Apache-2.0, safetensors)** — clean on every gate,
   but the HF checkpoints emit **COCO-17 body keypoints only**. Verified: the head in
   `usyd-community/vitpose-plus-base/config.json` has `num_labels: 17` (Nose, L/R_Eye,
   L/R_Ear, L/R_Shoulder, L/R_Elbow, L/R_Wrist, L/R_Hip, L/R_Knee, L/R_Ankle). The
   `dataset_index=5` MoE expert selects the *backbone* expert trained on COCO-WholeBody,
   **but the decoder head still emits 17 keypoints** — you do not get hands or face.
   → ViTPose alone **cannot** drive `openpose_full`.
2. **DWPose ONNX (Apache-2.0 code, 133 COCO-WholeBody keypoints)** — the only realistic
   way to produce hand + face conditioning. Carries an ONNX-format problem and a
   training-data license problem (below).

**Sapiens is out on both axes.** `facebook/sapiens-seg-0.3b` is CC-BY-NC-4.0 *and* ships
only `sapiens_0.3b_goliath_best_goliath_mIoU_7673_epoch_194.pth` — pickle. The newer
**Sapiens2** (arXiv 2604.21681, April 2026) is under a bespoke "Sapiens2 License" that is
non-commercial and additionally **prohibits biometric processing and surveillance
outright** — a face-analysis pipeline is arguably squarely inside the prohibition. Do not
put any sapiens variant in the `commercial_ok` pool.

**The legacy OpenPose torch path is a hard ADR-074 blocker.** `lllyasviel/Annotators`
ships `body_pose_model.pth` (209 MB), `hand_pose_model.pth` (147 MB), `facenet.pth`
(154 MB) — all pickle, no safetensors mirror. `controlnet_aux`'s `OpenposeDetector` loads
exactly these. So the pip-easy path is the one our registry gate refuses.

## Two blockers to decide before any adoption

### 1. ADR-074 says safetensors/GGUF only — DWPose is ONNX

`yzd-v/DWPose` (Apache-2.0) provides `dw-ll_ucoco_384.onnx` (134 MB) and `yolox_l.onnx`
(217 MB). ONNX is **not pickle** — it's protobuf, no arbitrary code execution on load —
so it is safe by ADR-074's *intent*, but it is not on the literal allowlist. Either amend
ADR-074 to admit ONNX as a third safe format, or the entire whole-body/hand/face
conditioning capability is unreachable. Same issue applies to InsightFace (`.onnx`) and
MediaPipe (`.task`/tflite, flatbuffer). **This is the single highest-leverage decision in
this survey** — most of the perception layer is ONNX, not safetensors.

### 2. COCO-WholeBody training data is non-commercial (and self-contradictory)

DWPose, RTMW, and the ViTPose++ wholebody expert are all trained on COCO-WholeBody. The
`jin-s13/COCO-WholeBody` README states the annotations belong to SenseTime Research and
are **"ONLY for research and non-commercial use"**, giving a commercial contact — while in
the same breath saying they are "licensed under a Creative Commons Attribution 4.0
License". Those two clauses contradict each other (CC-BY-4.0 permits commercial use).
I weight the explicit non-commercial sentence + named commercial contact higher than the
CC-BY tag, because it is the more specific and more recently-acted-upon term. **Conflict
flagged, not resolved.** Practical stance: mark DWPose `commercial_ok: false` pending a
legal read, even though the DWPose *code/weights* repo says Apache-2.0. Note this is a
weights-provenance argument, not a license-text argument — trained-model-output copyright
is genuinely unsettled law; this is conservatism, not a verified restriction.

## Body pose — the options

| Model | Size | Format | License | Verdict |
|---|---|---|---|---|
| `usyd-community/vitpose-plus-base` | ~0.09B, ~360 MB fp32 | safetensors | Apache-2.0 | **ADOPT** — body-17 only |
| `usyd-community/vitpose-plus-small/large/huge` | 0.02–0.6B | safetensors | Apache-2.0 | scale knob |
| `usyd-community/vitpose-base-simple` | ~0.09B | safetensors | Apache-2.0 | simpler decoder, COCO-17 |
| DWPose `dw-ll_ucoco_384.onnx` | 134 MB | ONNX | Apache-2.0 (code) | **ADOPT if ONNX allowed** — 133 kpts |
| RTMPose / RTMW (mmpose) | m/l/x | ONNX/TRT/TorchScript | Apache-2.0 | needs mmpose/mmcv stack — heavy |
| OpenPose (`lllyasviel/Annotators`) | 209+147+154 MB | **pickle .pth** | — | **REFUSED by ADR-074** |
| `facebook/sapiens-pose-*` | 0.3–2B | **.pth pickle** | CC-BY-NC-4.0 | **REFUSED ×2** |
| MediaPipe Pose Landmarker | ~10–30 MB | .task (tflite) | Apache-2.0 | CPU-cheap, 33 kpts, own format |

ViTPose is **top-down**: it needs a person detector first. The transformers docs example
uses `PekingU/rtdetr_r50vd_coco_o365` (`RTDetrForObjectDetection`) — Apache-2.0,
safetensors, transformers-native. That pairing gives a **fully gate-clean, pip-free,
no-native-compile body-pose path**: RT-DETR → boxes → ViTPose → 17 keypoints. This is the
one stack in this survey with zero blockers.

RTMPose/RTMW are technically strong (RTMW-l = 70.2 mAP on COCO-WholeBody, first
open-source model past 70; RTMW ~130+ fps) and Apache-2.0, but pulling in mmpose/mmcv
means the OpenMMLab dependency tree, which historically pins old torch and needs compiles.
Given our "prefer pip/diffusers-native over native CUDA compiles" constraint, RTMW is a
**containerize-only** option — same cost class as TRELLIS. Not worth it when DWPose ONNX
(which *is* a distilled RTMPose) gives the same 133 keypoints via plain onnxruntime.

## The ControlNet rendering convention — the detail that decides whether it works

This is where a "working" preprocessor silently produces garbage. ControlNet-openpose was
trained on a *specific* rendering, and the model keys off the colors. Verified from
`controlnet_aux/src/controlnet_aux/open_pose/util.py`:

- **18-keypoint body order** (OpenPose COCO order, *not* COCO-17): `0 Nose, 1 Neck,
  2 R_Shoulder, 3 R_Elbow, 4 R_Wrist, 5 L_Shoulder, 6 L_Elbow, 7 L_Wrist, 8 R_Hip,
  9 R_Knee, 10 R_Ankle, 11 L_Hip, 12 L_Knee, 13 L_Ankle, 14 R_Eye, 15 L_Eye, 16 R_Ear,
  17 L_Ear`. Note the **Neck** joint (index 1) — it does not exist in COCO-17 and must be
  synthesized as the midpoint of the two shoulders. This is the #1 conversion bug.
- **`limbSeq`** (1-indexed, 17 limbs): `[2,3],[2,6],[3,4],[4,5],[6,7],[7,8],[2,9],[9,10],
  [10,11],[2,12],[12,13],[13,14],[2,1],[1,15],[15,17],[1,16],[16,18]`.
- **`colors`**: 18 fixed RGB tuples marching through the spectrum, `[255,0,0]`,
  `[255,85,0]`, … `[255,0,85]`. Limb *i* takes `colors[i]`; these are **not decorative** —
  the color encodes limb identity.
- **Limbs** are drawn as filled ellipses (`cv2.fillConvexPoly`) with `stickwidth = 4`,
  color scaled to 60% intensity; keypoints drawn as full-intensity circles radius 4.
- **Hands**: keypoints as circles radius 4; edges colored by an HSV colormap over edge index.
- **Face**: 68 points as **white** (`255,255,255`) circles radius 3, **no connecting lines**.
- Canvas is **black**. Rendering is direct fill — no alpha blending in this path.

COCO-17 → OpenPose-18 conversion is therefore: reindex + synthesize Neck. ViTPose gives
COCO-17, so a converter is mandatory. DWPose's 133 (17 body + 6 feet + 68 face + 42 hands)
maps to the openpose_full layout the ControlNets were trained on with less surgery — which
is the real argument for DWPose over ViTPose for *conditioning* specifically.

Caveat: `xinsir/controlnet-openpose-sdxl-1.0` is known to be sensitive to which
preprocessor rendered the skeleton; ComfyUI had a tracked issue about matching it. If we
adopt, **validate rendered-skeleton → generated-image agreement empirically**, per-ControlNet.
Do not assume convention-compliance from code inspection alone.

## Face analysis

**InsightFace license — verified, and it is a real constraint.** The official
`deepinsight/insightface` python-package README: code is **MIT**, "no limitation for both
academic and commercial usage" — but *"The pretrained models we provided with this library
are available for **non-commercial research purposes only**, including both
auto-downloading models and manual-downloading models."* That covers **buffalo_l (326 MB;
SCRFD-10GF det + ResNet50@WebFace600K rec + 2d106/3d68 align), buffalo_m (313 MB),
buffalo_s (159 MB; MBF rec), antelopev2 (407 MB; SCRFD-10GF + ResNet100@Glint360K)**.
Commercial licensing goes through `redacted@example.com`.

Note we **already use ArcFace for LoRA identity eval** — that is internal research
evaluation, which sits inside the non-commercial grant. It is fine where it is. What is
*not* fine is promoting buffalo_l into the agent-selectable `commercial_ok` pool. Keep it
flagged `commercial_ok: false` and it stays usable for eval.

**Conflict flagged:** several 2025–2026 secondary blogs assert InsightFace is "all under a
permissive license." That is **wrong** and contradicts the upstream README. Weight the
primary source; ignore the blogs. This misconception is widespread enough that it's worth
a comment in the registry entry so nobody "fixes" the flag later.

Download situation: antelopev2 has a long history of broken/relocated auto-download links
(the auto-downloader has repeatedly 404'd; community mirrors proliferate). Any adoption
must **pin a specific mirror + revision + checksum** rather than rely on insightface's
auto-download, which is both unpinned and, per the README, still NC.

**Permissive face-embedding alternatives** are the weak spot of this survey. Search
surfaced AdaFace / FaceNet512 / dlib as "permissive", and an "EigenFace-256" effort
explicitly motivated by ArcFace/InsightFace license restrictions — but I could **not
verify** license + format for these against primary sources in this pass, and facenet-pytorch
weights are pickle. **Treat the permissive-face-recognition question as OPEN.** Do not
adopt on the strength of a blog table.

**Face parsing**: `jonathandinu/face-parsing` — SegFormer (fine-tuned from
`nvidia/mit-b5`), 84.6M params, **safetensors**, 19 classes (background, skin, nose,
eyeglasses, L/R eye, brows, ears, mouth, upper/lower lip, hair, hat, earring, necklace,
neck, cloth), transformers-native (`SegformerForSemanticSegmentation`). Format gate: clean.
**License gate: fails** — card says "non-commercial research and educational purposes",
inherited from CelebAMask-HQ. So: adoptable for research/eval, `commercial_ok: false`.
This makes face parsing an entirely NC-only capability right now — BiSeNet face-parsing
(the classic) is additionally pickle-only. No clean commercial face-parsing option found.

**MediaPipe** (Apache-2.0, `.task` flatbuffer, ~10–30 MB, CPU-fast): Pose Landmarker (33
kpts), Face Landmarker (478 FaceMesh pts + blendshapes), BlazeFace detection. Genuinely
permissive, tiny, and `controlnet_aux` already exposes `mediapipe_face`. Risks: the
`mediapipe` pip package carries its own protobuf/numpy pins that historically conflict
with a modern transformers stack — **verify against transformers 5.13.1 in a throwaway
venv before touching the main one**. Format is neither safetensors nor GGUF nor ONNX →
third format exception needed.

## VRAM / co-residency

All of these are small; the constraint is not capacity but **runtime conflict**.

- RT-DETR-r50 (~42M) + ViTPose-base (~0.09B): well under **1 GB** in bf16. Co-resides with
  an SDXL pipeline trivially. sm_86 does bf16, so no fp32 penalty needed.
- DWPose ONNX (134 + 217 MB weights): ~**1–1.5 GB** VRAM under onnxruntime CUDA EP
  including workspace. Co-resident is fine on paper — **but `onnxruntime-gpu` links its own
  CUDA/cuDNN and loading it in-process alongside torch 2.9.1+cu128 is a known source of
  symbol/version conflict.** Two safe outs: (a) `CPUExecutionProvider` (~1–2 s/frame,
  preprocessing is not the bottleneck next to diffusion — this is probably the right
  default), or (b) a separate short-lived process/container. Recommend **CPU EP first**;
  it dodges both the VRAM question and the CUDA-conflict question for near-zero cost.
- face-parsing SegFormer-b5 (84.6M): ~340 MB fp32 / ~170 MB bf16. Co-resident.
- InsightFace buffalo_l: ~1 GB under CUDA EP, or CPU. Same ORT caveat.
- MediaPipe: CPU, negligible.

Total perception layer, if all resident in bf16: **well under 3 GB** — leaves ~9 GB for a
diffusion model. **Nothing here forces a swap.** The real integration costs are (1) the
ONNX/tflite format exception in ADR-074, (2) onnxruntime-gpu ↔ torch coexistence, (3)
mediapipe's dependency pins.

## Recommended shape

- **Tier 1 (clean, commercial_ok: true)**: RT-DETR + ViTPose++ → COCO-17 → converter
  (synthesize Neck, reindex to OpenPose-18) → `draw_bodypose`. Body-only conditioning.
- **Tier 2 (NC-flagged)**: DWPose ONNX → 133 kpts → openpose_full (body+hand+face).
  Requires the ADR-074 ONNX amendment. Gate out of the agent-selectable pool.
- **Face**: keep InsightFace/ArcFace where it is (internal eval, NC). face-parsing
  SegFormer for research use. **Permissive face recognition + permissive face parsing are
  both unsolved** — flag as open research, don't paper over.
- **Do not adopt**: any sapiens (NC + pickle + biometric prohibition), legacy OpenPose
  torch (pickle), RTMW-via-mmpose (compile cost) unless Tier 2 proves insufficient.

## Sources

- [InsightFace python-package README](https://github.com/deepinsight/insightface/blob/master/python-package/README.md) — **primary**, upstream. MIT code / NC models split; pack contents + sizes.
- [InsightFace commercial licensing](https://www.insightface.ai/solutions/face-recognition-licensing) — vendor page, confirms paid commercial track.
- [yzd-v/DWPose HF repo](https://huggingface.co/yzd-v/DWPose/tree/main) — **primary**, authoritative for file formats/sizes (ONNX 134/217 MB) + Apache-2.0.
- [IDEA-Research/DWPose](https://github.com/IDEA-Research/DWPose) — **primary** upstream repo; Apache-2.0, ONNX branch.
- [jin-s13/COCO-WholeBody](https://github.com/jin-s13/COCO-WholeBody) — **primary** dataset repo; the NC-vs-CC-BY-4.0 contradiction is in its own README.
- [lllyasviel/Annotators](https://huggingface.co/lllyasviel/Annotators/tree/main) — **primary**; confirms openpose weights are pickle .pth only.
- [controlnet_aux open_pose/util.py](https://raw.githubusercontent.com/huggingface/controlnet_aux/master/src/controlnet_aux/open_pose/util.py) — **primary source code**; limbSeq/colors/stickwidth convention.
- [transformers ViTPose docs](https://huggingface.co/docs/transformers/en/model_doc/vitpose) — **primary**; RT-DETR pairing, MoE dataset_index semantics.
- [usyd-community/vitpose-plus-base config.json](https://huggingface.co/usyd-community/vitpose-plus-base/raw/main/config.json) — **primary**; the decisive `num_labels: 17` fact.
- [usyd-community/vitpose-plus-base](https://huggingface.co/usyd-community/vitpose-plus-base) — Apache-2.0, safetensors.
- [facebook/sapiens-seg-0.3b](https://huggingface.co/facebook/sapiens-seg-0.3b) — **primary**; CC-BY-NC-4.0 + .pth.
- [Sapiens2 LICENSE.md](https://github.com/facebookresearch/sapiens2/blob/main/LICENSE.md) — **primary**; NC + biometric/surveillance prohibition.
- [facebook/sapiens2](https://huggingface.co/facebook/sapiens2) — release/model card (April 2026).
- [jonathandinu/face-parsing](https://huggingface.co/jonathandinu/face-parsing) — **primary**; SegFormer, safetensors, NC terms, 19 classes.
- [mmpose RTMPose project](https://github.com/open-mmlab/mmpose/tree/main/projects/rtmpose) — **primary**; Apache-2.0, export targets.
- [RTMW paper (arXiv 2407.08634)](https://arxiv.org/html/2407.08634v1) — **primary**; 70.2 mAP COCO-WholeBody claim.
- [controlnet-aux PyPI](https://pypi.org/project/controlnet-aux/) — package status, preprocessor list, last release 2025-05-08.
- [MediaPipe Pose Landmarker docs](https://ai.google.dev/edge/mediapipe/solutions/vision/pose_landmarker/python) — **primary**; Apache-2.0, .task format.
- [PekingU/rtdetr_r50vd_coco_o365](https://huggingface.co/PekingU/rtdetr_r50vd_coco_o365) — detector checkpoint.

## Confidence + gaps

**High confidence**: InsightFace code/model license split; sapiens NC + pickle; OpenPose
weights pickle-only; DWPose ONNX formats/sizes; ViTPose++ Apache + safetensors + 17-kpt
head; the controlnet_aux rendering convention (read from source).

**Medium**: COCO-WholeBody's effective commercial status — the README **contradicts
itself**; my conservative reading is a judgment call, not a verified fact. Whether
`xinsir` ControlNets accept a ViTPose-derived skeleton — needs empirical test.

**Low / UNVERIFIED**: permissive face-recognition alternatives (AdaFace/FaceNet512/
EigenFace-256) — surfaced only in secondary sources with a table that also contained a
**verifiably false** claim about InsightFace being permissive; licenses and formats not
checked against primary sources. RTMPose/RTMW's real install cost on torch 2.9.1 (not
tested). MediaPipe's dep compatibility with transformers 5.13.1 (not tested). ViTPose
model sizes are inferred from HF's "0.1B params" rounding, not measured.
