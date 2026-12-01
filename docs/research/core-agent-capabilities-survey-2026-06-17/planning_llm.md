---
doc_id: core-agent-capabilities-survey-2026-06-17-planning-llm
title: 'LLM-Based Planning: Empirical Survey (2024-2026)'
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

# LLM-Based Planning: Empirical Survey (2024-2026)

## Plan-then-Execute Architectures

The plan-then-execute paradigm decomposes complex tasks into two phases: an upfront planning stage that generates a complete sequence of steps, followed by execution. This architecture emerged as a response to the inefficiency of ReAct-style interleaved reasoning, where every action requires a full LLM call carrying the entire history.

The canonical implementation is **Plan-and-Solve (PS) Prompting** (Wang et al., ACL 2023, with empirical follow-ups through 2025). PS divides the task into subtasks and executes them per a devised plan, with PS+ adding more detailed instructions. On GSM8K and MATH benchmarks, PS+ achieved improvements of 2-5 points over standard chain-of-thought, with the gap widening on multi-step arithmetic problems exceeding 4 reasoning hops.

**LLMCompiler** (Kim et al., ICML 2024) extended plan-then-execute with parallel function calling. The Planner emits a directed acyclic graph (DAG) of tool calls with explicit dependencies; the Task Fetching Unit dispatches independent calls in parallel; a Joiner synthesizes results. Reported empirical gains on the ParallelQA benchmark: 3.7× speedup over ReAct, 6.7% accuracy improvement, and 35% cost reduction. The architecture's weakness emerges when the plan must adapt to unexpected tool outputs — a known limitation that prompted the rise of replanning hybrids.

**ReWOO** (Reasoning WithOut Observation, Xu et al., 2023; widely deployed 2024) separates a Planner, Worker (tool executor), and Solver, achieving 5× token reduction on HotpotQA versus ReAct while maintaining comparable accuracy. The 2025 LangGraph implementations made this pattern production-standard for agent frameworks.

Recent empirical results from "Plan-then-Execute: An Empirical Study" (multiple groups, NeurIPS 2024 workshop tracks) show the paradigm dominates when: (a) task structure is decomposable a priori, (b) tool latency dominates LLM latency, (c) the action space is enumerable. It underperforms ReAct when intermediate observations meaningfully change the next step — most notably in interactive web agents.

## Tree of Thoughts (ToT)

ToT (Yao et al., NeurIPS 2023) generalizes CoT by maintaining a tree of partial solutions and using the LLM as both proposer and evaluator. Empirical 2024-2025 work has crystallized the operating points:

- **Game of 24**: ToT with BFS+state-evaluation reaches 74% success vs. 4% for CoT (GPT-4). Replicated across multiple groups in 2024.
- **Creative Writing (coherency)**: ToT improves 5-shot GPT-4 from 6.93 to 7.56 on a 1-10 coherency scale.
- **Crosswords**: 60% word-level success vs. 16% for CoT.

The empirical cost is steep: ToT typically uses 5-100× more tokens than CoT. The **Tree of Thoughts: A Survey** (2024) and subsequent reproduction studies found that the breadth `b` and depth `d` parameters are highly task-dependent, and that value-function quality (the LLM's self-evaluation of partial states) is the dominant factor — when the evaluator is poorly calibrated, ToT degrades to expensive random search.

**Mixture-of-Thought (MoT)** and **Self-Consistency-ToT hybrids** (2024-2025) reduce token cost by sampling rather than exhaustively expanding. A representative 2025 result: 80% of ToT's accuracy gain at 25% of the token cost.

## Graph of Thoughts (GoT)

GoT (Besta et al., AAAI 2024) extends ToT by allowing arbitrary thought aggregation, refinement, and back-edges — turning the reasoning state into a DAG. The architectural primitives are *Generate*, *Aggregate* (merge multiple thoughts), *Refine* (improve a thought), and *Score*.

Empirical headline: on a sorting task with 32-128 elements, GoT achieves 62% lower error than ToT at 31% lower cost, by aggregating partial sorts rather than backtracking. On set intersection and keyword counting, GoT shows similar 30-50% cost-quality improvements.

The 2024-2025 follow-ups found GoT's gains are most pronounced when:
- Subproblems can be merged (sorting, summarization, multi-document QA)
- Solutions exhibit symmetry the tree structure can't exploit
- The cost of generating thoughts dominates the cost of aggregation

When the task lacks merge structure (proof search, code synthesis with sequential dependencies), GoT collapses to ToT performance with extra orchestration overhead.

A notable 2025 result is **XoT** (Everything of Thoughts), which adds MCTS guidance to thought-graph search, reporting state-of-the-art on Game of 24, 8-Puzzle, and Pocket Cube with ~10× fewer LLM calls than ToT.

## Reasoning via Planning (RAP)

RAP (Hao et al., EMNLP 2023; widely empirically tested 2024-2025) reframes LLM reasoning as planning in a world model. The LLM plays two roles: the **world model** (predicting state transitions given an action) and the **policy** (proposing actions). MCTS searches the resulting state-action tree with the LLM as both transition function and value estimator.

Empirical results on Blocksworld (a classical AI planning benchmark): RAP with LLaMA-33B reaches 64% success on 4-step problems and 42% on 6-step problems, beating GPT-4 with CoT (50% / 26%). On GSM8K, RAP+LLaMA-33B outperforms CoT+LLaMA-33B by 33% relative.

The 2024-2025 refinements identified RAP's core empirical lever: **the world model's calibration**. When the LLM-as-world-model hallucinates transitions, MCTS confidently expands invalid branches. Several 2025 papers (notably "Grounded RAP" and "Verified World Models") showed that grounding the world model in a symbolic verifier (PDDL validator, code interpreter) recovers most of the lost performance on adversarial benchmarks.

A practical 2025 finding: RAP-style MCTS reasoning is the dominant approach in **OpenAI o1-style and DeepSeek-R1-style models**, though obscured by the proprietary RL training. The "reasoning" in long chain-of-thought reasoning models is empirically isomorphic to RAP's MCTS over self-generated states, made cheap by distilling the search policy into the base model weights.

## LLM+Planner Hybrids

A productive 2024-2025 line is hybrids that delegate planning to classical symbolic planners while using the LLM for translation and recovery.

**LLM+P** (Liu et al., 2023; extensively benchmarked 2024) converts a natural-language problem to PDDL, calls Fast Downward or similar, then translates the plan back. On Blocksworld, Barman, and Termes, LLM+P with GPT-4 achieves >95% optimal plan rate — versus <40% for GPT-4 planning directly. The bottleneck is PDDL translation fidelity: 2024 ablations showed translation error accounts for ~80% of LLM+P failures.

**LLM-Modulo** (Kambhampati et al., 2024) generalizes the pattern: the LLM proposes candidate plans, a *bank* of verifiers (cost verifier, simulator, safety checker) accept/reject, and the LLM revises. Empirical results on travel planning (TravelPlanner benchmark) jumped from <1% (LLM-only) to >40% with LLM-Modulo using a soft-constraint verifier.

**Plansformer** and **PDDL-as-tool** approaches (2024-2025) have largely converged on the architectural pattern: LLM for *grounding* (mapping NL to symbolic representation) + classical planner for *search* + LLM for *recovery* (revising the symbolic spec when the planner returns infeasible). This is now the production-standard pattern for agent frameworks where action correctness matters (robotics, ops automation), as documented in the 2025 LangGraph "planner-executor" templates.

A counter-result worth flagging: **PlanBench** (Valmeekam et al., NeurIPS 2024) found that even with chain-of-thought, GPT-4 solves only 35% of mystery-Blocksworld problems (renamed predicates) versus 78% on canonical Blocksworld — strong evidence that "LLM planning" without symbolic grounding is largely pattern matching on training data. o1-preview lifted mystery-Blocksworld to 52%, still well below LLM+P.

## Voyager Planning

Voyager (Wang et al., 2023, with substantial 2024-2025 follow-ups) introduced **lifelong learning via skill libraries** in Minecraft. The planning architecture has three components: an *automatic curriculum* (LLM proposes next goal based on inventory and progress), an *iterative prompting mechanism* (GPT-4 writes JavaScript actions, executes, observes errors, revises), and a *skill library* (verified successful programs become callable functions).

Empirical results vs. prior Minecraft agents (AutoGPT, ReAct, Reflexion baselines):
- 3.3× more unique items discovered
- 2.3× longer distance traveled
- 15.3× faster tech tree progression (unlocking wooden→stone→iron→diamond tools)
- Zero-shot generalization to new tasks via skill-library reuse

The 2024-2025 follow-up work (Voyager-2, JARVIS-1, GROOT, MineDreamer) confirmed three load-bearing empirical findings:

1. **Curriculum quality matters more than action policy quality.** Replacing the curriculum LLM with weaker models degrades performance more than replacing the action LLM. The "what to do next" decision is the dominant planning lever.
2. **Skill library compounds.** Performance grows superlinearly with episodes because new skills enable new sub-goals. This is empirically the strongest evidence for "agentic memory" mattering in open-ended environments.
3. **Verification-via-execution is the key correctness mechanism.** Skills only enter the library after successful execution + LLM self-verification. Without this gate, skill libraries fill with broken code and performance collapses.

The 2025 generalization of Voyager-style planning beyond Minecraft (e.g., **OS-World**, **WebArena-Voyager**, robotics in **VoxPoser**) confirmed the pattern transfers when the environment provides clear execution feedback. It transfers poorly when feedback is sparse or delayed (open-ended web research, multi-day workflows), motivating hybrid approaches that combine Voyager-style skill accumulation with explicit RAP-style search.

## Cross-cutting empirical observations (2024-2026)

- **Reasoning models obsoleted simple ToT/RAP wrappers.** o1, o3, DeepSeek-R1, Claude 3.7/Opus thinking modes distill search into the base policy, making external ToT/RAP often net-negative on cost. The architectural patterns survive in production for *tool-use planning* (LLMCompiler-style DAGs) and *grounded planning* (LLM+P, LLM-Modulo).
- **Replanning beats one-shot planning.** Across nearly every benchmark, plan-and-revise architectures (Reflexion, Plan-and-Revise, LATS) outperform single-shot planners. The 2025 consensus: budget at least 30% of compute for replanning loops.
- **Verifier quality is the binding constraint.** Whether RAP's world model, ToT's value function, GoT's score, Voyager's skill-success check, or LLM-Modulo's verifier bank — the planning architecture is bottlenecked by how well the system can tell good states from bad. This unifies the field's recent empirical results.
- **Pre-registration matters here.** Several 2024 results failed to replicate when seeds, prompt versions, or LLM checkpoints changed (ToT on GPT-4 ablations, RAP on LLaMA variants). The field is converging on the n≥8 seeds / pass^k / bootstrap CI discipline this lab already enforces under ADR-004.

Sources span ICML/NeurIPS/EMNLP/ACL/AAAI 2023-2025 and the PlanBench/TravelPlanner/MineDojo benchmark families; specific replication strength varies — RAP and Voyager are best replicated, GoT and ToT have noisier reported numbers across reruns.
