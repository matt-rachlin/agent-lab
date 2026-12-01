---
doc_id: vision-toolbox-survey-2026-07-15-integration-serving
title: 'Integration + serving: 20+ small models on one shared 12GB card'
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

# Integration & Serving Layer for a CV/Perception Toolbox on One 12 GB Card

**Date:** 2026-07-15 · **Target:** RTX 3080 Ti (12 GB, sm_86), torch 2.9.1+cu128, transformers 5.13.1, diffusers 0.39.0 · **Gate:** ADR-074 (safetensors/GGUF only, no pickle), license tracked per model.

---

## Bottom line

1. **Go transformers-native for ~80% of the control types.** In 2026 transformers covers depth, pose, detection (closed + open-vocab), segmentation, mask-generation and even super-resolution with `AutoModelFor*` + safetensors + `revision=` pinning. This buys ADR-074 compliance for free.
2. **`controlnet_aux` is an ADR-074 blocker, not a solution.** Its runtime downloads come from `lllyasviel/Annotators`, which is **100% pickle** (`.pth`/`.pt`/`.ckpt`, zero safetensors) and `license: other`. Adopting it means unpinned pickle downloads at runtime — exactly the failure mode the registry gate exists to prevent.
3. **Run a persistent perception sidecar, not process-per-job.** Your 93%-load-cost figure is the whole argument: for 50 MB–2 GB models the load is the job. Keep the pool **RAM-resident** (64 GB holds all of it) and pay only H2D transfer per call.
4. **ONNX Runtime is a real escape hatch and it does NOT fight torch** — but use it as a targeted fallback (DWPose, edge detectors), not a second platform.

---

## (a) transformers AutoModelFor* coverage in 2026

Verified pipeline tasks with vision `AutoModelFor*` classes: `image-classification`, `image-segmentation`, `object-detection`, `zero-shot-object-detection`, `depth-estimation`, `image-feature-extraction`, `keypoint-matching`, `zero-shot-image-classification`, plus `mask-generation` ([pipelines docs](https://huggingface.co/docs/transformers/main/en/main_classes/pipelines)). Note the naming trap: it is **`keypoint-matching`** (two-image correspondence), *not* `keypoint-detection` — human pose comes from VitPose's own class, not a generic pipeline.

What's now native and maps onto your 13 declared control types:

| Control type | Transformers-native path | License | Status |
|---|---|---|---|
| depth | `depth-anything/Depth-Anything-V2-Small-hf` (`AutoModelForDepthEstimation`) | **Apache-2.0** (Small only) | ADOPT |
| openpose | `usyd-community/vitpose-base-simple` (VitPose, in transformers since v4.48) | **Apache-2.0** | ADOPT |
| segment | `facebook/sam2.1-hiera-tiny` (`Sam2Model`, `mask-generation` pipeline) | **Apache-2.0** | ADOPT |
| detect (agent eyes) | `IDEA-Research/grounding-dino-tiny` (`AutoModelForZeroShotObjectDetection`) | **Apache-2.0** | ADOPT |
| cutout/matting | `ZhengPeng7/BiRefNet` (`AutoModelForImageSegmentation`) | **MIT** | ADOPT (caveat below) |
| upscale | `caidas/swin2SR-classical-sr-x4-64` (`Swin2SRForImageSuperResolution`) | **Apache-2.0** | ADOPT |
| canny | OpenCV `cv2.Canny` — no model at all | n/a | ADOPT (trivial) |
| hed/pidi/scribble/lineart/normal/mlsd | **no transformers-native equivalent** | — | GAP |
| tile/repaint | no model needed (resize / mask ops) | n/a | trivial |

**License landmines found:**
- **Depth Anything V2 Base/Large/Giant are CC-BY-NC-4.0** — only **Small (25M) is Apache-2.0** ([DepthAnything#320](https://github.com/DepthAnything/Depth-Anything-V2/issues/320)). Your `commercial_ok` pool gets Small only.
- **SAM 3** (released 2025-11-19; SAM 3.1 on 2026-03-27, [Meta](https://ai.meta.com/blog/segment-anything-model-3/)) is `license: other` on [facebook/sam3](https://huggingface.co/facebook/sam3) and is 0.9B params. Its promptable-concept-segmentation ("yellow school bus" → all instances) is genuinely the agent-eyes primitive you want, but it is **not permissive and not small**. Keep **SAM 2.1 (Apache-2.0, 39M)** as the commercial-pool default; register SAM 3 as research-only if at all.
- **`briaai/RMBG-2.0` is non-commercial** (weights open for non-commercial only; commercial requires a BRIA agreement — [model card](https://huggingface.co/briaai/RMBG-2.0)). Its architecture is BiRefNet; go straight to **MIT-licensed BiRefNet** instead and skip rembg entirely.
- SegFormer (`nvidia/*`) and `facebook/mask2former` carry restrictive/NC-flavoured terms — treat as license-caution, verify per checkpoint before adding to the agent-selectable pool. *(Not fully verified here — search returned NVIDIA's NGC/TAO repackage, which is a different artifact from the HF checkpoints.)*

**Caveat on BiRefNet:** loads via `trust_remote_code=True`. That's not pickle (weights are safetensors, so ADR-074 passes), but it *is* arbitrary Python executed at load. If your gate treats remote code as equivalent risk, vendor the modeling file at a pinned revision.

---

## (b) controlnet_aux / comfyui_controlnet_aux — the hidden-download problem

Two different packages, and the version numbers get conflated:
- **`controlnet-aux` (PyPI, HF-maintained)**: latest **0.0.10, published 2025-05-08**; Apache-2.0 package license; bundles canny, depth_leres, depth_midas, lineart_anime, mediapipe_face, mlsd, normal_bae, openpose, scribble_hed, softedge_pidinet, dwpose and more ([PyPI](https://pypi.org/project/controlnet-aux/)). Metadata still declares Python 3.7–3.9 — a smell for a 3.12 venv. **14 months without a release** = effectively maintenance-only.
- **`comfyui_controlnet_aux` (Fannovel16)**: the actively-developed one, but it's a ComfyUI custom node, not a library.

**The blocker is the weights, not the code.** `controlnet_aux` is described by its own authors as lllyasviel's annotators "connected to the Hugging Face Hub" — and [`lllyasviel/Annotators`](https://huggingface.co/lllyasviel/Annotators) contains **only pickle**: `ControlNetHED.pth` (29.4 MB), `table5_pidinet.pth` (2.87 MB), `body_pose_model.pth` (209 MB), `sk_model.pth`/`sk_model2.pth` (lineart), `mlsd_large_512_fp32.pth`, `ZoeD_M12_N.pt` (1.44 GB), `dpt_hybrid-midas-501f0c75.pt`, `RealESRGAN_x4plus.pth`, `lama.ckpt`, `*_oneformer_*.pth` (950 MB each). **Zero safetensors. License: "other"** (undocumented on the card).

So `controlnet_aux` fails you three ways at once: (1) pickle-only → ADR-074 refuses; (2) downloads happen **at first call with no revision pin** → your registry never sees them; (3) unclear license on the weights → can't populate `commercial_ok`.

**Verdict: do not adopt as a runtime dependency.** Optionally vendor it *offline* as a one-time conversion source: load a `.pth` in a throwaway container, re-serialize to safetensors, register with a pinned source-revision + sha256. That converts a runtime hazard into an auditable artifact.

**Partial ONNX escape:** DWPose (the good openpose replacement) is distributed as ONNX — `yzd-v/DWPose/yolox_l.onnx` (bbox) + `yzd-v/DWPose/dw-ll_ucoco_384.onnx` (pose) ([comfyui_controlnet_aux](https://github.com/Fannovel16/comfyui_controlnet_aux)). Note the alternative `hr16/DWPose-TorchScript-BatchSize5/*.torchscript.pt` is **TorchScript = pickle-adjacent → refuse**; take the `.onnx`. Given VitPose is Apache-2.0 and transformers-native, VitPose is still the better first choice; DWPose is the fallback if you need hands+face keypoints.

**Residual gap:** hed / pidi / scribble / lineart / normal_bae / mlsd have **no permissive, safetensors-native, transformers-hosted source** as of today. Options ranked: (1) drop them — canny + depth + pose covers most real ControlNet use; (2) offline-convert to safetensors and self-host under your own repo id; (3) implement classical substitutes (Canny/Sobel/DoG for scribble; depth-gradient → normals, which gets you `normal` from Depth Anything for free with no new model).

---

## (c) ONNX Runtime as a torch-fight-free path

**The dependency-conflict fear is unfounded — this is the key fact.** `onnxruntime-gpu` does not depend on torch and will not downgrade it. Better: it can **reuse PyTorch's own CUDA/cuDNN libraries** — "when installing PyTorch with CUDA support, the necessary CUDA and cuDNN DLLs are included, eliminating the need for separate installations", via simply importing torch first or calling `onnxruntime.preload_dlls()` ([CUDA EP docs](https://onnxruntime.ai/docs/execution-providers/CUDA-ExecutionProvider.html)). Avoid the `onnxruntime-gpu[cuda,cudnn]` extra — that pulls a *second* set of `nvidia-*` wheels (~2-3 GB) and is exactly how you get two CUDA runtimes in one venv.

Compatibility: CUDA 12.x is the PyPI default since ORT 1.19.0; ORT builds against **CUDA 12.x + cuDNN 9.x**, and any CUDA 12.x is compatible — so **cu128 is fine** ([install docs](https://onnxruntime.ai/docs/install/)). ORT 1.27.0 is the current release (2026-06-18, per PyPI — *secondary source, treat as approximate*). cuDNN 8 vs 9 builds are mutually incompatible; torch 2.9 ships cuDNN 9, so you're on the right side.

**Revision pinning: yes, trivially.** ONNX files are ordinary Hub files — `hf_hub_download(repo_id, filename, revision=<sha>)` pins them identically to safetensors. ADR-074 concerns pickle deserialization; **ONNX is protobuf, no code execution on load**, so it should be an *allowed* format alongside safetensors/GGUF. Recommend an explicit ADR-074 amendment saying so, otherwise you'll re-litigate this per model.

**Where ORT wins:** small fixed-shape CV models (YOLOX bbox, DWPose, edge detectors), no torch module code needed, ~50-100 MB memory footprint per session, fast init. **Where it loses:** dynamic shapes, anything transformers already covers (you'd be maintaining an export pipeline for nothing).

---

## (d) Model swapping: the real cost model

**Numbers first.** Full ADOPT-NOW pool ≈ **1.7 GB fp16 on disk**: DA-V2-Small (~50 MB), SAM2.1-tiny (~78 MB), VitPose-base (~180 MB), Swin2SR-x4 (~25 MB), Grounding-DINO-tiny (~350 MB), BiRefNet (~440 MB). Even 20 such models is **~5-8 GB — which fits in 64 GB RAM many times over, but not on a 12 GB card next to SDXL (~7-10 GB peak).**

**Your 93% number decomposes into three costs, and they are not equal:**
| Stage | Cost for a ~400 MB model | Avoidable by… |
|---|---|---|
| disk → CPU (safetensors mmap) + `from_pretrained` init (module graph, weight assign) | **~1-4 s** | keeping the object alive in a persistent process |
| CPU → GPU H2D transfer | **~30-80 ms** (pinned, ~12 GB/s PCIe 3.0 x16) | keeping it VRAM-resident |
| actual inference | 20-150 ms | — |

The gap between rows 1 and 2 is ~50×. **That's the whole design:** you do not need models VRAM-resident, you need them **process-resident**. A persistent sidecar that holds every model in CPU RAM and does `model.to('cuda', non_blocking=True)` per call turns a 3 s cold start into ~50 ms — while consuming **zero idle VRAM**, which is what lets it coexist with diffusion.

**Recommendation: persistent perception sidecar service.**
- One long-lived process, `torch.inference_mode()`, fp16 (or bf16 — sm_86 supports it) weights.
- **Two-tier pool:** all models pinned in CPU RAM (`pin_memory()` for the H2D fast path); a **VRAM LRU with a hard budget (default ~1.5 GB, configurable)** holding the 2-3 hottest models resident.
- **Eviction on pressure:** expose an `/unload_all` endpoint + honour your existing GPU lease/`gpu_probe`. When a diffusion job takes the lease, the sidecar drops its VRAM tier to 0 (`del` + `torch.cuda.empty_cache()`) and falls back to per-call H2D at 50 ms. **No OOM, no contention, no restart.** This is the property process-per-job cannot give you.
- Keep **process-per-job for diffusion** (unchanged — multi-GB loads, low call frequency, VRAM must be freed hard). The asymmetry is correct and principled: diffusion is load-rare/compute-heavy, perception is load-frequent/compute-trivial.
- Memory-cap the sidecar (`systemd-run --scope -p MemoryMax=`) per the box's OOM history.

**Why not process-per-job for perception:** at ~2-4 s load per call, a media_generator agent doing detect→segment→measure pays 10 s of pure loading per turn. That is the difference between an agent that can see and one that won't be called.

## (e) Batching

Honest assessment: **low priority, don't build it first.** These models are small and calls arrive one-at-a-time from an agent loop; batch=1 latency is already 20-150 ms. Batching helps only in the video/multi-frame case (per-frame depth or pose over a clip), where it's genuinely worth it: transformers image processors accept lists and return batched tensors natively, so `pipe(list_of_frames, batch_size=4)` is free to try. Cap batch at 4-8 — VRAM, not throughput, is your scarce resource, and activation memory for 1024×1024 inputs grows fast. For ONNX, batching requires the export to have dynamic batch axes; the stock DWPose/YOLOX exports mostly don't (hence the separate `-BatchSize5` TorchScript repo, which you're refusing anyway). Prefer: **fp16 + `channels_last` + resolution caps** — larger wins than batching, for a fraction of the work.

---

## Concrete architecture recommendation

1. **Amend ADR-074 to allow `.onnx`** (protobuf, no code exec) alongside safetensors/GGUF. Separately, decide the `trust_remote_code` policy (BiRefNet needs it) — recommend "allowed only with vendored modeling file at a pinned revision".
2. **Register the 6 ADOPT-NOW models** (below), all transformers-native, all safetensors, all revision-pinned, `commercial_ok=true` for all six.
3. **Ship `lab-perception` as a persistent sidecar**: RAM-resident pool + VRAM LRU (~1.5 GB budget) + lease-aware `unload_all`. Reuse the existing labjobs card + gpu_probe.
4. **Wire the 13 control types**: canny(cv2) / depth(DA-V2-S) / normal(from depth gradient) / openpose(VitPose) / segment(SAM2.1) / tile+repaint(pure ops) = **6 of 13 with zero pickle**. Declare hed/pidi/scribble/lineart/mlsd **unsupported** until offline-converted — better an honest registry than a lying one.
5. **Give media_generator eyes**: `detect(image, "text query")` → Grounding-DINO-tiny; `segment(image, box|point)` → SAM2.1; `measure()` → derive from mask/box + depth. That's the whole perception surface in ~470 MB.
6. **Delete the rembg path**; replace cutout with BiRefNet. **Delete the PIL-lanczos silent fallback**; replace with Swin2SR and make the fallback loud.

---

## Sources

- [HF transformers — pipelines reference](https://huggingface.co/docs/transformers/main/en/main_classes/pipelines) — primary; authoritative list of vision tasks + `AutoModelFor*` classes.
- [HF transformers — SAM2 model doc](https://huggingface.co/docs/transformers/model_doc/sam2) / [modeling_sam2.py @ v5.1.0](https://github.com/huggingface/transformers/blob/v5.1.0/src/transformers/models/sam2/modeling_sam2.py) — primary; SAM2 native since 2025-08-14, present in the v5.x line you run.
- [facebook/sam2.1-hiera-tiny](https://huggingface.co/facebook/sam2.1-hiera-tiny) — primary model card; Apache-2.0, 39M, safetensors.
- [facebook/sam3](https://huggingface.co/facebook/sam3) — primary; `license: other`, 0.9B, `Sam3Model` in transformers.
- [Meta — SAM 3 / 3.1 blog](https://ai.meta.com/blog/segment-anything-model-3/) — vendor primary; release dates 2025-11-19 / 2026-03-27.
- [lllyasviel/Annotators file tree](https://huggingface.co/lllyasviel/Annotators/tree/main) — primary; the pickle-only evidence, load-bearing for the controlnet_aux verdict.
- [controlnet-aux on PyPI](https://pypi.org/project/controlnet-aux/) — primary; v0.0.10, 2025-05-08, Apache-2.0, preprocessor list.
- [Fannovel16/comfyui_controlnet_aux](https://github.com/Fannovel16/comfyui_controlnet_aux) — primary repo; DWPose ONNX vs TorchScript sources.
- [ONNX Runtime — CUDA EP](https://onnxruntime.ai/docs/execution-providers/CUDA-ExecutionProvider.html) + [install](https://onnxruntime.ai/docs/install/) — primary; CUDA 12.x/cuDNN 9 matrix, torch-CUDA-lib reuse, `preload_dlls()`.
- [DepthAnything-V2 issue #320](https://github.com/DepthAnything/Depth-Anything-V2/issues/320) — maintainer thread; Small=Apache-2.0, Base/Large/Giant=CC-BY-NC-4.0.
- [depth-anything/Depth-Anything-V2-Small-hf](https://huggingface.co/depth-anything/Depth-Anything-V2-Small-hf) — primary model card.
- [ZhengPeng7/BiRefNet](https://huggingface.co/ZhengPeng7/BiRefNet) — primary; MIT, `AutoModelForImageSegmentation` + `trust_remote_code`.
- [briaai/RMBG-2.0](https://huggingface.co/briaai/RMBG-2.0) — primary; non-commercial license.
- [usyd-community/vitpose-base-simple](https://huggingface.co/usyd-community/vitpose-base-simple) + [VitPose doc](https://huggingface.co/docs/transformers/v4.48.2/model_doc/vitpose) — primary; Apache-2.0, native since v4.48.
- [IDEA-Research/grounding-dino-tiny](https://huggingface.co/IDEA-Research/grounding-dino-tiny) — primary; Apache-2.0, `AutoModelForZeroShotObjectDetection`.
- [caidas/swin2SR-classical-sr-x4-64](https://huggingface.co/caidas/swin2SR-classical-sr-x4-64) — primary; Apache-2.0, safetensors, transformers-native SR.
- [uwg/upscaler](https://huggingface.co/uwg/upscaler/tree/main/ESRGAN) / [GraydientPlatformAPI/safetensor-upscalers](https://huggingface.co/GraydientPlatformAPI/safetensor-upscalers/tree/main) — community re-uploads; safetensors ESRGAN exists but licenses/provenance unverified.

## Confidence + gaps

**High confidence:** the pickle verdict on `lllyasviel/Annotators` (file tree read directly); the Apache/MIT/NC licenses on all six ADOPT picks (model cards read directly); ONNX-Runtime/torch coexistence (primary docs); transformers task coverage.

**Medium:** ORT 1.27.0 / 2026-06-18 (PyPI listing via search snippet, not fetched); the official CUDA EP matrix is only documented through 1.20.x, so 1.21-1.27 CUDA 12.x support is inferred from the stated "any CUDA 12.x" compatibility rule.

**Unverified / gaps:** (1) exact fp16 disk sizes are computed from param counts, not measured. (2) The 1-4 s load vs ~50 ms H2D figures are **estimates from PCIe bandwidth and typical `from_pretrained` cost — benchmark these on m-box before committing to the sidecar design; the whole recommendation rests on that ratio holding.** (3) SegFormer/Mask2Former/OneFormer licensing is genuinely unresolved — search conflated NVIDIA's NGC/TAO repackage with the HF checkpoints; verify per checkpoint before use. (4) Whether `controlnet_aux` 0.0.10 actually imports on Python 3.12 (metadata says 3.7-3.9) — untested, and moot given the recommendation to reject it. (5) No source found for a permissive safetensors HED/PiDiNet/lineart — I believe this gap is real, but absence of evidence is weaker than the positive findings above.
