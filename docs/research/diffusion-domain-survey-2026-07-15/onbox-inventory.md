---
doc_id: diffusion-domain-survey-2026-07-15-onbox-inventory
title: 'Recon: on-box asset inventory'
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

# On-box Inventory for a Diffusion Domain — 2026-07-15

Read-only survey of m-box for planning a local image/video diffusion capability.
The GPU was busy with a running experiment throughout; **no model was loaded, no
pueue command run, nothing written outside the scratchpad.** All GPU facts come
from `nvidia-smi --query-gpu` (read-only) and `/proc/driver/nvidia`.

## 1. Hardware & driver

- **GPU:** NVIDIA GeForce RTX 3080 Ti, **12288 MiB** total. Ampere (GA102) — **bf16 yes,
  FP8 no** (no hardware FP8; NF4/INT8/GGUF are the low-precision paths that actually help).
- **Live VRAM at survey time:** **2442 MiB free / 12288 total** → ~9.8 GB already resident
  (the running EXP). A diffusion model **cannot** co-load right now; this is a shared-GPU
  discipline problem, not a capacity problem.
- **Driver:** `595.58.03` (NVIDIA **Open** Kernel Module), kernel modules loaded
  (`nvidia`, `nvidia_uvm`, `nvidia_drm`, `nvidia_modeset`). CUDA runtime pairs with the
  cu128 torch build below.
- **Sandbox gotcha:** `nvidia-smi` fails inside the Claude sandbox
  ("couldn't communicate with the NVIDIA driver"); it succeeds with the sandbox disabled.
  The driver is healthy — the sandbox blocks the device node.

## 2. Disk — where diffusion weights should live

| Mount | Device | Size | Used | Avail | Use% | Note |
|---|---|---|---|---|---|---|
| `/data` | md0 (**RAID0**) | 1.9T | 1.6T | **235G** | **88%** | tight; no redundancy; re-downloadable only |
| `/home` | nvme1n1p3 | 930G | 353G | **555G** | 39% | durable; roomy |

**Critical routing fact:** the HF cache already lives on `/home`
(`~/.cache/huggingface/hub`), i.e. the roomy durable disk — **not** on the 88%-full RAID0.
New diffusion downloads should keep targeting `~/.cache/huggingface` (or `/home`), never
`/data/lab`. `/data/lab/models/*` holds only agent/eval models (gui-owl 16G+5.7G,
minicheck 5.9G, awq 3.3G, qwen3-embedding 1.2G, hf/qwen3-4b) — **nothing diffusion**.
`store/models/*` are the same files surfaced via the spine symlink.

## 3. Diffusion models already cached (all under `~/.cache/huggingface/hub`, on /home)

**A large, ready SDXL + ControlNet + aux stack is already on disk** — this is the headline.

**SDXL base & photoreal fine-tunes**
- `stabilityai/stable-diffusion-xl-base-1.0` — 33G
- `RunDiffusion/Juggernaut-XL-v9` 14G, `Juggernaut-XI-v11` 6.7G
- `SG161222/RealVisXL_V5.0` 13G + `RealVisXL_V5.0_Lightning` 6.5G
- `Lykon/dreamshaper-xl-v2-turbo` 6.5G + `dreamshaper-xl-lightning` 6.5G
- `stablediffusionapi/realistic-vision-v51` 2G
- `diffusers/stable-diffusion-xl-1.0-inpainting-0.1` — 6.4G
- `madebyollin/sdxl-vae-fp16-fix` (the fp16-safe VAE — important for 12 GB)
- `stable-diffusion-v1-5/stable-diffusion-v1-5` (SD1.5 base)

**ControlNet / conditioning**
- `xinsir/controlnet-canny-sdxl-1.0` 4.7G, `controlnet-tile-sdxl-1.0` 2.4G,
  `controlnet-depth-sdxl-1.0` 2.4G
- `lllyasviel/ControlNet-v1-1` 1.4G (SD1.5), `flux_redux_bfl`, `ic-light` 1.7G

**LoRAs / sliders**
- `Linaqruf/pastel-anime-xl-lora`, `ntc-ai/SDXL-LoRA-slider.cinematic-lighting`,
  `…ultra-realistic-illustration`

**Scoring / aux vision (all small, all fit alongside a generator)**
- `yuvalkirstain/PickScore_v1` 3.7G (aesthetic/preference scoring)
- Segmentation/matting: `facebook/sam3` 3.3G, `Kijai/sam2-safetensors`,
  `briaai/RMBG-2.0` 845M, `PramaLLC/BEN2` 363M, `ZhengPeng7/BiRefNet*` (matting)
- Depth: `depth-anything/Depth-Anything-V2-Small-hf`; caption: `microsoft/Florence-2-base`
- Super-res/upscale: `Phips/4xRealWebPhoto_v4_dat2`, `caidas/swin2SR-classical-sr-x4-64`
- `laion/CLIP-ViT-H-14-laion2B`, `hustvl/vitmatte-small`, `jonathandinu/face-parsing`

**FLUX**
- `black-forest-labs/FLUX.1-dev` — **32G, full bf16 weights present**. This is the
  12B-param model; full precision does **not** fit 12 GB (see §6).

**Video — STUBS ONLY (not usable as-is)**
- `hunyuanvideo-community/HunyuanVideo` → **4.0K** (metadata only, weights not downloaded)
- `lllyasviel/FramePack_F1_I2V_HY_20250503` → **4.0K** (metadata only)

## 4. Existing diffusion tooling

- **No ComfyUI core install found** anywhere under `/home/user` or `/data/lab` (no
  `main.py`/`comfy.py`/`ComfyUI/` core dir). There **is** a desktop launcher
  (`~/.local/share/applications/comfyui.desktop`) that opens Chrome at
  `http://localhost:8188` — the ComfyUI convention port — so ComfyUI was clearly used
  at some point, but the runtime is not on disk now (removed, or lived in a venv/dir
  since deleted). **Standing up ComfyUI is a fresh-install task.**
- **Custom-node dev repos are present and mature** at
  `~/code/experimental/sdstack/`:
  - `ComfyUI-SDStackPro` — "SOTA SDXL professional-photography pipeline", **36 custom
    nodes across 6 build phases, 92 tests passing, 4 workflow JSONs (2K-fast,
    4K-editorial, 4K-documentary, 4K-landscape)**, explicitly **targets RTX 3080 Ti
    12 GB** with Ollama-coexistence patterns. ~10K lines of research synthesis in
    `research/SYNTHESIS.md` (model download list + memory-orchestration plan).
  - `ComfyUI-SDStackPipeline` — sibling pipeline.
  - `sdstack-flash` — **local Gradio app + RunPod Flash serverless GPU endpoints**
    (model-as-a-service; the cloud-offload path is already scaffolded).
- **No A1111 / stable-diffusion-webui, no InvokeAI, no kohya_ss** anywhere.

## 5. Python environments (diffusion readiness)

- `/data/lab/code/.venv-interp`: **torch 2.10.0+cu128** (CUDA 12.8 build, cuDNN 91002),
  **transformers 4.57.6**, **accelerate 1.6.0**. **No `diffusers`, no `xformers`, no
  `bitsandbytes`.**
- `/data/lab/code/.venv` (main lab gate) and `~/projects/clipdrop/.venv`: **no diffusers**.
- **Net: no environment on the box can run a diffusion pipeline today.** A dedicated venv
  needs `diffusers` (+ `xformers` optional on Ampere, `bitsandbytes` for NF4, `gguf` for
  FLUX quants). **Do not add these to `.venv` or `.venv-interp`** — the interp extra is
  already a known mypy-gate landmine (see memory: "interp extra breaks the mypy gate");
  a separate `.venv-diffusion` keeps the lab `just check` gate clean.

## 6. Local fit — 12 GB Ampere strategy

- **SDXL (base + all cached fine-tunes): the local workhorse — fits comfortably.** UNet in
  fp16/bf16 (~5 GB) + `sdxl-vae-fp16-fix` + the two text encoders sit under 8–9 GB with
  sequential CPU offload of the encoders; add one ControlNet + a LoRA and it still fits.
  **Lightning/turbo variants (RealVisXL Lightning, DreamShaper turbo/lightning) give
  1–8 step generation** — ideal when the GPU is contended by lab EXPs.
- **FLUX.1-dev (12B): does NOT fit in full bf16 (~24 GB+).** Ampere has no FP8, so the
  paths that work are **GGUF Q4/Q8 (city96) or bitsandbytes NF4**, with the **T5-XXL text
  encoder offloaded to CPU** and sequential module offload — ~8–11 GB, slow (tens of
  seconds/image) but functional. **The 32G cached copy is full-precision and won't run
  natively** — a quantized GGUF/NF4 checkpoint must be fetched first.
- **Video:** full HunyuanVideo/WAN don't fit. **FramePack is the one that does** — it's
  purpose-built for low-VRAM (≈6 GB) HunyuanVideo I2V via section/frame-packing. Its
  weights are currently **stubs**, so a real download is required before use.
- **Aux models** (upscalers, matting/bg-removal, SAM, depth, PickScore) are all small and
  run alongside a generator or in a quick sequential post-pass.
- **Training:** SDXL **LoRA** training fits 12 GB with 8-bit Adam + gradient checkpointing;
  full fine-tune / DreamBooth-XL does **not** — that's a cloud job. No trainer installed.

**Shared-GPU reality:** any diffusion load must respect the lab's GPU mutex
(`lab.core.gpu_lease` / `wait_for_gpu_free()`), run **detached + mem-capped**
(`systemd-run --user -p MemoryMax=…`), and be **single-model-resident** — a foreground
uncapped load has OOM-killed the whole box before (memory: "GPU/model loads run detached").
With 9.8 GB currently used by an EXP, diffusion work is serialized behind it.

## 7. Containers & MCP

- **Podman images present:** `lab-agent-sandbox:0.1`, `lab-experiment:0.5`, litellm,
  `valkey:8`, `postgres:16/18-alpine`, grafana/tempo/prometheus/alertmanager/blackbox,
  `openclaw-local` (5.52 GB), loom-runtime/pipeline, searxng, minio, squid, socat, uv.
  **No ComfyUI / diffusers image** — a diffusion container would be built fresh.
- **CDI GPU spec exists:** `/etc/cdi/nvidia.yaml` (`nvidia.com/gpu` device "0", maps
  `/dev/nvidia0` + `/dev/dri/renderD128`). GPU passthrough into podman via
  `--device nvidia.com/gpu=0` is **ready** — so a containerized ComfyUI/diffusers service
  (aligning with ADR-039 if it ever becomes agent-driven) is viable without new host setup.
- **MCP (noted, available):** **OpenArt MCP** (hosted image/video generation — Seedream,
  FLUX, video models; a cloud-offload path that needs no local VRAM) and **Hugging Face
  MCP** (authenticated as `mattrachlin`; model/dataset/space search, doc search, plus
  `Z-Image-Turbo` and dynamic-Space image tools).

## 8. Adjacent context (shares the GPU)

- **XTTS voice daemon** at `~/code/staging/voice-stack/m-xtts/` (pkg `m_xtts`; config
  `~/.config/m-xtts/config.toml`, `default_model = "alice-sj"`, `default_voice = "jenny"`).
  It serves TTS milestone speech (`gpuw say`) and is a **co-tenant on the 12 GB card** —
  another reason a diffusion generator must be single-model-resident and lease-aware.
  (The path `~/projects/m-xtts/CLAUDE.md` referenced in global instructions is stale; the
  live tree is under `staging/voice-stack`.)

## 9. Recommendations (adopt / defer / skip)

- **ADOPT — SDXL as the local workhorse.** The photoreal fine-tune + ControlNet + LoRA +
  scoring library is *already downloaded* and sized for this card. Stand up a runtime:
  either a fresh **ComfyUI** (the SDStackPro 36-node pipeline is built and tested against
  it) or a lean **diffusers Gradio** app. Create a dedicated **`.venv-diffusion`**
  (diffusers + xformers + accelerate) — keep it out of `.venv`/`.venv-interp`.
- **ADOPT — FramePack** for local low-VRAM I2V video (download the real weights; they're
  stubs now).
- **ADOPT — OpenArt / HF MCP** as the zero-VRAM cloud path for anything that won't fit or
  when the card is busy with an EXP.
- **DEFER — FLUX.1-dev local.** High quality but needs a **GGUF Q4/Q8 or NF4** checkpoint
  fetched (the cached 32G bf16 won't run) and T5 CPU-offload; slow. Worth it for hero
  images, not for iteration.
- **DEFER to cloud — full HunyuanVideo/WAN video, SDXL full fine-tune / DreamBooth, large
  batches.** `sdstack-flash` already has RunPod serverless endpoints scaffolded; use that
  or OpenArt MCP.
- **SKIP — A1111 / InvokeAI / kohya.** Redundant given the ComfyUI + SDStackPro investment;
  adding them fragments effort. (Revisit kohya only if local LoRA *training* becomes a
  recurring need — it does fit in 12 GB.)
- **WATCH — disk routing.** Keep every diffusion download on `/home`
  (`~/.cache/huggingface`, 555 G free); **never** on `/data` RAID0 (88 % full, no
  redundancy). Containerize the runtime via the existing CDI spec if it grows an agent
  surface.

## Sources

- NVIDIA Open GPU Kernel Modules — https://github.com/NVIDIA/open-gpu-kernel-modules
- NVIDIA CDI (Container Device Interface) support — https://docs.nvidia.com/datacenter/cloud-native/container-toolkit/latest/cdi-support.html
- ComfyUI — https://github.com/comfyanonymous/ComfyUI
- Hugging Face Diffusers (memory / offload docs) — https://huggingface.co/docs/diffusers/optimization/memory
- Stable Diffusion XL 1.0 base — https://huggingface.co/stabilityai/stable-diffusion-xl-base-1.0
- SDXL fp16-fix VAE — https://huggingface.co/madebyollin/sdxl-vae-fp16-fix
- FLUX.1-dev — https://huggingface.co/black-forest-labs/FLUX.1-dev
- FLUX GGUF quantizations (city96) — https://huggingface.co/city96/FLUX.1-dev-gguf
- FramePack (low-VRAM HunyuanVideo I2V) — https://github.com/lllyasviel/FramePack
- HunyuanVideo — https://huggingface.co/tencent/HunyuanVideo
- xinsir SDXL ControlNet (canny) — https://huggingface.co/xinsir/controlnet-canny-sdxl-1.0
- PickScore v1 (aesthetic scoring) — https://huggingface.co/yuvalkirstain/PickScore_v1
- bitsandbytes (NF4/8-bit) — https://github.com/bitsandbytes-foundation/bitsandbytes
- OpenArt — https://openart.ai/
