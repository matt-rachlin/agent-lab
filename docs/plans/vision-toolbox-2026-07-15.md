---
doc_id: plan-vision-toolbox-2026-07-15
title: 'Vision/perception toolbox — design + build plan'
zone: lab
kind: plan
status: active
owner: m
created: '2026-07-15'
last_updated: '2026-07-15'
last_verified: '2026-07-15'
tags:
- lab
- research
- plan
- vision
- perception
---

# VISION / PERCEPTION Toolbox — Design & Build Plan

**Date:** 2026-07-15 · **Author:** lab (vision-expansion design pass)
**Inputs:** the 10 survey notes under `vision-research/`, the real code under
`packages/lab-diffusion` / `lab-bodies` / `lab-eval`, ADR-017/039/074/076, and live
verification against `.venv-diffusion` + the HF Hub API on 2026-07-15.
**Target:** 1× RTX 3080 Ti (12 GB, sm_86 — bf16 yes, FP8 no), 64 GB RAM, torch 2.9.1+cu128,
transformers 5.13.1, diffusers 0.39.0, Python 3.12.

---

## 0. What I verified before deciding (and what changed)

The surveys are good. Six of their load-bearing claims are wrong or stale, and four of them
change a recommendation. I checked these against the live venv and the Hub API rather than
inheriting them.

**Resolved in our favour — every "verify the import first" caveat clears.** I ran the real
`.venv-diffusion` interpreter against `transformers 5.13.1`. Present: `Sam2Model`,
`Sam2VideoModel`, `Sam2Processor`, `Sam3Model`, `SamHQModel`, `SamModel`,
`Florence2ForConditionalGeneration`, `VitPoseForPoseEstimation`, `RTDetrForObjectDetection`,
`GroundingDinoForObjectDetection`, `AutoModelForZeroShotObjectDetection`,
`DFineForObjectDetection`, `Deimv2ForObjectDetection`, `AutoModelForDepthEstimation`,
`Swin2SRForImageSuperResolution`, `VitMatteForImageMatting`, `UperNetForSemanticSegmentation`,
`OneFormerForUniversalSegmentation`, `GotOcr2ForConditionalGeneration`, `Owlv2ForObjectDetection`.
**Every model class this plan depends on already exists in our pinned stack.** The
caption-tag-ocr note's "verify Florence2 on 5.13.1", the segmentation note's "check `Sam3Model`
imports", and the detection note's "confirm DEIMv2" are all resolved: yes.

**Broken claims that change decisions:**

1. **`ZhengPeng7/BiRefNet-matting` has NO license field.** The matting note calls it "MIT" and
   makes it the cutout default. The repo's README frontmatter carries `library_name`, `tags`,
   `repo_url`, `pipeline_tag` — and no `license:`. Under `registry.py`'s own validator
   (`UNKNOWN_LICENSE_IDS` → cannot be `commercial_ok`), it lands non-commercial. Same for
   `BiRefNet_lite`. **`ZhengPeng7/BiRefNet_dynamic` IS `license: mit`, is 220.7M params, and is
   trained 256²–2304² dynamic** — it is the correct default and it kills the variant sprawl.
2. **`BiRefNet-matting/model.safetensors` is 884,878,856 bytes (885 MB), not "~440 MB fp16".**
   It is fp32. Every BiRefNet VRAM estimate in that note is derived from the wrong number.
3. **Marigold normals AND depth v1-1 are `license: openrail++`, not Apache-2.0.** The
   depth-normal-edges note asserts Apache for both and calls normals "the only clean-license
   safetensors normals path". It is use-restricted (SD2 lineage — this should have been the tell).
   **The normals recommendation flips to depth-gradient from DA-V2-Small**, which the
   integration note already proposed and which is Apache and free.
4. **`lllyasviel/Annotators` is `license: other`, undocumented.** Both notes treat the pickle
   format as the blocker and conversion as the fix. It isn't. Converting the format leaves the
   license *unknown*, and ADR-074's validator refuses `commercial_ok` on an unknown license.
   **Converting HED/PiDiNet/lineart buys internal-only capability, permanently.** The only edge
   model worth converting for a commercial outcome is MTEED/Anyline (`TheMistoAI`, MIT).
5. **`lab-eval` does NOT import `lab-diffusion`** (the task brief says it does). Its pyproject
   deps are `lab-core, lab-platform, lab-observability, scipy, numpy`, and
   `scorers/diffusion/__main__.py` says so explicitly: *"ADR-017 puts lab.eval above
   lab.diffusion, so the edge must be a process boundary, not an import."* This is decisive for §2.
6. **The "13 control types" is actually 15 keys → 12 distinct names → 8 union indices.**
   `CONTROL_UNION_INDEX` maps `pose→openpose`, `seg→segment`, `inpaint→repaint` as aliases, and
   collapses `hed/pidi/scribble`→2 and `canny/lineart/anime`→3. **We only have to satisfy 8
   conditioning slots, not 13.** That reframes the whole preprocessor problem as nearly solved.

**Confirmed as stated:** `Comfy-Org/Real-ESRGAN_repackaged/RealESRGAN_x4plus.safetensors` =
66,857,836 B, bsd-3-clause. `Phips/4xNomosWebPhoto_RealPLKSR.safetensors` = 29,590,440 B,
cc-by-4.0 (the repo's `pytorch` tag is misleading; the safetensors is there). `facebook/sam3` =
859.9M, gated, `license: other`. `smp-hub/upernet-convnext-tiny` = MIT + safetensors.
`dfine-small-coco` = 10.4M, Apache. `wd-eva02-large-tagger-v3` = 315.2M, Apache, safetensors+ONNX.
`florence-community/Florence-2-large-ft` = 770.4M, MIT, no remote code.

**One new landmine, unflagged by any note:** `PaddlePaddle/PaddleOCR-VL-1.6` carries the
`custom_code` tag — it is `trust_remote_code`, not "transformers-compatible" as the note claims.
It is Apache and safetensors, but it is not free of the remote-code surface.

**Two more corrections worth keeping:** `usyd-community/vitpose-plus-base` is 125.4M (not "~0.09B");
`fal/AuraSR-v2` is 617.6M (~1.2 GB bf16, not the "~2.5 GB class" the note guessed).

---

## 1. Taxonomy of the perception layer

Organised by role. Verdicts: **NOW** (phase 1–2), **LATER** (phase 3+, or blocked on a decision),
**SKIP** (rejected, with reason).

### (a) ControlNet preprocessors — the 8 union indices

This is the highest-leverage bucket because the consumer is already written and untested.

| idx | names | source | license | verdict |
|---|---|---|---|---|
| 3 | canny, lineart, anime | `cv2.Canny` — **no weights** | BSD-3 (opencv) | **NOW** |
| 6 | tile | **no model** — the control image *is* the (blurred) image | n/a | **NOW** |
| 7 | repaint, inpaint | **no model** — mask ops; SAM 2.1 supplies masks | n/a | **NOW** |
| 1 | depth | `depth-anything/Depth-Anything-V2-Small-hf` (24.8M) | Apache-2.0 | **NOW** |
| 4 | normal | **depth-gradient from the DA-V2 map** — no second model | Apache-2.0 | **NOW** |
| 5 | segment, seg | `smp-hub/upernet-convnext-tiny` → ADE20K-150 palette | MIT | **NOW** |
| 0 | openpose, pose | `PekingU/rtdetr_r50vd_coco_o365` → `usyd-community/vitpose-plus-base` → COCO17→OpenPose18 | Apache-2.0 | **NOW** |
| 2 | hed, pidi, scribble | *no permissive safetensors source exists* | — | **LATER / conditional** |

**That is 7 of 8 union indices with zero pickle, zero license risk, and two new model
downloads totalling under 400 MB.** The residual is index 2.

**Index 2 decision:** `ControlNetHED.pth` (29.4 MB) and `table5_pidinet.pth` (2.87 MB) live in
`lllyasviel/Annotators`, which is `license: other` and undocumented. Converting them to
safetensors passes the format gate and *still fails the license gate* — they can only ever be
`commercial_ok: false, internal_only: true`. So:
- **NOW:** route `hed`/`pidi`/`scribble` to a **Canny+blur+threshold soft-edge approximation** and
  label it honestly in the result (`method: "softedge-approx-canny"`). Softedge conditioning is
  tolerant; ControlNet-Union's soft-edge slot accepts a range of detectors.
- **LATER (phase 3):** convert **MTEED / Anyline** (`TheMistoAI/MistoLine`, MIT code+weights —
  the one edge model with a license that permits re-serialization *and* commercial use). It is
  also the Flux Union Pro 2.0 recommended soft-edge preprocessor. ~35 MB.
- **SKIP:** HED/PiDiNet/lineart `sk_model` conversion. Two gates, one fixable. Not worth the
  quarantined-unpickle machinery for a permanently internal-only artifact.
- **SKIP:** MLSD (`mlsd_large_512_fp32.pth`) — same license problem, and index 2 isn't even its
  slot; ControlNet-Union-Promax has no MLSD index in our map.
- **SKIP:** `controlnet_aux` as a runtime dep — 100% pickle weights, unpinned first-call
  downloads, undocumented license. It fails ADR-074 three ways.

### (b) Segmentation / matting

- **NOW** `facebook/sam2.1-hiera-tiny` (39M, Apache, safetensors, `Sam2Model` + `Sam2VideoModel`
  verified present). The always-resident agent eye. Point/box/mask → mask, images and video.
- **NOW** `ZhengPeng7/BiRefNet_dynamic` (220.7M, **MIT**, safetensors, 256²–2304²) as the cutout
  backbone, replacing rembg. One model, any resolution, no variant sprawl.
- **NOW** `smp-hub/upernet-convnext-tiny` (MIT, safetensors) for ADE20K-150 palette → index 5.
- **LATER** `facebook/sam2.1-hiera-large` (224M) as the quality swap-in; `syscv-community/sam-hq-vit-base`
  (94.8M, Apache) if thin-structure mask quality (hair, wires) proves limiting;
  `hustvl/vitmatte-small-composition-1k` (25.8M, Apache, **transformers-native, no remote code**)
  as a stage-2 trimap refiner — the highest hair ceiling we can legally ship.
- **LATER** `shi-labs/oneformer_ade20k_swin_large` — MIT, so conversion is licensed, and it gives
  semantic+instance+panoptic from one model. Only if upernet-tiny's ADE20K mIoU disappoints.
- **SKIP** `briaai/RMBG-2.0` / `RMBG-1.4` — non-commercial + gated (401) + it *is* BiRefNet.
- **SKIP** `rembg` — ONNX auto-download into `~/.u2net/` with no revision pin, an MIT wrapper that
  can silently select the non-commercial `bria-rmbg` backend, and a second CUDA runtime. Delete
  the dependency.
- **SKIP** SegFormer ADE20K (NVIDIA non-commercial), Mask2Former (CC-BY-NC weights), FastSAM /
  MobileSAM (AGPL + pickle), InSPyReNet (Google-Drive .pth), MODNet, MatAnyone (S-Lab NC + .pth).
- **DEFER, do not adopt** `facebook/sam3` — 859.9M, gated, `license: other`. `Sam3Model` imports
  fine, so this is purely a legal question, not an engineering one. Do not open it until someone
  reads the SAM License.

### (c) Detection / grounding

- **NOW** `IDEA-Research/grounding-dino-tiny` (172.3M, Apache, safetensors). Open-vocab, text-prompted.
  This single model is what gives `media_generator` eyes.
- **NOW** `ustc-community/dfine-small-coco` (10.4M, Apache). Closed-set COCO-80. **This is the
  honest counting instrument** — it returns N discrete instances with per-instance confidence,
  where the VLM critic returns a guess. Effectively free VRAM.
- **LATER** `openmmlab-community/mm_grounding_dino_tiny_o365v1_goldg_v3det` (172.9M, Apache) —
  +11.7 LVIS-minival AP over GDINO. Long-tail nouns are exactly what an agent prompts with; this
  is the upgrade that matters, not `-base`.
- **LATER** `google/owlv2-base-patch16-ensemble` — a second opinion for ensemble-disagreement signal.
- **SKIP** everything Ultralytics (YOLOv8/11/26 — AGPL **and** pickle), YOLOv9 (GPL), YOLO-World
  (GPL), RF-DETR (pickle-only `.pth` lifecycle), Grounding DINO 1.5/1.6 (weights do not exist
  publicly — API-only; treat every quoted 1.5/1.6 number as vendor marketing).
- **SKIP** DEIMv2 S/M/L/X — Apache repo, DINOv3-licensed backbone. The Nano/Pico tier is clean but
  D-FINE already occupies that slot with a steadier integration.

### (d) Restoration / upscale / denoise / face-restore

- **NOW** `Comfy-Org/Real-ESRGAN_repackaged` (66.9 MB, **BSD-3**, safetensors, verified). Kills the
  silent PIL-lanczos fallback in one commit. Note the current `_realesrgan()` path is *doubly*
  dead: it imports `realesrgan`+`basicsr` (unmaintained, hard-breaks on torch 2.9's
  `torchvision.transforms.functional_tensor` rename) **and** passes `model_path=None`, which would
  fetch a `.pth`. We do not fix that function; we replace it with a direct safetensors state-dict
  load into a local RRDBNet.
- **NOW** `caidas/swin2SR-classical-sr-x4-64` (12.2M, Apache, transformers-native). Zero-friction
  A/B baseline against Real-ESRGAN.
- **LATER** `Phips/4xNomosWebPhoto_RealPLKSR` (29.6 MB, cc-by-4.0, safetensors verified) — the best
  modern *real-photo* x4 that is both safetensors and commercially usable. Attribution is the only
  obligation; register `license_id: cc-by-4.0, commercial_ok: true` and carry the attribution.
- **LATER** `fal/AuraSR-v2` (617.6M, Apache) for *generated-image* upscale only. It is generative —
  it hallucinates texture. **Hard rule: never on the perception/measurement path.** Hallucinated
  detail is a correctness bug there, not a style choice.
- **SKIP** CodeFormer (NTU S-Lab, non-commercial), SUPIR (non-commercial + won't co-reside),
  UltraSharp / UltraSharpV2 / AnimeSharp (CC-BY-NC-SA), stable-diffusion-x4-upscaler (OpenRAIL++,
  slow, tile-only).
- **SKIP for now** the whole spandrel conversion program (HAT / DAT / NAFNet / SCUNet). NAFNet is
  genuinely MIT and the denoise slot is genuinely empty — but nothing in our pipeline demands
  denoise today, and the conversion tooling is a phase-4 investment. Face restore has **no
  permissive option**: GFPGAN is Apache but its packages are broken on torch 2.9, CodeFormer is NC.
  **Declare face-restore unsupported.** An honest gap beats a broken tool.

### (e) Understanding — caption / tag / OCR

- **NOW** `florence-community/Florence-2-large-ft` (770.4M, **MIT**, safetensors, native — verified,
  no `trust_remote_code`). One model = caption + `<OD>` + `<OCR>` + `<OCR_WITH_REGION>` +
  `<REFERRING_EXPRESSION_SEGMENTATION>` + `<REGION_PROPOSAL>`. **Never use `microsoft/Florence-2-*`**
  — its remote code is broken on transformers ≥4.50 and will not load on our 5.13.1.
  Text-in-image QA ("did the sign render correctly?") comes free with the captioner.
- **NOW** `SmilingWolf/wd-eva02-large-tagger-v3` (315.2M, Apache, safetensors+ONNX) for LoRA dataset
  captioning on tag-conditioned bases (Illustrious/NoobAI/Pony/SD1.5-anime). This is a
  distribution-matching constraint, not a preference: a VLM emits "azure hair", the trainer needs
  the literal `blue_hair` token. Known limit: Danbooru cutoff 2024-02-28.
- **LATER** `florence-community/Florence-2-base-ft` (0.23B) for the always-resident tier.
- **KEEP** JoyCaption (already on box, 8B, Apache, still current at Beta One) as the swap-in prose
  captioner for Flux/SDXL LoRA datasets. 17 GB — cannot co-reside.
- **SKIP** `pixai-labs/pixai-tagger-v0.9` — Apache and it is the *only* fix for the character-tag
  cutoff (char F1 0.865 vs 0.61), but it is `.pth`-only. It is the most valuable blocked model in
  the survey. Revisit in phase 4 *with* the conversion tooling, not before.
- **SKIP** PaddleOCR-VL (custom_code; and our OCR need is scene text, not document parsing),
  dots.ocr / DeepSeek-OCR-2 (flash-attn native compile), camie-tagger (GPL), surya (revenue-gated
  OpenRAIL), CLIP-interrogator (2023 relic — this is just VLM captioning now).

### (f) Video perception

- **NOW** `facebook/sam2.1-hiera-tiny` video mode (`Sam2VideoModel` verified) — the same weights as
  (b). Segment + track for free.
- **NOW** `scenedetect-headless` (PySceneDetect 0.7, BSD-3, CPU-only, container-correct).
- **NOW** `torchvision.models.optical_flow.raft_small/raft_large` — **already installed**
  (torchvision 0.24.1). Zero new dep. Flag: torchvision's weight artifact on disk is `.pth` via the
  hub cache, so it does not enter the registry — it is a *library-provided* model, not a registry
  entry. Use it for flicker metrics and warping, do not register it.
- **LATER** `TensorForger/RIFE-safetensors` (12.2 MB, MIT) for interpolation — a community re-host
  of RIFE v4; prefer our own conversion from Practical-RIFE 4.25 under the MIT grant.
- **LATER** SeedVR2-3B (Apache) as the only temporally-consistent upscaler that fits — swap-only,
  GGUF/fp16+BlockSwap. **Do not take the fp8 tier**: sm_86 has no FP8; you get the memory win and
  none of the speed.
- **SKIP** CoTracker3 (CC-BY-NC), MatAnyone (NC + pickle), Cutie (MIT, but SAM 2.1 covers it),
  DEVA (superseded), vid.stab/ffmpeg stabilization (GPL contamination risk on our ffmpeg build).
- **SKIP** VBench's detectron2-dependent dims (detectron2 wants CUDA ≤12.1; we're cu128).
  Cherry-pick `temporal_flickering` / `motion_smoothness`, which need only RAFT-style flow.

### (g) Image-ops (relight / colorize / inpaint-helpers)

Lowest priority. Nothing here unblocks a written consumer.

- **LATER** MI-GAN ONNX (~27 MB, **MIT**, official ONNX export) — the best cost/benefit item in the
  whole survey, and the honest answer for object *removal* (diffusion inpaint solves a different
  problem: fill-with-new-content). Gated on the ONNX decision (§5).
- **LATER** InstantStyle on IP-Adapter — zero new weights, a config change, diffusers-native.
- **SKIP** IC-Light v1 (OpenRAIL-M weights → its own license class, needs a hand-written pipeline
  wrapper since diffusers 0.39.0 has no `ICLightPipeline`), IC-Light v2 (non-commercial),
  DDColor (license genuinely unstated anywhere — blocked independent of format), big-lama (a
  converter's MIT declaration does not bind upstream's silence — do not launder it), ShadowFormer /
  HomoFormer (no license + pickle), DeOldify / Gatys NST / ColorizeNet (relics).
- **SPIKE, not adopt** Attentive Eraser — tuning-free self-attention redirection on our *existing*
  diffusion weights; the only honest answer for object-effect removal (shadow remains after erase)
  and for shadow removal generally.
- **LATER** VQAScore `clip-flant5-xl` — genuinely orthogonal to our four existing scorers, which are
  all the same CLIP/BLIP axis in disguise. `xxl` is 11B and does not fit; take the xl, swap-only.

---

## 2. Package design — **a new `lab-vision` workspace package, below `lab-diffusion`**

**Recommendation: create `packages/lab-vision`, depending only on `lab-core` + `lab-platform`,
sitting as a leaf sibling below `lab-diffusion`.**

The brief offered three options and premised one of them on `lab-eval` importing `lab-diffusion`.
It doesn't — verified in §0. So the DAG argument is cleaner than expected.

Today's real edges: `lab-diffusion` declares only `lab-core` + `lab-platform` ("a leaf sibling of
lab-interp"). `lab-bodies` declares `lab-diffusion` + `lab-eval`. `lab-eval` deliberately does
**not** import `lab-diffusion` and reaches it through a subprocess boundary.

There are three consumers and they are on different levels:

1. **ControlNet conditioning (pre)** — `lab.diffusion.pipelines.controlled_t2i` needs
   `preprocess(image, kind) → control image`. Consumer is *inside* lab-diffusion.
2. **Post-processing chains (post)** — `cutout.py`, `upscale.py`. Also inside lab-diffusion.
3. **Agent tools (eyes)** — `media_generator` in lab-bodies, reaching the **host** service.
   Consumer is *above* lab-diffusion.

A `lab.diffusion.vision` subpackage satisfies (1) and (2) but forces the agent-eyes surface to
route through a *generation* package, and it welds perception's dependency set (opencv,
segmentation-models-pytorch, possibly onnxruntime) onto the diffusion extra. Extending
`pipelines/` is worse: those modules are *recipes* (request → artifact → provenance), and a
preprocessor is a pure function `image → image`. Wrong shape, wrong lifecycle, wrong tests.

**Why a separate package below lab-diffusion wins:**

- **The DAG works with no cycle.** `lab-vision → {lab-core, lab-platform}` only. `lab-diffusion`
  imports it (consumers 1+2). `lab-bodies` already sits above `lab-diffusion`, so it gets consumer
  3 for free. `lab-eval` could import it directly for detection-based eval *without* touching
  lab-diffusion — which is exactly the boundary `scorers/diffusion/__main__.py` is protecting.
- **Perception is not generation.** Different weights, different licenses, different VRAM shape,
  different serving model (§3). Merging them means the diffusion extra drags opencv and smp, and
  the torch-less gate venv gets a new way to break.
- **The registry is reusable as-is.** `lab.diffusion.registry` is pure data + stdlib + pydantic +
  pyyaml, explicitly "safe to import in the torch-less gate venv" — but it lives in the wrong
  package for lab-vision to import (that would be an upward edge). **Move `registry.py` down into
  `lab-core` or `lab-platform`** and have both domains import it, OR give lab-vision its own
  `models/*.yaml` directory validated by the same `ModelEntry` schema re-exported from a shared
  home. I recommend the former: `lab.platform.model_registry`, with `lab.diffusion.registry`
  kept as a re-export shim for one release. The ADR-074 gate is a *lab-wide* policy object; it
  was only ever in lab-diffusion because that was the first domain to need it. Perception weights
  need identical license/format gating and must not get a second, weaker gate.

**Proposed layout:**

```
packages/lab-vision/src/lab/vision/
├── ops/                    # pure functions, no registry, no GPU
│   ├── canny.py            # cv2.Canny + the invert/threshold conventions
│   ├── tile.py             # blur/downsample — the control image IS the image
│   ├── mask_ops.py         # erode/dilate/trimap/feather/bbox↔mask
│   ├── palette.py          # ADE20K-150 palette table + id→RGB
│   └── skeleton.py         # COCO17→OpenPose18 (synthesize Neck) + draw_bodypose
├── models/                 # *.yaml registry entries (same ModelEntry schema)
├── loaders/                # one module per family: sam2, gdino, dfine, depth_anything,
│                           #   vitpose, birefnet, upernet, florence2, wd_tagger, esrgan
├── tasks.py                # the typed task surface: segment/detect/depth/... → dataclasses
├── service.py              # the persistent perception sidecar (§3)
├── client.py               # torch-less client — what lab-diffusion + the host UDS route use
└── control.py              # kind → control image; the ONLY thing controlled_t2i imports
```

`ops/` has no torch and no weights, so `canny`, `tile`, `mask_ops`, `palette`, and `skeleton`
are unit-testable in the gate venv — which is where the silent-garbage bugs (§8) actually live.

---

## 3. The serving decision — **a persistent, RAM-resident perception sidecar holding ZERO idle VRAM**

This is the crux and it deserves the sharpest answer.

**The measurement we already own.** `scorers/diffusion/__main__.py` records it: the sweep drivers
spawned one process per (image, metric), so every image cold-loaded Qwen2.5-VL-3B + two CLIP-H
backbones + SigLIP — 5 model loads per image, **430 s of an EXP-080 smoke's 860 s (~36 s/image)**.
The fix was one process per (metric, block): load the backbone once, score the block through it.
Crucially, the docstring notes *"VRAM is unaffected: still ONE scorer resident at a time (the
process exits between metrics), which is ADR-076-compatible."* That is the precedent, and it is
the shape of the answer here too.

**The decomposition that decides it.** The 93% is not one cost, it is three, and they differ by
~50×:

| stage | ~400 MB model | avoidable by |
|---|---|---|
| disk → CPU (safetensors mmap) + `from_pretrained` module-graph init + weight assign | **1–4 s** | keeping the object alive **in a process** |
| CPU → GPU H2D (pinned, ~12 GB/s PCIe) | **~30–80 ms** | keeping it **in VRAM** |
| inference | 20–150 ms | — |

**We do not need models VRAM-resident. We need them process-resident.** That single observation
dissolves the ADR-076 conflict the brief asks me to reconcile. There is nothing to reconcile:

**Decision: `lab.vision.service` is a long-lived host process that holds every perception model
pinned in CPU RAM and holds ZERO bytes of VRAM at idle.** Each call does
`model.to('cuda', non_blocking=True)` → infer → free → back to zero. Cold start goes from ~3 s to
~50 ms, and the sidecar never appears in `nvidia-smi` between calls.

Against ADR-076, rule by rule:
- **Rule 1 (lease-and-wait):** the sidecar acquires the lease per call, same as any other loader.
  Calls are 50–200 ms, so lease churn is cheap and diffusion is never starved.
- **Rule 2 (single-model-resident):** the rule's text is *"At most one **generative** model in VRAM
  at a time."* Perception models are not generative, and at idle we hold zero anyway. Untouched.
- **Rule 3 (detached + memory-capped):** the sidecar runs under
  `systemd-run --user -p MemoryMax=12G -p MemorySwapMax=0` as a user unit. **Non-negotiable** —
  a RAM-resident pool is exactly the shape that has OOM-killed this box three times.
- **Rule 4 (process-per-job):** this is the one real tension, and the honest framing is that
  rule 4's *purpose* is provable VRAM release. A process that returns to zero VRAM after every
  call and can be verified doing so (peak-VRAM capture per call, same as the generative path)
  delivers rule 4's property without rule 4's mechanism. **Amend ADR-076 to scope rule 4 to
  generative loads**, and state the perception exemption with its condition: zero idle VRAM,
  memory-capped, lease-respecting, peak-VRAM-instrumented.

**Rejected: process-per-job for perception.** A `detect→segment→measure` agent turn pays ~10 s of
pure loading. That is the difference between an agent that can see and one that is never called.
The 36 s/image scoring regression is the same bug; we already learned it once.

**Rejected as the primary platform: ONNX Runtime.** It is a real escape hatch and it does not
fight torch (ORT can reuse torch's own CUDA/cuDNN via `preload_dlls()`; never install the
`onnxruntime-gpu[cuda,cudnn]` extra — that pulls a second ~2–3 GB CUDA runtime and is precisely how
you get two CUDA runtimes in one venv). But adopting it as a platform means maintaining an export
pipeline for models transformers already serves natively. **Use ORT only where the weights are
ONNX-native and there is no torch alternative** (DWPose, MI-GAN, wd-tagger's ONNX twin), and
**default to `CPUExecutionProvider`** — for a preprocessor next to a diffusion model, 1–2 s on CPU
costs nothing and dodges both the VRAM question and the CUDA-symbol-conflict question for free.

**Deferred, not adopted: the VRAM LRU tier.** The integration note proposes a ~1.5 GB hot-model
LRU. Phase 0 measures whether per-call H2D actually costs 50 ms on *our* PCIe. If it does, the LRU
buys nothing and adds an eviction protocol. If H2D turns out to cost 500 ms, we add an opt-in LRU
with a hard budget and drop it to zero on any foreign lease acquisition. **Measure first; the
whole recommendation rests on that ratio holding, and no note measured it.**

---

## 4. License landmines — every non-permissive model, and how the gate handles it

`registry.py` already does the work. Three mechanisms: `commercial_ok: bool|"conditional"`,
`internal_only: bool`, and the validator that forces `commercial_ok=false` on any `license_id` in
`{"", "unknown", "unverified"}`. `agent_selectable(Intent.COMMERCIAL)` returns only
`commercial_ok is True and not internal_only`. Nothing new is needed.

| model | license | registry posture |
|---|---|---|
| Ultralytics YOLO (v8/11/26), YOLOv10/v12 | AGPL-3.0 | **never registered.** AGPL §13 obliges publishing the whole derivative's source if reachable over a network — and `media_generator` is. Apache alternatives are equal or better; there is no reason to take the risk. Gate the `ultralytics` pip package out at the venv level, not the registry level. |
| YOLOv9, YOLO-World, camie-tagger-v2 | GPL-3.0 | not registered (copyleft). |
| `briaai/RMBG-2.0` / `1.4` | bria-rmbg (NC) + **gated** | not registered. Also unfetchable unattended (401). |
| CodeFormer | NTU S-Lab 1.0 (NC) | not registered → **face-restore is declared unsupported**. |
| SUPIR, UltraSharp(V2), AnimeSharp | NC / CC-BY-NC-SA | not registered. |
| InsightFace buffalo_l / antelopev2 | MIT code, **models research-only** | **keep exactly where it is** — LoRA identity eval sits inside the NC grant. `commercial_ok: false, internal_only: true`. Add a comment in the YAML: several 2025–26 blogs claim InsightFace is permissive; they are **wrong** and contradict the upstream README. Nobody should "fix" this flag later. Pin a mirror+revision+checksum — the antelopev2 auto-download has repeatedly 404'd. |
| `jonathandinu/face-parsing` | NC (CelebAMask-HQ inheritance) | `commercial_ok: false`. **No clean commercial face-parsing option exists today** — flag as open, don't paper over. |
| DWPose (`dw-ll_ucoco_384.onnx`) | Apache code; **COCO-WholeBody data self-contradicts** (NC sentence + CC-BY-4.0 tag in one README) | `commercial_ok: false` pending a legal read. Conservative by choice, not by verified restriction. |
| `facebook/sam3` | custom SAM License, **gated** | not registered. Engineering is ready (`Sam3Model` imports); the blocker is purely legal. |
| Depth Anything V2 **Base/Large/Giant**, all of DA3 | CC-BY-NC-4.0 | not registered. **Only DA-V2-Small is Apache.** Do not trust HF's license *tag* for DA3 — it was wrong on `DA3-LARGE` and the org corrected it to CC-BY-NC. |
| Marigold depth + normals v1-1 | **openrail++** (verified — the notes say Apache) | if ever registered: own license class, `commercial_ok: "conditional"`. Not adopted; normals come from depth-gradient. |
| `Phips/4xNomosWebPhoto_RealPLKSR` | **cc-by-4.0** | `commercial_ok: true` + attribution carried in the entry + the C2PA stamp. |
| `Comfy-Org/Real-ESRGAN_repackaged` | **bsd-3-clause** | `commercial_ok: true`. |
| `ZhengPeng7/BiRefNet-matting`, `BiRefNet_lite` | **no license field** | `license_id: "unknown"` → validator forces `commercial_ok: false`. **This is why the default is `BiRefNet_dynamic` (MIT).** |
| `lllyasviel/Annotators` (HED/PiDi/lineart/MLSD/openpose) | **"other", undocumented** | permanently non-commercial even after conversion. Not registered. |
| IC-Light v1 | creativeml-openrail-m weights (Apache code) | own license class if adopted; `commercial_ok: "conditional"`. Do **not** inherit upstream's bundled RMBG-1.4. |
| DDColor | **unstated anywhere** | blocked on license alone, independent of format. |
| SDXL ControlNet-Union | Apache-2.0 | already registered. Note Flux Union Pro 2.0 is flux-dev-non-commercial — the *ControlNet* gates `commercial_ok` independent of every preprocessor license. |

**The trap to name once:** "code MIT" ≠ "weights commercial". Mask2Former's LICENSE is MIT and its
MODEL_ZOO says CC-BY-NC. InsightFace's code is MIT and its models are research-only. IC-Light's
code is Apache and its weights are OpenRAIL-M. `rembg` is MIT and can select BRIA's NC weights
from an MIT-looking API. **The registry asks about weights; only weights answer.**

---

## 5. Format landmines — the pickle gate, honestly

`LOADABLE_FORMATS = {"safetensors", "gguf"}`. `PICKLE_FORMATS = {"pickle","ckpt","bin","pt","pth"}`.
Extending the set requires an ADR amendment, by design: *"a data-entry error must not be able to
defeat the gate."*

**Adopt-now models, format by format — all clean, no conversion:**

| model | format | verified |
|---|---|---|
| `facebook/sam2.1-hiera-tiny` | safetensors | ✅ Hub API |
| `IDEA-Research/grounding-dino-tiny` | safetensors | ✅ |
| `ustc-community/dfine-small-coco` | safetensors | ✅ |
| `depth-anything/Depth-Anything-V2-Small-hf` | safetensors | ✅ |
| `usyd-community/vitpose-plus-base` | safetensors | ✅ |
| `PekingU/rtdetr_r50vd_coco_o365` | safetensors | ✅ |
| `ZhengPeng7/BiRefNet_dynamic` | safetensors | ✅ (+ `custom_code` — see below) |
| `smp-hub/upernet-convnext-tiny` | safetensors | ✅ |
| `florence-community/Florence-2-large-ft` | safetensors, **no remote code** | ✅ |
| `SmilingWolf/wd-eva02-large-tagger-v3` | safetensors + ONNX | ✅ |
| `Comfy-Org/Real-ESRGAN_repackaged` | safetensors, 66,857,836 B | ✅ file listing |
| `caidas/swin2SR-classical-sr-x4-64` | safetensors | ✅ |
| `cv2.Canny`, tile, repaint | **no weights at all** | n/a |

**Every phase-1 and phase-2 model is safetensors. Zero conversions are required to ship the
perception layer.** That is the single most important format finding in this plan, and it is the
opposite of what the surveys' framing implies.

**The `trust_remote_code` surface is a separate gate the ADR does not cover.** BiRefNet carries the
`custom_code` tag: weights pass ADR-074, but `AutoModelForImageSegmentation.from_pretrained(...,
trust_remote_code=True)` executes `birefnet.py` fetched from the Hub. That is arbitrary Python at
load, gated only on a revision pin — *and* it is the exact path that trips BiRefNet issue #285
(meta-tensor error on transformers 5.x; the maintainer's workaround is "downgrade to <5.0", which
we cannot do). **Decision: vendor `birefnet.py` + `BiRefNet_config.py` into
`lab/vision/loaders/_birefnet_vendored.py` at a pinned revision, and `safetensors.torch.load_file()`
the weights.** This removes the remote-code surface and the transformers-5 blocker in one move, and
it is the maintainer's own documented alternative. **Add remote-code to ADR-074 as a named policy:
allowed only with the modeling file vendored at a pinned revision.**

**The ONNX decision — and the argument the notes get wrong.** Three notes say "ONNX is protobuf, no
code execution on load, so it satisfies ADR-074's intent — just amend it." That is too quick.
Read the ADR's own stated principle in `registry.py`: the admitted formats are *"safe containers: a
declarative header + raw tensor blobs, with **nothing in the format's grammar that can name code to
run**."* **An ONNX file is not raw tensor blobs — it is a computation graph, and its grammar can
name code**: a node may declare an op in a non-standard domain (`com.microsoft`, a custom domain),
and the runtime resolves that name to a registered kernel. That cannot introduce *new* code, but it
is categorically different from safetensors, and it is not the property GGUF was admitted on.

**Recommendation: amend ADR-074 to admit ONNX as a third format, with a structural restriction that
restores the property** — reject any model whose graph declares an operator outside the standard
`ai.onnx` / `ai.onnx.ml` domains. This is mechanically checkable in ~15 lines with the `onnx`
package (**already installed in `.venv-diffusion`: onnx 1.22.0**), it runs in the registry's own
validator, and it keeps rule 2's thesis intact: a data-entry error cannot defeat the gate.

**What ONNX unlocks if admitted:** DWPose (the only realistic hand+face conditioning path — but
`commercial_ok: false` on the COCO-WholeBody read anyway), MI-GAN (27 MB, MIT, official export —
the best cost/benefit item in the survey), wd-tagger on CPU at zero VRAM, BEN2's fallback path.
**Nothing in phase 1 or 2 needs it.** So: do the amendment in phase 3, when MI-GAN and DWPose are
the actual asks — not speculatively. And **refuse the TorchScript variants**
(`hr16/DWPose-TorchScript-BatchSize5/*.torchscript.pt`) — TorchScript is pickle-adjacent and must
stay refused.

**Is conversion honest?** Sometimes, and the test is the license, not the format. For an
MIT/Apache pickle (OneFormer, MTEED, NAFNet, pixai-tagger, SEA-RAFT), re-serialization is licensed,
the pickle is never loaded by prod (only by a one-shot conversion in a throwaway container with no
network and no host mounts), and we register *our* artifact with provenance (source repo + revision
+ conversion date + sha256). That is ADR-074 satisfied in substance, and the residual risk — the
conversion step itself unpickles untrusted data — is real and must be contained, not waved at.
For an unlicensed or "other"-licensed pickle (`lllyasviel/Annotators`, big-lama, DDColor,
ShadowFormer), **conversion is laundering** — it converts an obvious blocker into a subtle one.
**Skip those.** The gate is doing its job; the answer is to accept the gap, not to route around it.

---

## 6. Phased build plan

Ordering principle: the ControlNet preprocessors unblock 8 already-written conditioning slots that
have never once been exercised; the agent's eyes unblock real workflows. Do both first.
Every phase has an e2e that would *fail* if the phase were fake.

### Phase 0 — Foundations + the measurement the design rests on (1 build session)
**Deliverables:** `packages/lab-vision` scaffold; move `registry.py` → `lab.platform.model_registry`
with a re-export shim in `lab.diffusion.registry`; `ops/` (canny, tile, mask_ops, palette,
skeleton) pure + unit-tested; opencv-python-headless into `.venv-diffusion`; **the load-cost
benchmark**: `from_pretrained` cold vs warm-process H2D for DA-V2-Small / SAM2.1-tiny /
GDINO-tiny / BiRefNet_dynamic, peak-VRAM captured.
**Agent team:** 1 (single committer — this touches the DAG).
**Gates:** `just check` green; the shim keeps every existing lab-diffusion import working.
**E2E that proves it:** the benchmark prints the 1–4 s vs ~50 ms table on *our* PCIe. **If H2D is
not ≥10× cheaper than `from_pretrained`, the §3 sidecar design is wrong and phase 2 changes.**
This is the one place I am consuming an unmeasured claim, so it gets measured before it's built on.

### Phase 1 — ControlNet preprocessors: 7 of 8 union indices, zero pickle (2 sessions)
**Deliverables:** `lab/vision/control.py` exposing `preprocess(image, kind) → PIL.Image`;
loaders for DA-V2-Small, upernet-convnext-tiny, RT-DETR+ViTPose; the COCO17→OpenPose18 converter
(**synthesize Neck as the shoulder midpoint — the #1 conversion bug**) and `draw_bodypose` matching
`controlnet_aux`'s verified convention (18-kpt order, the 17-entry `limbSeq`, the 18 fixed RGB
limb colors, `stickwidth=4` filled ellipses at 60% intensity, black canvas); depth-gradient →
normals in ScanNet convention; 4 registry YAMLs. `controlled_t2i.py` gains a `control_signals`
entry that accepts `kind` + a *source image* and preprocesses in-band.
**Agent team:** 2 parallel (preprocessors / skeleton+conventions), 1 committer.
**Gates:** `just check`; every `CONTROL_UNION_INDEX` key either resolves to a preprocessor or
raises a *named* `UnsupportedControlType` — never a silent wrong image.
**E2E that proves it:** for each of canny / depth / normal / openpose / segment / tile / repaint:
`source image → preprocess → controlled_text_to_image → generated image`, and **assert the output
follows the control**, not merely that it ran. Concretely for canny: re-run Canny on the *generated*
image and require edge-map IoU with the control above a floor. A pipeline that ignores its control
signal produces a plausible image and passes a smoke test — the IoU is what makes this real.

### Phase 2 — The perception sidecar + the agent's eyes (2 sessions)
**Deliverables:** `lab/vision/service.py` (RAM-resident pool, zero idle VRAM, lease-per-call,
peak-VRAM per call, labjobs card, `systemd-run -p MemoryMax=12G` user unit); `client.py`;
SAM 2.1-tiny + Grounding-DINO-tiny + D-FINE-small loaders; **host UDS routes**
`/segment /detect /measure /depth /caption /tag /ocr /remove_background /upscale` on
`lab.diffusion.service` (or a sibling socket) — which also closes the four existing
`HostRouteUnavailable` gaps for `upscale`/`cutout`/`score`.
**Agent team:** 2 parallel (service+pool / loaders), 1 committer.
**Gates:** `just check`; **`nvidia-smi` shows the sidecar at 0 MB between calls** (this is the
ADR-076 claim — assert it, don't assert-by-comment); a diffusion job started mid-perception-load
still gets the lease.
**E2E that proves it:** *"detect → count → compare to the VLM critic which we PROVED cannot
count."* Generate N images with prompts naming an exact count ("three red apples on a table"),
run `detect("apple")` and `critique_image`, and **tabulate detector-count vs VLM-count vs
ground-truth-prompt-count.** The expected result — the detector is right and the critic is not —
is the finding that justifies the whole tool. If the critic wins, we learn something better.

### Phase 3 — Cutout, upscale, understanding: kill the two silent fallbacks (2 sessions)
**Deliverables:** `cutout.py` rewritten on vendored BiRefNet_dynamic (delete `rembg_available()`,
delete the rembg dep); `upscale.py` rewritten on Real-ESRGAN safetensors + Swin2SR (delete the
`realesrgan`/`basicsr` import path and the `model_path=None` fetch; **the PIL-lanczos fallback
becomes a loud error, not a `method=` string nobody reads**); Florence-2-large-ft +
wd-eva02-tagger loaders; tiling + overlap-blend owned by `upscale.py` regardless of backend
(the OOM is the 4096² output tensor, not the weights).
**Agent team:** 2 parallel, 1 committer.
**Gates:** `just check`; `cutout` and `upscale` have **no code path that returns a
not-actually-processed artifact**.
**E2E that proves it:** *"SAM mask → inpaint that respects it."* `detect("mug")` →
`segment(box)` → dilate → `edit_image(mask)` → assert the edit is confined to the mask (pixel-diff
outside the mask below a floor). Plus: a hair-heavy portrait through cutout, composited on a flat
background, with the alpha histogram showing a real soft edge rather than a binary one.

### Phase 4 — Video + the ONNX amendment + the conversion program (2 sessions, conditional)
**Deliverables:** ADR-074 amendment (ONNX + the standard-domain-only validator + the
remote-code-must-be-vendored policy); SAM 2.1 video track; scenedetect-headless; the quarantined
converter (throwaway container, no network, no host mounts, `weights_only=True`, sha256 +
provenance out); MI-GAN ONNX; MTEED/Anyline → index 2; pixai-tagger.
**Gates:** the ONNX validator rejects a synthetic custom-op model in a unit test.
**E2E:** MI-GAN erase on a real photo vs SDXL-inpaint erase, side by side — the point is to show
they solve *different* problems, which is the claim justifying both.

### Phase 5 — Deferred / conditional
VQAScore `clip-flant5-xl` (orthogonal scorer, swap-only); SeedVR2-3B GGUF; ViTMatte refine
cascade; mm-grounding-dino upgrade; OneFormer conversion. Each gated on a phase-1–3 measurement
showing the current tier is the binding constraint.

**Not scheduled, deliberately:** face restore (no permissive option), face parsing (NC only),
face recognition beyond the existing NC-grant eval use (permissive alternatives unverified — the
one secondary source proposing them also contained a verifiably false claim about InsightFace),
relight, colorize, shadow removal, stabilization.

---

## 7. Agent tool surface

`media_generator` runs containerized (ADR-039), **gets no GPU**, and reaches a host UDS socket.
So every perception model is on the *host* side of that socket — the sidecar and the container
never share an address space. The body's tools stay thin wrappers over `MediaBackend`, exactly as
today. Nine new tools, taking the surface from 7 to 16:

```python
segment(image, *, points=None, boxes=None, text=None) -> {masks:[{rle, area, bbox, score}], method}
    # SAM 2.1. `text` routes via Grounding-DINO boxes → SAM (Grounded-SAM, two Apache models).

detect(image, *, query, threshold=0.3) -> {objects:[{label, bbox, score}], count, model}
    # Grounding-DINO-tiny (open-vocab) or D-FINE (closed-set COCO-80 when query ∈ COCO).
    # `count` is the load-bearing field: an auditable integer, not a VLM's guess.

measure(image, *, target=None, bbox=None) -> {bbox, area_px, area_frac, centroid,
                                              relative_size, depth_rank|None}
    # Derived from mask/box (+ optional DA-V2 depth for near/far ordering). No new weights.

depth(image, *, output="map"|"stats") -> {sha256, near_is_white: True, model}
    # DA-V2-Small. Relative → min-max normalize, NO inversion. Doubles as the `depth` control.

remove_background(image, *, tier="quality") -> {sha256, alpha_mean, method}
    # BiRefNet_dynamic. Replaces `cutout`; keep `cutout` as a deprecated alias for one release.

upscale(image, *, scale=4, model="realesrgan") -> {sha256, method, width, height}
    # EXISTS — rewire to Real-ESRGAN safetensors. `method` never silently says pil-lanczos again.

caption(image, *, detail="brief"|"detailed") -> {text, model}
    # Florence-2-large-ft <CAPTION>/<DETAILED_CAPTION>.

tag(image, *, threshold=0.35) -> {tags:[{tag, prob, category}], model}
    # wd-eva02-v3. Calibrated per-tag probabilities — the thing a VLM structurally cannot give.

ocr(image, *, with_regions=False) -> {text, regions:[{text, bbox}]|None}
    # Florence-2 <OCR>/<OCR_WITH_REGION>. Free with the captioner.
```

**Not exposed to the agent:** `preprocess(kind)`. Control-image production is an *implementation
detail of generation*, not a decision the model should make — it belongs inside
`controlled_text_to_image`'s `control_signals`, where the kind is already declared. Exposing it
would let the model hand a depth map to the canny slot, which produces a confidently wrong image
and no error.

**Not exposed:** anything `commercial_ok: false`. The pool gate already does this for model
selection; the *tool* surface needs the same discipline — a tool whose only backend is NC (face
parse, DWPose full-body) must not exist in the commercial-intent tool list. Build `build_tools()`
to take `intent` and filter, mirroring `Registry.agent_selectable`.

**`restore_face` is deliberately absent.** No permissive backend exists. A tool that silently does
nothing is worse than a missing tool.

---

## 8. Risks — what will actually bite us

**1. Preprocessor output conventions — the #1 silent-garbage risk, and it produces no error.**
Every one of these is a coherent, confidently-wrong image, never an exception:
- **Depth polarity.** Relative models (DA-V2-Small) emit inverse-depth: higher = nearer →
  min-max normalize, **no inversion**, near=white. Metric models emit meters: higher = *farther* →
  must invert. **Same API shape, opposite polarity.** We adopt Small (relative) precisely to avoid
  the metric trap; if anyone ever adds a Metric variant, this is where it breaks.
- **Edge inversion.** Detectors emit white-on-black; human sketches are black-on-white. The WebUI's
  "invert (from white bg & black line)" preprocessor exists solely for this. Also: near-white
  lines may fall under the detection floor entirely.
- **Normals axis signs.** ScanNet protocol: blue=front, red=left, green=top. A flipped sign is
  invisible in review. Our depth-gradient path must be validated against a rendered ground-truth
  normal pass, not eyeballed.
- **The OpenPose Neck joint.** COCO-17 has no Neck; OpenPose-18 index 1 is Neck. Forgetting to
  synthesize it (shoulder midpoint) yields a skeleton the ControlNet was never trained on, and
  limb colors are *not decorative* — the color encodes limb identity.
- **SAM masks into a seg-ControlNet.** SAM is class-agnostic and emits no palette; the seg slot
  wants an ADE20K-150 palette image. Feeding SAM masks there will not work and will not complain.
**Mitigation:** every convention lives in `ops/` as a pure function with a unit test asserting the
convention (polarity, palette id→RGB, limbSeq/colors table, Neck synthesis), and phase 1's e2e
asserts control-following by IoU rather than by "it produced an image."

**2. The load-cost ratio is unmeasured.** §3 rests entirely on `from_pretrained` (1–4 s) being
≥10× H2D (~50 ms). Both figures are estimates from PCIe bandwidth and typical init cost — **no
note measured either on this box.** Phase 0 measures them before phase 2 builds on them.

**3. Runtime downloads that dodge revision pinning.** This is how the CV ecosystem ships:
`controlnet_aux` fetches from `lllyasviel/Annotators` at first call with no pin; `rembg` pulls
`.onnx` into `~/.u2net/` from GitHub releases and ships `MODEL_CHECKSUM_DISABLED` as an escape
hatch; `insightface` auto-downloads (and has repeatedly 404'd); torchvision's RAFT lands `.pth` in
the hub cache. **Every one of these bypasses the registry — the single place license and
provenance policy is enforced.** Mitigation: `pin_hf_cache()` on every loader, `revision=` on every
`from_pretrained`, and a test that fails if a loader can reach the network without a pinned
revision. Reject any dependency whose weights arrive at first *call* rather than at install.

**4. Torch/venv fights.** `uv sync --all-packages` has twice stripped or reinstalled `.venv`
packages with permissions containers can't read; adding opencv + segmentation-models-pytorch +
(later) onnxruntime to `.venv-diffusion` is exactly the shape that has broken this venv before.
`mediapipe`'s protobuf/numpy pins are a known conflict source with a modern transformers stack —
**verify in a throwaway venv before touching `.venv-diffusion`** (and we're not adopting mediapipe,
so the cheapest mitigation is: don't). `onnxruntime-gpu[cuda,cudnn]` pulls a second CUDA runtime —
never install the extra; import torch first or call `preload_dlls()`.

**5. Grounding DINO fp16 is broken.** transformers #32672 ("mat1 and mat2 must have the same
dtype, Float vs Half") was opened 2024-08 and **is still open**. We're Ampere → use bf16 or plain
fp32. Do not assume `.half()` works. At 172M params, fp32 costs nothing.

**6. Temporal flicker.** Per-frame SISR hallucinates independent high-frequency detail every frame;
Real-ESRGAN per-frame is the canonical offender. Only a real spatio-temporal VSR model *solves*
it (SeedVR2). Flow-guided warping and 3-tap smoothing reduce it. **Log the limitation; do not
adopt MatAnyone to fix it** (NC + pickle).

**7. The sidecar becomes the new OOM.** A RAM-resident pool that grows unbounded is the failure
mode this box already has three scars from. The `MemoryMax` cap is not optional, and the pool needs
a max-model count with LRU *eviction from RAM*, not just from VRAM.

**8. Scope creep into the NC swamp.** Face restore, face parsing, face recognition, colorize,
relight and shadow removal are all individually tempting and all individually NC or unlicensed.
The honest posture is a declared gap. **A capability we cannot ship commercially is a capability
we should not build a tool for** — build the tool the day the license exists, not before.

---

## Summary of decisions

1. **New `lab-vision` package** below `lab-diffusion`, depending only on `lab-core`+`lab-platform`;
   move the ADR-074 registry down to `lab-platform` as lab-wide policy.
2. **Persistent RAM-resident perception sidecar, zero idle VRAM**, lease-per-call, memory-capped.
   Not process-per-job (10 s/turn of pure loading). Not ONNX-as-platform. ADR-076 rule 4 gets
   scoped to generative loads; rules 1–3 are satisfied as written.
3. **7 of 8 ControlNet union indices with zero pickle and zero license risk**, from two new
   downloads (DA-V2-Small, upernet-convnext-tiny) plus RT-DETR+ViTPose and pure-cv2 ops.
   Index 2 (hed/pidi/scribble) gets an honest Canny-derived approximation now and MTEED later.
4. **Every phase-1/2/3 model is safetensors.** No conversion is needed to ship the layer.
   Conversion is reserved for MIT/Apache pickles in phase 4, and is refused for
   unlicensed/"other" ones — where it would be laundering, not remediation.
5. **ONNX in phase 4 with a standard-domain-only validator**, not a bare amendment: an ONNX graph
   *can* name code, which is exactly the property GGUF was admitted for lacking.
6. **BiRefNet_dynamic (MIT), not BiRefNet-matting (no license field).** **Depth-gradient normals
   (Apache), not Marigold (openrail++).** Both corrections found by verification, not inherited.
7. **Nine new agent tools**, host-side, intent-filtered. `restore_face` deliberately absent.
