---
doc_id: symbolic-bdi-llm-architectures-survey-2026-06-17-world-models
title: 'world_models'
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

# world_models

I have sufficient material from the searches. Let me synthesize the research report.

# World Models and Model-Based Reasoning with LLMs (2024–2026)

## 1. Framing: From Autoregressive Reasoning to Simulated Futures

The dominant paradigm of LLM reasoning — autoregressive chain-of-thought (CoT) — generates a single forward trajectory of tokens and commits to it. A growing body of work argues this is structurally inadequate for tasks that require **anticipating consequences, backtracking, or counterfactual exploration**. The proposed alternative is **model-based reasoning**: the LLM (or a coupled module) acts as a *world model* that predicts state transitions, and a *planner* searches over imagined trajectories before committing to an action. This frame draws explicitly from model-based RL (Dreamer, MuZero) and from cognitive-science dual-process accounts (Kahneman's System I/II): augment reactive policies with deliberative simulation.

Two foundational threads anchor the current literature:

- **PAL (Program-Aided Language Models)** — Gao et al., ICML 2023. The LLM decomposes a problem into a Python program; execution is offloaded to a deterministic interpreter. PAL effectively externalizes the "world model" as a Python runtime — arithmetic and symbolic state are tracked by code, not by the LLM. On GSM8K, PAL with Codex beat PaLM-540B CoT by 15 points absolute; on GSM-hard, by 40 points. The 2024 NAACL follow-up "Program-Aided Reasoners (Better) Know What They Know" showed PAL also improves *calibration* on OpenAI models by ~50% over CoT — a side effect of deterministic execution collapsing one source of uncertainty.

- **RAP (Reasoning via Planning)** — Hao et al., EMNLP 2023. The same LLM is prompted in two roles: as an *agent* that proposes actions, and as a *world model* that predicts the next state given (state, action). MCTS with UCB1 explores the resulting reasoning tree; rewards come from task-specific signals (self-evaluation likelihood, action confidence, goal heuristic). RAP on LLaMA-33B surpassed CoT-GPT-4 on Blocksworld plan generation by 33% relative. The architecture — LLM-as-world-model + classical search — became the template most 2024–2026 work builds on.

## 2. The 2024–2026 Trajectory: Five Active Subthreads

### 2.1 LLM-as-World-Model — Sharpening the Claim

Several 2025 papers stress-test whether LLMs *actually* function as world models or merely look like they do.

- **"LLM-Based World Models Can Make Decisions Solely, But Rigorous Evaluations Are Needed"** (arXiv 2411.08794, updated March 2026) argues that prior claims conflated world-model fidelity with downstream planning success. The authors disentangle the two: in model-based planners like MuZero, the world model is inseparable from search, value, and policy networks, and the same conflation has been quietly imported into LLM evaluations. They propose protocols that isolate transition prediction from action selection.

- **"From Word to World"** (OpenReview 2026) proposes a three-level evaluation framework — fidelity/consistency, scalability/robustness, agent utility — across five text-based environments. Headline empirical results: sufficiently trained world models scale predictably with data and capacity; action verification with a world model boosts GPT-4o on WebShop by 5.5%; warm-started RL with world-model rollouts gains 15% on SciWorld. The benefits hinge on **behavioral coverage**: world models trained only on expert trajectories fail under distribution shift.

- **"Making LLMs into World Models with Precondition and Effect Knowledge"** (COLING 2025, Riedl et al.) separates the two functions explicitly: one fine-tuned model predicts action *applicability* (preconditions), another predicts *effects*. Synthetic data generation drives training; human studies validate alignment with commonsense dynamics.

### 2.2 External / Hybrid World Models — Don't Trust the Static Prior

A recurring finding is that the LLM's implicit world model, fixed at pretraining, drifts from any specific environment's true dynamics. The fix is to externalize state.

- **"Enhancing LLM Planning by Building External World Models"** (AgentScen 2025) reframes world-modeling as **program synthesis**: the LLM emits an explicit transition function as code, refined by accumulating failed test cases from environment interaction. Achieves perfect accuracy on Blocksworld with GPT-4 and LLaMA3-70B, with dramatically fewer LLM queries than RAP-style in-context simulation.

- **CoEx (EMNLP 2025 Findings)** maintains a *neurosymbolic belief state*: an object-oriented symbolic memory (factual state, programmatically updated) plus an LLM-inferred textual layer for higher-order inference. The two co-evolve as subgoals are attempted. Outperforms prior agent paradigms on ALFWorld, PDDL, and Jericho.

- **WorldLLM** (arXiv 2506.06725, 2025) takes a Piagetian angle: a curiosity-driven RL "experimenter" collects evidence against the current LLM hypotheses; a Bayesian "scientist" updates a natural-language theory $H$ that is then injected into the prompt to refine $P(s_{t+1} \mid s_t, a_t, H)$. Avoids fine-tuning while still adapting to environment-specific rules.

- **RAWM** (EMNLP 2025 Findings) — Retrieval-Augmented World Models. Stores past experiences in a memory; a small MLP head over a pretrained embedding model is RL-trained (PPO) to retrieve the most predictive in-context examples. Gains across Game24, Blocksworld, BabyAI without fine-tuning the LLM.

- **"Language Agents Meet Causality"** (ICLR 2025) goes further: train a causal representation learning (CRL) module to produce a *causal* world model, with latent causal variables linked to natural language. The LLM queries this simulator. Advantage grows with planning horizon — confirming that fidelity matters most for long rollouts.

### 2.3 RAP's Descendants — Search Architectures

RAP's MCTS-over-LLM template has proliferated. The library accompanying RAP, **LLM Reasoners**, became a standard implementation substrate. Notable architectural extensions:

- **Modular Agentic Planner (MAP)** — Webb, Mondal, Momennejad, *Nature Communications* Sept 2025 — replaces RAP's two-role prompting with **six brain-inspired modules** (error monitoring, action proposal, state prediction, state evaluation, task decomposition, task coordination). Action proposal + state prediction + state evaluation jointly drive tree search. Significant gains on graph traversal, Tower of Hanoi, PlanBench, StrategyQA, and crucially **transfers across tasks** better than monolithic agents. Combinable with smaller LLMs.

- **SimuRA / SiRA (Simulative Reasoning Architecture)** — Deng, Neubig, Hu, Xing et al., arXiv 2507.23773 (July 2025) — generalizes RAP to web-browsing agents. Belief states are compact natural-language summaries; a hierarchical decomposition isolates perception, simulative planning, and action selection. World-model-based planning shows up to **124%** improvement over autoregressive planning on flight search (0% → 32.2% success). Framed as the model-agnostic "general agent" architecture.

### 2.4 Training World-Modeling Behavior with RL

A shift from prompting to *training* world-modeling competence directly.

- **RWML (Reinforcement World Model Learning)**, arXiv 2602.05842 — self-supervised RL aligning the LLM's predicted next state with the realized next state in a pretrained embedding space (avoids the model collapse and reward hacking of token-level next-state prediction or LLM-as-judge). Gains 19.6 points on ALFWorld and 6.9 on τ²-Bench without any expert data or task-success signal; combined with task-success rewards, beats direct task-success RL by 6.9/5.7 points and matches expert-data training.

- **VAGEN** (arXiv 2510.16907, late 2025) extends world-modeling RL to **vision-language model agents**. Decomposes reasoning into StateEstimation + TransitionModeling, with a dense **WorldModeling Reward** on each turn's state prediction and a **Bi-Level GAE** for turn-aware credit assignment. A 3B VLM trained this way reaches 0.82 on a 5-task suite — beating GPT-5 (0.75), Gemini 2.5 Pro (0.67), and Claude 4.5 (0.62), a striking small-model result driven entirely by structured world-model supervision.

### 2.5 Coupling World Models with Foundation Models for Embodied Decisions

- **FOUNDER** (arXiv 2507.12496) grounds foundation-model representations into the state space of a learned WM via an autoencoder, with a KL alignment constraint; a temporal-distance predictor gives a dense reward for goal-conditioned RL. Enables multi-modal task specification (text or video) over an embodied WM.

- **BiTAgent** (arXiv 2512.04513) is among the most recent — a bidirectional, task-aware coupling between MLLMs and world models. A gated fusion adapter balances semantic (MLLM) and dynamic (WM) experts per layer; a "shared imagination space" generates rollouts whose alignment with task semantics is rewarded densely. The first framework to claim *joint gradient-level optimization* of MLLM and WM.

## 3. Cross-Cutting Themes

**Where does the world model live?**
The field has fanned out across three options: (1) *inside the LLM prompt* (RAP, SimuRA) — flexible but drifts, expensive; (2) *as external symbolic/program code* (PAL, AgentScen 2025, CoEx symbolic layer) — high fidelity but brittle; (3) *as a separately learned module* (causal CRL, RWML, VAGEN, FOUNDER) — best fidelity, requires training infrastructure. CoEx's neurosymbolic belief state is an attempt at synthesis.

**Search vs. learning.**
RAP and its descendants invest in MCTS / structured tree search at inference. RWML, VAGEN and FOUNDER invest at training time, internalizing simulation. The 2025–2026 evidence suggests training-time investment dominates when the environment is fixed; inference-time search dominates when the environment is novel. CoEx and WorldLLM occupy a middle ground: online refinement of the world model against the live environment.

**Calibration as a quiet win.**
A consistent and underappreciated finding: model-based reasoning improves calibration, not just accuracy (PAL on OpenAI models, +50% calibration). The deterministic execution step in PAL, the explicit state in RAP/CoEx, and the structured StateEstimation in VAGEN all collapse one source of self-reported uncertainty.

**Benchmarks gravitating to multi-step planning.**
Blocksworld and PlanBench (plan generation), ALFWorld and Jericho (embodied text), τ²-Bench (long-horizon tool use), WebShop and SciWorld (web/sim), and a new ColorMixing benchmark from the 2025 AgentScen paper are emerging as the canonical evaluation surface. CoT-style benchmarks (GSM8K, BBH) are increasingly seen as poor discriminators here — most show ceiling effects.

## 4. Implications for Deployable Local Agents

For lab work targeting a single Ampere GPU and local-first stacks, the literature points clearly:

1. **PAL-style externalization is the cheapest win**: a Python interpreter as world model is dramatically more reliable than asking a 7–13B LLM to track variables in its head, and improves calibration as a free side effect.
2. **RAP-style MCTS over LLM rollouts is expensive** — the original used 4× 24GB A100s for LLaMA-33B with 10 rollouts. For a 12GB-budget local agent, MAP's modular decomposition with small LLMs, or CoEx's neurosymbolic belief state, are more tractable.
3. **The most surprising 2025–2026 small-model result** is VAGEN — a 3B VLM trained with world-modeling RL beating frontier models on multi-turn agent tasks. The lesson: structured world-modeling supervision is a quality multiplier that may be more leverage than parameter scale.
4. **Don't trust the static internal world model.** CoEx, WorldLLM, RAWM, and the AgentScen external-WM paper all independently arrive at this: any agent expected to survive distribution shift needs a mechanism for the world model to *update* during interaction.

The trajectory from PAL (2022) through RAP (2023) to MAP, VAGEN, SimuRA, CoEx, BiTAgent (2025–2026) is a clear progression: externalize state, decompose roles, train the simulator explicitly, and couple it bidirectionally with the foundation model. The unit of competence has shifted from "the LLM can answer" to "the agent can imagine, verify, and revise."

---

### Sources

- Hao et al., *Reasoning with Language Model is Planning with World Model* — https://aclanthology.org/2023.emnlp-main.507/
- RAP / LLM Reasoners — https://github.com/Ber666/RAP
- Gao et al., *PAL: Program-aided Language Models* (ICML 2023) — https://reasonwithpal.com/ ; https://github.com/reasoning-machines/pal
- *Program-Aided Reasoners (Better) Know What They Know* (NAACL 2024) — https://aclanthology.org/2024.naacl-long.125.pdf
- Webb, Mondal, Momennejad, *A brain-inspired agentic architecture to improve planning with LLMs* (Nat. Commun. 2025) — https://www.nature.com/articles/s41467-025-63804-5
- Deng et al., *SimuRA / SiRA* — https://deeplearn.org/arxiv/624951/ ; https://arxiv.org/pdf/2507.23773
- *Enhancing LLM Planning by Building External World Models* (AgentScen 2025) — https://aclanthology.org/2025.agentscen-1.2.pdf
- *Language Agents Meet Causality* (ICLR 2025) — https://proceedings.iclr.cc/paper_files/paper/2025/file/5c5bc3553815adb4d1a8a5b8701e41a9-Paper-Conference.pdf
- Xie et al., *Making LLMs into World Models with Precondition and Effect Knowledge* (COLING 2025) — https://aclanthology.org/2025.coling-main.503.pdf
- *LLM-Based World Models Can Make Decisions Solely* — https://arxiv.org/html/2411.08794v2
- *CoEx — Co-evolving World-model and Exploration* (EMNLP 2025 Findings) — https://aclanthology.org/2025.findings-emnlp.1179.pdf
- *RAWM — Retrieval-Augmented World Models* (EMNLP 2025 Findings) — https://aclanthology.org/2025.findings-emnlp.504.pdf
- *VAGEN: Reinforcing World Model Reasoning for Multi-Turn VLM Agents* — https://arxiv.org/html/2510.16907v1
- *FOUNDER: Grounding Foundation Models in World Models* — https://arxiv.org/pdf/2507.12496
- *WorldLLM: Curiosity-driven theory-making* — https://arxiv.org/html/2506.06725v1
- *RWML — Reinforcement World Model Learning* — https://arxiv.org/html/2602.05842
- *BiTAgent — Bidirectional MLLM/WM coupling* — https://arxiv.org/html/2512.04513
- *From Word to World* (OpenReview 2026) — https://openreview.net/pdf?id=CqXq9vhGNp
