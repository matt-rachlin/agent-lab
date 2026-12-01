---
doc_id: vision-toolbox-survey-2026-07-15-matting-bgremoval
title: 'Matting + background removal'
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

# Background Removal + Matting — 2026 Landscape Survey

**Date:** 2026-07-15 · **Target:** RTX 3080 Ti (12 GB, sm_86), torch 2.9.1+cu128, transformers 5.13.1, diffusers 0.39.0
**Consumer:** `cutout.py` (currently wraps uninstalled `rembg`), ControlNet preprocessor layer, `media_generator` body perception tools

---

## Bottom line

**Adopt BiRefNet (MIT, safetensors, ~220 M params) as the cutout backbone — but load it via vendored model code, not `trust_remote_code`, and not via `rembg`.** BiRefNet is the 2026 quality/licence/size sweet spot: MIT, safetensors-native, ~440 MB fp16 weights, ~3.5 GB inference VRAM at 1024² fp16 — comfortably co-resident with an SDXL/Flux-class model on 12 GB if you swap-in per call.

Three hard findings that change the obvious plan:

1. **BRIA RMBG (1.4 and 2.0) is a licence dead-end for us.** RMBG-2.0's HF `license_name` is `bria-rmbg-2.0`, license tag `other`, gated `auto`, linking CC BY-NC 4.0 — non-commercial only, commercial use requires a paid BRIA agreement. It is also **gated** (an unauthenticated fetch of the repo returns HTTP 401), so it cannot be pulled by an unattended pinned downloader without a token + accepted form. And the punchline: RMBG-2.0's repo ships `birefnet.py` — **RMBG-2.0 *is* the BiRefNet architecture**, retrained on BRIA's licensed data. We get ~the same architecture under MIT from the original author. There is no architectural reason to take the licence hit.
2. **BiRefNet has an open transformers 5.x incompatibility** — and we run transformers 5.13.1. Issue #285 ("Tensor.item() cannot be called on meta tensors", from `_check_and_adjust_experts_implementation` in `modeling_utils.py`) was **still open as of 2026-02-03**, with the maintainer's stated workaround being *downgrade to transformers <5.0* — which we cannot do (it would break SAM3 and our transformers 5 stack). A partial fix landed in the HF repos on 2026-02-04 (commit `e2bf8e4`, "Fix the no attribute 'all_tied_weights_keys' issue in transformers==5.0.0"); all BiRefNet repos show `lastModified` 2026-02-04, consistent with that commit. **Whether `e2bf8e4` also clears the meta-tensor error is unverified — this needs a smoke test before adoption.** This blocker is entirely an artefact of the `AutoModel` + `trust_remote_code` path; loading `model.safetensors` into a vendored `BiRefNet` class bypasses `modeling_utils` init entirely and sidesteps it. That is the recommended path anyway (see below).
3. **Most of the classic names on the list are pickle-only and therefore refused by the ADR-074 gate.** InSPyReNet (`ckpt_base.pth`, fetched from **Google Drive**), MODNet (`.ckpt`), RVM (`.pth`), MatAnyone (`.pth`) — all blocked. Several are also non-commercial. Details below.

---

## Taxonomy — pick the right output type

- **Binary / salient mask** (u2net, isnet, BiRefNet-general): a hard 0/255 matte. Fine for solid-edged objects, ControlNet `segment`/`repaint` masks, and object isolation. Fails on hair, fur, smoke, glass.
- **Alpha matte, trimap-free** (BiRefNet-matting, BEN2, MODNet, RVM): predicts continuous α ∈ [0,1] directly from RGB. This is what "cutout that doesn't look cut out" needs. **This is the right default for a generation pipeline** — compositing generated subjects onto generated backgrounds is exactly where hard edges betray the composite.
- **Alpha matte, trimap-based** (ViTMatte, SDMatte): needs a trimap (known-fg / known-bg / unknown band) as a second input. Highest ceiling on hair and transparency, but the trimap has to come from somewhere. The classic pattern is a two-stage cascade: salient model → erode/dilate to trimap → ViTMatte refine. **The trimap requirement is why these are a stage-2 upgrade, not a stage-1 dependency.**

---

## Contenders — verified

| Model | HF repo id | Size | License | Format | Verdict |
|---|---|---|---|---|---|
| **BiRefNet** (general) | `ZhengPeng7/BiRefNet` | 220.7 M params (F16), 838 K downloads | **MIT** | safetensors ✅ | **ADOPT** — general default, 1024² |
| **BiRefNet-matting** | `ZhengPeng7/BiRefNet-matting` | ~0.2 B | **MIT** | safetensors ✅ | **ADOPT** — trimap-free α; trained P3M-10k / AM-2k / Human-2k |
| **BiRefNet_HR** | `ZhengPeng7/BiRefNet_HR` | 220.7 MB safetensors, 28.7 K dl | **MIT** | safetensors ✅ | ADOPT for 2048² work |
| **BiRefNet_HR-matting** | `ZhengPeng7/BiRefNet_HR-matting` | ~0.2 B | **MIT** | safetensors ✅ | Best α at 2048² (rel. 2025-02-12) |
| **BiRefNet_dynamic** | `ZhengPeng7/BiRefNet_dynamic` | 220.7 M (F16) | **MIT** | safetensors ✅ | 256²–2304² any-res; best single-model choice if you hate variant sprawl |
| **BiRefNet_lite** | `ZhengPeng7/BiRefNet_lite` | **44.3 M params, 177.6 MB** | MIT (card unclear) | safetensors ✅ | **ADOPT** as the always-resident tier |
| **BEN2** | `PramaLLC/BEN2` | 31.5 K dl | **MIT** | **safetensors ✅ + ONNX** | **ADOPT** — 2nd opinion; no transformers dep |
| **ViTMatte-small** | `hustvl/vitmatte-small-composition-1k` | 103 MB safetensors (207 MB repo) | **Apache-2.0** | safetensors ✅ | **ADOPT** — transformers-native, trimap refiner |
| RMBG-2.0 | `briaai/RMBG-2.0` | safetensors + ONNX (fp16/int8/q4) | `bria-rmbg-2.0` / **CC BY-NC 4.0**, **gated** | safetensors ✅ | **REJECT** — NC + gated; is BiRefNet anyway |
| RMBG-1.4 | `briaai/RMBG-1.4` | — | `bria-rmbg-1.4`, NC | — | **REJECT** — NC, superseded |
| InSPyReNet | `plemeri/transparent-background` | base/fast | MIT code | **`.pth` via Google Drive** ❌ | **BLOCKED** — pickle-only + GDrive fetch |
| MODNet | `ZHKKKe/MODNet` | 6 M | Apache-2.0 code (PPM data NC) | **`.ckpt`** ❌ | **BLOCKED** — pickle; superseded by BiRefNet-matting |
| RVM | `PeterL1n/RobustVideoMatting` | 14.5 MB | — | `.pth` ❌ / **ONNX ⚠️** | Legacy — frozen at v1.0.0 (2021) |
| MatAnyone (CVPR'25) | `PeiqingYang/MatAnyone` | — | **NTU S-Lab 1.0 = NON-COMMERCIAL** | **`.pth`** ❌ | **REJECT** — double blocker |
| SDMatte (ICCV'25) | `LongfeiHuang/SDMatte`, `1038lab/SDMatte` | SD-UNet class | check | safetensors ✅ | Watch — diffusion-heavy, must swap |
| Matte-Anything | `hustvl/Matte-Anything` | SAM+GroundingDINO+ViTMatte | — | repo, not pip | Skip — it's a *composition*, build it ourselves |

**Sizing note:** BiRefNet's 220.7 M params are stored F16 (plus 497,664 I64), i.e. ~440 MB on disk. `BiRefNet_lite` at 44.3 M / 177.6 MB is a genuine 5× shrink — the tier to keep permanently resident.

---

## The `rembg` question — does it still work in 2026? Yes. Should we wrap it? **No.**

`rembg` is **alive and healthy**: v2.0.76 released **2026-06-03** (2.0.75 on 2026-04-08, 2.0.74 on 2026-03-25), MIT, `python >=3.11,<3.14` (our 3.12 qualifies). It exposes ~16 ONNX backends — u2net, u2netp, u2net_human_seg, u2net_cloth_seg, silueta, isnet-general-use, isnet-anime, sam, **birefnet-general, birefnet-general-lite, birefnet-portrait, birefnet-dis, birefnet-hrsod, birefnet-cod, birefnet-massive**, and **bria-rmbg** — plus optional `pymatting` alpha-matting refinement and `[gpu]` extra pulling `onnxruntime-gpu>=1.23.2`.

So the package works. It's still wrong for us, for four concrete reasons:

1. **Format gate.** rembg is ONNX-only and auto-downloads `.onnx` blobs into `~/.u2net/` from GitHub releases on first use. That is neither safetensors nor GGUF, is not HF-revision-pinned, and `MODEL_CHECKSUM_DISABLED` exists as an escape hatch — the opposite of our registry discipline. It is an unpinned network fetch at inference time.
2. **Licence contamination.** rembg's MIT licence covers the *orchestrator*, not the weights. `bria-rmbg` is selectable from an MIT-looking API while carrying BRIA's NC terms. Any `commercial_ok` agent pool that can reach a rembg `model_name` string can silently select an NC model. That's a policy hole, not a licence.
3. **Runtime conflict.** `onnxruntime-gpu` ships its own CUDA/cuDNN libs which are a well-known source of loader conflicts alongside a torch cu128 build in one venv. We'd be adding a second CUDA runtime to the diffusion venv for no capability gain.
4. **No capability gain.** rembg's *best* backends are BiRefNet variants — which we can load natively from MIT safetensors, at higher resolution, with our own pinning, in the torch we already have.

**Verdict: drop the rembg dependency. `cutout.py` should wrap BiRefNet directly.**

---

## What `cutout.py` should wrap

```
cutout.py
├── tier "fast"     → BiRefNet_lite        (44 M / 178 MB) — always-resident, agent perception
├── tier "quality"  → BiRefNet-matting     (~0.2 B)        — DEFAULT; trimap-free α, hair-safe
├── tier "hr"       → BiRefNet_HR-matting  (~0.2 B @2048²) — print/upscale path
├── tier "refine"   → ViTMatte-small       (Apache-2.0)    — optional stage-2 trimap refine
└── tier "alt"      → BEN2                 (MIT)           — 2nd opinion / transformers-free fallback
```

**Loading strategy — vendor, don't `trust_remote_code`.** The upstream path is `AutoModelForImageSegmentation.from_pretrained('ZhengPeng7/BiRefNet', trust_remote_code=True)`, which executes `birefnet.py` fetched from the Hub. That is (a) arbitrary remote code execution gated only on a revision pin, and (b) precisely the path that trips the open transformers-5.x meta-tensor bug. Vendor `birefnet.py` + `BiRefNet_config.py` into our tree, `safetensors.torch.load_file()` the weights, pin the HF revision for the *weights only*. This removes the `trust_remote_code` surface **and** the transformers-5 blocker in one move, and it's the maintainer's own documented alternative ("clone the GitHub repo and load via the BiRefNet class").

**Video.** RVM is frozen at v1.0.0 (2021) and pickle/ONNX-only; MatAnyone is the 2025 SOTA but is S-Lab non-commercial *and* `.pth`. Both fail our gates. For 2026, the pragmatic video path is **BEN2's `segment_video()`** (MIT, batch ≤3 on consumer GPUs per the model card) or per-frame BiRefNet-matting with temporal smoothing. Accept temporal flicker as a known limitation and log it; do not adopt MatAnyone.

---

## Local fit — 12 GB reality

Upstream measures BiRefNet at **3.5 GB (FP16) / 4.8 GB (FP32) inference VRAM at 1024²**, ~57.7 ms on a 4090 FP16. Our 3080 Ti is Ampere sm_86: **bf16/fp16 yes, FP8 no** — fp16 is the operating point. 3.5 GB alongside SDXL (~7–8 GB with `--lowvram`/tiled VAE) is *tight but feasible*; alongside a Flux-class model it is not. `BiRefNet_lite` at 178 MB weights (~1–1.5 GB working set) co-resides comfortably. Recommended policy: **`lite` resident, `matting`/`HR` swap-in** under the existing GPU-lease/`wait_for_gpu_free()` discipline, with model-load jobs detached and memory-capped per the box's OOM history.

---

## Open questions / needs empirical check

- **Does HF commit `e2bf8e4` (2026-02-04) actually clear issue #285 under transformers 5.13.1?** Unverified; the issue was open 2026-02-03 and the commit message only names `all_tied_weights_keys`. Smoke-test before pinning. (Mooted if we vendor.)
- `BiRefNet_lite`'s model card licence field did not render in the API response; the parent repo and project are MIT — confirm per-repo before registry entry.
- BEN2 param count / VRAM not published; measure locally.
- No public head-to-head BEN2 vs BiRefNet vs RMBG-2.0 benchmark with numbers was found — BEN2's card shows images, not metrics. Treat "BEN2 beats X" claims as vendor marketing until we run our own paired eval.

---

## Sources

- [ZhengPeng7/BiRefNet — HF model card](https://huggingface.co/ZhengPeng7/BiRefNet) · author's canonical repo; MIT, safetensors, 0.2B params
- [HF API: ZhengPeng7/BiRefNet](https://huggingface.co/api/models/ZhengPeng7/BiRefNet) · authoritative metadata — 220,202,578 F16 params, MIT, lastModified 2026-02-04
- [HF API: ZhengPeng7/BiRefNet_lite](https://huggingface.co/api/models/ZhengPeng7/BiRefNet_lite) · 44,333,848 F32 params / 177.6 MB
- [HF API: ZhengPeng7/BiRefNet_HR](https://huggingface.co/api/models/ZhengPeng7/BiRefNet_HR) · MIT, 220.7 MB safetensors
- [HF API: ZhengPeng7/BiRefNet_dynamic](https://huggingface.co/api/models/ZhengPeng7/BiRefNet_dynamic) · MIT, 256–2304px dynamic
- [ZhengPeng7/BiRefNet-matting](https://huggingface.co/ZhengPeng7/BiRefNet-matting) · MIT; trimap-free matting, P3M-10k/AM-2k/Human-2k
- [BiRefNet GitHub README](https://github.com/ZhengPeng7/BiRefNet) · primary; model zoo, VRAM (3.5 GB FP16), speed, 2025 updates
- [BiRefNet issue #285 — transformers 5.x incompatibility](https://github.com/ZhengPeng7/BiRefNet/issues/285) · primary; **open as of 2026-02-03**, meta-tensor error
- [BiRefNet HF commit e2bf8e4](https://huggingface.co/ZhengPeng7/BiRefNet/commit/e2bf8e4460fc8fa32bba5ea4d94b3233d367b0e4) · partial transformers-5.0.0 fix, 2026-02-04
- [HF API: briaai/RMBG-2.0](https://huggingface.co/api/models/briaai/RMBG-2.0) · authoritative — `license_name: bria-rmbg-2.0`, tag `other`, gated `auto`, CC BY-NC 4.0 link, ships `birefnet.py`
- [briaai/RMBG-2.0 model card](https://huggingface.co/briaai/RMBG-2.0) · returns HTTP 401 unauthenticated — gate confirmed empirically
- [briaai/RMBG-1.4](https://huggingface.co/briaai/RMBG-1.4) · custom `bria-rmbg-1.4` licence, NC
- [BRIA HF model licence agreement](https://bria.ai/bria-huggingface-model-license-agreement/) · vendor licence text
- [rembg on PyPI (JSON API)](https://pypi.org/pypi/rembg/json) · authoritative — v2.0.76 on 2026-06-03, MIT, py>=3.11,<3.14, onnxruntime>=1.23.2
- [rembg GitHub README](https://github.com/danielgatis/rembg) · primary; 16 backends incl. birefnet-* and bria-rmbg, `~/.u2net/`, pymatting
- [HF API: PramaLLC/BEN2](https://huggingface.co/api/models/PramaLLC/BEN2) · MIT; model.safetensors + BEN2_Base.pth + ONNX
- [PramaLLC/BEN2 card](https://huggingface.co/PramaLLC/BEN2/blob/main/README.md) · Confidence Guided Matting, `segment_video()`, batch ≤3
- [hustvl/vitmatte-small-composition-1k](https://huggingface.co/hustvl/vitmatte-small-composition-1k) · Apache-2.0, 103 MB safetensors
- [ViTMatte in transformers docs](https://huggingface.co/docs/transformers/model_doc/vitmatte) · native support confirmed
- [MatAnyone GitHub (CVPR 2025)](https://github.com/pq-yang/MatAnyone) · NTU S-Lab 1.0, `.pth`, needs first-frame mask
- [S-Lab License 1.0 text](https://github.com/VQAssessment/ExplainableVQA/blob/master/S-Lab-LICENSE) · "non-commercial purpose" clause verified
- [RobustVideoMatting GitHub](https://github.com/PeterL1n/RobustVideoMatting) · v1.0.0 (2021) only; .pth/.onnx/.torchscript
- [plemeri/transparent-background](https://github.com/plemeri/transparent-background) · InSPyReNet pip pkg; ckpt_base.pth via Google Drive
- [ZHKKKe/MODNet](https://github.com/ZHKKKe/MODNet) · Apache-2.0 code; PPM alpha mattes CC BY-NC-SA 4.0
- [SDMatte (ICCV 2025) arXiv 2508.00443](https://arxiv.org/abs/2508.00443) · diffusion-grafted interactive matting
- [1038lab/SDMatte](https://huggingface.co/1038lab/SDMatte) · safetensors repackage for ComfyUI
</content>
</invoke>
