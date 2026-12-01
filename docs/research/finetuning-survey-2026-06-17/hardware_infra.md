---
doc_id: finetuning-survey-2026-06-17-hardware-infra
title: 'Fine-Tuning Hardware + Infrastructure: 2025-2026 Practitioner''s Guide'
zone: lab
kind: guide
status: active
owner: m
created: '2026-06-17'
last_updated: '2026-06-17'
tags:
- lab
- research
- survey
---

# Fine-Tuning Hardware + Infrastructure: 2025-2026 Practitioner's Guide

## GPU Sizing: Memory Math First

Fine-tuning memory budget breaks down into four buckets: model weights, gradients, optimizer states, and activations. For Adam/AdamW in bf16 mixed precision, the standard rule is **~16 bytes per parameter** for full fine-tuning (2 bytes weights + 2 bytes gradients + 4+4 bytes for fp32 master weights + 4 bytes momentum + 4 bytes variance, with the activation cost layered on top). A 7B model needs ~112 GB just for the static state — already beyond a single H100 80GB before you account for activations and KV cache.

**Practical single-GPU ceilings (2025-2026):**

| Hardware | VRAM | Full FT (bf16) | LoRA r=16 | QLoRA 4-bit |
|---|---|---|---|---|
| RTX 3080 Ti / 3090 / 4090 | 12-24 GB | none | up to 7B | up to 13B |
| L40S / A6000 Ada | 48 GB | up to 1.5B | up to 13B | up to 34B |
| A100 80GB | 80 GB | up to 3B | up to 34B | up to 70B |
| H100 80GB | 80 GB | up to 3B | up to 34B | up to 70B |
| H200 / MI300X | 141-192 GB | up to 7B | up to 70B | up to 120B |
| B200 | 192 GB | up to 7B | up to 70B+ | up to 120B+ |

For the 12 GB Ampere card in this lab, the realistic ceiling is **QLoRA on 7B class models** with aggressive sequence length limits (2048-4096 tokens), tiled attention, and gradient checkpointing. Full fine-tuning is off the table; even LoRA on 13B requires offloading.

## Parallelism Choice: FSDP vs DeepSpeed ZeRO-3

Both shard the model state across ranks; the practical differences in 2025-2026:

**FSDP2 (PyTorch native, preferred for new work):**
- Per-parameter sharding (FSDP2's `fully_shard` API replaced the FSDP1 `FullyShardedDataParallel` wrapper).
- Cleaner integration with `torch.compile`, selective activation checkpointing, and TP composition via DTensor.
- Better support for 2D/3D parallelism (FSDP + TP + PP) — the path everyone takes at 70B+.
- HSDP (Hybrid Sharded Data Parallel) shards within a node, replicates across nodes — the right pattern for multi-node fine-tuning where inter-node bandwidth is the bottleneck.

**DeepSpeed ZeRO-3:**
- More mature CPU/NVMe offload (`zero_optimization.offload_optimizer` + `offload_param` to CPU or NVMe).
- ZeRO-Infinity for offloading weights themselves — the only realistic path for fine-tuning models larger than aggregate GPU memory on a single node.
- Integrates with HuggingFace Accelerate and Trainer with less ceremony than FSDP2 still, but the gap is closing.

**Decision rule:** If you have enough aggregate VRAM, use FSDP2. If you must offload weights/optimizer to CPU or NVMe to fit the model at all, ZeRO-3 with offload is still ahead. For composition with TP (Megatron-style tensor parallel) at 70B+, FSDP2's DTensor integration wins.

The communication cost ordering for ZeRO/FSDP stages: stage 1 (optimizer shard) ≈ DDP, stage 2 (+ gradient shard) adds an all-reduce, stage 3 (+ parameter shard) adds all-gathers per forward + backward — roughly 1.5× the comm volume of DDP. With slow interconnects (sub-NVLink, e.g. PCIe-only multi-GPU rigs) the comm overhead can dominate and you want HSDP or aggressive sharding granularity tuning.

## Gradient Accumulation: When and How Much

Gradient accumulation trades wall-clock time for effective batch size. Useful when:
- Your hardware can fit one or two samples but the recipe wants global batch 256+.
- You're tuning a learning rate that depends on effective batch size (most recipes do).

**Watchouts:**
- The infamous HuggingFace Trainer gradient accumulation loss-averaging bug (fixed late 2024) — if you're on an older version, micro-batch loss was incorrectly averaged when padding was present. Update to current `transformers` (4.46+) or use Unsloth's patched trainer.
- With FSDP, gradient accumulation should use `no_sync()` on intermediate micro-batches to skip the all-reduce — saves significant comm time. PyTorch's FSDP2 does this automatically when you set `set_requires_gradient_sync(False)` on intermediate steps.
- Activation checkpointing + accumulation compose well; expect 30-40% throughput hit from checkpointing in exchange for ~5× memory headroom for activations.

## FlashAttention: Now Table-Stakes

FlashAttention-3 (2024) is the current floor on H100/H200/B200 — 1.5-2× over FA2 by leveraging FP8 + async tensor cores + warp specialization. For Ampere (3090, A100, A6000), you're stuck on FA2 — FA3 doesn't backport because it depends on Hopper-specific features.

**What you actually need:**
- `pip install flash-attn --no-build-isolation` — the binary wheel install dance is finally smooth in 2025.
- For long context (>8K), FA2's variable-length packing (`flash_attn_varlen_func`) saves significant compute on padding — the right default for any SFT/DPO pipeline.
- Ring attention + FA for sequences beyond a single GPU's KV memory — important if you're fine-tuning at 32K+ context.
- xFormers' `memory_efficient_attention` is the fallback on older GPUs or AMD; performance gap to FA2 is ~20%.

For the 12 GB Ampere card here, FA2 is non-optional — without it, sequence length ceiling drops by ~3× from the O(n²) attention memory.

## FP8 Training: Real but Selective

FP8 training in 2025-2026 is production for pretraining at scale (Megatron-LM, NVIDIA NeMo, MS-AMP), but the picture for fine-tuning is more nuanced:

- **Hardware floor:** Hopper (H100/H200) or Blackwell (B200/GB200). Ada Lovelace (4090, L40S) has the FP8 tensor cores but framework support lagged. Ampere has no FP8 path.
- **TransformerEngine** (NVIDIA) is the canonical library. Drop-in `te.LayerNormLinear`, `te.MultiheadAttention` etc. with `fp8_autocast` context manager.
- **Delayed scaling** (collect max abs values over a window, scale FP8 ops accordingly) is the stable recipe; current scaling per-tensor is also viable on Blackwell.
- **Per-tensor vs per-block** scaling: Blackwell + DeepSeek-style fp8 training has popularized **per-128-element block scaling** for activations, **per-128×128 block** for weights — DeepSeek-V3's main training recipe. More numerical headroom than per-tensor.

For fine-tuning specifically: **FP8 forward + bf16 backward** is a safer recipe than full FP8 — gradient noise from FP8 backward sometimes destabilizes SFT/DPO loss. Test on your data before committing.

Expected speedup: 1.4-1.7× over bf16 on H100 for transformer fine-tuning, slightly higher on B200. Memory savings: ~30% for activations (weights stay bf16 in mixed-precision recipes).

## Post-FT Serving: vLLM vs SGLang

After you've fine-tuned, you have a choice between throughput-optimized batch inference (vLLM) and structured/programmatic serving (SGLang). Both moved fast in 2024-2025; current standings:

**vLLM (current major: v0.6+, V1 engine):**
- PagedAttention is still the differentiator for high-concurrency batch serving.
- V1 engine (2025) rewrote the scheduler — significantly better TTFT and multi-LoRA serving.
- **Multi-LoRA hot-swap**: serve dozens of LoRA adapters on top of one base model — the killer feature for fine-tuning pipelines. Push adapter weights, no full reload.
- Speculative decoding via Medusa, EAGLE-2, or draft models — 1.5-2.5× throughput on memory-bound workloads.
- FP8 KV cache + FP8 weights for inference; AWQ/GPTQ/Marlin kernels production-grade.

**SGLang (current major: v0.4+):**
- **RadixAttention** prefix-caching: significant TTFT wins when prompts share prefixes (system prompts, few-shot examples, agent tool descriptions). The right pick for agentic workloads with repeated context.
- Structured generation: native xgrammar / outlines integration with negligible overhead.
- Constrained decoding for tool use / JSON schemas — production-quality, faster than vLLM's outlines bridge.
- Tied or ahead of vLLM on Llama-class throughput for many workloads as of mid-2025.

**Decision rule:** Agent workloads with shared system prompts + structured output → SGLang. High-volume diverse-prompt serving or multi-adapter LoRA serving → vLLM. Many shops run both behind a router. For local agent serving on a 12 GB card, SGLang's prefix caching saves significant TTFT on repeated tool-use contexts; this lab's own ADR-015 spike landed at 8.9× over baseline at BFCL 0.838 c16.

## Budget Guidance 2025-2026

**Cloud GPU spot pricing (approximate, USD/hr, late 2025):**

| GPU | Spot | On-demand |
|---|---|---|
| A100 80GB | $0.80-1.50 | $1.80-3.00 |
| H100 80GB | $1.80-2.80 | $3.00-5.00 |
| H200 141GB | $2.50-3.50 | $4.00-6.00 |
| L40S 48GB | $0.60-1.00 | $1.20-2.00 |
| B200 192GB | $4.00-6.00 | $6.50-10.00 |
| MI300X 192GB | $1.50-2.50 | $2.50-4.00 |

The Blackwell premium is shrinking fast; expect H100 prices to keep falling through 2026 as B200 supply normalizes. MI300X is the value play if your framework stack supports ROCm cleanly (vLLM does; some FA3 recipes don't).

**Rules of thumb for fine-tuning budgets:**
- 7B QLoRA SFT on 100K samples: 1 × H100 for 4-8 hours, ~$20-50 spot.
- 7B full FT on 100K samples: 4-8 × H100 for 4-8 hours, ~$80-200 spot.
- 70B QLoRA: 1 × H100 for 1-2 days, ~$50-150 spot.
- 70B full FT: 16-32 × H100 multi-node for 1-3 days, $1K-5K range.
- 70B continued pretrain on 100B tokens: 64-128 × H100 for 1-2 weeks, $20K-80K.

**Local rig economics:** A single 4090 (~$1800) or 5090 (~$2500) covers QLoRA on most 13B-class workloads. A used A100 80GB ($10-15K) or new L40S ($8K) covers serious 70B QLoRA + LoRA full-precision serving. Dual 3090s with NVLink (~$1500-2000 used) is still surprisingly competitive for QLoRA workflows where the bottleneck is VRAM not compute. The break-even vs cloud for a single researcher is roughly 1500-2500 H100-equivalent hours per year.

**The 2026 inflection:** B200 + Blackwell datacenter rentals are normalizing; if you're starting a multi-month fine-tuning campaign in 2026, pricing your batches against B200 spot rather than H100 is the right exercise — the FP8/FP4 throughput gains often beat the per-hour premium for large models. For sub-13B fine-tuning, H100 spot remains the price-performance sweet spot through at least mid-2026.

## Infrastructure Glue: What Actually Bites

A few things that consume disproportionate time relative to the headline parallelism / kernel choices:

- **Checkpoint I/O:** FSDP2's `SHARDED_STATE_DICT` to local NVMe, then async upload to object storage. Saving a 70B full checkpoint to a single rank's CPU is the single largest source of stalls in multi-node SFT.
- **Dataset streaming:** WebDataset + `wds.split_by_node` + `wds.split_by_worker` for 100B+ token pretrain; HuggingFace `datasets.IterableDataset` with `to_iterable_dataset(num_shards=...)` for SFT.
- **Mixed precision gotchas:** Optimizer master weights must stay fp32; gradient scaling for fp16 is mostly dead in favor of bf16 (no scaling needed). For FP8, the unscale step lives in TransformerEngine.
- **Compile + FSDP interaction:** `torch.compile(model)` outside the FSDP wrap, with `fullgraph=False`. Compile-then-FSDP causes graph breaks at all-gather boundaries.
- **NCCL tuning:** `NCCL_P2P_LEVEL=NVL`, `NCCL_IB_HCA` for multi-node IB, `NCCL_ASYNC_ERROR_HANDLING=1` for graceful failure. Topology-aware FSDP process group ordering matters more than people expect at 8+ nodes.

The arc of 2025-2026 fine-tuning infrastructure is consolidation: FSDP2 absorbing TP via DTensor, vLLM/SGLang both serving LoRA adapters natively, FP8 becoming default on Hopper+, and the long-context recipe (ring attention + FA + sequence parallelism) standardizing. The boring stack works; pick the parallelism that matches your interconnect and the serving engine that matches your workload shape.
