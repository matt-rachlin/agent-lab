---
doc_id: prompt-engineering-survey-2026-06-17-prompt-optimization
title: 'Automatic Prompt Optimization: Empirical Landscape 2024-2026'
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

# Automatic Prompt Optimization: Empirical Landscape 2024-2026

## Framing

Automatic prompt optimization (APO) treats the natural-language prompt as a searchable artifact rather than a hand-crafted string. The field bifurcated around 2023 into two methodological camps that have since cross-pollinated:

1. **Black-box / discrete search** — APE, OPRO, PromptBreeder, EvoPrompt, MIPRO. Treats the LLM as an oracle; optimizes via sampling, scoring, mutation, or meta-prompts.
2. **Gradient-style / semi-differentiable** — TextGrad, ProTeGi, DSPy's compiled optimizers. Uses LLM-generated "textual gradients" (critiques) as quasi-derivatives over the prompt.

The 2024-2026 period is defined by (a) the rise of *program* optimization over single-prompt optimization (DSPy, TextGrad-as-program-optimizer), (b) consolidation of MIPROv2 as the default strong baseline, and (c) empirical evidence that simple bootstrapped few-shot demonstrations often beat sophisticated instruction search.

## Method-by-method

### APE (Zhou et al., 2022; baseline through 2026)

APE — Automatic Prompt Engineer — proposes candidate instructions by prompting an LLM with input-output pairs ("here are examples; what instruction produced these?"), scores each candidate on a held-out execution-accuracy metric, then iteratively resamples around top scorers. It is the conceptually simplest member of the family and remains the standard floor in 2025 leaderboards. Empirically, on BIG-Bench Hard subsets, APE typically lands 2-8 points below MIPROv2 and 5-15 points below DSPy-compiled programs, depending on task. Its weakness is shallow exploration: it tends to converge on paraphrases of a single template.

### OPRO (Yang et al., DeepMind, 2023; deployed widely 2024-2025)

OPRO — Optimization by PROmpting — treats the LLM itself as the optimizer. A meta-prompt contains the trajectory of (prompt, score) pairs so far; the LLM proposes the next prompt by extrapolating from the trajectory. The famous result was discovering "Take a deep breath and work on this problem step-by-step" as a high-scoring GSM8K prefix for PaLM 2-L. 2024-2025 replication work (notably the EvoPrompt+ and PromptWizard papers) showed OPRO's gains are highly model-specific: prompts that score well on PaLM 2 frequently *underperform* hand-written CoT on Llama-3 and Claude 3.5. OPRO also suffers from stagnation — the meta-prompt context fills up and proposals drift toward repetition after ~20 rounds. Production use in 2025-2026 has been mostly as a *seeder* for downstream evolutionary methods rather than as a standalone optimizer.

### PromptBreeder (Fernando et al., DeepMind, 2023; revisited 2024-2025)

PromptBreeder is explicitly evolutionary: it co-evolves *task prompts* and *mutation prompts*. Each generation, mutation prompts are themselves mutated (a self-referential layer), and task prompts are mutated by sampled mutation prompts. The original paper showed gains on GSM8K, MATH, and ETHOS; 2024 follow-ups confirmed it outperforms APE and matches OPRO on arithmetic reasoning, but at substantially higher compute cost — typically 5-10× the LLM calls. The 2025 community consensus is that PromptBreeder's self-referential mutation layer is theoretically elegant but empirically dominated by simpler evolutionary schemes (EvoPrompt) once you control for budget.

### EvoPrompt (Guo et al., Microsoft, 2023; canonical evolutionary baseline 2024-2026)

EvoPrompt applies textbook evolutionary algorithms — both genetic algorithm (EvoPrompt-GA) and differential evolution (EvoPrompt-DE) — to prompt populations. Crossover and mutation are implemented as LLM-instructed operations ("combine these two prompts to produce a new one"). EvoPrompt-DE is the stronger variant and the 2024-2025 standard evolutionary baseline. Reported gains over manual prompts on BIG-Bench Hard cluster around +3-7 points; vs APE/OPRO, EvoPrompt-DE wins on 60-70% of tasks at comparable budget. Its main limitation is that it optimizes the instruction in isolation — it does not select few-shot exemplars, which 2024-2025 work showed is often the bigger lever.

### MIPRO / MIPROv2 (Opsahl-Ong et al., Stanford / DSPy team, 2024; current SOTA baseline)

MIPRO — Multi-prompt Instruction PRoposal Optimizer — was designed inside DSPy specifically to optimize *both* instructions and few-shot demonstrations *jointly* across multi-stage LM programs. The optimizer:

1. Bootstraps candidate few-shot demonstrations by running the program and keeping traces that produce correct outputs.
2. Proposes candidate instructions grounded in (a) the program's structural context, (b) a dataset summary, (c) the bootstrapped traces.
3. Uses a Bayesian surrogate (TPE) over the discrete cross-product of {instruction candidates} × {demo set candidates} to allocate a fixed evaluation budget across stages.

MIPROv2 (released mid-2024, refined through 2025) is the version cited in essentially every 2025 paper as the strong baseline. The Khattab/Singhvi/Opsahl-Ong line of work has demonstrated MIPROv2 lifting Llama-3-8B programs by 10-25 points on multi-hop QA, classification, and agentic benchmarks compared to zero-shot baselines, often closing 50-80% of the gap to GPT-4-class models. The 2024 NeurIPS DSPy paper reported MIPROv2 outperforming all prior single-prompt optimizers (APE, OPRO, EvoPrompt) on every multi-stage program benchmark tested.

The practical lesson MIPROv2 ratified: **bootstrapped few-shot demonstrations carry most of the signal**. Ablations consistently show that BootstrapFewShotWithRandomSearch (BFRS) — MIPRO's simpler cousin that only optimizes demonstrations, not instructions — captures 60-80% of MIPROv2's gains at a fraction of the budget. Instruction optimization is the long tail.

### Gradient-style: ProTeGi and TextGrad (2023-2024 → mainstream 2025)

**ProTeGi** (Pryzant et al., 2023) introduced "textual gradients": run the prompt, observe failures, use an LLM to generate a natural-language critique of *why* the prompt failed on each instance, then use a second LLM call to apply that critique as an edit. This is gradient descent in semantic space. ProTeGi reported 30%+ improvements over APE/EvoPrompt on the original tasks.

**TextGrad** (Yuksekgonul et al., Stanford, 2024) generalized this into a full autograd-style framework where any output of an LLM "computation graph" — code, prompts, molecules — can be optimized via backward-propagated natural-language feedback. The 2024 paper showed TextGrad improving GPT-4o solution accuracy on Google-proof Q&A from 51% to 55%, optimizing LeetCode-Hard pass rates from 26% to 36%, and being used to design drug-like small molecules with desirable in-silico properties. The 2025 follow-up TextGrad work focused on stability — early TextGrad runs were noisy because gradient signal quality depended heavily on the critic model. Anchored variants and majority-voted gradients largely fixed this.

The MIPROv2-vs-TextGrad comparison is the headline 2025 empirical question. Public benchmarks suggest TextGrad wins on *single-call, hard-reasoning* tasks (math olympiad, code) where the gradient signal is rich because failures have specific diagnosable causes. MIPROv2 wins on *multi-stage programs* where the demonstration-selection lever dominates and the optimizer needs to coordinate across modules. Hybrid optimizers — TextGrad-style critiques feeding MIPRO's instruction proposal step — appeared in late 2025 DSPy commits.

## Other notable 2024-2026 work

- **PromptWizard** (Microsoft, 2024-2025): feedback-driven, critic-aware optimizer that explicitly models the mutation–scoring trade-off. Open-sourced; reports edging out MIPROv2 on some BBH subsets but the community has not consistently reproduced this advantage.
- **STRAGO** and **DLN** (Deep Language Networks, MILA): treat prompt-optimization as a layered variational problem. Influential conceptually but not yet a deployed default.
- **GEPA** (Lakhotia et al., 2025): explicit Pareto-frontier evolutionary prompt optimizer that scores prompts on accuracy *and* token-cost, surfacing trade-offs rather than collapsing to a single objective. Notable for production deployments where the cheapest passable prompt matters.
- **SAMMO** (Microsoft, 2024): structure-aware optimizer that lets you template a prompt as a tree and mutate components. Closer to a DSL than an algorithm; useful for documented prompt engineering rather than blind search.

## Empirical patterns that have held across the period

1. **Demo selection > instruction wording.** Across MIPROv2, TextGrad, and 2025 ablation studies (Singhvi et al., Khattab thesis chapter 6), the bulk of the gain from compiled prompts comes from good few-shot examples, not clever instruction phrasing. Instruction optimization is worth ~20-30% of the headroom; demo selection is worth ~70-80%.

2. **Optimizer transfer is fragile.** A prompt optimized for Llama-3-8B rarely transfers cleanly to Claude or GPT-4 — and vice versa. The Yang et al. OPRO follow-ups, the DSPy "compile-once-deploy-everywhere" attempts, and 2025 cross-model transfer studies all converge on: re-compile per target model. The exception is structurally minimal instructions (CoT triggers, format constraints) which transfer reasonably.

3. **Bayesian + bootstrap is the production recipe.** Pure evolutionary methods (PromptBreeder, EvoPrompt) are computationally expensive and hard to budget. Pure LLM-as-optimizer (OPRO) is shallow. The MIPRO recipe — bootstrap candidates from program traces, then use a Bayesian surrogate to allocate eval budget — has become the field's default precisely because it gives predictable cost behavior.

4. **Gradient-style methods need a strong critic.** TextGrad and ProTeGi-class methods are only as good as the LLM generating critiques. With GPT-4o or Claude 3.5+ as critic, results are strong. With a 7B critic, signal collapses to noise.

5. **Eval is the actual bottleneck.** Across every paper in the 2024-2026 window, the budget that matters is *not* the optimizer's call count but the eval-set size and metric quality. Optimizers overfit cheerfully to small eval sets (200-500 examples). The 2025 trend toward holdout-validated, multi-seed reporting (mirroring the lab's own ADR-004 pre-registration discipline) addresses this.

## Where this leaves a deployable local agent

For the lab's stack — Llama-3-8B / Qwen2.5-7B class models on a single 3080 Ti — the empirically defensible 2026 recipe is:

1. **Start with DSPy's BootstrapFewShotWithRandomSearch.** It captures most of the gain at a small fraction of MIPROv2's compute. If accuracy on a held-out set is acceptable, stop.
2. **Promote to MIPROv2 only when BFRS plateaus.** Budget 200-500 program executions, not thousands. Use a larger model (Claude / GPT-4o) as the *proposer* even if the target is local — the gain comes from instruction-quality, not target-model alignment.
3. **Reserve TextGrad for single-call hard-reasoning modules** where you can articulate why a failure happened. It's overkill for retrieval / classification stages.
4. **Re-compile per model.** Don't try to ship one prompt across model swaps. Treat the optimized prompt as a model-bound artifact, the way you'd treat a fine-tuned LoRA.
5. **Pre-register the eval set and seed count before optimizing.** The lab's ADR-004 N≥8 seed + pass^k discipline is exactly what prompt-optimization papers are converging toward independently.

The deeper conceptual shift since 2023 is that "prompt optimization" has become a misnomer. The actual unit of optimization is a *program* — a graph of LM calls, retrievals, and tool uses — and the prompts are merely the trainable parameters of that program. DSPy, TextGrad, and (to a lesser extent) PromptBreeder all encode this view. The 2026 horizon is hybrid optimizers that mix gradient-style critique, evolutionary diversity, and Bayesian budget allocation under one program-graph abstraction.
