---
doc_id: core-agent-capabilities-survey-2026-06-17-planning-classical
title: 'Classical Planning Approaches Informing LLM Agents'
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

# Classical Planning Approaches Informing LLM Agents

## Overview

Classical AI planning offers half a century of formal machinery for reasoning about actions, goals, and constraints — exactly the brittle parts of LLM agent behavior. As LLM agents have moved from chat assistants toward long-horizon, multi-step tool use (2024-2026), researchers have rediscovered classical planning not as a replacement but as a scaffold: LLMs supply commonsense world knowledge and natural-language interfacing; classical planners supply soundness, completeness, and provably correct action sequences. This survey covers STRIPS, PDDL, HTN, and partial-order planning, then surveys where they still beat pure LLM planners.

## STRIPS — the foundational representation

STRIPS (Stanford Research Institute Problem Solver, Fikes & Nilsson 1971) introduced the action representation that anchors nearly all classical planning. A STRIPS action is a triple: **preconditions**, **add list**, **delete list**, all expressed as conjunctions of first-order literals. A state is a set of literals (closed-world assumption). Planning is search through state space: apply an action whose preconditions hold, update the state by removing the delete list and adding the add list, repeat until the goal conjunction is satisfied.

STRIPS made several simplifying assumptions that proved load-bearing: atomic time, deterministic actions, fully observable state, single agent, no exogenous events. These assumptions are what make planning *tractable* and *sound*. They are also exactly the assumptions LLM agents routinely violate — which is why LLM agents wander.

For LLM agents, STRIPS provides the conceptual frame for "action schemas" — tool definitions with preconditions and effects. When an agent framework lists tools with descriptions like "requires authenticated session," "produces a file at path X," it is implicitly writing STRIPS-style action specs. The 2024-2026 trend toward typed tool schemas (Anthropic tool definitions, OpenAI function calling, MCP) is, in a real sense, STRIPS rediscovered. The gap: most LLM tool schemas omit *effects* (what the world looks like after the call), which means the LLM cannot reason about action chaining without re-executing.

## PDDL — the lingua franca

PDDL (Planning Domain Definition Language, McDermott et al. 1998, born from the AIPS-98 planning competition) is the standardization of STRIPS-style representation with enough extensions to be useful: typed objects, quantification, conditional effects, numeric fluents (PDDL 2.1), durative actions for temporal planning (PDDL 2.1), preferences and constraints (PDDL 3), object fluents. A PDDL problem splits into a **domain file** (action schemas, predicates, types) and a **problem file** (objects, initial state, goal).

PDDL is the interface where LLMs and classical planners meet most cleanly in 2024-2026. The dominant pattern is **LLM-as-translator, planner-as-solver**:

- Liu et al.'s **LLM+P** (2023) showed GPT-4 translating natural-language descriptions into PDDL, dispatching to a classical planner (Fast Downward), then translating the plan back into natural language. On the Blocksworld and several IPC domains, LLM+P achieved near-100% solution rates where direct GPT-4 planning fell to 30-60%.
- Guan et al.'s **LLM-DM** (2023, NeurIPS) used LLMs to *learn* PDDL action models from natural-language descriptions, with humans correcting errors. The resulting models were then used by sound planners.
- The **ACPBench** benchmark (IBM, AAAI 2025) evaluates LLMs on atomic reasoning tasks over PDDL domains — applicability, progression, validation, justification, landmarks. Even frontier models scored below 70% on most tasks as of late 2025, with significant gaps on progression and landmark reasoning.

The robustness story is consistent: LLMs are remarkably good at *generating* PDDL when given examples, mediocre at *reasoning over* PDDL semantics, and bad at *long-horizon planning* without an external solver.

## HTN — Hierarchical Task Networks

HTN planning (Sacerdoti's NOAH 1975, Erol et al.'s formalization 1994, SHOP/SHOP2 by Nau et al. 1999-2003) replaces goal-directed search with **method decomposition**. Instead of "achieve state G," the planner is given an abstract task ("travel to Paris") and a library of methods that decompose it into sub-tasks with ordering constraints, terminating in primitive actions.

HTN matches how humans actually plan: top-down refinement constrained by domain expertise encoded in the method library. The trade-off is that HTN is not goal-directed in the classical sense — it cannot synthesize novel decompositions, only execute and choose among library methods. This makes it knowledge-intensive but fast.

For LLM agents, HTN maps directly onto the dominant 2024-2026 agent architecture: **plan-and-execute** with sub-agent delegation. ReAct, Plan-and-Solve, and the explosion of "manager → worker" agent frameworks (AutoGen, CrewAI, LangGraph) are HTN in modern clothing. The agent's "plan" is a method decomposition; sub-agents are method implementations. What classical HTN gets right that LLM agents often get wrong:

- **Termination**: SHOP2's methods either bottom out at primitives or fail. LLM agents loop.
- **Method preconditions**: A SHOP2 method has explicit applicability conditions. LLM agents pick sub-agents by description-similarity, with no soundness check.
- **Backtracking**: Failed decompositions cleanly backtrack. LLM agents either retry blindly or escalate.

Recent work (**LLM-HTN**, **HTN-Augmented Planning**, 2024-2025) uses LLMs to *propose* method decompositions that a classical HTN planner then validates against a library. This hybrid retains LLM commonsense flexibility while pruning unsound decompositions.

## Partial-order planning

Partial-order planning (POP — TWEAK, UCPOP, SNLP from the 80s-90s) abandons the assumption that the plan is a totally-ordered sequence. Instead, the plan is a partial order of actions plus a set of **causal links** ("action A's effect P is needed by action B's precondition P"), and the planner only commits to ordering when a **threat** appears (some other action might delete P between A and B).

POP fell out of favor in the late 90s when forward search with strong heuristics (FF, Fast Downward) outperformed it on benchmark sets. But the *idea* — least-commitment, explicit causal structure — is exactly what LLM agents need for parallel tool use. The 2024-2026 wave of parallel-tool-call frameworks (Anthropic's parallel tool use, LLMCompiler from UC Berkeley) implicitly reconstruct partial-order plans: identify independent tool calls, dispatch in parallel, sequence only where data dependencies require.

LLMCompiler (Kim et al., ICML 2024) is the cleanest instance: an LLM "planner" emits a DAG of tool calls with explicit dependencies; a runtime executor exploits the parallelism. The DAG is a partial-order plan; the dependencies are causal links. Reported speedups: 1.8-3.7× over sequential ReAct, with equivalent or better accuracy.

## Where classical planning still beats LLM planners (2024-2026)

Five regimes where pure LLM planning remains demonstrably worse than classical or hybrid approaches:

**1. Long-horizon combinatorial planning.** Valmeekam et al.'s **PlanBench** (NeurIPS 2023) and follow-ups through 2025 show LLM performance collapses on Blocksworld with >5 blocks, Logistics with >3 packages, and Mystery Blocksworld (obfuscated predicate names) regardless of model scale. GPT-4 solves ~35% of standard Blocksworld instances and ~3% of obfuscated ones; Fast Downward solves 100% of both in milliseconds. The October 2024 reasoning models (o1, o1-preview) closed the gap on standard Blocksworld to ~83% but remained below 50% on Mystery Blocksworld and still well below sound planners. The lesson: LLMs pattern-match domain-named tokens; they do not reason over the underlying action structure.

**2. Provable correctness and verification.** When a plan must be *certified* sound — robotics safety, aerospace mission planning, formal verification, surgical task planning — classical planners' soundness guarantees are non-negotiable. NASA's mission planners, autonomous vehicle behavior planners (Waymo, Apollo Auto), and surgical robot frameworks continue to use classical or hybrid planners precisely because LLM plans cannot be model-checked the way a PDDL plan + validator (VAL) can.

**3. Optimality and resource-constrained scheduling.** Job-shop scheduling, vehicle routing, factory MES, satellite scheduling — anywhere planning is also optimization under hard constraints — remains the domain of constraint solvers (OR-Tools, Gurobi) and temporal planners (Optic, POPF). LLMs cannot match optimal or even consistent good-enough solutions on these. The 2024-2025 wave of "LLMs for combinatorial optimization" papers (e.g., OPRO, EvoPrompt) shows LLMs are useful for *hyperparameter* search around solvers, not as solvers themselves.

**4. Domains with sparse training data.** Classical planning generalizes by representation. An LLM trained without seeing a domain's specific predicate names performs near-randomly. Kambhampati's group at ASU has repeatedly shown (2023-2025) that obfuscating predicate and action names — preserving the planning structure but breaking surface tokens — collapses LLM performance while leaving classical planners untouched. This is the strongest evidence that LLM "planning" is fundamentally retrieval-shaped, not search-shaped.

**5. Incremental replanning under unexpected state.** When an executed action fails or the world changes mid-plan, classical planners (RePOP, LPG-adapt, JSHOP2) can repair plans locally by reusing causal structure. LLM agents typically discard the entire plan and re-prompt from scratch, losing the work already done and often producing inconsistent recovery. The cost shows up in agent benchmarks like **AgentBench** and **SWE-bench**: rerolls dominate token spend on long trajectories.

## The Kambhampati critique

Subbarao Kambhampati's group (ASU) has been the most consistent skeptic of LLM-as-planner claims through 2023-2026. Their position, refined across "Can LLMs Really Reason and Plan?" (CACM 2024), "On the Planning Abilities of Large Language Models" (NeurIPS 2023), and follow-ups, is summarized: LLMs are excellent **idea generators** and **format translators**, terrible **search operators**. The productive role for LLMs in planning is as part of an **LLM-Modulo** framework: LLM proposes, sound verifier checks, loop until verified. The verifier is classical (VAL, SAT solver, model checker, domain-specific simulator). This framing has held up empirically across 2024-2025.

Even OpenAI's o-series reasoning models — which substantially improved on planning benchmarks — did not falsify the critique. They improved by spending more inference compute on internal search; they did not become sound. Mystery Blocksworld results show this clearly.

## Implications for LLM agent design

For agent builders in 2026, the classical planning literature offers four concrete prescriptions:

1. **Write tool schemas with explicit effects, not just preconditions.** Even informally — "after success, file F exists at path P with content matching schema S" — gives the LLM material for chain-of-thought reasoning about plan structure.
2. **For long-horizon tasks, generate a plan once and execute, don't re-plan every step.** ReAct's interleaved think-act-observe is wasteful when the task structure is knowable upfront. Plan-and-execute (with HTN-style decomposition) is cheaper and more reliable.
3. **Use sound verifiers wherever the domain admits one.** Type checkers, linters, schema validators, unit tests, formal models — all are cheap external soundness checks. The LLM-Modulo pattern (propose, verify, repair) is the dominant correct-by-construction agent architecture.
4. **For combinatorial sub-problems, call a real solver.** Don't ask the LLM to solve TSP, schedule a project, or pack a knapsack. Translate to a solver input, dispatch, translate back. LLM+P is the template.

## Open frontiers

Active research areas as of mid-2026:

- **Neuro-symbolic planning**: differentiable planning operators, learned heuristics for classical search (LeapFrog, LAMA-NN).
- **PDDL synthesis from demonstration**: learning domain models from agent traces without human labeling.
- **Verifier-guided decoding**: constraining LLM token generation to provably-valid action sequences during plan emission.
- **Probabilistic and contingent planning** with LLMs in partially-observable domains, where classical planners (POMDPs, contingent FF) remain expensive but sound.

The trajectory is toward hybrid systems. The 2026 consensus is no longer "LLMs will subsume classical planning" — it is "classical planning will subsume the soundness-critical core of LLM agents." That inverts the 2023 narrative, and matches the deliverable-agent framing where reliability is the unit of success.

## Key references

- Fikes & Nilsson, "STRIPS: A new approach to the application of theorem proving to problem solving" (1971)
- McDermott et al., PDDL specification (1998); Fox & Long, PDDL 2.1 (2003)
- Erol, Hendler & Nau, "HTN planning: Complexity and expressivity" (AAAI 1994); Nau et al., SHOP2 (JAIR 2003)
- Liu et al., "LLM+P: Empowering LLMs with Optimal Planning Proficiency" (2023)
- Guan et al., "Leveraging Pre-trained LLMs to Construct and Utilize World Models for Model-based Task Planning" (NeurIPS 2023)
- Valmeekam et al., "PlanBench: An Extensible Benchmark for Evaluating LLMs on Planning" (NeurIPS 2023); follow-ups through 2025
- Kambhampati et al., "LLMs Can't Plan, But Can Help Planning in LLM-Modulo Frameworks" (ICML 2024)
- Kim et al., "An LLM Compiler for Parallel Function Calling" (ICML 2024)
- IBM, "ACPBench: Reasoning about Action, Change, and Planning" (AAAI 2025)
