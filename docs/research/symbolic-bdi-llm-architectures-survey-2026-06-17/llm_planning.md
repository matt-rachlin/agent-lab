---
doc_id: symbolic-bdi-llm-architectures-survey-2026-06-17-llm-planning
title: 'LLMs as Planners: A Survey of Approaches, Critiques, and Empirical Findings (2024-2026)'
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

# LLMs as Planners: A Survey of Approaches, Critiques, and Empirical Findings (2024-2026)

## 1. Framing the Debate

The question of whether large language models can plan — in the formal AI sense of constructing a sequence of actions that provably achieves a goal — has been one of the most contentious in the field since 2022. The debate is bifurcated. On one side, a growing literature claims LLMs exhibit planning-like behavior through prompting (chain-of-thought, ReAct, Tree-of-Thoughts) and that scaling closes residual gaps. On the other side, Subbarao Kambhampati and collaborators (Valmeekam, Stechly, Sreedharan, Marquez, Olmo) have produced a methodologically careful body of empirical work arguing that LLMs are fundamentally not planners — they are approximate retrieval engines whose apparent planning is brittle, miscalibrated, and collapses under obfuscation. Reconciling these positions requires distinguishing **autonomous planning** (LLM produces a verified plan unaided) from **LLM-Modulo frameworks** (LLM generates candidates, a sound verifier critiques, the loop iterates).

## 2. The Kambhampati Critique

The foundational empirical paper is Valmeekam et al., "PlanBench: An Extensible Benchmark for Evaluating Large Language Models on Planning and Reasoning about Change" (NeurIPS 2023, extended through 2024-2025). PlanBench evaluates on classical planning domains — Blocksworld, Logistics, Mystery Blocksworld (the same problems with predicates renamed) — and asks the LLM to produce a sound plan that a verifier (VAL) confirms reaches the goal.

Key findings, updated through their 2024 paper "Planning in Strawberry Fields: Evaluating and Improving the Planning and Scheduling Capabilities of LRM o1":

- **GPT-4 on Blocksworld**: ~35% one-shot plan accuracy on standard Blocksworld; this drops to ~5% on Mystery Blocksworld where the same underlying problem has obfuscated predicate names. The 30-point drop is the cleanest evidence that the model is pattern-matching the surface form, not reasoning over the underlying state-action structure.
- **o1-preview / o1**: a step-change. On standard Blocksworld o1 achieves ~98% accuracy. On Mystery Blocksworld it still drops sharply (to roughly 50-60%) but the gap narrows. On harder Randomized Mystery Blocksworld and on longer plan lengths, o1 still degrades, and Valmeekam et al. argue cost-per-correct-plan makes it uncompetitive with classical planners (Fast Downward solves these instances in milliseconds with guarantees).
- **Self-verification is unreliable**. Stechly, Marquez, Kambhampati (2024, "On the Self-Verification Limitations of Large Language Models on Reasoning and Planning Tasks") show that asking an LLM to verify its own plan does not help — false positives and false negatives are common, and iterative self-critique sometimes makes plans worse. This is a direct attack on ReAct-style self-correction and on LLM-as-judge for planning.

The Kambhampati position, stated most clearly in his 2024 ICML position paper "Can LLMs Really Reason and Plan?" and his September 2024 blog post "LLMs Can't Plan, But Can Help Planning in LLM-Modulo Frameworks," is: use the LLM as an **idea generator** for candidate plans, action schemas, heuristics, or domain models — but always pair it with a **sound external verifier** (PDDL planner, model-checker, simulator). The LLM is in the loop; it is not the planner.

## 3. PDDL + LLM: Three Integration Patterns

The PDDL-coupled literature has converged on three patterns.

**Pattern A — LLM translates natural language to PDDL, classical planner solves.** Liu et al. (LLM+P, 2023, extended 2024) showed GPT-4 can translate a natural language description of a Blocksworld instance into PDDL with reasonable accuracy on simple domains; Fast Downward then solves it optimally. On the 4 domains tested, LLM+P approached 100% solve rate vs ~35% for GPT-4 solving directly. The bottleneck is translation fidelity, not search.

**Pattern B — LLM authors the domain model (predicates, action schemas) from examples or NL descriptions.** Guan et al., "Leveraging Pre-trained Large Language Models to Construct and Utilize World Models for Model-based Task Planning" (NeurIPS 2023, follow-up work 2024-2025). The LLM proposes a PDDL domain, a human or automated checker (sometimes another LLM, sometimes the planner itself crashing on malformed input) provides feedback, the LLM revises. This shifts the human effort from writing PDDL by hand to reviewing/correcting LLM-drafted PDDL.

**Pattern C — LLM as heuristic inside classical search.** A smaller line of work uses the LLM to score states or suggest action subsets to prune the search frontier. Less mature; sample efficiency and latency are the open questions.

The 2024-2025 verdict on PDDL+LLM is that Pattern A (translate-then-solve) is the most reliable when the domain can be expressed in PDDL at all. The hard part — and the reason Pattern B matters — is that real-world agent domains often cannot be cleanly axiomatized in PDDL, so the brittleness of LLM translation in long-tail vocabulary becomes the bottleneck.

## 4. LLM-Planner, Embodied Settings

Song et al., "LLM-Planner: Few-Shot Grounded Planning for Embodied Agents with Large Language Models" (ICCV 2023, with follow-ups), set the template for embodied planning: the LLM proposes a high-level plan in natural language conditioned on retrieved few-shot examples, the plan is grounded into low-level controller actions, and a re-planning loop fires when execution fails. On ALFWorld, LLM-Planner with GPT-3 achieved competitive success rates with one to two orders of magnitude less training data than supervised baselines. The 2024 extensions (HuggingGPT-style task routing, SayCan-derived value grounding) all share this structure: LLM proposes, a downstream affordance/value model filters, execution provides feedback. None of these systems are tested under Kambhampati-style obfuscation, so the question of whether they generalize beyond the training distribution remains open.

## 5. ReAct and Plan-then-Execute

Yao et al.'s ReAct (ICLR 2023) interleaves reasoning traces and actions. Its empirical success on HotPotQA and ALFWorld led to widespread adoption as the default agent loop. The 2024-2025 critique is that ReAct's "reasoning" steps do not constitute planning — they are local reactions that happen to call tools. When the horizon extends beyond ~5 steps, ReAct agents drift: they re-derive the same sub-goal repeatedly, lose track of constraints established earlier, and fail to backtrack from dead ends.

**Plan-then-Execute** (also called "plan-and-solve," Wang et al. 2023; ReWOO, Xu et al. 2023; LATS, Zhou et al. 2024) addresses this by separating phases: the LLM emits a full plan up front, then executes step-by-step, optionally re-planning on failure. Empirically this reduces tool-call count (the plan amortizes reasoning) and improves long-horizon success on WebArena, ToolBench, and AgentBench. It does not solve the underlying brittleness — if the initial plan is wrong, executing it faithfully just fails efficiently — but it is a clean separation that makes failure modes diagnosable.

The 2024-2026 production trend is hybrid: a planner LLM call (often a stronger model with longer context) emits a structured plan; a cheaper executor LLM runs the steps with ReAct-style local reasoning; a verifier (rules, tests, or another LLM call with explicit checklist) gates progression.

## 6. Tree of Thoughts for Planning

Yao et al.'s Tree of Thoughts (NeurIPS 2023) frames reasoning as search over a tree of intermediate states with explicit branching, evaluation, and backtracking. For planning-flavored tasks (Game of 24, creative writing, mini crosswords) ToT substantially outperformed CoT. The 2024 follow-ups (LATS combining ToT with MCTS and external feedback; Graph of Thoughts; ReST-MCTS*) extend this to longer horizons. Empirically:

- ToT helps when (a) the branching factor is bounded and (b) the LLM can score partial states cheaply and accurately.
- On classical planning benchmarks (Blocksworld, Logistics) ToT does **not** close the gap to classical planners. Stechly et al. (2024) report that ToT-style search over GPT-4 plans on Blocksworld is dominated by the cost of evaluating partial plans incorrectly — the search amplifies miscalibrated value estimates.
- LATS-style integration with environment feedback (real execution, real rewards) is more promising than self-evaluation, consistent with the broader self-verification critique.

## 7. LLM+ICE and Related Iterative Correction Frameworks

LLM+ICE (Iterative Correction with Experts) and similar 2024 frameworks formalize the LLM-Modulo idea: LLM proposes plan, expert critic (a sound verifier — VAL for PDDL, type-checker for code, test suite for software synthesis) produces grounded counter-examples, LLM revises conditioned on the critique. This is the production-grade pattern Kambhampati advocates. Empirically it works — on Blocksworld with VAL feedback, GPT-4 reaches plan accuracy in the 80s after a small number of iterations — but the **verifier is doing the planning-correctness work**; the LLM is doing structured search guided by the verifier's gradient. Take away VAL, and accuracy collapses to the unaided 35%.

## 8. What Does the Empirical Picture Show in 2025-2026?

Consolidating across the literature:

1. **Unaided LLM planning on novel, obfuscated, or long-horizon problems is unreliable.** Best frontier models (o1, o3, Claude Opus 4.x, Gemini 2.5 Pro) hit ceilings well below classical planners on PlanBench-style domains. The gap narrows on the surface form of common domains and widens on obfuscation.
2. **LLM-Modulo frameworks (LLM + sound verifier) work and are the production-grade pattern.** Cost is the verifier — if you have one, the LLM accelerates plan discovery. If you don't, the LLM cannot manufacture soundness.
3. **Hybrid agent architectures** (plan-then-execute with a planner LLM, executor LLM, and verifier) dominate purely reactive ReAct loops at horizons >5-10 steps.
4. **Self-verification is fragile.** Use an external check whenever possible (compiler, test runner, simulator, classical solver, type system, rule engine).
5. **Translate-then-solve (LLM → PDDL → Fast Downward)** is the most reliable closed-form recipe when the domain admits PDDL, which is rare for real agent tasks.
6. **Reasoning models (o1/o3, R1, Claude with extended thinking) shift the curve** — they are better planners than non-reasoning models, but the Mystery Blocksworld and longer-horizon evidence suggests they have not crossed a qualitative threshold. The improvement is on the same brittleness curve, not off it.

## 9. Implications for Deployable Local Agents

For the lab's mission — deployable local agents on a single 12 GB GPU — the practical takeaways:

- **Don't ask a 7-32B local model to plan unaided** over horizons longer than 3-5 steps. Best-case it does, often it doesn't, and you cannot tell from the trace.
- **Build the verifier first.** For coding agents: tests, type-checks, lint. For tool-using agents: schema validation, postcondition checks, replay simulation. For data-pipeline agents: dry-run + diff. The verifier is what makes a local-model agent shippable.
- **Decompose plan-then-execute explicitly.** A small reasoning-tuned local model for planning (or a single Claude Sonnet call for the plan, local executor) plus a cheap fast executor pays for itself in reliability and latency over a monolithic ReAct loop.
- **PDDL is worth the effort for narrow domains.** If the agent's action space can be axiomatized (file operations, deterministic API calls, robot primitives), Pattern A — LLM → PDDL → Fast Downward — gives you guaranteed-sound plans with the LLM doing only the linguistic translation work it is good at.
- **Treat any "the model planned this" trace as untrusted** until a downstream check confirms the plan reaches the goal in execution. The trace is a hypothesis, not evidence.

## 10. Open Questions Through 2026

Three threads worth tracking: (1) whether process-reward-model-trained reasoning models can be shown to plan on obfuscated domains, which would be the first real evidence of a qualitative shift; (2) whether neurosymbolic architectures (LLM + differentiable planner, LLM + theorem prover) reach the point of being deployable rather than research prototypes; (3) whether the LLM-Modulo formulation gets first-class tooling support in agent frameworks (LangGraph, AutoGen, smolagents) such that "attach a verifier" becomes as standard as "attach a retriever" is today. The Kambhampati critique has aged well from 2023 to 2026; the field is slowly converging on its prescription even when it does not cite it.
