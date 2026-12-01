---
doc_id: vision-toolbox-survey-2026-07-15-depth-normal-edges
title: 'ControlNet preprocessor stack — depth, normals, edges'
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

# ControlNet Preprocessor Stack — 2026 Survey (depth / normal / edges)

Research date: 2026-07-15. Target: RTX 3080 Ti 12 GB (sm_86, bf16 yes / FP8 no), torch 2.9.1+cu128,
diffusers 0.39.0, transformers 5.13.1. Gate: ADR-074 refuses pickle (`.pt`/`.pth`/`.ckpt`).

---

## 0. Headline finding: the classic annotator stack is pickle-only and our gate refuses all of it

`controlnet_aux` is alive — **v0.0.10, released 2025-05-08, Apache-2.0**, maintained by HF
([PyPI](https://pypi.org/project/controlnet-aux/)). The *code* is fine. The **weights are the blocker**.

Every classic annotator downloads from **`lllyasviel/Annotators`**, which is **23 files, 10.6 GB,
100 % pickle, zero safetensors**, license declared only as **"other"**
([file listing](https://huggingface.co/lllyasviel/Annotators/tree/main)):

| File | Size | Feeds |
|---|---|---|
| `ControlNetHED.pth` | 29.4 MB | HED / softedge / scribble |
| `table5_pidinet.pth` | 2.87 MB | PiDiNet / softedge / scribble |
| `sk_model.pth`, `sk_model2.pth` | 17.2 MB ea | lineart realistic / coarse |
| `mlsd_large_512_fp32.pth` | 6.34 MB | MLSD straight lines |
| `scannet.pt` | 291 MB | normal_bae |
| `dpt_hybrid-midas-501f0c75.pt` | 493 MB | depth_midas |
| `ZoeD_M12_N.pt` | 1.44 GB | depth_zoe |
| `res101.pth` | 531 MB | depth_leres |
| `body_pose_model.pth` / `hand_pose_model.pth` | 209 / 147 MB | openpose |
| `lama.ckpt`, `ControlNetLama.pth` | 410 / 205 MB | repaint/inpaint |

`comfyui_controlnet_aux` (Fannovel16, Apache-2.0, 30+ preprocessors, the de-facto reference set)
pulls from the *same* `lllyasviel/Annotators` bucket, plus `.onnx` and `.torchscript.pt` variants
([repo](https://github.com/Fannovel16/comfyui_controlnet_aux)). It is a superset (adds Depth Anything
v1/v2, Metric3D, TEED, AnyLine, DWPose, Animal Pose, OneFormer, Unimatch optical flow) but inherits
the same format problem.

**Consequence:** `pip install controlnet-aux` and calling `HEDdetector.from_pretrained(...)` will
trip ADR-074 at first weight load. Two viable paths:

- **(A) Native-safetensors replacements** — exist for DEPTH and NORMAL only (see below). Preferred.
- **(B) One-time quarantined pickle→safetensors conversion** — for the edge nets there is *no*
  alternative. These are tiny (2.87–29.4 MB) and architecturally trivial. Load once with
  `torch.load(weights_only=True)` inside a throwaway container with no network, re-serialize via
  `safetensors.torch.save_file`, register the converted artifact with provenance. This is ~an
  afternoon and permanently unblocks 6 of the 13 control types. `weights_only=True` works on all of
  these (plain state-dicts, no custom classes) — that materially de-risks the conversion step.

---

## 1. DEPTH

**The convention question, resolved.** Sources conflict; I weight the annotator source code highest.
`controlnet_aux/midas/__init__.py` clones the depth tensor, subtracts min, divides by max, then
`(depth_pt * 255.0).clip(0, 255).astype(np.uint8)` — **no inversion**. MiDaS emits *disparity*
(inverse depth: higher = nearer), so **near = WHITE, far = BLACK** is the trained convention. A
counter-claim ("ControlNet expects black closest") appears in a
[discussion on `SargeZT/controlnet-v1e-sdxl-depth`](https://huggingface.co/SargeZT/controlnet-v1e-sdxl-depth/discussions/7)
— that is a third-party SDXL model, not the reference implementation, and is contradicted by the code.
**Use near=white.**

**The metric-depth trap (this will silently produce garbage).** Relative models
(`Depth-Anything-V2-Small-hf`) return inverse-depth-like `predicted_depth` where **higher = nearer** →
min-max normalize directly, done. Metric models (`Depth-Anything-V2-Metric-Indoor/Outdoor-*`,
DepthPro, Metric3D) return **meters, where higher = FARTHER** → you must **invert** before
normalizing (indoor max 20 m, outdoor max 80 m). Same API shape, opposite polarity, no error raised.

`control_v11f1p_sd15_depth` is explicitly preprocessor-agnostic: *"It is not over-fitted to one
preprocessor… will work better with different depth estimation, different preprocessor resolutions,
or even with real depth created by 3D engines"*
([model card](https://huggingface.co/lllyasviel/control_v11f1p_sd15_depth)). So any well-normalized
near-white map works; you are not locked to MiDaS.

| Model | HF repo | Size | License | Format | Verdict |
|---|---|---|---|---|---|
| **Depth Anything V2 Small** | `depth-anything/Depth-Anything-V2-Small-hf` | **24.8 M params** | **Apache-2.0** | safetensors | **ADOPT** |
| DA V2 Base/Large | `…-Base-hf` / `…-Large-hf` | 97 M / 335 M | **CC-BY-NC-4.0** | safetensors | blocked for `commercial_ok` |
| **Depth Anything 3** (Nov 2025) | `depth-anything/DA3-*` | S→G | **CC-BY-NC-4.0** (all sizes) | safetensors | blocked |
| **Marigold depth v1-1** | `prs-eth/marigold-depth-v1-1` | SD2-based ~2 GB | **Apache-2.0** | diffusers-native | fallback / quality |
| DepthPro | `apple/DepthPro-hf` | 1.0 B (fp16) | **Apple-ASCL** | safetensors | metric+focal; restrictive license |
| Metric3D v2 | `zachL1/Metric3D` | ViT-L/g | **BSD-2, non-commercial** | — | blocked |
| MiDaS / ZoeDepth / LeReS | `lllyasviel/Annotators` | 493 MB–1.44 GB | "other" | **pickle** | refused |

**DA3 license note — worth flagging.** ByteDance's DA3 (released 2025-11-14, SOTA: +35.7 % camera
pose, +23.6 % geometry over VGGT) had `DA3-LARGE` *tagged* Apache-2.0 on HF while GitHub said
CC-BY-NC-4.0. The org resolved it explicitly: *"The license for the L-size model is CC BY-NC 4.0"*
([discussion](https://huggingface.co/depth-anything/DA3-LARGE/discussions/2)). **Do not trust the HF
license tag for DA3** — it was wrong. All DA3 is non-commercial.

Net: **DA V2 Small is the only Apache-licensed, safetensors, transformers-native depth model at a
size that co-resides trivially.** It is also exactly what Flux Union Pro 2.0 recommends.

## 2. NORMAL

Convention (from [`control_v11p_sd15_normalbae`](https://huggingface.co/lllyasviel/control_v11p_sd15_normalbae)):
**ScanNet protocol / NYU-V2 visualization — blue = front, red = left, green = top.** The card notes it
*"can accept normal maps from rendering engines as long as the normal map follows ScanNet's protocol"* —
so a Blender/3D-engine normal pass is a legitimate zero-model source if you match the axis signs.
Getting a sign flipped is the classic silent-garbage failure here.

- **Normal-BAE** — the reference preprocessor, but needs `scannet.pt` (291 MB, **pickle**). Refused.
- **DSINE** — no clean safetensors distribution found; ships as author `.pt`.
- **Marigold normals v1-1** — `prs-eth/marigold-normals-v1-1`, **Apache-2.0**, released 2025-05-15,
  fine-tuned from stable-diffusion-2, **merged into diffusers core since v0.28.0** → safetensors,
  `MarigoldNormalsPipeline`, no custom repo, no CUDA compile.
  **This is the only clean-license safetensors normals path.** Verify its axis convention against
  ScanNet empirically before wiring to ControlNet — Marigold documents its own output space, and I
  did not verify it matches BAE's sign convention. Assume a flip may be needed.
- **Metric3D v2** does normals too, but BSD-2-non-commercial.

## 3. EDGES — all pickle, all tiny, conversion is the only path

- **Canny** — `cv2.Canny`. **No weights, no VRAM, no license, no gate.** This is a free win and
  should ship today; it is the single cheapest closure of a declared control type we have.
  Convention: **white edges on black**.
- **HED** (`ControlNetHED.pth`, 29.4 MB) — soft nested edges. Powers `softedge_hed`, `scribble_hed`.
- **PiDiNet** (`table5_pidinet.pth`, **2.87 MB**) — cheapest learned edge detector; `softedge_pidinet`.
- **TEED** — "Tiny and Efficient Edge Detection" (arXiv 2308.06468), current SOTA-ish tiny detector;
  bundled in comfyui_controlnet_aux and supported by ControlNet-Union.
- **AnyLine** — [TheMistoAI/ComfyUI-Anyline](https://github.com/TheMistoAI/ComfyUI-Anyline),
  **MIT code**, but weights are **`MTEED.pth`** (modified TEED) from `TheMistoAI/MistoLine/Anyline`
  → **pickle**. Best-in-class line quality (contour accuracy, textures, fonts, less noise) and the
  **recommended soft-edge preprocessor for Flux Union Pro 2.0**. MIT license makes conversion clean.
- **Lineart** (`sk_model.pth` realistic / `sk_model2.pth` coarse, 17.2 MB ea) + **lineart-anime**.
- **MLSD** (`mlsd_large_512_fp32.pth`, 6.34 MB) — straight line segments only; architecture/interiors.
  Useless on organic subjects.

**Inversion — the #1 silent failure.** All detectors output **white lines on black background**, and
that is what ControlNet expects. Human-supplied sketches are **black on white** and must be inverted
(this is precisely what the WebUI "invert (from white bg & black line)" preprocessor exists for). A
non-inverted sketch does not error — it produces a coherent, confidently wrong image. Note also the
threshold is strict: near-white-but-not-white lines may not register as lines at all.

## 4. SCRIBBLE / SOFTEDGE / TILE

- **SCRIBBLE** is **not a model.** It is HED or PiDiNet followed by non-maximum suppression +
  thresholding to a sparse binary sketch (`scribble_hed`, `scribble_pidinet`). Free once HED/PiDi exist.
- **SOFTEDGE** is the same two nets *without* the sparsification, plus "safe" variants
  (`softedge_hedsafe`, `softedge_pidsafe`) that quantize edge intensity to suppress
  hallucinated detail. Free once HED/PiDi exist.
- **TILE has no preprocessor at all.** Per
  [`control_v11f1e_sd15_tile`](https://huggingface.co/lllyasviel/control_v11f1e_sd15_tile): the
  control image **is the image itself** (typically a blurred/downsampled crop). It *"ignores the
  details in an image and generates new details"* and *"ignores global prompts if local tile
  semantics and prompts mismatch."* Conceptually super-resolution-like but not limited to it.
  → **Tile closes with zero models and zero VRAM.** Combined with Canny and the
  scribble/softedge derivations, a large fraction of our 13 declared types are cheap.

## 5. Consumer-side conventions (SDXL Union / Flux)

- **`xinsir/controlnet-union-sdxl-1.0`** — **Apache-2.0**, 10+ conditions (openpose, depth, canny,
  lineart, anime lineart, MLSD, scribble, HED, PiDi/softedge, TEED, segment, normal). ProMax adds
  tile deblur / variation / super-res / inpaint / outpaint. Bucket-trained → any aspect ratio.
  **The card does not document per-type input conventions** — inherit lllyasviel's (near=white depth,
  white-on-black edges, ScanNet normals).
- **`Shakker-Labs/FLUX.1-dev-ControlNet-Union-Pro-2.0`** — modes canny / soft edge / depth / pose /
  gray, trained **512×512, bf16**. Recommended pairs, straight from the card:
  `cv2.Canny` @ **0.7**, `AnylineDetector` @ **0.7**, `depth-anything` @ **0.8**, `DWPose` @ **0.9**,
  `cv2.cvtColor` gray @ **0.9**. License is **flux-1-dev-non-commercial** — the *ControlNet itself*
  gates `commercial_ok`, independent of preprocessor licenses.
- **Resolution rule:** run the detector at its native resolution (512 for most classic nets, 518 for
  DA-V2's patch grid) and **resize the map to the exact generation resolution** — SDXL multiple of 8,
  Flux multiple of 16. Resize the *map*, not the latent. Use nearest/bilinear for depth, and prefer
  nearest for sparse line maps to avoid grey anti-aliased edges that fall under the detection floor.

---

## 6. Adoption plan (ordered by cost)

1. **Canny + Tile** — zero weights, zero VRAM, today. Closes 2 of 13 declared types.
2. **DA V2 Small-hf** — `pip`-free, transformers-native, Apache-2.0, ~50 MB fp16. Closes depth.
3. **Marigold normals v1-1** — diffusers-native, Apache-2.0. Closes normal (verify axis signs).
4. **Pickle→safetensors conversion batch** — HED, PiDiNet, MLSD, lineart ×2 (~73 MB total).
   Closes HED/softedge/scribble/lineart/MLSD = 5–6 more types. MIT-licensed MTEED/AnyLine optional.
5. **Marigold depth v1-1** — only if DA-V2-Small quality proves insufficient; costs a swap.

Blocked outright for `commercial_ok`: DA3 (all), DA V2 Base/Large, Metric3D, DepthPro (Apple-ASCL).

---

## Sources

- [PyPI: controlnet-aux](https://pypi.org/project/controlnet-aux/) — authoritative for version/date/license (0.0.10, 2025-05-08, Apache-2.0).
- [GitHub: huggingface/controlnet_aux](https://github.com/huggingface/controlnet_aux) — upstream repo; preprocessor list, Apache-2.0, not archived.
- [HF: lllyasviel/Annotators file tree](https://huggingface.co/lllyasviel/Annotators/tree/main) — primary evidence for the pickle-only blocker (23 files, 10.6 GB).
- [controlnet_aux midas/__init__.py](https://raw.githubusercontent.com/huggingface/controlnet_aux/master/src/controlnet_aux/midas/__init__.py) — **source-of-truth for depth polarity** (min-max → uint8, no inversion → near=white).
- [HF: Depth-Anything-V2-Small-hf](https://huggingface.co/depth-anything/Depth-Anything-V2-Small-hf) — Apache-2.0, 24.8 M params, safetensors.
- [HF: DA3-LARGE licence discussion](https://huggingface.co/depth-anything/DA3-LARGE/discussions/2) — org-official CC-BY-NC-4.0 clarification; HF tag was wrong.
- [GitHub issue: DA-V2 Base license](https://github.com/DepthAnything/Depth-Anything-V2/issues/162) — Small=Apache-2.0, Base/Large/Giant=CC-BY-NC-4.0.
- [HF: apple/DepthPro-hf](https://huggingface.co/apple/DepthPro-hf) — Apple-ASCL, 1.0 B, safetensors, metric + focal length.
- [HF docs: Marigold usage (diffusers)](https://huggingface.co/docs/diffusers/using-diffusers/marigold_usage) + [prs-eth/marigold-normals-v1-1](https://huggingface.co/prs-eth/marigold-normals-v1-1) — Apache-2.0, in diffusers core since v0.28.0.
- [HF: lllyasviel/control_v11p_sd15_normalbae](https://huggingface.co/lllyasviel/control_v11p_sd15_normalbae) — ScanNet protocol; blue=front, red=left, green=top.
- [HF: lllyasviel/control_v11f1p_sd15_depth](https://huggingface.co/lllyasviel/control_v11f1p_sd15_depth) — preprocessor-agnostic depth statement.
- [HF: lllyasviel/control_v11f1e_sd15_tile](https://huggingface.co/lllyasviel/control_v11f1e_sd15_tile) — tile semantics; no preprocessor.
- [HF: xinsir/controlnet-union-sdxl-1.0](https://huggingface.co/xinsir/controlnet-union-sdxl-1.0) — Apache-2.0, 10+ conditions.
- [HF: Shakker-Labs/FLUX.1-dev-ControlNet-Union-Pro-2.0](https://huggingface.co/Shakker-Labs/FLUX.1-dev-ControlNet-Union-Pro-2.0) — modes, recommended preprocessors + conditioning scales, 512×512 bf16, non-commercial.
- [GitHub: Fannovel16/comfyui_controlnet_aux](https://github.com/Fannovel16/comfyui_controlnet_aux) — de-facto reference set, Apache-2.0, 30+ preprocessors.
- [GitHub: TheMistoAI/ComfyUI-Anyline](https://github.com/TheMistoAI/ComfyUI-Anyline) — MIT, MTEED.pth (pickle), TEED-derived (arXiv 2308.06468).
- [GitHub: yvanyin/Metric3D](https://github.com/yvanyin/metric3d) — BSD-2, non-commercial.
- [HF discussion: SargeZT/controlnet-v1e-sdxl-depth](https://huggingface.co/SargeZT/controlnet-v1e-sdxl-depth/discussions/7) — the conflicting "black=closest" claim; deweighted vs. annotator source.

## Confidence + gaps

- **High:** pickle-only status of `lllyasviel/Annotators` (direct file listing); DA-V2 Small Apache-2.0 + safetensors; DA3 CC-BY-NC (org-stated); depth near=white (annotator source code); tile has no preprocessor; controlnet-aux 0.0.10 date/license.
- **Medium:** Marigold normals' exact axis convention vs. ScanNet — **unverified, test before wiring**. TEED standalone weight distribution/format not directly inspected (only via AnyLine's MTEED.pth). DSINE safetensors availability — I found none, but did not exhaustively search HF mirrors.
- **Unverified:** whether `weights_only=True` loads cleanly for *every* annotator listed (asserted from architecture, not tested). Exact fp16 VRAM figures below are computed from param counts, not measured. Whether any community safetensors mirror of `lllyasviel/Annotators` exists with trustworthy provenance — searched, found none I would trust.
