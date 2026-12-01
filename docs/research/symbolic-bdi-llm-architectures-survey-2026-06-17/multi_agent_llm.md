---
doc_id: symbolic-bdi-llm-architectures-survey-2026-06-17-multi-agent-llm
title: 'LLM-Based Multi-Agent System Architectures: A Comparative Survey (2024–2026)'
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

# LLM-Based Multi-Agent System Architectures: A Comparative Survey (2024–2026)

## Introduction

Multi-agent systems (MAS) built atop large language models have evolved from academic curiosities into production infrastructure over the 2024–2026 window. The core premise — that orchestrating multiple specialized LLM "agents" can outperform a single monolithic model — has driven a proliferation of frameworks with markedly different philosophies. This survey compares the dominant architectures across orchestration topology, communication model, state management, and deployment characteristics.

## The Architectural Spectrum

Multi-agent frameworks cluster along three axes:

1. **Topology**: flat (peer-to-peer conversation) vs. hierarchical (supervisor/worker) vs. graph (explicit DAG/cyclic flows)
2. **Coordination primitive**: conversation/messages, role-based handoffs, state mutation, or shared blackboards
3. **Determinism**: emergent (LLM decides next speaker) vs. prescribed (developer codes the flow)

Frameworks earlier in the cycle (AutoGen, CAMEL) leaned emergent and conversational. Later entrants (LangGraph, OpenAI Agents SDK) lean prescribed and graph-structured, reflecting hard lessons about debuggability and reliability in production.

## AutoGen (Microsoft)

AutoGen pioneered the **conversation-as-coordination** model. Agents are participants in a group chat; an orchestrator selects the next speaker via either round-robin, a manual selector function, or an LLM-driven `GroupChatManager`. The 0.4 rewrite (late 2024) replaced the original synchronous chat loop with an actor-model runtime (`autogen-core`), where agents communicate via typed messages over an event bus, optionally distributed across processes.

Key properties:
- **Async event-driven core** with pluggable runtimes (single-threaded, distributed)
- **AssistantAgent + UserProxyAgent** as foundational primitives; UserProxy executes tools/code
- **Selector group chat** uses an LLM to pick the next speaker based on conversation history — powerful but a notorious source of nondeterminism
- **AutoGen Studio** (low-code visual builder) and **AutoGen Bench** ship alongside

The 0.4 redesign was a direct response to production complaints about the 0.2 chat loop being opaque and difficult to observe. Splitting `autogen-core` (runtime), `autogen-agentchat` (high-level patterns), and `autogen-ext` (integrations) lets teams adopt only the layer they need.

## CrewAI

CrewAI took a different tack: **role-based teams with prescribed processes**. Each agent has a role, goal, and backstory; "tasks" are explicit work units assigned to agents; a "Crew" runs the tasks under one of two processes — `sequential` (linear pipeline) or `hierarchical` (a manager agent delegates and reviews).

Distinguishing characteristics:
- **No framework dependency on LangChain** as of mid-2024 — CrewAI rebuilt its own primitives for performance and licensing independence
- **Flows** (added 2024) provide an event-driven layer beneath Crews — explicit state machines with `@start`, `@listen`, `@router` decorators, conditional branching, and persistence
- **Tasks are first-class artifacts** with structured outputs (Pydantic models), context passing, and per-task tools
- Strong **enterprise positioning** with CrewAI Enterprise (managed control plane, observability, traces)

CrewAI's bet is that role metaphors map cleanly onto how product teams already think. The Flow primitive added in 2024 acknowledged that pure role-based dispatch wasn't enough for complex workflows requiring branching logic.

## LangGraph (LangChain)

LangGraph reframes multi-agent systems as **stateful graphs**. Nodes are functions (often agent invocations); edges are transitions; a typed shared `State` object (typically a TypedDict with reducers) is the coordination substrate. Cycles are first-class, enabling ReAct-style loops, retry logic, and human-in-the-loop interrupts.

Defining features:
- **Explicit graph compilation** — the topology is code, not an emergent LLM decision
- **Checkpointing** via pluggable backends (in-memory, SQLite, Postgres) — state persists between invocations, enabling pause/resume, time-travel debugging, and durable workflows
- **`interrupt()` / `Command`** primitives for synchronous human approval and dynamic edge routing
- **Subgraphs** for nested composition; **supervisor**, **swarm**, and **hierarchical team** patterns are documented as recipes rather than baked-in abstractions
- **LangGraph Platform** provides managed deployment, scheduling, and a Studio UI for trace inspection

LangGraph has become the dominant choice for production agents requiring durable state and auditability, partly because the explicit graph makes failures locatable in a way emergent group chats cannot.

## CAMEL-AI

CAMEL was the earliest public framework (2023) to formalize the **role-playing** pattern: two agents (`AI User` and `AI Assistant`) negotiate a task through structured dialogue, with an "inception prompt" priming each role. The framework grew into a broader research platform with `Workforce` (multi-agent collaboration with a coordinator + task planner), `OWL` (an agent framework that briefly topped the GAIA benchmark in early 2025), and a heavy emphasis on **data generation for fine-tuning** (CAMEL conversations have seeded several open instruction datasets).

CAMEL's research orientation shows: it ships more experimental topologies (Embodied Agent, Critic-in-the-Loop, Babyagi-style task decomposition) than production-hardened patterns. It's the framework most useful when the goal is to study multi-agent dynamics rather than ship.

## OpenAI Swarm → Agents SDK

OpenAI released **Swarm** in October 2024 as an "educational" framework demonstrating two primitives: **agents** (instructions + tools) and **handoffs** (one agent transferring control to another by returning an `Agent` from a tool call). Handoffs are the entire coordination mechanism — no supervisor, no graph, no shared state object beyond conversation history.

In March 2025, OpenAI deprecated Swarm in favor of the **Agents SDK**, a production-grade rewrite preserving the handoff metaphor while adding:
- **Guardrails** (input/output validators that can short-circuit execution)
- **Tracing** (built-in OpenAI dashboard integration, with OpenTelemetry export)
- **Sessions** (durable conversation state)
- **Voice agents** and **realtime API** support
- **Model-agnostic operation** via LiteLLM, despite OpenAI branding

The Agents SDK is the cleanest expression of the **handoff-as-control-flow** philosophy. It deliberately rejects graph-based explicitness in favor of letting each agent's tool list (including handoff tools) define the topology dynamically.

## MetaGPT

MetaGPT encodes a **simulated software company** — Product Manager, Architect, Project Manager, Engineer, QA — with standardized operating procedures (SOPs) governing artifact handoffs (PRD → design doc → API spec → code → tests). The 2023 paper introduced "encoded SOPs" as a way to constrain LLM hallucination through process discipline.

The framework's 2024–2026 evolution added:
- **Data Interpreter** mode for analytical/scientific workflows
- **MGX** (a hosted multi-agent IDE)
- **AFLOW** (automated agent workflow optimization via MCTS search over workflow graphs)

MetaGPT's specialization to software engineering limits its general applicability but produces the most coherent end-to-end demos in that vertical.

## ChatDev

ChatDev is the closest cousin to MetaGPT — a simulated software company driven by **structured chains of chats** between role-playing agents. Its contribution was the **Chat Chain** abstraction: phases (design, coding, testing, documentation) each consist of a chat between two specific roles with a defined termination condition. Less production-oriented than MetaGPT but influential as a research artifact, particularly for the **Communicative Agents for Software Development** paper.

## Supervisor and Hierarchical Patterns

Across frameworks, several orchestration patterns have crystallized as reusable architectures:

**Supervisor pattern**: a single "router" agent receives every message, decides which worker agent should handle it, and returns control to itself after each step. The supervisor's tool list is essentially `[handoff_to_agent_A, handoff_to_agent_B, ...]`. Implemented natively by LangGraph (`create_supervisor`), achievable in Agents SDK via handoffs that bounce back, and the default `hierarchical` process in CrewAI.

**Hierarchical teams**: supervisors of supervisors. A top-level router dispatches to team-level supervisors, each managing their own workers. LangGraph documents this as a recipe; it appears organically in MetaGPT (Architect supervises Engineer team) and CrewAI Flows (a Flow can spawn sub-Crews).

**Swarm / handoff mesh**: no fixed supervisor — any agent can hand off to any other. Topology emerges from each agent's available handoffs. OpenAI Agents SDK and LangGraph's `langgraph-swarm` package both expose this; CrewAI does not natively support it.

**Blackboard / shared workspace**: agents read and write a shared state object rather than message each other directly. LangGraph's State is the cleanest example. AutoGen and CrewAI both bolt this on via shared memory/context but it's not the primary primitive.

**Pipeline / sequential**: deterministic ordering, no LLM-driven routing. CrewAI's sequential process and LangGraph's linear chains.

## Comparative Summary

| Framework | Primary primitive | Topology | State model | Production posture |
|---|---|---|---|---|
| AutoGen 0.4+ | Async messages between agents | Flat group chat or custom | Conversation history + actor state | Distributed runtime, OTel tracing |
| CrewAI | Roles + Tasks + Processes | Sequential, hierarchical, or Flow-graph | Task outputs + Flow state | Enterprise control plane |
| LangGraph | Nodes + edges + State | Arbitrary graph (cycles allowed) | Typed state with checkpointing | LangGraph Platform, durable execution |
| CAMEL | Role-play dialogue | Two-agent or Workforce coordinator | Conversation | Research-oriented |
| OpenAI Agents SDK | Agents + Handoffs + Guardrails | Emergent from handoff tools | Sessions | Built-in tracing, voice/realtime |
| MetaGPT | SOP-encoded roles | Fixed software-company hierarchy | Standardized artifacts | Vertical product (MGX) |
| ChatDev | Chat Chain between roles | Phase pipeline with two-role chats | Chat history | Research artifact |

## Convergent Trends 2024–2026

Several patterns have emerged across frameworks regardless of original philosophy:

1. **Durable state is now table stakes.** AutoGen 0.4 added persistent runtime state; CrewAI added Flows with state; LangGraph centered on checkpointing from the start; Agents SDK added Sessions. The "in-memory chat loop" model proved untenable for any workflow longer than a few minutes.

2. **Observability has standardized on OpenTelemetry.** Custom tracing schemas (LangSmith, AutoGen logs, CrewAI telemetry) increasingly expose OTel exporters so traces land in Datadog, Honeycomb, or Phoenix without framework lock-in.

3. **Human-in-the-loop is a first-class primitive**, not a hack. LangGraph's `interrupt()`, CrewAI's `human_input=True` tasks, Agents SDK guardrails, and AutoGen's `UserProxyAgent` all converged on synchronous approval gates with durable resume.

4. **Graphs are eating conversations.** The emergent-conversation model that defined early AutoGen and CAMEL has lost ground to explicit graphs (LangGraph) or explicit handoffs (Agents SDK). Production teams want failures localized to a node, not buried in a 40-message group chat.

5. **Guardrails moved from prompt-engineering to runtime validation.** Agents SDK guardrails, NeMo Guardrails integration, and CrewAI's `guardrail` parameter on tasks all reflect this — output validation runs as code, not as another LLM call.

6. **Model-agnostic by default.** Every major framework now ships LiteLLM or equivalent integration. Provider-locked frameworks (early Swarm, early Agents SDK) have explicitly opened up.

## Open Questions and Tensions

The field has not converged on:

- **How much determinism is right?** Agents SDK and CrewAI sequential lean prescribed; AutoGen group chat and CAMEL Workforce lean emergent. The honest answer is task-dependent, but no framework offers a clean migration path between modes.
- **Where does state live?** State-in-graph (LangGraph) vs. state-in-conversation (Agents SDK) vs. state-in-tasks (CrewAI) produce different debugging experiences and different failure modes under concurrency.
- **What's the right abstraction for tool ecosystems?** MCP (Model Context Protocol) adoption is broad — AutoGen, LangGraph, Agents SDK, and CrewAI all integrate — but tool composition across agents (which tools does which agent see?) remains framework-specific.
- **Cost and latency accounting.** Multi-agent systems are 3–10x more expensive than single-agent baselines on most tasks. Frameworks largely punt this to the user; no consensus has emerged on when multi-agent is actually justified.

## Conclusion

The 2024–2026 window has resolved one philosophical question — explicit graphs and handoffs beat emergent group chats for production reliability — while leaving open the deeper questions of when multi-agent topologies actually justify their cost and complexity. The frameworks now sort cleanly: LangGraph for stateful, auditable workflows; Agents SDK for handoff-driven agent meshes with OpenAI-tier tracing; CrewAI for role-modeled team workflows; AutoGen for distributed actor-style agent systems; CAMEL and MetaGPT for research and vertical-specific deployments. The winning architectures are those that made failure modes addressable — durable state, explicit topology, runtime guardrails — rather than those that promised the most autonomous agent behavior.
