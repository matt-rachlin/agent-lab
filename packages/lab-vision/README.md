---
doc_id: package-lab-vision-readme
title: lab-vision package
zone: lab
kind: readme
status: active
owner: m
created: '2026-07-16'
last_updated: '2026-07-16'
last_verified: '2026-07-16'
tags: [lab, vision, perception, package]
---

# lab-vision

Host-side perception for the lab. The package owns immutable, safetensors-only
model declarations; CPU-resident loaders; and a sidecar that runs GPU inference
in a persistent child process and returns the whole process tree to zero idle
VRAM when idle.

The base package is safe to import without torch.

## Runtime venv (reproducible)

The sidecar's GPU child runs under a dedicated venv holding the CUDA 12.8
perception stack + lab-platform's runtime closure — separate from the workspace
`.venv` (CPU/dev, no torchvision). `lab.vision`/`lab.core`/`lab.platform` are
supplied at run time via `PYTHONPATH` (workspace srcs), not installed.

- Pinned closure: `packages/lab-vision/vision-runtime.lock` (63 pins; torch +
  torchvision are the `+cu128` builds from `download.pytorch.org/whl/cu128`).
- Provision: `scripts/provision-vision-venv.sh` (recreates `.venv-vision`,
  ~5 GB); `scripts/provision-vision-venv.sh --check` resolves the lock without
  downloading. The `vision` extra in `pyproject.toml` names the model stack; the
  lock additionally pins the sidecar's lab-platform closure (redis, …).

## Sidecar architecture (zero idle VRAM)

The parent (uvicorn/FastAPI) NEVER initializes CUDA and holds no models; every
GPU route dispatches through `GpuWorkerManager.submit()` to a single persistent
child spawned with the `spawn` start method (never `fork`). The child is the only
place torch/CUDA is touched. A watchdog evicts the child after
`LAB_VISION_IDLE_TIMEOUT_SEC` of inactivity, so the OS reclaims the entire
~310 MiB CUDA context and the sidecar tree holds 0 GPU VRAM while idle; the next
call respawns it warm. `_verify_sidecar_zero_vram.py` certifies the tree: 0 GPU
before any request, >0 during a real detect, back to 0 after idle eviction.

## Loader ABI

Every loader exposes an immutable `ModelSpec` and implements five operations:
`loaded`, idempotent CPU-only `load()`, `to_device()`, `infer()`, and
failure-safe `to_cpu()`. `ModelSpec` refuses anything except an exact
`.safetensors` filename at a full 40-character Hub commit revision with a
verified weight license.

`ModelPool` (inside the GPU child) is the sole GPU owner. It keeps loader objects
resident in CPU RAM, serializes calls, acquires `lab.core.gpu_lease` for each
call, records peak allocated CUDA bytes, and moves the model back to CPU before
emptying the CUDA cache and releasing cuBLAS workspaces. A call fails closed if
allocated/reserved CUDA bytes exceed the measured framework floor (~140 KiB
allocated / 4 MiB reserved — the irreducible cuDNN/cuBLAS context that no
in-process cleanup can drive to literal zero; true zero comes from evicting the
child). Loader results therefore contain CPU/Python data only.

`lab.vision` is a PEP-420 namespace contribution. Do not add
`src/lab/__init__.py`.
