---
doc_id: diffusion-domain-survey-2026-07-15-language-diffusion
title: 'Diffusion language models (research track)'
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

# Diffusion Language Models — Landscape for a 12 GB Local Lab (July 2026)

**Scope:** discrete / masked diffusion LLMs (dLLMs) as a research track for local, agent-driven
workflows. Hardware frame: one RTX 3080 Ti (12 GB, Ampere SM86, bf16 yes / FP8 no), 64 GB RAM,
~235 GB disk. Date of survey: 2026-07-15. All numbers below are sourced (see Sources).

---

## 1. What these models are and how inference works

A diffusion LLM replaces left-to-right autoregressive (AR) decoding with **iterative denoising over a
whole block of positions at once**. The dominant open paradigm is **absorbing-state / masked diffusion**:
the forward process progressively replaces tokens with a `[MASK]` absorbing state; the reverse process is
a Transformer trained to predict the masked tokens. Lineage: **D3PM** (Austin 2021, formalized discrete
diffusion) → **SEDD** (score-entropy) → **MDLM** (Sahoo, NeurIPS 2024 — the "SUBS" substitution
parameterization that reduces the loss to a *weighted mixture of masked-LM cross-entropies*, +17% PPL
over SEDD) → **MD4 / Duo** (Sahoo 2025, sharpened objectives). This training recipe is why scaling to
LLaDA-size worked: it's essentially BERT-style MLM under a principled continuous-time ELBO.

**Inference loop (masked dLLM):** start from an all-`[MASK]` block of length L; run N denoising steps;
at each step the model predicts a distribution over every masked position *in parallel*, commits the
highest-confidence ones, and **remasks** the rest for the next step. Key knobs:

- **Steps N** vs sequence length L — fewer steps = faster but lower quality; this is the tunable
  quality/speed dial AR models don't have.
- **Remasking strategy** — *low-confidence remasking* (keep only high-confidence tokens; LLaDA's default),
  random remasking, or *semi-autoregressive / block* remasking (decode left-to-right in blocks).
- **Any-order / arbitrary-order generation** — positions can be filled in a data-dependent order
  (Dream's "confidence" ordering), which is what gives native **infilling** and **planning** advantages.

**The KV-cache problem (central to local viability):** bidirectional attention means naive dLLMs recompute
attention over the whole block every step, so despite "parallel decoding" their *wall-clock* speed often
**lagged** AR at equal size. Two lines fixed this: (a) **block diffusion** architectures that restore a
causal KV cache between blocks, and (b) **training-free cache approximations** like Fast-dLLM.

---

## 2. Open checkpoints (the ones that matter)

### LLaDA family (Renmin U. / GSAI-ML; Ant Group for MoE line)
- **LLaDA 8B** — arXiv 2502.09992 (Feb 2025; NeurIPS 2025 **oral**). 8B dense, trained *from scratch* on
  **2.3T tokens** (0.13M H800-hrs) + SFT on 4.5M pairs. **MIT license.** HF: `GSAI-ML/LLaDA-8B-Base`,
  `GSAI-ML/LLaDA-8B-Instruct`. Competitive with **LLaMA3-8B** in-context; notably **breaks the reversal
  curse** (beats GPT-4o on reversal-poem completion). The reference open dLLM.
- **LLaDA 1.5** — arXiv 2505.19223 (May 2025). Adds **VRPO** (variance-reduced preference optimization) —
  the DPO-analog for masked diffusion, tackling high-variance ELBO likelihood estimates via antithetic
  sampling + Monte-Carlo budget allocation. Gains over SFT-only: GSM8K +4.7, HumanEval +3.0, MBPP +1.8,
  IFEval +4.0, Arena-Hard +4.3. HF: `GSAI-ML/LLaDA-1.5`.
- **LLaDA-V** — vision-language variant (LLaDA + visual instruction tuning). Fast-dLLM confirms it as a
  supported multimodal target.
- **LLaDA-MoE (7B-A1B)** — arXiv 2509.24389 (Sept 2025, Ant Group + Renmin U.; "first native-MoE dLLM").
  **7B total / ~1.4B active**, 64 experts top-8, trained from scratch on ~20T tokens. Matches
  **Qwen2.5-3B-Instruct** on knowledge/code/math/agent tasks at 1.4B active — the most *local-friendly*
  quality/compute point in the family.
- **LLaDA 2.0 / 2.1** — arXiv 2512.15745 (Dec 2025, InclusionAI/Ant). Scales the MoE line to **~100B**
  with token-editing. Repo `inclusionAI/LLaDA2.X`. **Offload/cloud-only** on our hardware.

### Dream family (HKU NLP + Huawei Noah's Ark)
- **Dream 7B** — arXiv 2508.15487. 7B, **adapted from Qwen2.5-7B** weights (not from scratch — cheaper
  path). **Apache-2.0.** HF: `DreamLM/Dream-v0-Base-7B`, `Dream-v0-Instruct-7B`. Rivals/exceeds
  same-size AR on general/math/**planning**; arbitrary-order + infilling + tunable steps. Uses a custom
  `diffusion_generate()` in HF transformers. **Docs state ≥20 GB VRAM in bf16** — does *not* fit 12 GB
  natively.
- **Dream-Coder 7B** — arXiv 2509.01142. First *fully* open (data+code+weights) diffusion code LLM,
  adapted from Qwen2.5. Emergent any-order decoding (sketch-first for hard algorithms, L→R for
  completions). **HumanEval pass@1: 66.5 base / 82.9 instruct; MBPP 75.9 / 79.6** — matches AR baselines,
  best-in-class among dLLMs. Native infilling makes it a strong *local code draft/infill engine*.

### Block-diffusion & objective lineage (research substrate, small checkpoints)
- **MDLM** — arXiv 2406.07524, NeurIPS 2024, `kuleshov-group/mdlm`. The objective everyone builds on.
- **BD3-LM (Block Discrete Denoising Diffusion)** — arXiv 2503.09573, **ICLR 2025 oral**,
  `kuleshov-group/bd3lms`. Diffusion *within* blocks, AR *between* blocks → **restores KV caching** and
  arbitrary-length generation. Block size interpolates AR↔diffusion. SOTA diffusion PPL 20.73 (vs AR 17.54)
  on OWT. This is the architectural idea the commercial models (Mercury) and Fast-dLLM v2 converged on.
- **Eso-LMs (Esoteric LMs)** — arXiv 2506.01928. Any-order diffusion fusing AR + MDM with a KV cache.
- These are GPT-2/small-scale — ideal for *from-scratch training on the 3080 Ti* in interp experiments.

### Closed frontier (context only — not local)
- **Inception Mercury / Mercury 2** — arXiv 2506.17298. First commercial-scale dLLM. Independently
  measured (Artificial Analysis) at **1109 tok/s (Coder Mini) / 737 tok/s (Coder Small) on one H100**,
  ~10× faster than speed-optimized AR at comparable quality (Mercury Coder ≈ GPT-4.1-nano quality).
  Mercury 2 (Feb 2026) is a reasoning dLLM at **~1000 tok/s** vs ~89 tok/s (Claude 4.5 Haiku reasoning).
  Closed API only.
- **Gemini Diffusion** — Google, announced I/O 2025. Frontier-scale dLLM, closed. Establishes that the
  paradigm scales; no weights.

---

## 3. Speed / quality vs autoregressive — the honest picture

- **Quality at equal size: roughly at parity.** LLaDA-8B ≈ LLaMA3-8B; Dream-7B ≈ Qwen2.5-7B;
  Dream-Coder ≈ AR code baselines. dLLMs do *not* yet beat AR on raw benchmarks — the pitch is
  **speed + controllability at similar quality**, plus a few genuine capability wins (reversal curse,
  planning, infilling).
- **Speed is conditional, not automatic.** Vanilla masked dLLMs were often *slower* wall-clock than AR
  because of the no-KV-cache problem. The unlock is **Fast-dLLM** (arXiv 2505.22618, **NVlabs**,
  training-free): block-wise approximate KV cache (2–3.6× alone) + confidence-aware parallel decoding →
  **up to 27.6× end-to-end** over vanilla LLaDA (8-shot, 1024-gen). Generalizes across LLaDA, Dream,
  LLaDA-V. **Fast-dLLM v2** (arXiv 2509.26328) bakes this into a block-diffusion architecture.
- **Reality check for agents (important for this lab):** *"The Bitter Lesson of Diffusion Language Models
  for Agentic Workflows"* (arXiv 2601.12979, Jan 2026) finds current dLLMs underperform AR on **tool
  calling**, suffer from **KV-cache/long-context** limits in multi-step loops, despite theoretical speed
  advantages. Read this before betting on dLLMs as agent *drivers*. Their sweet spot is more likely
  **draft/infill sub-engines** than top-level orchestrators.

---

## 4. Inference tooling maturity

- **HF transformers:** Both LLaDA and Dream ship custom code with a `diffusion_generate()` /
  remasking-aware sampler. Dream pins older `transformers==4.46.2` + `torch==2.5.1` — expect
  trust-remote-code and version-pinning friction. Native bf16 needs ~16 GB (LLaDA-8B) / ≥20 GB (Dream-7B).
- **llama.cpp:** **Dream and LLaDA support is merged**, exposed via **`llama-diffusion-cli`** (see
  ggml-org discussion #12208). This is the single most important local-fit fact: it means **GGUF
  quantization** of these models to Q4/Q5, running the diffusion denoising loop on the 3080 Ti.
- **Fast-dLLM** ships an official NVlabs repo (drop-in on top of LLaDA/Dream, GPU path).
- **Unsloth** has begun documenting diffusion-LLM local runs (e.g. DiffusionGemma), signaling
  ecosystem-level fine-tuning support arriving.
- Edge/NPU forks exist (`LLADA.CPP`), evidence of a real optimization community.

## 5. Fine-tuning story

- **SFT** works exactly like MLM training (mask-and-predict); LLaDA/Dream/Dream-Coder release recipes.
- **Preference alignment** is the hard part — **VRPO (LLaDA 1.5)** is the reference method for DPO-style
  alignment under the high-variance diffusion ELBO. Any lab RLHF/DPO work on dLLMs must start here.
- **Adaptation from AR weights** (Dream from Qwen2.5) is a cheap path — you can convert an existing AR
  checkpoint into a diffusion sampler with continued training, far cheaper than LLaDA's from-scratch 2.3T.
- On a 12 GB card: full FT of 7–8B is out; **QLoRA/LoRA on the masked-diffusion objective** is the
  realistic local FT path (and an under-explored recipe — most published FT is multi-GPU).

## 6. What a small lab can uniquely investigate (open questions)

1. **dLLM as a local draft/infill engine inside an AR agent loop** — use Dream-Coder for fill-in-the-middle
   code edits or LLaDA for constrained-region rewriting, with an AR model as the planner/tool-caller.
   Directly tests the "Bitter Lesson" boundary and fits the lab's *deployable local agent* mission.
2. **Remasking-strategy / step-count sweeps** — the quality/speed dial is a clean, cheap ExpRun sweep on
   one GPU (steps × block-size × remasking policy × confidence threshold), with pass^k + bootstrap CIs.
   Almost no published local-hardware Pareto curves exist for the 3080-Ti class.
3. **Interp on any-order generation** — dLLMs expose *decoding order* as an observable. Which positions get
   committed first, and does commit-order correlate with a planning/parse structure? Small BD3-LM/MDLM
   checkpoints are trainable from scratch on the 3080 Ti — a genuine mech-interp substrate AR models lack.
4. **Fast-dLLM validation at Q4** — does the approximate-KV-cache speedup survive GGUF quantization on
   Ampere, and what's the quality tax? Publishable, hardware-grounded, nobody's measured it locally.
5. **Infilling / constrained-decoding evals** — dLLMs' native bidirectionality should beat AR at FIM and
   grammar-constrained generation; build an eval harness (there's active work on CFG-constrained dLLM
   decoding — arXiv 2602.00612) and measure on local checkpoints.
6. **Contamination-safe reversal-curse & bidirectional-reasoning probes** — LLaDA's reversal-curse win is
   a concrete, reproducible capability claim to stress-test with the lab's paired orig/perturbed protocol.

---

## Sources
- [LLaDA — arXiv 2502.09992](https://arxiv.org/abs/2502.09992) — primary paper, NeurIPS 2025 oral (authoritative).
- [ML-GSAI/LLaDA repo](https://github.com/ML-GSAI/LLaDA) — official code + MIT license + HF checkpoint links.
- [LLaDA 1.5 — arXiv 2505.19223](https://arxiv.org/abs/2505.19223) & [HF GSAI-ML/LLaDA-1.5](https://huggingface.co/GSAI-ML/LLaDA-1.5) — VRPO alignment (authoritative).
- [LLaDA-MoE — arXiv 2509.24389](https://arxiv.org/abs/2509.24389) & [aibase launch note](https://www.aibase.com/news/21246) — MoE dLLM specs (paper authoritative; news secondary).
- [LLaDA2.0 — arXiv 2512.15745](https://arxiv.org/pdf/2512.15745) & [inclusionAI/LLaDA2.X repo](https://github.com/inclusionAI/LLaDA2.X) — 100B MoE scaling (authoritative).
- [Dream 7B — arXiv 2508.15487](https://arxiv.org/abs/2508.15487) & [DreamLM/Dream repo](https://github.com/DreamLM/Dream) — checkpoints, Apache-2.0, ≥20 GB VRAM, transformers usage (authoritative).
- [Dream-Coder 7B — arXiv 2509.01142](https://arxiv.org/abs/2509.01142) & [HKU NLP blog](https://hkunlp.github.io/blog/2025/dream-coder/) — code dLLM, HumanEval/MBPP numbers (authoritative).
- [BD3-LM / Block Diffusion — arXiv 2503.09573](https://arxiv.org/pdf/2503.09573) & [kuleshov-group/bd3lms](https://github.com/kuleshov-group/bd3lms/blob/main/README.md) — ICLR 2025 oral, KV-cache-enabling architecture (authoritative).
- [MDLM — arXiv 2406.07524](https://arxiv.org/pdf/2406.07524) & [kuleshov-group/mdlm](https://github.com/kuleshov-group/mdlm) — NeurIPS 2024 objective (authoritative).
- [Eso-LMs — arXiv 2506.01928](https://arxiv.org/pdf/2506.01928) — any-order diffusion + KV cache (authoritative).
- [Fast-dLLM — arXiv 2505.22618](https://arxiv.org/abs/2505.22618) & [NVlabs page](https://nvlabs.github.io/Fast-dLLM/) — training-free KV cache + parallel decoding, 27.6× (authoritative, NVIDIA).
- [Fast-dLLM v2 — arXiv 2509.26328](https://arxiv.org/pdf/2509.26328) — block-diffusion efficient variant.
- [Mercury — arXiv 2506.17298](https://arxiv.org/html/2506.17298v1) & [Inception blog](https://www.inceptionlabs.ai/blog/introducing-mercury) — commercial dLLM throughput (vendor + paper; closed model).
- [Mercury 2 launch — BusinessWire](https://www.businesswire.com/news/home/20260224034496/en/) — ~1000 tok/s reasoning dLLM (vendor PR).
- [llama.cpp diffusion support — ggml-org discussion #12208](https://github.com/ggml-org/llama.cpp/discussions/12208) — LLaDA/Dream merged, `llama-diffusion-cli` (primary, the local-fit enabler).
- ["Bitter Lesson of dLLMs for Agentic Workflows" — arXiv 2601.12979](https://arxiv.org/pdf/2601.12979) — agentic reality check; tool-calling/KV-cache/long-context limits (recent preprint, weight moderately).
- [CFG-constrained dLLM decoding — arXiv 2602.00612](https://arxiv.org/pdf/2602.00612) — constrained-decoding tooling (recent preprint).

**Confidence & gaps:** Model families, licenses, param counts, benchmark deltas, and the llama.cpp
diffusion-CLI merge are well-sourced (papers + official repos). *Gaps:* (1) no first-party benchmark of
LLaDA/Dream **at Q4 GGUF on a 3080 Ti** — quantized VRAM (~4.5–5 GB est.) and tok/s are inferred from
generic 7–8B GGUF behavior, not measured for the diffusion sampler; (2) LLaDA-MoE open-weight release
status ("soon" as of Sept 2025) should be re-verified on HF before planning around it; (3) the Bitter-Lesson
agentic findings are a single recent preprint — treat as directional, not settled.
