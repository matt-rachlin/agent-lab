---
doc_id: runbook-mech-interp-hooks
title: Mechanistic interpretability hooks — activation caching with TransformerLens
zone: lab
kind: runbook
status: active
owner: m
created: '2026-06-17'
last_updated: '2026-07-04'
last_verified: '2026-06-17'
tags:
- lab
- runbook
- interp
- transformer-lens
depends_on:
- kind: code
  target: packages/lab-interp/src/lab/interp/hooks.py
---

# Mechanistic interpretability hooks

Quick guide to installing TransformerLens, opening an activation cache
over a local model forward pass via `lab.interp.hooks`, and staying
inside the 12 GB VRAM budget on the 3080 Ti.

The public surface lives in
[`packages/lab-interp/src/lab/interp/hooks.py`](../../packages/lab-interp/src/lab/interp/hooks.py).
ADR-054 records the broader mech-interp scope (method + causal-validation
bar); this runbook covers the practical "how do I get a cache out of a 7B
model" path.

## 1. Install

`transformer-lens` is an opt-in extra on the `lab-interp` workspace
package — the base `uv sync` deliberately skips it so the default
environment stays light. Install via the extra:

```bash
cd /data/lab/code
just interp-setup   # populates a SEPARATE .venv-interp with transformer-lens + torch
```

`lab.interp.hooks` itself imports clean without the extra installed;
the import only fails at the first call to `install_activation_cache`,
with a `RuntimeError` that points back at this install command.

**Running interp scripts**: always use `.venv-interp/bin/python
scripts/expNNN_*.py`. Do **not** `uv pip install transformer-lens` into
`.venv` — it drags a `transformers` pin that breaks the `mypy` / `pyright`
gate on unrelated files, and `uv run` reverts it anyway. The separate
`.venv-interp` exists precisely to avoid that churn.

## 2. Example session — cache layer-12 residual stream on qwen2.5-7b

```python
from lab.interp.hooks import install_activation_cache

with install_activation_cache(
    "qwen2.5-7b",          # any HookedTransformer model id
    layers=[12],           # expands to blocks.12.hook_resid_post
) as handle:
    cache = handle.forward("The capital of France is")
    resid = cache["blocks.12.hook_resid_post"]
    print(resid.shape)     # [batch=1, seq, d_model]
```

The handle is a context manager: on exit it drops its reference to the
`HookedTransformer` so the next `torch.cuda.empty_cache()` (or the GC)
can reclaim VRAM. For multi-hook-point captures, pass explicit
TransformerLens hook names via the `hook_points=` kwarg — `layers=`
and `hook_points=` are unioned and deduped.

## 3. Memory budget — 12 GB VRAM ceiling

| Model | bf16 weight footprint | TransformerLens load | Verdict on 3080 Ti (12 GB) |
|---|---|---|---|
| qwen2.5-0.5b | ~1 GB | ~1.5 GB | Easy. Use for hook-name exploration / unit tests. |
| qwen2.5-1.5b | ~3 GB | ~4 GB | Easy. |
| qwen2.5-7b   | ~14 GB headline → ~11 GB after attn/MLP folding | ~11–12 GB | At the edge. Workable for small-batch caches; one extra activation tensor can OOM. |
| **qwen3-14b** | **~28 GB** | — | **Does not fit.** TransformerLens does not stream weights to disk. Use the 7B base or smaller. |

Practical guardrails:

- **Cache exactly what you need.** Pass `layers=[...]` or
  `hook_points=[...]` — `run_with_cache` without a `names_filter`
  captures *every* hook point and balloons VRAM by ~3x.
- **Single-prompt forward passes.** TransformerLens batches by stacking
  along dim 0; long prompts at batch >1 are what tips qwen2.5-7b over.
- **Free promptly.** Use the handle as a context manager, then
  `torch.cuda.empty_cache()` before loading the next model.
- **Reach for larger models via remote inference, not local hooks.**
  Mech-interp wants white-box access; production-scale models are
  served via llama-swap / SGLang and are out of scope for `lab.interp`.

## 4. What's next (probe stub)

`lab.interp.probes.attach_linear_probe` is currently a
`NotImplementedError` stub — see its module docstring for the planned
shape (training loop + serializer). The hooks landed first so callers
can start caching activations now and feed them into ad-hoc probe
notebooks while the trained-probe API stabilizes.
