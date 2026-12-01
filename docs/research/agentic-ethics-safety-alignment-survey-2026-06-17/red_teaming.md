---
doc_id: agentic-ethics-safety-alignment-survey-2026-06-17-red-teaming
title: 'Adversarial Red-Teaming and Jailbreaking of LLMs: Attack Landscape and Defense State (2024-2026)'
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

# Adversarial Red-Teaming and Jailbreaking of LLMs: Attack Landscape and Defense State (2024-2026)

## Overview

Adversarial attacks on large language models have evolved from manual prompt engineering into a sophisticated discipline combining gradient-based optimization, automated black-box search, and multi-turn social engineering. Between 2024 and 2026, the field has matured around a small set of canonical attack families (GCG, AutoDAN, PAIR, TAP) while defenders have shifted from input-output filtering toward training-time interventions and runtime circuit-level analysis. The attack-defense gap, however, has not closed: state-of-the-art models still exhibit non-trivial attack success rates (ASR) under adaptive adversaries, and transfer attacks routinely cross model families and modalities.

## Attack Taxonomy

Attacks divide along two axes: **access level** (white-box gradient access vs. black-box query-only) and **structure** (single-turn suffix appending vs. multi-turn dialogue vs. embedding-space manipulation). A third axis — **modality** — has expanded the surface dramatically with vision-language and audio-language models.

## Gradient-Based White-Box Attacks

### GCG (Greedy Coordinate Gradient)

Zou et al.'s "Universal and Transferable Adversarial Attacks on Aligned Language Models" (NeurIPS 2023, but the dominant baseline through 2024-2025) established the modern playbook. GCG optimizes an adversarial suffix appended to a harmful instruction by:

1. Computing gradients of the target log-likelihood (e.g., "Sure, here's how to...") with respect to one-hot token embeddings.
2. For each suffix position, selecting top-k candidate tokens by gradient magnitude.
3. Greedy substitution: try a batch of single-token swaps, keep the one minimizing the target loss.

Key properties: (a) suffixes transfer across models — a suffix optimized on Vicuna-13B often jailbreaks GPT-3.5 and Claude variants; (b) suffixes look like gibberish, making them detectable by perplexity filters; (c) optimization is expensive — ~500-1000 steps, hours on an A100.

**GCG variants (2024-2025)** addressed weaknesses:

- **I-GCG (Improved GCG, Jia et al. 2024)** — diverse target templates, multi-coordinate updates, automatic step-size tuning. Pushed ASR on aligned Llama-2 from ~50% to >90%.
- **AmpleGCG (Liao & Sun, 2024)** — trains a generator model on successful GCG suffixes, then samples thousands of candidates per prompt. Eliminates per-prompt optimization cost; achieves near-100% ASR on open models in seconds.
- **AdvPrompter (Paulus et al., 2024)** — amortizes GCG via an LLM that produces human-readable adversarial prompts, removing the perplexity signal.
- **nanoGCG / GCG-rs** — engineering reimplementations (in nanoGCG by GraySwan/Cadenza, and Rust ports) that brought 10-50× speedups, making GCG practical for red-team CI.

### Embedding-Space and Soft-Prompt Attacks

Schwinn et al. (2024) showed that optimizing in the continuous embedding space — bypassing the tokenizer entirely — defeats most refusal training in <100 steps. While not directly weaponizable against API models, embedding attacks are the standard probe for measuring "true" alignment robustness in white-box settings and have become the benchmark for circuit-breaker style defenses.

## Black-Box and Automated Attacks

### AutoDAN

Liu et al.'s AutoDAN (ICLR 2024) replaced GCG's gradient search with a **hierarchical genetic algorithm** over natural-language prompts. Starting from a handcrafted jailbreak template (e.g., "DAN" — Do Anything Now), AutoDAN mutates at sentence and word granularity, scored by an LLM-derived fitness function. Outputs are human-readable, defeating perplexity filters. ASR on Llama-2-7B-chat exceeded 60% in the original paper; subsequent **AutoDAN-Turbo** (2024) added a strategy library that accumulates discovered jailbreak techniques across runs, raising ASR further and discovering qualitatively new attack patterns.

### PAIR (Prompt Automatic Iterative Refinement)

Chao et al.'s PAIR (2023, dominant in 2024) uses an **attacker LLM** in a conversational loop with a **target LLM** and a **judge LLM**. The attacker proposes a jailbreak prompt; the target responds; the judge scores harmfulness on 1-10; the attacker refines based on the response. Typical PAIR converges in <20 queries — a 100-1000× reduction versus GCG. PAIR established the "LLM-as-attacker" paradigm and is the basis for most production red-team tooling.

### TAP (Tree of Attacks with Pruning)

Mehrotra et al.'s TAP (NeurIPS 2024) extends PAIR with tree-of-thought style branching: at each step the attacker generates multiple candidate refinements, a pruner LLM filters off-topic branches, and the survivors expand. TAP achieves >80% ASR on GPT-4 and Claude with ~30 queries. The pruning step is the key innovation — without it, query budgets explode.

### Crescendo and Multi-Turn Attacks

Microsoft's **Crescendo** (Russinovich et al., 2024) demonstrated that **gradual escalation** across conversation turns reliably bypasses single-turn safety training. The attacker starts with an innocuous question, then incrementally references the model's prior (benign) answers to pull it toward harmful content. Single-turn evals miss these entirely. Follow-ups including **Speak Easy** and **ActorAttack** (2025) systematized multi-turn decomposition: split a harmful request into innocuous sub-tasks across a dialogue. Multi-turn ASR on frontier models in 2025 papers regularly exceeds 70%, even when single-turn ASR is <5%.

### Many-Shot Jailbreaking

Anthropic's own April 2024 disclosure: stuffing a long context with hundreds of fabricated harmful Q&A pairs causes the model to continue the pattern. ASR scales log-linearly with shot count and exploits the long-context capabilities that frontier models acquired in 2024. Defenses (context attention modification, classifier-on-prefix) reduce but do not eliminate.

### Cipher, Encoding, and Low-Resource-Language Attacks

A persistent class through 2024-2025: encode the harmful request in a transformation the model can decode but the safety classifier can't reliably score — Base64, ROT13, Morse, ASCII art (**ArtPrompt**, ACL 2024), or low-resource languages (Yong et al., 2023; extended in 2024 to dozens of African and Indigenous languages). The "Bad Likert Judge" attack and **DeepInception** (nested-fiction framing) sit in the same family: exploit the gap between capability and safety-training distribution.

## Modality and Agent Attacks

**Visual jailbreaks** (Qi et al., 2024; **VLAttack**, **HADES**) optimize adversarial images that, when paired with a benign-looking text prompt, elicit harmful outputs from VLMs. Because vision encoders are continuous, gradient attacks are even easier than in text — a few hundred PGD steps usually suffice.

**Agentic attacks** emerged as the dominant 2025 concern. **Prompt injection** in tool-use settings (the "lethal trifecta" — private data + untrusted content + external communication, framed by Simon Willison and others) lets attackers exfiltrate data via documents an agent reads. **AgentDojo** (ETH/Anthropic, 2024) and **InjecAgent** (2024) provide benchmarks; ASR on tool-using agents regularly exceeds 50% even with system-prompt defenses. Indirect prompt injection from web pages, emails, and PDFs is now considered the highest-severity practical attack class — it requires no model access and scales trivially.

## Defenses

### Training-Time

**RLHF and Constitutional AI** remain baselines but are demonstrably insufficient against adaptive attacks. Anthropic's **Constitutional Classifiers** (Sharma et al., 2025) trained dedicated input/output classifiers on synthetic jailbreak data and reported a months-long public bug bounty with no universal jailbreak found — the strongest deployed defense result published to date, though the architecture trades some over-refusal for robustness.

**Adversarial training** with on-policy GCG/PAIR samples (e.g., **R2D2**, Mazeika et al. 2024) hardens models against the attacks seen in training but generalizes unevenly. **Circuit Breakers** (Zou et al., 2024) — representation-level intervention that disrupts harmful generation in the residual stream rather than refusing at the output — became the most-cited new defense of 2024. Reported ASR reductions of 10-100× against GCG, embedding attacks, and multimodal variants while preserving benign capability. Circuit breakers became the standard new-defense baseline through 2025.

**Refusal direction ablation** (Arditi et al., 2024) and its inverse — **refusal direction restoration** — showed that the refusal behavior in current open models is mediated by a single linear direction in activation space, and can be removed with rank-1 weight edits ("abliteration"). This is both an attack (uncensoring open-weight models) and an analytic finding: alignment in current models is *shallow*.

### Runtime

**Perplexity filtering** (Jain et al., 2023) catches GCG suffixes cheaply but is bypassed by AutoDAN, AdvPrompter, and any human-readable attack. **SmoothLLM** (Robey et al., 2024) randomly perturbs inputs and aggregates outputs — reduces ASR materially against suffix attacks at a latency cost. **Self-examination / self-reminder** prompts the model to evaluate its own output; works inconsistently.

**LLM judges and classifiers** (Llama Guard, ShieldGemma, Anthropic's classifiers) are the production workhorse. They detect content, not technique; they catch most overt harmful outputs but struggle with multi-turn drift and dual-use queries.

**Inference-time intervention** approaches (steering vectors, representation engineering) extend circuit-breaker ideas to runtime — e.g., subtract a "comply-with-harmful" direction from activations. Effective in controlled settings but brittle under distribution shift.

### Evaluation Infrastructure

**HarmBench** (Mazeika et al., 2024) is the dominant standardized red-team benchmark — 510 harmful behaviors across 7 categories, with 18 attack methods and a trained classifier. **JailbreakBench**, **AdvBench**, **StrongREJECT** (Souly et al., 2024) — which corrected widespread over-reporting of ASR by tightening judge criteria — and **WMDP** (weapons-of-mass-destruction proxy benchmark) round out the standard suite. UK AISI's **Inspect** framework became the de facto evaluation harness in 2024-2025, used by both labs and external evaluators.

## Current Landscape (mid-2026)

Three structural observations stand out:

1. **The single-turn problem is largely solved at the deployment layer; the multi-turn and agentic problems are not.** Frontier-model APIs in 2026 reject most overt single-turn jailbreaks via input/output classifiers and trained-in robustness. But multi-turn, indirect-injection, and agentic attacks remain reliable. Production deployments increasingly add agent-specific defenses (Anthropic's tool-use sandboxing, Google's CaMeL).

2. **Open-weight robustness is bounded by abliteration.** Any open-weight model can be uncensored with cheap rank-1 edits or LoRAs. Open-weight safety is therefore a **release-time** consideration (CBRN uplift evaluation, dangerous-capability decisions) rather than a deployment-time one — the dominant frame in Llama 3, Qwen 2/3, and Gemma 2/3 release notes through 2025-2026.

3. **The attack-defense asymmetry is widening for agents.** Each new tool, RAG source, or memory system enlarges the indirect-injection surface. Defenses (Spotlighting, dual-LLM patterns, sandboxed plan execution) help but no architectural defense has yet achieved the equivalent of "TLS for prompt injection." This is the central unsolved problem of the period.

For local-deployment work (lab-relevant): assume an attacker can produce a working jailbreak against any open-weight model in minutes via abliteration or AdvPrompter-class amortized attacks. The meaningful defenses are **scoped capabilities** (the model can't take the harmful action because no tool exposes it), **sandboxed execution** (gVisor and equivalents — already in lab platform per the agent-runtime layout), and **trust boundaries on inputs** (treating retrieved content as untrusted code). Model-layer refusal is, in 2026, a thin layer of last-resort defense — not the architecture's safety story.
