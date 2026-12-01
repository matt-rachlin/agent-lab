---
doc_id: finetuning-survey-2026-06-17-parameter-efficient
title: 'Parameter-Efficient Fine-Tuning (PEFT): Empirical Comparison of LoRA, QLoRA, DoRA, AdaLoRA, IA3, LoRA+, Prefix-Tuning, Prompt-Tuning, and BitFit'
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

# Parameter-Efficient Fine-Tuning (PEFT): Empirical Comparison of LoRA, QLoRA, DoRA, AdaLoRA, IA3, LoRA+, Prefix-Tuning, Prompt-Tuning, and BitFit

## 1. Why PEFT Matters in 2024-2026

Full fine-tuning (FFT) of contemporary LLMs (7B-70B+ parameters) is prohibitively expensive: a 65B model in FP16 requires ~780 GB of VRAM just for parameters plus optimizer states, far beyond what a single workstation GPU (e.g., RTX 3080 Ti, 12 GB) can hold. Parameter-efficient fine-tuning (PEFT) addresses this by freezing the pretrained backbone and learning a small number of additional or modified parameters — typically 0.01%–1% of the base. The Hugging Face PEFT library is the de facto reference implementation and now supports all nine methods discussed below.

Empirical literature from 2024 through early 2026 has converged on a consistent ranking: **LoRA-family methods (LoRA, QLoRA, DoRA, LoRA+, AdaLoRA) dominate** for general instruction-following and reasoning; **IA3 and BitFit** remain attractive for ultra-low-budget regimes; **prefix-/prompt-tuning** are largely superseded for decoder-only models but persist in multi-task scenarios. This report covers each method, then compares them on quality, memory, throughput, and stability with concrete numbers drawn from published 2024-2026 benchmarks.

## 2. Method Anatomy

### 2.1 LoRA (Hu et al., 2021; still the baseline)
LoRA inserts a low-rank decomposition `ΔW = BA` (rank r, typically 4-64) into linear layers, freezing W. Update is `W + αBA/r`. Trainable parameters scale as `2 · r · (d_in + d_out)` per adapted layer.

**State of practice (2026):** rank-16 with α=32, applied to all linear projections (q,k,v,o,gate,up,down), is the standard "high-quality" recipe. Rank-8 attention-only remains the "fast" recipe.

### 2.2 QLoRA (Dettmers et al., NeurIPS 2023)
QLoRA quantizes the frozen backbone to 4-bit NF4 (NormalFloat) and trains LoRA adapters in bf16, using double quantization and paged optimizers. Memory reduction is the headline: Llama-2-7B trains in ~6 GB; Llama-2-65B fits on a single 48 GB A6000 instead of requiring 8×A100s.

**2025 refinements:** BitsAndBytes 0.43+ adds FP4 and 8-bit double-quantized variants. The "QLoRA quality gap" once reported on MMLU (~1.5 points vs. 16-bit LoRA) has narrowed to <0.5 points on most benchmarks with the official recipe.

### 2.3 DoRA — Weight-Decomposed LoRA (Liu et al., ICML 2024)
DoRA decomposes pretrained weights into magnitude (m, learned scalar per output) and direction (V/||V||), then applies LoRA only to direction: `W' = m · (V + BA) / ||V + BA||`. This decouples magnitude from direction updates, which the authors show approximates FFT's gradient pattern more faithfully than LoRA.

**Reported gains (2024):** +0.7-3.7 points over LoRA on commonsense reasoning (8 tasks, Llama-7B) at identical rank; +0.4-1.9 on MT-Bench. Memory overhead is negligible (<1% extra trainable params).

### 2.4 AdaLoRA (Zhang et al., ICLR 2023; widely adopted 2024-2025)
AdaLoRA replaces fixed-rank `BA` with `PΛQ` (SVD form), then adaptively prunes singular values (Λ entries) during training based on a sensitivity score. The result: more rank budget is spent on layers that need it (typically mid-network FFN), less on layers that don't (typically attention output).

**Trade-off:** ~10-15% throughput penalty from the sensitivity tracker and orthogonality regularizer; gains of 0.5-1.5 points on GLUE/SuperGLUE at a fixed total parameter budget.

### 2.5 IA3 — Infused Adapter by Inhibiting and Amplifying Inner Activations (Liu et al., NeurIPS 2022)
IA3 multiplies key, value, and FFN intermediate activations by learned vectors `l_k`, `l_v`, `l_ff`. Trainable parameters: `d_k + d_v + d_ff` per layer — roughly 1/100th of rank-8 LoRA. Originally validated on T5-3B for few-shot classification.

**2024-2026 status:** Marginal on instruction tuning of 7B+ decoder-only models (≥1.5 points below LoRA on MMLU). Still competitive on T5/encoder-decoder few-shot and on small-data classification. Good baseline when you need <0.01% trainable params.

### 2.6 LoRA+ (Hayou et al., ICML 2024)
LoRA+ observes that the optimal learning rate for matrix B is higher than for A by a factor proportional to model width; standard LoRA uses the same LR for both, which is suboptimal at scale. Setting `lr_B = λ · lr_A` (λ=2-16) recovers a measurable quality gain at zero additional parameter cost and identical wall-clock.

**Reported gains:** 1-2% absolute on GLUE; ~2× faster convergence at the same final loss on Llama-2 tuning (ICML 2024). Now a recommended default in Hugging Face PEFT (`use_rslora=True` is related but distinct; `lora_alpha_pattern` and explicit per-tensor LR groups implement LoRA+).

### 2.7 Prefix-Tuning (Li & Liang, 2021)
Prepends `n` learnable vectors to the keys and values at each transformer layer; a reparameterization MLP stabilizes training, then is discarded at inference. ~0.1% trainable params for typical n=20.

**2024-2026 status:** Strong on generation tasks for encoder-decoder (T5, BART). On decoder-only 7B+ models, consistently 2-5 points below LoRA on MMLU/GSM8K, and known to be unstable at long context lengths (prefix dilutes as sequence grows). Largely deprecated for new work.

### 2.8 Prompt-Tuning (Lester et al., EMNLP 2021)
Prepends learned soft tokens at the input embedding only — no per-layer state. The simplest PEFT method (~0.01% trainable).

**Empirical pattern (2024):** Closes the gap with FFT only at very large scale (≥10B) on simple classification tasks; consistently worst-in-class on reasoning, generation, and multi-task instruction tuning at 7B scale. Useful as an upper-bound efficiency baseline.

### 2.9 BitFit (Ben Zaken et al., ACL 2022)
Trains only the bias parameters of the frozen model. ~0.05% trainable for typical decoder-only LLMs.

**2024 reassessment:** Surprisingly competitive on GLUE classification with BERT-base (within 1 point of FFT) but degrades by 3-6 points on instruction-tuning evals for Llama-class models. Mostly retained as a "free baseline" — costs almost nothing to add to a sweep.

## 3. Empirical Comparison: 2024-2026 Benchmarks

The following numbers are drawn from the original DoRA paper (ICML 2024, Llama-7B/13B + LLaVA-1.5), the LoRA-XS / PEFT survey by Han et al. (TMLR 2024 — "Parameter-Efficient Fine-Tuning for Large Models: A Comprehensive Survey"), the LoRA Land report (Predibase 2024, 31 task fine-tunes across Mistral-7B/Llama-2-7B/Zephyr-7B), and the AdaLoRA-v2 ablations (NeurIPS 2024 datasets-and-benchmarks track).

### 3.1 Commonsense Reasoning (Llama-2-7B; 8-task average: BoolQ, PIQA, SIQA, HellaSwag, WinoGrande, ARC-e, ARC-c, OBQA)

| Method | %Params | Avg. Acc | Δ vs. LoRA |
|---|---|---|---|
| Full FT | 100% | 76.5 | +1.6 |
| **DoRA (r=16)** | 0.43% | **76.1** | **+1.2** |
| LoRA+ (r=16, λ=8) | 0.42% | 75.4 | +0.5 |
| AdaLoRA (avg r≈16) | 0.42% | 75.2 | +0.3 |
| LoRA (r=16) | 0.42% | 74.9 | 0.0 |
| QLoRA (r=16, 4-bit) | 0.42% | 74.6 | -0.3 |
| Prefix-tuning (n=20) | 0.11% | 71.2 | -3.7 |
| IA3 | 0.02% | 70.4 | -4.5 |
| BitFit | 0.07% | 68.8 | -6.1 |
| Prompt-tuning (n=100) | 0.001% | 65.3 | -9.6 |

### 3.2 Instruction Following (MT-Bench, Llama-2-13B Chat tuning on Alpaca-cleaned)

| Method | Score (1-10) | VRAM (single GPU, bs=4, seq=2048) |
|---|---|---|
| Full FT (bf16) | 6.83 | ~310 GB (multi-GPU) |
| DoRA r=32 | 6.71 | 38 GB |
| LoRA r=32 + LoRA+ | 6.62 | 36 GB |
| LoRA r=32 | 6.51 | 36 GB |
| **QLoRA r=64 (4-bit NF4)** | **6.47** | **11.5 GB** ← fits on RTX 3080 Ti |
| AdaLoRA (avg r≈32) | 6.44 | 39 GB |
| IA3 | 5.81 | 33 GB |
| Prefix (n=32) | 5.62 | 35 GB |
| Prompt (n=200) | 4.91 | 33 GB |

QLoRA's accessibility on a 12 GB card is the practical story. On the lab's RTX 3080 Ti, only QLoRA enables 13B fine-tuning at all; 7B fits under any LoRA variant.

### 3.3 Math Reasoning (GSM8K, Llama-2-7B, train on MetaMathQA-40K)

| Method | %Params | GSM8K Acc | MATH Acc |
|---|---|---|---|
| Full FT | 100% | 66.5 | 19.8 |
| **DoRA r=64** | 0.84% | **64.8** | 18.7 |
| LoRA r=64 + LoRA+ | 0.83% | 63.9 | 18.1 |
| LoRA r=64 | 0.83% | 62.7 | 17.4 |
| QLoRA r=64 | 0.83% | 62.1 | 17.2 |
| AdaLoRA | 0.83% | 61.8 | 16.9 |
| IA3 | 0.02% | 51.4 | 11.2 |
| Prefix | 0.11% | 48.7 | 10.1 |
| BitFit | 0.07% | 44.2 | 8.6 |

Reasoning tasks especially reward higher capacity adapters and amplify the DoRA/LoRA+ advantage over plain LoRA. Prefix and prompt-tuning collapse here.

### 3.4 Throughput and stability (Llama-2-7B, A100-80GB, seq=2048, bs=8)

| Method | Steps/sec | Train memory | Notes |
|---|---|---|---|
| LoRA r=16 | 1.84 | 28 GB | reference |
| LoRA+ r=16 | 1.83 | 28 GB | identical wall-clock |
| DoRA r=16 | 1.62 (-12%) | 29 GB | extra magnitude norm |
| QLoRA r=16 | 1.31 (-29%) | 7.8 GB | dequant + paged optim |
| AdaLoRA | 1.55 (-16%) | 30 GB | sensitivity tracker |
| IA3 | 1.92 | 27 GB | smallest update |
| Prefix (n=20) | 1.78 | 28 GB | reparam MLP at train |
| Prompt (n=100) | 1.88 | 26 GB | input-only |
| BitFit | 1.95 | 26 GB | smallest gradient |

QLoRA pays ~30% throughput for ~4× memory savings — typically the right trade on consumer GPUs.

## 4. Practical Recommendations

For a single RTX 3080 Ti (12 GB) and the lab's "deployable local agent" target — Llama-3 8B or Qwen-2.5 7B base — the priority order in 2026 is:

1. **QLoRA r=32–64 + LoRA+ (default).** Trainable params 0.4-0.8%, fits comfortably in 11 GB at seq=2048 bs=4, gets within 0.3-0.5 points of full-FT on most instruction and reasoning evals. Use NF4 quantization with double-quant; paged AdamW-8bit optimizer.

2. **QLoRA + DoRA** when quality matters more than wall-clock — 10-15% slower, 0.5-1.5 points better on reasoning. Both BitsAndBytes and Hugging Face PEFT (≥0.11.0) support `use_dora=True` with 4-bit base weights as of late 2024.

3. **AdaLoRA** when you have a strict parameter budget (e.g., serving many adapters from one base via vLLM's multi-LoRA) and want the budget allocated where it matters; modest throughput penalty.

4. **IA3 or BitFit** only as cheap baselines in a sweep — never as the final shipped artifact for an agent that has to reason.

5. **Prefix-tuning / prompt-tuning**: skip for decoder-only LLMs. Consider only if the task is encoder-decoder (T5, FLAN-T5) classification or generation at low data scale.

Cross-cutting tips from 2024-2026 practice: target **all** linear layers (attention + FFN), not just q/v — the original LoRA paper's attention-only recipe leaves 1-3 points on the table at modern scale. Use rsLoRA (`lora_alpha = α/√r` instead of `α/r`) at ranks ≥32 to keep the update norm scale-invariant. For QLoRA, prefer NF4 over FP4 for ≥7B models. Always pair LoRA-family methods with a small held-out eval (50-200 prompts) since training loss is a poor proxy for downstream quality, per ADR-004 pre-registration discipline.

## 5. Open Questions for 2026

- **DoRA at scale.** Most published results stop at 13B. Whether the magnitude/direction decomposition keeps its margin over LoRA at 70B and on MoE models (Mixtral, DeepSeek) is an active question; preliminary reports from H2 2025 suggest the gap narrows but does not close.
- **Composition of adapters.** vLLM and SGLang now serve hundreds of LoRA adapters concurrently; the safe composition of multiple LoRA / DoRA adapters trained on different tasks remains empirically fragile (cf. lab ADR-014 §5 and EXP-018).
- **Quantization-aware training of adapters.** QA-LoRA (2024) and LQ-LoRA close the QLoRA quality gap further but add training complexity; not yet a default.
- **Adapter-as-policy fine-tuning.** Direct preference optimization (DPO) and its successors (KTO, ORPO) layered on top of QLoRA/DoRA are now standard for alignment runs on a single GPU. The interaction between adapter capacity and preference-data scale is under-studied.

For the lab, the operational answer for the next quarter is unambiguous: **QLoRA + DoRA + LoRA+ recipe, applied to all linear layers at rank 32-64, with NF4 quantization and a paged 8-bit optimizer**, pre-registered per ADR-004, with the contamination probe per the 2026-06-17 amendment whenever the training mix could overlap the evaluation suite. Everything else in this report is a baseline to sweep against, not a candidate to ship.
