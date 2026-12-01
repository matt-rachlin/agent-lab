---
doc_id: gpu-coordination
title: 'GPU coordination runbook'
zone: lab
kind: runbook
status: active
owner: m
created: '2026-07-13'
last_updated: '2026-07-13'
last_verified: '2026-07-13'
tags:
- lab
- runbook
- gpu
- coordination
- lease
- vram
depends_on:
- kind: code
  target: packages/lab-platform/src/lab/platform/gpu_coordination.py
- kind: code
  target: packages/lab-core/src/lab/core/gpu_lease.py
- kind: code
  target: packages/lab-platform/src/lab/platform/gpu_probe.py
  mode: reference
---

# GPU coordination runbook

The lab has one RTX 3080 Ti (12 GB). Two big models cannot coexist. This
runbook documents the unified coordination surface.

## Primitives

| Module | Purpose |
| --- | --- |
| `lab.core.gpu_lease` | Valkey-backed mutual-exclusion lease. Acquire before loading a model; released on context exit. |
| `lab.platform.gpu_probe` | `nvidia-smi` + ollama state probe. Fail-safe: a blind probe is treated as busy. |
| `lab.platform.gpu_coordination` | Composition layer: `with_gpu_for()` waits for the GPU, acquires a lease, and yields. |

## Callers

Any code that loads a torch model (transformers, sentence-transformers,
TransformerLens, etc.) must go through `with_gpu_for()`:

```python
from lab.platform.gpu_coordination import with_gpu_for

with with_gpu_for("my-model", vram_threshold_mb=2000):
    model = load_model(...)
    ...
```

Current wrapped sites:

- `lab.bodies.gui_act.gui_act` — GUI-Owl-7B (process-wide lease via `atexit`).
- `lab.interp.hooks` — `install_activation_cache()` (lease tied to handle lifetime).
- `lab.rag.rerank` — `LabReranker` (lease tied to model lifetime).
- `scripts/build_mathlib_retrieval_kb.py` — embedding step.
- `scripts/build_lean_tactics_kb.py` — embedding step.
- `scripts/exp046_theorem_prover.py` — retrieval embedder (process-wide).
- `scripts/exp074_toolcall_ft_mech_diff.py` — TransformerLens loads.

## GPU-free services

Services that never load a model declare themselves via environment:

```ini
Environment=LAB_AGENT_GPU_FREE=1
```

`with_gpu_for()` skips the lease when this variable is set. Current consumers:

- `exp030b-daily-eval.service`
- `exp030b-abort-check.service`
- `exp030b-weekly-review.service`

## Lease metadata

`gpu_lease()` accepts `vram_threshold_mb`. This is stored in a companion
Valkey key (`lab:gpu:lease:vram`) with the same TTL and heartbeat, so probes
and a future scheduler know how much VRAM is reserved before `nvidia-smi`
shows the load.

## CLI

```bash
uv run python -m lab.core.gpu_lease --status
uv run python -m lab.core.gpu_lease --release
uv run python -m lab.platform.gpu_probe
```

## Fail-safe rules

1. A held lease makes `gpu_busy()` and `wait_for_gpu_free()` treat the GPU as busy.
2. An unknown `nvidia-smi` reading is treated as busy.
3. A lease probe failure (Valkey down) is treated as held.
4. Use `respect_lease=False` only for raw telemetry, never before a model load.
