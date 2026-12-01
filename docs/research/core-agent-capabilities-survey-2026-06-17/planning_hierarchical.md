---
doc_id: core-agent-capabilities-survey-2026-06-17-planning-hierarchical
title: 'Hierarchical Task Decomposition for LLM Agents: 2024-2026 Research Landscape'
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

# Hierarchical Task Decomposition for LLM Agents: 2024-2026 Research Landscape

Hierarchical task decomposition has emerged as the dominant strategy for extending LLM agents beyond single-shot reasoning into reliable long-horizon execution. Between 2024 and 2026, the field has consolidated around several distinct architectural patterns — recursive prompting, symbolic-neural HTN hybrids, agent trees, and verifier-driven refinement loops — each addressing specific failure modes of monolithic LLM planning.

## 1. The case for decomposition

A January 2025 roadmap by Puerta et al. quantified why naive LLM planning fails on structured tasks: across 15 IPC-2023 hierarchical planning domains, a basic LLM Planner produced infeasible plans on nearly 70% of problems and correct hierarchical decompositions on essentially none. The transformer's static computational budget cannot simultaneously satisfy plan correctness and decomposition feasibility for complex domains. This benchmarking work crystallized a research consensus: LLMs need scaffolding that externalizes the hierarchy rather than asking the model to hold it implicitly.

The taxonomy survey by Huang et al. (2024, "Understanding the planning of LLM agents") organized the design space into five categories — Task Decomposition, Plan Selection, External Module, Reflection, and Memory — that subsequent work has filled in.

## 2. Pure prompting approaches to decomposition

The 2024-2025 literature significantly refined the original DecomP/Least-to-Most family.

**MLDT (Multi-Level Decomposition Task planning, 2024)** introduced an explicit three-level cascade for open-source LLMs on long-horizon robotics: goal-level decomposition produces independent subgoals; task-level decomposition expands each subgoal into a sequential subtask list grounded in environment observations; action-level decomposition emits primitive operators. Each level retrieves semantically similar few-shot demonstrations, keeping per-call context narrow. This explicit staging closed much of the gap between open-source and proprietary models on long-context plans.

**ADaPT (As-Needed Decomposition and Planning)** treats decomposition as recursive rather than upfront. A controller first tries to execute the entire task with an LLM executor; only on failure does it call a planner LLM that produces a short 3-5 step plan with explicit And/Or logical operators. Each subtask recurses through the same controller. This "as-needed" pattern resists cascading errors from premature over-decomposition and adapts plan depth to executor capability — yielding success-rate improvements of 28% on ALFWorld, 27% on WebShop, and 33% on TextCraft over flat baselines.

**ReCAP (Recursive Context-Aware Reasoning and Planning, 2025)** addressed two failure modes in deep recursion: plan drift and context bloat. ReCAP generates the complete subtask list in one pass, executes only the first item, then refines the remaining list on completion — preserving global intent without rebuilding plans each step. Crucially, when returning from a child subgoal, the parent's remaining plan is re-injected into the active context window so reasoning across recursion depths shares a coherent thread. Memory grows linearly with depth rather than exploding from few-shot duplication.

**Hi-CoT (Hierarchical Chain-of-Thought, 2025)** restructured CoT itself as alternating `<instruction>` and `<execution>` blocks, with each instruction updating the immediate sub-objective based on the previous execution's output. Reported gains: +6.2% average accuracy across reasoning benchmarks while reducing trace length by 13.9%, by replacing flat reasoning with continuously-updated step-level plans.

**Select-Then-Decompose (S&D, EMNLP 2025)** observed that no single decomposition method dominates: it adds a Selection Module that classifies task complexity and routes between IO, CoT, Plan-and-Solve, ReAct, and Plan-and-Execute strategies, plus a Validation Module that scores candidate solutions and escalates through a staged switching mechanism when confidence falls below threshold.

## 3. Neuro-symbolic HTN integration

A distinct research line returns to classical Hierarchical Task Networks but uses LLMs to fill gaps.

**ChatHTN (PMLR 2025, Munoz-Avila/Aha/Rizzo)** interleaves symbolic HTN decomposition with ChatGPT-generated decompositions whenever no applicable method is available in the symbolic library. The system is provably sound: any plan it generates correctly achieves the input tasks, because LLM-generated decompositions are verified against domain operators before committing. A November 2025 follow-up adds online method learning — when ChatGPT generates a successful decomposition, ChatHTN generalizes it into a reusable HTN method, reducing future LLM calls dramatically (15-applicability-condition methods learned that complete in nanoseconds vs. seconds-per-LLM-query).

**ProcLLM (2511.07568)** formalizes the problem as an MDP and embeds HTNs as procedural knowledge. The agent iterates between HTN planning (updating the current subtask based on progress) and action execution. Hand-coded HTNs dramatically improve performance on agentic benchmarks regardless of base LLM; LLM-generated HTNs improve performance more modestly. Critically, ProcLLM uses natural-language task descriptions rather than HDDL/PDDL — preserving HTN's structural benefits without forcing translation to formal logic.

**L.E.A.R.N. (Smith & MacLellan)** flips the workflow: the HTN learner is primary, and the LLM proposes new operators when the HTN cannot decompose a state. The LLM emits operator names, arguments, descriptions, and preconditions; the HTN learner searches for operator sequences reproducing demonstrated outputs.

**Towards a General Framework for HTN Modeling with LLMs (2511.18165)** introduces L2HP, extending the L2P library to support LLM-driven generation of HDDL domains. The accompanying empirical study identifies three durable research directions: HTN-specific evaluation benchmarks, advanced prompting techniques for output reliability, and robust parsers for structured planning output.

**StructuThink (EMNLP Findings 2025)** uses HTN knowledge graphs as a "decision constraint graph" rather than a full planner — a cheaper middle ground between PDDL-grade formalism and pure prompting. Comparing Basic Context vs. HTN-Knowledge Prompt vs. HTN Compose on ALFWorld tasks, integrating HTN structure improved logical coherence from 62.1% (basic) and execution success significantly.

**Hierarchical Planning for Complex Tasks with Knowledge Graph-RAG and Symbolic Verification (2504.04578)** combines hierarchical decomposition with KG-RAG and a Symbolic Validator that doubles as failure detector by aligning expected vs. observed world states.

## 4. Agent trees and structured composition

**ReAcTree (2511.02424)** dynamically constructs an agent tree in subgoal space, not action space. Each LLM agent node can reason, act, or expand the tree with new subgoals plus a control flow operator (sequence, fallback, parallel) borrowed from Behavior Trees. Conceptually it extends Least-to-Most from static reasoning to dynamic agentic planning. Two memory systems back the tree: episodic memory provides subgoal-level few-shot retrieval per node; working memory shares environment observations across nodes. On WAH-NL, ReAcTree with Qwen 2.5 72B reached 61% success — nearly doubling ReAct's 31%.

**HyperTree Planning (HTP, 2505.02322)** generalizes Tree-of-Thoughts using a hypertree where each edge connects a parent to a *set* of child nodes, providing a natural structural foundation for divide-and-conquer. The construction algorithm runs selection, expansion, construction, and decision phases.

**HALO (2505.13516)** orchestrates multi-agent decomposition in three tiers: a high-level planning agent decomposes the task, mid-level role-design agents instantiate specialized subagents for each subtask, and low-level inference agents execute. Each subtask becomes a workflow-search problem driven by MCTS, yielding a 14.4% average improvement over SOTA on HumanEval, MMLU, and MATH.

**TDAG (Dynamic Task Decomposition and Agent Generation, 2024)** spawns a custom subagent per subtask rather than reusing a single executor — improving granularity and isolation in compositional tasks like ItineraryBench.

## 5. Plan refinement loops

**PIVOT (Plan-Inspect-eVOlve Trajectories, 2605.11225)** treats trajectories as optimizable objects. The four-stage loop — PLAN generates candidate trajectories; INSPECT executes and computes textual gradients encoding plan-execution discrepancies; EVOLVE applies the signals to produce improved trajectories; VERIFY runs a final global constraint check — uses monotonic acceptance to guarantee non-decreasing quality. With HITL feedback it achieves ~94% relative improvement in constraint satisfaction on GAIA, and the autonomous variant uses 3-5x fewer tokens than competing refinement methods.

**Plan Verification (Hariharan et al., 2509.02761)** formalizes the refinement operator as V = P∘J (Planner-composed-with-Judge), proves geometric convergence E[E^(k+1)] ≤ (1-δ)E[E^k] toward a fixed point under conservative-judge assumptions, and empirically shows 96.5% of plans converge within 3 iterations (62% need none, 89% by iteration 2). Iterative refinement adds 5-10% recall across Judge-Planner pairings (e.g., GPT o4-mini, Gemini 2.5, DeepSeek-R1, LLaMA 4 Scout) with stable precision.

**PlanGEN (EMNLP 2025)** is a Mixture-of-Algorithms framework: a constraint-generation agent extracts instance-specific constraints, a verification agent scores plans, and a UCB-driven selection agent picks from inference algorithms (Best-of-N, Tree-of-Thoughts, REBASE) based on instance complexity, refining iteratively until score crosses threshold.

**MPO (Meta Plan Optimization, EMNLP Findings 2025)** decouples high-level meta-planning from execution and trains the meta-planner with DPO over preference pairs of meta-plans, judged by downstream task success. The meta-planner improves through feedback without manually-designed prompts or hand-coded procedures.

**SAGE (Self-Abstraction from Grounded Experience, 2511.05931)** runs Exploration → Plan Abstraction → Plan-Augmented Execution: after an initial unstructured rollout, the agent induces a concise plan from its own grounded trajectory and re-executes conditioned on that plan. On SWE-Bench Verified, SAGE reached 73.2-74% Pass@1 with Mini-SWE-Agent and OpenHands CodeAct backbones; +7.2% relative over Mini-SWE-Agent with GPT-5.

**Intrinsic Self-Critique (2512.24103)** demonstrates a zero/few-shot iterative loop with no external verifier or training — the LLM critiques its own plan, accumulates failed-plan history as context, and regenerates. The crucial design elements are a clear domain definition (preconditions explicit), proper prompt structure, and explicit failure-and-critique accumulation across iterations.

## 6. Hierarchical RL meets LLM agents

**HiPER (Hierarchical Plan-Execute RL, Feb 2026, 2602.16165)** explicitly factorizes the policy into a high-level planner proposing subgoals and a low-level executor carrying them out, then introduces Hierarchical Advantage Estimation (HAE) that aggregates returns over each subgoal's execution. HAE provably reduces variance vs. flat GAE for sparse-reward long-horizon training. Results: 97.4% on ALFWorld and 83.3% on WebShop with Qwen2.5-7B-Instruct (+6.6% / +8.3% over prior SOTA).

**EPO (Environment Preference Optimization, 2408.16090)** decomposes ALFRED tasks with separate subgoal-prediction and low-level-action LLMs, generating preference signals from multimodal environment feedback to train both — first place on the ALFRED leaderboard.

**SCALAR (2025)** couples an LLM planner with RL controllers via a dynamically expanding skill library. The LLM proposes new skills whose preconditions are reachable through existing compositions but whose termination conditions are not, narrowing RL exploration. Crafter benchmark: 86.3% diamond-collection success.

**RetroAct (NAACL 2025)** jointly fine-tunes planner and reflector LLMs using two-phase IL+RL with an off-policy joint policy gradient — co-evolving task-planning and self-reflection rather than treating reflection as a frozen overlay.

## 7. Emerging consensus and remaining gaps

Four patterns are stabilizing across this work. First, **shallow upfront plans plus on-demand expansion** (ADaPT, ReCAP, ReAcTree) consistently outperform either fully-eager decomposition or pure ReAct, because plan depth should match executor capability. Second, **structured re-injection of parent context** during recursion (ReCAP) is necessary to prevent plan drift when subtask trees get deep. Third, **judge-and-revise loops converge geometrically within 3 iterations** for well-specified domains, so the cost-benefit favors short refinement loops over expensive search. Fourth, **HTN structures dramatically improve agentic performance** when used as soft constraints in prompts (StructuThink) or as a backbone the LLM fills in (ChatHTN, ProcLLM), and the procedural knowledge is reusable across instances.

Persistent gaps include: no standardized HTN-for-LLM benchmark; weak parsers for LLM-emitted HDDL/structured plans; limited grounding of LLM-generated decompositions against precondition models without expensive symbolic verification; and unclear cost-vs-quality tradeoffs between recursive prompting depth, refinement iterations, and learned vs. inference-time planning.

Sources:
- [ChatHTN: Interleaving Approximate (LLM) and Symbolic HTN Planning](https://proceedings.mlr.press/v288/munoz-avila25a.html)
- [ProcLLM: Embedding Procedural Knowledge into an Agentic LLM](https://arxiv.org/pdf/2511.07568)
- [A Roadmap to Guide the Integration of LLMs in Hierarchical Planning](https://arxiv.org/html/2501.08068)
- [L.E.A.R.N. Hybrid HTN-LLM Architecture](https://openreview.net/pdf?id=aKJl1p8hWb)
- [StructuThink (EMNLP Findings 2025)](https://aclanthology.org/2025.findings-emnlp.1331.pdf)
- [HyperTree Planning](https://arxiv.org/pdf/2505.02322)
- [Towards a General Framework for HTN Modeling with LLMs (L2HP)](https://arxiv.org/html/2511.18165v1)
- [ReAcTree: Hierarchical LLM Agent Trees](https://arxiv.org/pdf/2511.02424)
- [Online Learning of HTN Methods for ChatHTN](https://arxiv.org/html/2511.12901)
- [HALO: Hierarchical Autonomous Logic-Oriented Orchestration](https://arxiv.org/pdf/2505.13516)
- [Decomposed Prompting (DecomP)](https://arxiv.org/pdf/2210.02406)
- [Select-Then-Decompose (EMNLP 2025)](https://aclanthology.org/2025.emnlp-main.278.pdf)
- [MLDT: Multi-Level Decomposition](https://arxiv.org/pdf/2403.18760)
- [ADaPT: As-Needed Decomposition and Planning](https://arxiv.org/html/2311.05772v2)
- [ReCAP: Recursive Context-Aware Reasoning and Planning](https://arxiv.org/html/2510.23822)
- [Hi-CoT: Hierarchical Chain-of-Thought](https://arxiv.org/html/2604.00130)
- [Intrinsic Self-Critique for Planning](https://www.arxiv.org/pdf/2512.24103)
- [RetroAct (NAACL 2025)](https://aclanthology.org/2025.naacl-long.6.pdf)
- [PlanGEN (EMNLP 2025)](https://aclanthology.org/2025.emnlp-main.1042.pdf)
- [Plan Verification via Judge-Planner](https://arxiv.org/pdf/2509.02761)
- [MPO: Meta Plan Optimization](https://aclanthology.org/2025.findings-emnlp.210.pdf)
- [Planning + Reflective Self-Correction (PMLR 2025)](https://proceedings.mlr.press/v278/wang25a.html)
- [SAGE: Self-Abstraction from Grounded Experience](https://arxiv.org/html/2511.05931)
- [PIVOT: Plan-Inspect-eVOlve Trajectories](https://arxiv.org/html/2605.11225)
- [SCALAR (OpenReview 2025)](https://openreview.net/forum?id=eDcGexzTQW)
- [Understanding the planning of LLM agents: A survey](https://hf.co/papers/2402.02716)
- [HiPER: Hierarchical RL with Explicit Credit Assignment](https://hf.co/papers/2602.16165)
- [EPO: Hierarchical LLM Agents with Environment Preference Optimization](https://hf.co/papers/2408.16090)
- [TDAG: Dynamic Task Decomposition and Agent Generation](https://hf.co/papers/2402.10178)
- [Hierarchical Planning with KG-RAG and Symbolic Verification](https://hf.co/papers/2504.04578)
