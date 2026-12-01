# lab-vision GPU inference cert — findings (2026-07-17)

Ran the real end-to-end sidecar cert (`_verify_sidecar_zero_vram.py`) against a real image
(ultralytics bus.jpg) on the free GPU. It surfaced two genuine gaps the stubbed unit tests
could not — the models were never exercised on the real path as shipped.

## What IS proven
- **Zero-idle-VRAM at startup**: the sidecar preloads the 3 foundation loaders (SAM2, Grounding-DINO,
  D-FINE) and reports `sidecar_vram_before_mib=0` — no idle VRAM held before inference.
- **The guard is real + strict**: `VisionService.infer` enforces `cuda.memory_allocated()==0 and
  cuda.memory_reserved()==0` after every inference and raises `IdleVramViolation` otherwise. It
  correctly rejected a leaky teardown (below) rather than passing it.

## What BLOCKS a full-inference PASS

### 1. The `vision` extra was incomplete → no runnable runtime venv
`packages/lab-vision/pyproject.toml` declared only `torch/transformers/safetensors`. The loaders
also need **torchvision** (SAM2's fast image processor hard-requires it) and **timm** (Depth-Anything/
UperNet/ViTPose backbones) — **added here**. But that is still not sufficient for the *sidecar*: its
GPU-lease path (`ModelPool`, service.py:180) imports **redis**, part of lab-platform's runtime closure.
A runnable sidecar venv must therefore install lab-platform's deps too, not just the model stack. An
isolated `.venv-vision` (torch 2.10 + torchvision 0.25 + transformers 4.57.6 + timm + redis + …) was
provisioned in-session to reach real inference for the diagnosis below.

### 2. D-FINE zero-idle-VRAM leak — real, and version-INDEPENDENT
An `auto`/`closed` detect on a COCO query routes to `dfine-small-coco`, which after
`to_cpu()+gc.collect()+cuda.empty_cache()` retains ~9.7 MB allocated / ~27 MB reserved →
`IdleVramViolation`. **Confirmed identical under BOTH transformers 5.13.1 (.venv-diffusion,
allocated=10121216) AND transformers 4.57.6 (.venv-vision, allocated=9711616)** — so it is NOT a
transformers-version artifact (an earlier hypothesis that it was, and a corresponding `<5` pin, were
disproven and reverted). The loader `infer()` correctly `del`s its tensors and `to_cpu()` moves the
model off-GPU, so the ~10 MB is retained by the D-FINE model/processor internals (a registered/cached
GPU tensor `to("cpu")` does not move). This is a genuine loader-level cleanup defect to investigate
(candidate fixes: reinstantiate or explicitly clear the D-FINE detection-head cache on `to_cpu`, or
drop+reload the processor). The zero-idle-VRAM guard is doing its job by rejecting it.

## Cert harness improvement landed
`_verify_sidecar_zero_vram.py` gained `--expected-count` (default 3) so the correctness anchor is
curatable to any known-count image/query instead of a hard-coded 3.

## UPDATE 2026-07-17 — the "leak" is the CUDA context floor; the real gap is architectural

Provisioned `.venv-vision` (torch 2.10 + torchvision 0.25 + transformers 4.57.6 + timm + redis) and
instrumented the real detect path. Findings, all measured:

- **The ~10 MB `IdleVramViolation` is NOT a loader leak.** After `to_cpu()+gc+empty_cache()` the torch
  residual is `allocated=9711616 / reserved=27262976`, **constant across 5 repeated inferences and
  unchanged even after `del model; del processor`** — so nothing accumulates and nothing is model-held.
- **9.5 MB of it is cuBLAS workspace**, released by `torch._C._cuda_clearCublasWorkspaces()`; that drops
  `allocated` to a constant **143360 (≈140 KB)** / `reserved` **4 MiB**, identical for D-FINE and
  Grounding-DINO — the irreducible framework floor (anchor-grid cache + allocator min block). The
  loader `infer()`/`to_cpu()` are correct; the strict `memory_allocated()==0` guard is what is wrong.
- **The decisive gap is nvidia-smi, not torch.** The cert's real gate is the sidecar PID's nvidia-smi
  `used_memory`, which after any inference is **~310 MiB** — the CUDA/cuDNN/cuBLAS **context**,
  unreleasable while the process holds it. `sidecar_vram_after==0` is therefore **architecturally
  unsatisfiable for the current in-process design**, independent of any loader fix.

### Decision required — two ways to actually make it PASS
1. **Subprocess-per-inference (true 0-idle-VRAM).** Keep loaders in the parent's CPU RAM; on each detect
   `fork` a child that moves the loader to CUDA, infers, returns the result over a pipe, and **exits** —
   releasing the entire ~310 MiB context so the parent's nvidia-smi stays at 0. This delivers the headline
   contract (frees the whole 12 GB for SGLang/ollama when idle) at the cost of per-call context-init
   latency (~1-2 s). This is the recommended production design and the change the rebuild is missing.
2. **Accept the context; re-scope the contract to "0 idle *model* VRAM."** Add `_cuda_clearCublasWorkspaces()`
   to cleanup, relax the torch guard to the measured framework floor, and change the cert to tolerate the
   ~310 MiB CUDA context. Cheaper, but the sidecar then permanently occupies ~310 MiB of the 12 GB card —
   weakening the reason the zero-idle-VRAM sidecar exists.

### Also still true
- Runtime provisioning is real work: a runnable sidecar venv needs the corrected `vision` extra PLUS
  lab-platform's runtime closure (redis, …). `.venv-vision` captures a working set.
- Cert harness gained `--expected-count`; curate query/count on the real detector output when it can run.
