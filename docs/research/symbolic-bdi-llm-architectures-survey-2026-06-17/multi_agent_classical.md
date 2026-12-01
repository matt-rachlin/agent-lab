---
doc_id: symbolic-bdi-llm-architectures-survey-2026-06-17-multi-agent-classical
title: 'Classical Multi-Agent System Architectures: Foundations and Modern Relevance'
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

# Classical Multi-Agent System Architectures: Foundations and Modern Relevance

## Introduction

Multi-agent systems (MAS) research has a rich classical heritage spanning four decades, predating the current LLM-agent era by enough time that the field developed mature theoretical frameworks for the hardest problems: how autonomous agents discover each other, divide labor, share partial results, resolve resource contention, and reach collective decisions without a central controller. As 2024-2026 has seen an explosion of LLM-based multi-agent systems (AutoGen, CrewAI, LangGraph, Claude Sub-Agents), the classical architectures have re-entered relevance as architectural patterns whose decades of refinement offer rigorous answers to coordination problems the LLM community is rediscovering.

## Contract Net Protocol (CNP)

Reid Smith's Contract Net Protocol, introduced in his 1980 IEEE TC paper "The Contract Net Protocol: High-Level Communication and Control in a Distributed Problem Solver," is arguably the most influential classical coordination mechanism. The protocol formalizes task allocation through a market-like bidding process with four canonical message types: **task announcement** (manager broadcasts a task with eligibility specs and bid requirements), **bid** (contractors respond with capability claims and resource estimates), **award** (manager selects winning bid), and **report** (contractor returns results).

The protocol's power lies in three properties. First, it requires no global controller — any agent can be a manager for one task and a contractor for another, with role assignment fluid and per-task. Second, it cleanly handles capability heterogeneity: bids carry self-assessment information, letting agents that know themselves best self-select. Third, it gracefully degrades: announcements that receive no bids simply fail, and the manager can retry, decompose, or abandon.

CNP was standardized as a FIPA Interaction Protocol (FIPA-CONTRACT-NET, SC00029H) and became the workhorse of industrial agent systems for manufacturing scheduling, supply chain coordination, and distributed sensor networks. Variants include iterated CNP (multi-round bidding), recursive CNP (contractors becoming managers for sub-tasks), and confirmation-based CNP for unreliable networks.

**2024-2026 relevance**: CNP has resurfaced in LLM-agent frameworks under different names. The "orchestrator-worker" pattern in Claude Code's sub-agent system, AutoGen's GroupChatManager, and the dispatcher patterns in CrewAI are all recognizable as variants of CNP where the bidding step is replaced by LLM-mediated selection over agent descriptions. Recent papers (e.g., "Agentic Workflows" surveys from 2025) explicitly invoke CNP as the formal predecessor. The relevant insight the LLM community is rediscovering: when announcement-to-bid information is rich (capabilities, costs, current load), allocation quality dominates over orchestrator intelligence. The classical CNP literature on bid evaluation functions, deadlock avoidance via timeout semantics, and announcement focusing (broadcast vs. focused vs. directed) translates almost verbatim to LLM-agent dispatch design.

## Blackboard Systems and Hearsay-II

The Hearsay-II speech-understanding system (Erman, Hayes-Roth, Lesser, Reddy, 1980, ACM Computing Surveys) introduced the blackboard architecture: a shared structured memory partitioned into abstraction levels, surrounded by independent **knowledge sources** (KS) that monitor the blackboard, recognize when their preconditions are satisfied, and contribute hypotheses. Coordination is implicit — there is no message-passing among KSes; all communication flows through the blackboard.

Hearsay-II's blackboard had levels from raw acoustic signal up through phrase hypotheses, with KSes specialized to each level (phoneme recognition, word matching, syntactic parsing, semantic interpretation). A scheduler (the "focus of attention" mechanism) selected which triggered KS to execute next, balancing data-driven (bottom-up evidence) and goal-driven (top-down expectation) reasoning.

The blackboard model's key contribution was **opportunistic problem solving**: no fixed pipeline, no predetermined control flow. Whichever KS could make the most credible contribution given current blackboard state ran next. This made it well-suited to ill-structured problems where the path to solution is itself part of the problem.

Subsequent systems (HASP/SIAP for sonar interpretation, BB1 as a general framework, GBB as a commercial product) extended the model with multiple blackboards, hierarchical control blackboards (where the control problem itself was solved opportunistically), and real-time variants.

**2024-2026 relevance**: The blackboard has become the dominant pattern for LLM-agent shared memory. The "shared scratchpad" in CrewAI, the message history in AutoGen group chats, vector stores accessed by multiple agents in LangGraph, and explicit "workspace" abstractions in research systems like Microsoft's Magentic-One (2024) are all blackboard variants. The 2025 literature on "swarm" patterns increasingly cites Hearsay-II for the principle that loose coupling through shared state is more robust than tight RPC-style coupling. The classical insight worth recovering: blackboards work when (a) the shared state has clear abstraction levels, (b) KS preconditions are precise enough to avoid constant re-triggering, and (c) the control regime explicitly arbitrates between competing contributions. Modern systems often skip (c), producing the well-known "echo chamber" pathology where agents amplify each other's outputs.

## Market-Based Coordination

Market-based MAS generalize CNP into full economic mechanisms: agents have utility functions, resources have prices, and allocation emerges from auctions or exchanges. The seminal work is Wellman's Walras algorithm (1993) and the broader research program on computational mechanism design that took shape through the late 1990s and 2000s.

Key mechanism families include **single-item auctions** (English, Dutch, sealed-bid, Vickrey), **combinatorial auctions** for bundled goods (essential when items have complementarity — Sandholm's CABOB and Cramton's spectrum auction work are foundational), and **continuous double auctions** for ongoing resource markets. The Trading Agent Competition (TAC, 2000-2015) drove empirical progress on bidding strategies and market design.

Market mechanisms have desirable properties: **incentive compatibility** (Vickrey-Clarke-Groves mechanisms make truth-telling dominant), **individual rationality** (agents only participate if better off), **budget balance**, and **Pareto efficiency** under suitable conditions. They naturally handle scale because price signals aggregate information efficiently, and they accommodate self-interested agents — important when agents are operated by different principals.

Applications spanned grid computing (Spawn, Popcorn), bandwidth allocation, electricity markets (PowerMatcher), and supply chain scheduling.

**2024-2026 relevance**: Market mechanisms have re-entered relevance in two ways. First, **inference-compute markets** — recent work on LLM router systems and the OpenAI/Anthropic/Google API marketplaces effectively implement bidding for inference capacity. Second, **token-economy multi-agent systems**: papers in 2024-2025 (e.g., Anthropic's research on multi-agent reward design, work from Stanford CRFM) explore auction-based credit assignment when multiple LLM agents collaborate, building directly on classical VCG mechanism design. The unsolved-in-classical-MAS problem that re-emerges with LLMs: utility functions are now defined over natural-language goals, making bid valuation itself a hard sub-problem.

## FIPA and Agent Platforms (JADE)

The Foundation for Intelligent Physical Agents (FIPA), established 1996 and folded into IEEE in 2005, produced the most comprehensive standardization effort in MAS history: ACL (Agent Communication Language) based on speech-act theory, with performatives like `inform`, `request`, `query-if`, `propose`, `accept-proposal`; standard interaction protocols (Contract Net, Request, Subscribe, Iterated Contract Net); content languages (SL, KIF); and the Agent Management Reference Model specifying directory facilitators, agent management systems, and message transport.

JADE (Java Agent DEvelopment Framework), developed by Telecom Italia Lab from 1998, became the dominant FIPA-compliant platform. It provided container-based agent runtime, white-pages (AMS) and yellow-pages (DF) services, behavior-based programming (one-shot, cyclic, parallel, FSM behaviors), and full FIPA protocol implementations. JADE was used in production for telecom service composition, supply chain management, and as the runtime for the ASCENS and ACOSO EU projects.

The FIPA stack's lasting contribution was treating agent communication as a first-class engineering concern with formal semantics. ACL performatives carry **mentalistic** preconditions and postconditions (e.g., `inform(p)` requires the sender to believe p and not believe the recipient already believes p), giving a rigorous basis for compliance testing.

**2024-2026 relevance**: The mainstream LLM-agent frameworks have, somewhat embarrassingly, largely re-invented FIPA without the formalism. Anthropic's Model Context Protocol (MCP, 2024), Google's Agent2Agent (A2A) protocol (2025), and IBM/Linux Foundation's recent agent communication efforts revisit problems FIPA-ACL solved: standard message envelopes, capability discovery (cf. FIPA DF), protocol negotiation. The classical literature on ACL semantics, conformance testing, and ontology integration (FIPA had OWL-S-style service ontologies before OWL-S) is increasingly cited in 2025 surveys on agent interoperability. JADE itself, while no longer actively developed, is referenced as the reference architecture multiple LLM frameworks aspire toward. The hard lesson FIPA paid in advance: standardization without semantic precision produces fragmented dialects, exactly what's emerging across MCP/A2A/proprietary frameworks now.

## Distributed Constraint Optimization Problems (DCOP)

DCOP formalizes multi-agent coordination as distributed optimization: a set of variables held by agents, a set of constraints (often binary), and the goal of finding an assignment that minimizes total cost (or maximizes utility) — with the catch that no agent sees the global constraint graph. The DCOP framework crystallized in the early 2000s (Modi, Tambe, Yokoo, Pearce, Hirayama), unifying earlier distributed constraint satisfaction work.

Key algorithms include **ADOPT** (Asynchronous Distributed OPTimization, Modi et al. 2003) — the first complete asynchronous algorithm with polynomial space; **DPOP** (Distributed Pseudotree Optimization, Petcu and Faltings 2005) — exploits a pseudotree arrangement of the constraint graph for efficient utility propagation; **MGM** (Maximum Gain Messages) and **DSA** (Distributed Stochastic Algorithm) — incomplete but scalable local search; and **Max-Sum** — a belief-propagation variant that handles n-ary constraints, used heavily in distributed sensor coordination.

DCOP has rigorous properties: ADOPT and DPOP find provably optimal solutions; complexity classes are well-characterized (DCOP is NP-hard in general, tractable for specific topologies); and the framework cleanly separates the optimization problem from the communication protocol.

Applications include distributed meeting scheduling, sensor networks (target tracking, signal coverage), smart grid load balancing, traffic light coordination, and disaster response resource allocation.

**2024-2026 relevance**: DCOP has entered relevance for **multi-agent LLM resource allocation** under constraints. When multiple LLM agents share GPU memory, API rate limits, or human attention, the allocation problem is structurally a DCOP. 2024-2025 work on agentic workflow scheduling (e.g., Berkeley's work on agent compute markets, recent OSDI/SOSP papers on LLM inference scheduling) reaches for DCOP formulations. A subtler thread: in **constitutional multi-agent systems** where each agent has local preferences/constraints and they must agree on joint action (a common setup in safety-research multi-agent setups), DCOP's complete algorithms provide a rigorous benchmark against which LLM-mediated negotiation can be compared. The classical insight at risk of being lost: incomplete local-search DCOP methods (DSA, MGM) have well-characterized convergence and quality bounds that LLM-agent negotiation almost never matches but should be evaluated against.

## Synthesis: What the Classical Architectures Offer the Modern Stack

Four threads connect 2024-2026 LLM-agent practice back to classical MAS:

1. **Coordination patterns recur.** Orchestrator-worker is CNP; shared scratchpad is blackboard; agent-to-agent protocols are FIPA-ACL; resource arbitration is DCOP or market mechanism. The patterns are stable because they correspond to fundamental coordination structures.

2. **The classical literature solved problems still open in the modern stack.** Bid evaluation, blackboard control regimes, ACL semantics, DCOP completeness — these are mature topics in classical MAS and active confusion in 2025 LLM-agent practice.

3. **The 2024-2026 trend is toward formalization.** MCP, A2A, the IBM/Linux Foundation work, and the emerging "agent interoperability" research all push toward FIPA-style standards. The trajectory is clear: the field is reinventing what's already in the textbook.

4. **The new contribution is the natural-language layer.** What LLM-agents bring that classical MAS lacked: ad-hoc capability descriptions, flexible task decomposition, robust failure handling through reasoning. The strongest 2024-2026 systems combine classical coordination structure (CNP-style allocation, blackboard-style shared state) with LLM-mediated message content. The weakest are pure ad-hoc message-passing systems that paid no attention to forty years of accumulated wisdom on why naive multi-agent designs fail.

For the lab's deployable-local-agent focus, the practical takeaway is that the coordination layer should borrow heavily from classical MAS: CNP for task allocation among sub-agents, blackboard-style shared state with explicit abstraction levels and control arbitration, and DCOP formulations for resource contention against the GPU lease, MLflow concurrency, and token budgets. The LLM layer should sit *inside* a classical coordination skeleton, not replace it.
