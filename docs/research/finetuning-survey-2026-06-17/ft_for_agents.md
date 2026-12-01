---
doc_id: finetuning-survey-2026-06-17-ft-for-agents
title: 'Fine-Tuning for Tool-Use and Agentic Capability (2024-2026)'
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

# Fine-Tuning for Tool-Use and Agentic Capability (2024-2026)

## Overview

Fine-tuning (FT) for tool-use has matured from imitation of single-call function-calling traces into multi-turn, multi-tool, agentic post-training pipelines that combine SFT, preference optimization (DPO/RLHF), and increasingly online RL with verifiable rewards. The Berkeley Function-Calling Leaderboard (BFCL) has become the de facto benchmark, with successive versions (V1 → V3 → V4) pushing the field from AST-matchable single calls toward multi-turn agentic, memory, and web-search categories. Open-weight specialist models from xLAM, NexusRaven, Hermes Function Calling, FireFunction, ToolACE, Hammer, and watt-tool now rival closed frontier models on BFCL, often with 7B-8B parameters — directly relevant to a 12 GB Ampere deployment target.

## Foundational lineage: Gorilla and NexusRaven

**Gorilla (Patil et al., 2023, ongoing)** established the template: SFT a base LLM on (instruction, API-call) pairs synthesized from real API documentation, with *retriever-aware training* — the model sees retrieved docs at train time so it can ground calls in current API signatures at inference. Gorilla introduced AST-based functional correctness scoring instead of string match, which became the BFCL evaluation core. The Gorilla project also runs the leaderboard (gorilla.cs.berkeley.edu/leaderboard) and Berkeley Function-Calling Leaderboard. The lineage matters because nearly every subsequent specialist model uses AST scoring as its primary objective signal.

**NexusRaven-V2 (Nexusflow, late 2023; influence through 2024)** is a 13B Llama-2 derivative tuned only on synthesized function-call traces (no GPT-4 distillation, for license cleanliness). It introduced *nested and parallel call traces* as a training target and demonstrated that a mid-size open model could match GPT-4 on zero-shot calling for unseen APIs. Its main technical contribution was the explicit emphasis on "explanation + call" outputs, which influenced later schema designs (Hermes' XML tags, FireFunction's JSON envelope).

## ToolBench and ToolLLM

**ToolBench / ToolLLM (Qin et al., ICLR 2024)** scaled the SFT recipe: ~16,000 real REST APIs from RapidAPI, ~127K instructions, and — critically — a **DFS-based decision tree** for generating multi-step trajectories rather than greedy ReAct chains. The DFSDT trajectories taught models to backtrack on failed calls, which single-path ReAct SFT cannot. ToolLLaMA (the resulting model) showed that the *trajectory generation algorithm* during data synthesis matters as much as the underlying API mix. ToolBench-eval (pass rate + win rate vs ChatGPT) became a second standard benchmark alongside BFCL, though it has been criticized for noisy API endpoints (RapidAPI churn) — newer work uses BFCL V3+ instead.

## ReAct-style FT vs schema-mode FT

A meaningful 2024-2025 fork:

- **Schema-mode FT** (FireFunction, Hermes-FC, Functionary, xLAM): the model emits a structured envelope (JSON, XML, or a custom token) and a runtime parser dispatches. Training data is short — system prompt with tool schemas + user turn + assistant call. Optimizes for BFCL AST scores.
- **ReAct-style FT** (Agent-FLAN, AgentTuning, FireAct, ToolACE multi-turn): the model emits interleaved `Thought / Action / Observation` traces over many turns. Training data is long-horizon. Optimizes for end-task success on AgentBench/WebArena-style suites and BFCL V3 multi-turn.

The two approaches converged in 2025: schema-mode models added multi-turn data (Hermes 3, xLAM-2), and ReAct-style models added structured-output constraints. By BFCL V3 (late 2024) every serious entrant trains on both single-turn structured calls *and* multi-turn agent rollouts.

## xLAM family (Salesforce) — the workhorse line

The **xLAM series (Salesforce AI, 2024-2025)** is the most consequential open-weight specialist lineage. Key papers and releases:

- *APIGen* (NeurIPS 2024): an automated pipeline that synthesizes verifiable function-calling data through a three-stage validation (format, execution, semantic) before any goes into training. The 60K released dataset (Salesforce/xlam-function-calling-60k) became the most-downloaded FC dataset on HF and underlies many other specialists.
- **xLAM-1B / 7B / 8x7B / 8x22B** (2024): small models punching above weight on BFCL — xLAM-7B reached the top of BFCL V2 in mid-2024.
- **xLAM-2** (early 2025): adds multi-turn training via *APIGen-MT* — multi-turn human-AI conversation synthesis with task validation. The 8B and 70B variants posted SOTA-tier numbers on BFCL V3 multi-turn categories, beating GPT-4o on several sub-categories at the time.

For the 12 GB Ampere target, **xLAM-2-8B at int4/bf16** is one of the strongest candidates.

## Hermes Function Calling (Nous Research)

**Hermes 2 Pro and Hermes 3 (Nous Research, 2024)** ship explicit function-calling as a first-class capability of a general-purpose assistant. The recipe is publicly documented: SFT on a Hermes-FC dataset mixing single-call, parallel-call, and ReAct-style traces, with XML-style `<tool_call>` and `<tool_response>` tags. Hermes-2-Pro-Llama-3-8B has been a consistent top-tier open 8B for function calling and is notable for keeping strong general chat ability — the schema-mode-only specialists often regress on non-FC chat. Hermes 3 (released August 2024, paper "Hermes 3 Technical Report") extends this with agentic system-prompt steering and is the production-grade 8B / 70B / 405B Llama-3.1 fine-tune most relevant to a deployable local agent.

## FireFunction-v2 (Fireworks)

**FireFunction-v2 (Fireworks AI, mid-2024)** is a Llama-3-70B FT aimed at production function-calling latency and accuracy. The published recipe blends function-calling SFT with general instruction data (about 50/50) explicitly to avoid the FC-specialist regression problem. On BFCL v1/v2 it scored within a few points of GPT-4o while being self-hostable. The Fireworks blog post (2024) made the methodological point clearly: **catastrophic forgetting of general capability is the dominant risk** in FC FT, and the mix ratio between FC and general data is the most important hyperparameter.

## Hammer, watt-tool, ToolACE — the 2025 wave

By 2025 a cluster of 7B-8B specialists trained on synthesized + curated data caught the top of BFCL:

- **ToolACE (2024)**: emphasizes diversity (API pool of 26K functions) and accuracy filtering via dual-LLM verification. ToolACE-8B (Llama-3) posted top-5 BFCL scores at release.
- **Hammer (MadeAgents, 2024-2025)**: "irrelevance-aware" training — explicitly adds negative examples where no tool should be called, addressing the over-calling failure mode that plagued earlier specialists.
- **watt-tool-8B / 70B (Watt AI, early 2025)**: brief BFCL V3 leader; recipe public, builds on xLAM data + additional multi-turn synthesis.

The common thread: **the data pipeline (synthesis → validation → diversity → negatives) became more important than model architecture or loss function**. Most of these used vanilla SFT or SFT+DPO, not exotic RL.

## RL for tool-use (2025-2026)

The big methodological shift in late 2025 is **online RL with verifiable rewards (RLVR) for tool-use**, riding the DeepSeek-R1 / GRPO wave:

- **ToRL / Tool-Star / ReTool / ToolRL**: a series of 2025 papers applying GRPO-style RL where the verifiable reward is *execution success* of the tool call sequence (does the SQL return the right answer, does the code compile, does the API return 200 with the right shape). Reported improvements of 10-30 percentage points on multi-turn BFCL over SFT-only baselines.
- **Agent-R1, RAGEN, Search-R1** (mid-2025): extend RLVR to search + retrieve + reason loops, jointly training the model to decide when to call the retriever and how to use the result.
- The Qwen3 (April 2025) and Qwen3-Coder series ship with tool-use as a first-class RL'd capability, and the Qwen3 technical report documents the agentic RL recipe (multi-stage SFT → DPO → RL with execution rewards).

For a single-GPU lab, the relevant RL recipes are GRPO (no value model) at 7B-8B with LoRA, which fits in 12 GB at int4 / bf16 mixed precision; the bottleneck is rollout generation throughput, not training memory.

## BFCL improvements via FT — what actually moves the score

Empirically across the leaderboard from V1 to V4:

1. **Multi-turn synthesized data** (APIGen-MT, ToolACE-MT) is the single biggest lever for the V3+ multi-turn categories. SFT-on-single-call models cap around 40-50% multi-turn even at 70B.
2. **Irrelevance / negative examples** (Hammer) buys ~5-15 points on the "relevance detection" sub-categories.
3. **Parallel and nested calls** in training data (NexusRaven, xLAM) — modest gains, but the failure mode without them is severe (models emit sequential calls when parallel is required).
4. **Schema-faithful generation** via constrained decoding or grammar-aware FT (Functionary, xLAM) eliminates ~all malformed-JSON errors, which were 5-15% of BFCL failures in 2023.
5. **Execution-grounded RL** (2025): the new SOTA-mover for V3/V4, especially in multi-turn.
6. **Mixing in general data** (FireFunction, Hermes) preserves chat ability — necessary for any deployable agent that isn't pure tool-router.

## Caveats and methodology issues

- **Benchmark contamination**: BFCL test APIs are public; several papers (PaCoST EMNLP'24 and follow-ups) document score inflation from training on adjacent data. Paired orig/perturbed evaluation at n≥100 is the emerging standard for credible FC FT claims.
- **Catastrophic forgetting** of general chat is the dominant FC-specialist failure mode; only models with explicit general-data mixing (Hermes, FireFunction, Qwen3) retain usable conversational ability.
- **BFCL V4 (2025)** adds web-search, memory, and format-sensitivity categories that single-shot SFT does not address — RL or curriculum SFT required.
- **Closed leaderboard winners shift monthly**; the open-weight Pareto frontier for ≤12 GB VRAM is currently (early-mid 2026) bounded by xLAM-2-8B, Hermes-3-8B, watt-tool-8B, ToolACE-8B, and Qwen3-8B fine-tunes — choice depends on whether the workload is single-turn structured calls, multi-turn agentic, or general chat with tools.

## Practical takeaways for a deployable 12 GB local agent

- **Start with a strong general 8B FC base** (Hermes-3-8B or Qwen3-8B-Instruct) rather than a schema-only specialist — preserves chat fallback.
- **SFT with APIGen-MT-shaped multi-turn data** plus negatives (Hammer-style) gets ~80% of the way to current open-weight SOTA without RL.
- **GRPO with execution-verifiable rewards** is the next 10-15 points, but requires a real tool sandbox in the rollout loop — significant engineering, modest model-side cost.
- **Evaluate paired orig/perturbed BFCL subsets** to defuse contamination concerns before grounding a finding.
- **Watch the data pipeline, not the loss**: the 2024-2026 record is unambiguous that synthesis-quality + diversity + validation dominates loss-function or architectural choices for FC FT.
