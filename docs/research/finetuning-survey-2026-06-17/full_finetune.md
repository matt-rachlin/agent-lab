---
doc_id: finetuning-survey-2026-06-17-full-finetune
title: 'Full Parameter Fine-Tuning in 2025-2026: When It Earns Its Keep'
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

# Full Parameter Fine-Tuning in 2025-2026: When It Earns Its Keep

## The honest framing

By late 2025, parameter-efficient fine-tuning (PEFT) — LoRA, QLoRA, DoRA, and their descendants — has become the default for adapting open-weight LLMs. Yet full-parameter fine-tuning (FFT) has not been retired. It remains the canonical approach when the work being done to the model is *structural* rather than *stylistic*: re-pretraining on a new domain, recovering capabilities lost to aggressive quantization, building base models for downstream PEFT, or producing the reference checkpoint against which adapter methods are measured. The interesting question in 2026 is not "FFT vs LoRA" in the abstract — it is "when does the delta justify 10–50× the compute and engineering effort?"

## When FFT is worth the cost

A practical decision rubric, drawn from the picture that has settled across labs and open-source practitioners:

**Reach for FFT when:**

1. **Domain shift is large.** Adapting a general LLM to clinical notes, low-resource languages, code in an unusual stack, or a proprietary corpus that diverges substantially from the pretraining mix. LoRA's low-rank update sits inside the span of existing weights; FFT can rewrite representations. The Allen Institute's OLMo continued-pretraining work and the Llama-3 medical/legal adaptations published in 2024–2025 both showed measurable gaps where LoRA plateaued and FFT continued to improve.
2. **Instruction-tuning a *base* model from scratch.** The first SFT pass on a raw pretrained checkpoint is almost always full-parameter at the frontier labs. PEFT is then layered on the resulting instruct model for downstream task adaptation.
3. **Knowledge injection, not just behavior shaping.** LoRA is excellent at "respond in this format" or "follow this persona." It is weaker at "incorporate this body of factual content." When the goal is to internalize new facts (not just retrieve them via RAG), FFT outperforms — though continued pretraining followed by SFT is the more disciplined recipe.
4. **Producing the gold reference.** When you are running an ablation and need an upper bound on what fine-tuning can achieve, FFT is the ceiling.
5. **Distillation targets.** Training a smaller dense model on a teacher's outputs typically uses FFT on the student.
6. **Alignment / RLHF / DPO at scale.** RLHF policy training is usually full-parameter; PEFT-RLHF works for small-scale alignment but is not the production path at frontier labs.

**Stick with PEFT when:**

- The task is narrow (single domain, single format) and the base model is already strong on it.
- You need to serve many fine-tuned variants from one base model (multi-tenant) — LoRA adapters compose cleanly at serving time, FFT checkpoints do not.
- Your dataset is small (<100k examples) — FFT overfits faster than LoRA on small data because every parameter has gradient signal.
- Hardware budget is tight. A 70B FFT requires ~16× the memory of a rank-16 LoRA at equivalent batch size.

## Memory and compute: the actual numbers

The memory footprint of FFT is dominated by the optimizer state, not the weights themselves. For a model with `P` parameters trained in mixed precision with AdamW:

- **Weights (bf16):** 2P bytes
- **Gradients (bf16):** 2P bytes
- **Optimizer state (fp32 master weights + fp32 momentum + fp32 variance):** 12P bytes
- **Activations:** highly variable; scales with sequence length × batch × hidden dim

Total: roughly **16P bytes** before activations. A 7B model is ~112 GB. A 70B model is ~1.12 TB. A 405B model is ~6.5 TB. The 12 GB on a 3080 Ti cannot hold a 7B model's optimizer state under naive FFT — not even close. FFT on consumer hardware is largely a fiction unless you push hard on the techniques below.

By contrast, rank-16 LoRA on a 7B model adds ~20M trainable parameters; the optimizer state is ~240 MB. The 7B base weights can be 4-bit quantized (3.5 GB) and frozen. QLoRA on a 7B fits comfortably in 12 GB.

## FSDP, DeepSpeed ZeRO, and the sharding landscape

By 2025–2026 the parallelism story has consolidated. Two stacks dominate:

**PyTorch FSDP / FSDP2.** FSDP shards parameters, gradients, and optimizer states across data-parallel ranks (this is "Fully Sharded Data Parallel", semantically equivalent to ZeRO-3). FSDP2, available in PyTorch 2.4+ and stabilized through 2025, uses `DTensor` instead of the older flat-parameter scheme. The benefits: cleaner integration with tensor parallel, per-parameter sharding (no padding waste), better mixed-dtype handling, and proper `state_dict` semantics. As of 2026 FSDP2 is the default in `torchtune`, the Hugging Face TRL stack, and most lab-internal training frameworks. The older FSDP1 is being deprecated.

**DeepSpeed ZeRO.** Still widely used, especially via the Hugging Face `accelerate` integration. ZeRO-1 shards optimizer state only; ZeRO-2 adds gradients; ZeRO-3 shards weights as well (equivalent to FSDP). ZeRO-Offload pushes optimizer state to CPU; ZeRO-Infinity pushes to NVMe. For frontier-scale training (>100B), ZeRO-3 + tensor parallel + pipeline parallel ("3D parallelism") is the standard combination, though Megatron-LM and NVIDIA's NeMo handle this more natively than DeepSpeed alone.

**Practical guidance.** For a single node with 8 GPUs training a 7B–13B model, FSDP2 with `SHARD_GRAD_OP` (ZeRO-2 equivalent) is usually the right starting point — full sharding is overkill and adds communication overhead. For 70B on a single node, full sharding (`FULL_SHARD`) becomes necessary. Above 70B you need multi-node and almost certainly tensor parallelism inside each node combined with FSDP across nodes. The 405B Llama-3.1 reference training used 4-way tensor parallel, 8-way pipeline parallel, FSDP across the rest, on 16k H100s.

## Gradient checkpointing

Activation memory is the second great consumer after optimizer state. Gradient checkpointing (re-materialization) trades compute for memory: instead of storing every layer's activations for backward, store only checkpoints at layer boundaries and recompute the intermediates. The cost is roughly a 30% wall-clock penalty (one extra forward pass) for a 5–10× reduction in activation memory.

In practice in 2025–2026:

- **Always on for FFT at 7B+.** Without it, sequence length 4096 with batch 1 may not fit.
- **Selective checkpointing.** Newer approaches checkpoint only the attention block, not the MLP, recovering some of the throughput loss. PyTorch's `torch.utils.checkpoint` and FSDP's `apply_activation_checkpointing` both support this.
- **CPU offloading of activations.** Available in DeepSpeed and increasingly in FSDP2; useful when even checkpointing is not enough but you have PCIe bandwidth to spare.

## Mixed precision: bf16 standard, fp8 emerging, fp4 experimental

The mixed-precision landscape has stabilized:

**bf16** is the unambiguous default for both pretraining and FFT. The wider exponent range eliminates the loss-scaling dance that fp16 required, and the precision loss in the mantissa is tolerable for stable training. Optimizer master weights stay in fp32. Every serious training framework defaults to this.

**fp8** entered production training in 2024 on H100/H200 hardware and is now mainstream for frontier training in 2025–2026. Two formats: E4M3 (more mantissa, for forward) and E5M2 (more exponent, for backward gradients). NVIDIA's Transformer Engine, MS-AMP, and the integration in PyTorch 2.5+ (`torch._scaled_mm`) make fp8 GEMMs accessible without writing CUDA. The wins: ~1.5–2× throughput vs bf16, ~50% less memory for weights and activations during the forward/backward pass. The catch: optimizer state stays in higher precision, careful per-tensor scaling is required, and certain operations (LayerNorm, softmax) stay in bf16/fp32. The Ampere-class RTX 3080 Ti referenced in this lab's hardware frame does **not** support fp8 tensor cores — fp8 is Hopper (H100/H200) and Blackwell (B100/B200/B300, GB200/GB300) only.

**fp4 / mxfp4.** Blackwell-class GPUs added native fp4 support, and 2025 saw the first credible papers demonstrating stable fp4 *training* (not just inference quantization). DeepSeek and others published fp4 training results within ~0.5% of bf16 baselines on >1T-token runs. As of mid-2026 this is still an active research frontier rather than a default, but the trajectory is clear.

**Quantization-aware fine-tuning.** Distinct from training in lower precision: QAT/QLoRA-style approaches train adapters on top of 4-bit (NF4, INT4) frozen weights. For FFT, the closest equivalent is the GaLore / Q-GaLore family (low-rank gradient projection) and the recent FT8 / "true fp8 FFT" work, which keeps weights and gradients in fp8 throughout.

## The 2025–2026 PEFT landscape, briefly, for contrast

To make the FFT-vs-PEFT decision cleanly you need a sense of where PEFT has moved:

- **LoRA** remains the baseline. Rank 8–64 covers most use cases.
- **DoRA** (Weight-Decomposed LoRA) consistently closes ~30–50% of the LoRA-to-FFT gap with the same parameter budget. Increasingly the default choice over vanilla LoRA when quality matters.
- **QLoRA** (4-bit NF4 base + LoRA) is the consumer-GPU workhorse. 70B fine-tunes fit in 48 GB with QLoRA; the 3080 Ti can QLoRA a 7B.
- **PiSSA, OLoRA, LoRA+** — initialization tricks that converge faster than vanilla LoRA.
- **ReFT** — representation-level steering, much smaller parameter counts than LoRA for some tasks.
- **Spectrum / Targeted FFT** — fine-tune only the layers with highest signal-to-noise, a hybrid that captures some FFT benefits at lower cost.

The empirical pattern across 2024–2025 leaderboards: on narrow tasks with strong base models, LoRA/DoRA reach within 1–2 points of FFT. On domain-shift, knowledge-injection, and out-of-distribution generalization, the gap widens to 5–15 points and FFT wins.

## A worked example: when this lab would reach for FFT

Most experiments in this lab will be PEFT — they are narrow capability probes on strong base models with limited compute (one 3080 Ti, 12 GB). FFT is essentially unavailable locally above ~1B parameters without aggressive offloading. The pre-registration discipline (ADR-004, N≥8 seeds with pass^k) makes FFT particularly expensive because it multiplies the per-seed cost. The realistic FFT path from this box is: rent H100s or B200s on a cloud burst for a single FFT reference run, then run the seeded PEFT comparison locally.

Cases where this lab would justify the cloud burst:

- **Capability ceiling experiments.** When a finding needs an upper bound — "is the LoRA result limited by the method or the base model?" — one FFT run answers it.
- **Continued pretraining on a target corpus** before any task-specific FT, when the corpus diverges substantially from the base model's mix.
- **Distilling a frontier teacher into a smaller dense student** for local deployment. The student training is FFT; the teacher inference is API.

Most everything else — instruction-following improvements, format adherence, tool-use grounding, persona, domain QA where the domain is already represented in pretraining — is a LoRA or DoRA job on the local box.

## Recommendations heading into late 2026

1. **Default to PEFT.** Reach for FFT only when the decision rubric above triggers. The cost differential is too large to absorb casually.
2. **When FFT is needed, use FSDP2 with bf16 as the baseline.** Add gradient checkpointing immediately. Add fp8 if the hardware supports it. Hold optimizer state in fp32.
3. **Don't conflate "more parameters trained" with "better result."** On small datasets, FFT overfits faster than LoRA. The Pareto frontier shifts with dataset size; below ~100k high-quality examples, PEFT often wins outright.
4. **Track the contamination probe (ADR amendment, 2026-06-17).** FFT especially risks fitting to leaked eval data because every parameter can absorb it. A paired orig/perturbed eval at n≥100 is the minimum guardrail.
5. **Treat fp8 FFT as production-ready on Hopper/Blackwell, experimental on older hardware.** The throughput win is real, but only with proper scaling and only on supported GPUs.
6. **Watch fp4 training results through late 2026.** If the Blackwell-class fp4 work continues to hold up, the cost ratio between FFT and PEFT may compress enough to shift the default in the other direction by 2027.

The high-level takeaway: FFT in 2026 is a specialist tool for structural model surgery, not a general method. The systems engineering — FSDP2 sharding, gradient checkpointing, mixed precision — has matured to the point where it is no longer the bottleneck. The bottleneck is knowing when the work being done actually requires rewriting the weights versus steering them.
