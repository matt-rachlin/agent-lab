---
doc_id: mas-survey-2026-06-17-llm-orchestration-frameworks
title: 'LLM-based Multi-Agent System Frameworks: A 2026 Architectural and Empirical Comparison'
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

## Phase 5: Synthesize

I have enough verified material. Producing the cited report.

---

# LLM-based Multi-Agent System Frameworks: A 2026 Architectural and Empirical Comparison

The LLM agent landscape consolidated through 2025 around eight serious framework families: **LangGraph**, **Microsoft AutoGen 0.4 / Agent Framework**, **AG2**, **CrewAI**, **Camel-AI**, **OpenAI Agents SDK** (formerly Swarm), **MetaGPT**, and **ChatDev**. They diverge sharply on what an "agent" is, how state moves between agents, and what they consider a deployable substrate. This report synthesizes architectural differences, 2025–2026 benchmark evidence, and production-readiness signals.

## 1. Orchestration Models — Five Distinct Paradigms

The frameworks resolve to five orchestration paradigms.

**Graph (LangGraph).** Agents, tools, and checkpoints are nodes; edges are conditional and can branch or loop. State is an explicit typed object with reducers that govern how concurrent updates merge — "critical for parallel multi-agent systems" ([QubitTool 2026](https://qubittool.com/blog/ai-agent-framework-comparison-2026)). The graph is fully introspectable, which is why LangGraph maps cleanly to enterprise audit-trail and rollback requirements ([Medium / ATNO 2026](https://medium.com/@atnoforgenai/10-ai-agent-frameworks-you-should-know-in-2026-langgraph-crewai-autogen-more-2e0be4055556)).

**Conversation (AutoGen / AG2).** A `GroupChat` of agents exchange messages, with a configurable speaker-selection policy. State is conversation history plus an optional `MemoryStream`; persistence is manual (Redis or file) ([QubitTool 2026](https://qubittool.com/blog/ai-agent-framework-comparison-2026)). Microsoft's `autogen` and the community-led `AG2` fork have diverged: in September 2024 original creators Chi Wang and Qingyun Wu left Microsoft and stood up **AG2AI**, retaining the `autogen` and `pyautogen` PyPI names and the 20k-member Discord; Microsoft re-architected v0.4 from scratch, and in October 2025 announced AutoGen and Semantic Kernel are merging into a unified **Microsoft Agent Framework**, with AutoGen itself entering maintenance mode ([dev.to / Saplin 2025](https://dev.to/maximsaplin/microsoft-autogen-has-split-in-2-wait-3-no-4-parts-2p58)).

**Role-play (CrewAI, Camel-AI).** Agents are defined by persona (role, goal, backstory); tasks have expected outputs; the framework sequences execution. CAMEL pioneered open-ended two-agent dialogue (NeurIPS 2023) but, per a 2025 evaluation, "provides no formal quality gate — either agent can produce low-quality output that propagates unchecked" ([arXiv 2603.08425](https://arxiv.org/html/2603.08425v1)). CrewAI adds hierarchical crews and a manager agent to plug that gap.

**Handoff (OpenAI Agents SDK).** Sequential transfers of control between agents, more pipeline than graph. OpenAI evolved the experimental **Swarm** project into a "production-grade Agents SDK with sandbox execution and a harness system" ([QubitTool 2026](https://qubittool.com/blog/ai-agent-framework-comparison-2026)), with first-class tracing and approval callbacks.

**SOP-as-code (MetaGPT, ChatDev).** Agents play software-company roles (PM, architect, engineer, QA) and execute a fixed Standard Operating Procedure. MetaGPT "uses carefully orchestrated SOPs to generate software" and outperforms ChatDev's chat-chain approach on a composite score of 3.9 vs 2.1 — but ChatDev raises a Quality metric from 0.1523 to 0.3953 over MetaGPT through iterative natural-language/code refinement ([arXiv 2308.00352](https://arxiv.org/html/2308.00352v6); [arXiv 2307.07924](https://arxiv.org/html/2307.07924v5)). Both couple tightly to software-engineering workflow and don't generalize.

## 2. State, HITL, and Observability

State persistence is the single sharpest production discriminator. LangGraph's **Checkpointer API** (memory, SQLite, Postgres backends) is the only framework with native time-travel and rewind/replay. CrewAI, AG2, and Strands require developer-managed persistence. Claude Agent SDK persists session+working-dir but at a session granularity, not per-step ([QubitTool 2026](https://qubittool.com/blog/ai-agent-framework-comparison-2026)).

Human-in-the-loop quality follows the same gradient: LangGraph offers a first-class `interrupt()` primitive at any node that resumes from checkpoint; OpenAI Agents SDK provides harness-level approval callbacks; CrewAI and AG2 require custom tools.

Observability splits into native vs bolted-on. **LangGraph Studio** gives visual step-through and state inspection; **OpenAI Agents SDK** ships built-in spans/traces; **Strands** uses OpenTelemetry. CrewAI and AG2 emit basic logs and rely on third-party Langfuse/LangSmith/Arize ([Alice Labs 2026](https://alicelabs.ai/en/insights/best-ai-agent-frameworks-2026)). A 2025 survey of agent-evaluation platforms notes that "most current frameworks lack built-in support for evaluating safety and policy compliance" — none fully meet enterprise deployment requirements out of the box ([arXiv 2503.16416](https://arxiv.org/html/2503.16416v2)).

## 3. MCP and A2A — Protocol Convergence

By 2026, the **Model Context Protocol** has achieved "near-universal adoption across the AI stack, with Anthropic, OpenAI, Google, and Microsoft all integrating native MCP support" ([Latenode 2025](https://latenode.com/blog/langgraph-mcp); [n1n.ai 2026](https://explore.n1n.ai/blog/mcp-tools-2026-model-context-protocol-guide-2026-05-12)). LangGraph reached MCP via the `langchain-mcp-adapters` bridge and now treats it as the default tool-calling protocol. AG2 has native MCP and A2A support in 0.12+; Claude Agent SDK has first-party MCP (Anthropic authored the protocol); CrewAI v1.14+ added A2A. In late 2025 both A2A and MCP entered Linux Foundation governance, ending single-vendor control ([meta-intelligence.tech 2025](https://www.meta-intelligence.tech/en/insight-a2a-mcp)).

Note that some primary-source comparisons claimed "LangGraph and AutoGen do not natively support either protocol" ([OpenAgents 2026](https://openagents.org/blog/posts/2026-02-23-open-source-ai-agent-frameworks-compared)) — this is wrong as of mid-2026 for LangGraph (MCP is default) and AG2 (native MCP+A2A in 0.12+), and reflects partisan framing from a competing project. Treat with caution.

## 4. Benchmarks: 2025–2026 Empirical Landscape

The six benchmarks that gate real production decisions in 2026 are GAIA, SWE-bench Verified, OSWorld, τ²-Bench, WebArena, and METR HCAST ([decodethefuture 2026](https://decodethefuture.org/en/ai-agent-benchmarks-2026/); [MarkTechPost 2026](https://www.marktechpost.com/2026/04/26/top-7-benchmarks-that-actually-matter-for-agentic-reasoning-in-large-language-models/)).

**τ-Bench / τ²-Bench (Sierra).** Three domains — airline (50 examples), retail (114), telecom (114) — measuring tool-agent-user interaction with policy adherence. The 2025 update added 75+ fixes for ambiguous instructions and impossible constraints, plus voice and knowledge subsets ([sierra-research/tau2-bench](https://github.com/sierra-research/tau2-bench)). τ-Bench is the benchmark "surfac[ing] the reliability crisis that one-shot benchmarks miss entirely" ([decodethefuture 2026](https://decodethefuture.org/en/ai-agent-benchmarks-2026/)).

**MultiAgentBench (ACL 2025).** The most relevant MAS-specific benchmark — six domains (research proposal writing, Minecraft building, DB error analysis, collaborative coding, Werewolf, resource bargaining), with milestone-based KPIs and topology comparison. Key empirical findings: **graph topology beats star/chain/tree** in the research scenario; cognitive planning lifts milestone achievement by 3%; GPT-4o-mini reached the highest average task score ([arXiv 2503.01935](https://arxiv.org/abs/2503.01935); [ACL Anthology 2025](https://aclanthology.org/2025.acl-long.421/); code at [ulab-uiuc/MARBLE](https://github.com/ulab-uiuc/MARBLE)). This is the first benchmark whose result directly validates LangGraph-style graph orchestration as architecturally preferred over chain-of-thought-style chains.

**AgentBench.** Evaluates 29 LLMs across eight environments (OS, DB, KG, gaming, embodied AI) and exposes "significant gaps between commercial and open source models" ([benchmarkingagents.com](https://benchmarkingagents.com/benchmarks-list/)).

**Framework-level performance (vendor-reported).** A 2026 head-to-head on multi-step tasks from QubitTool reports: **LangGraph 94%** accuracy, **Claude Agent SDK 92%**, **AG2 91%**, **OpenAI Agents 90%**, **Strands 89%**, **CrewAI 87%** — with cost per task ranging from CrewAI's $0.12 to AG2's $0.45 (conversation-heavy) ([QubitTool 2026](https://qubittool.com/blog/ai-agent-framework-comparison-2026)). These numbers are vendor-curated and "vary significantly with task type, model selection, and prompt quality" — treat as directional, not authoritative. The accuracy gradient does, however, align with the MultiAgentBench finding that explicit-graph orchestration outperforms looser conversation-based topologies.

A consolidating concern: top scores cluster between **74–94% on easier suites, but those numbers are inflated by 5–15 points by contamination, scaffolding, and single-run reporting** ([decodethefuture 2026](https://decodethefuture.org/en/ai-agent-benchmarks-2026/)) — directly echoing the contamination-probe amendment in this lab's own ADR-004.

## 5. Production Readiness

Two converging signals matter. First, **GitHub momentum**: "LangGraph surpassed CrewAI in GitHub stars during early 2026, driven by enterprise adoption" ([Medium / ATNO 2026](https://medium.com/@atnoforgenai/10-ai-agent-frameworks-you-should-know-in-2026-langgraph-crewai-autogen-more-2e0be4055556)). Second, **deployment patterns**: Alice Labs's 2026 ranking based on 18+ production deployments places LangGraph #1, Claude Agent SDK #2, CrewAI #3, AutoGen/AG2 #4, Semantic Kernel #5, LlamaIndex #6, Pydantic AI #7 ([Alice Labs 2026](https://alicelabs.ai/en/insights/best-ai-agent-frameworks-2026)). The Alice Labs authors emphasize that "framework choice is necessary but insufficient" — production success requires observability tooling, evaluation harnesses for regression, guardrails, and deployment surfaces with streaming/sessions/idempotency layered on top.

MetaGPT and ChatDev remain academic-grade for general use — neither paper or repo demonstrates production telemetry, HITL, or deployment patterns matching the top tier. Camel-AI similarly is research-leading on emergent-society work but cited as having no quality gate ([arXiv 2603.08425](https://arxiv.org/html/2603.08425v1)).

## 6. Use-Case Fit Matrix

Triangulating across the sources, the consensus winners by use case in mid-2026:

| Use case | Best framework | Why |
|---|---|---|
| Complex stateful workflows, audit/rollback | **LangGraph** | Graph + checkpointer + LangGraph Studio |
| Anthropic-native production agents | **Claude Agent SDK** | First-party MCP, session sandbox, hooks/skills/subagents |
| Rapid multi-agent prototyping | **CrewAI** | Declarative role/goal/backstory; lowest engineer-overhead |
| Research conversation, code-collab | **AG2** | Free-form GroupChat, native MCP+A2A 0.12+ |
| AWS-native + huge tool catalogs | **Strands** | OTEL + semantic tool search over 6k+ entries |
| Sequential support / voice agents | **OpenAI Agents SDK** | Handoff model, built-in tracing |
| Enterprise/.NET, Azure stacks | **Semantic Kernel** | C#/Python/Java parity + App Insights |
| Data-grounded RAG agents | **LlamaIndex** | First-class retrieval/index/query engines |
| Software-company role-play (research only) | **MetaGPT / ChatDev** | SOP coordination; coupled to SWE workflows |
| Two-agent emergent dialogue (research) | **Camel-AI** | Open-ended; no quality gate — not production-ready |

## 7. What this implies for `~/lab/`

Three takeaways relevant to the lab's deployable-local-agent mission:

1. **MultiAgentBench's graph-topology result** ([arXiv 2503.01935](https://arxiv.org/abs/2503.01935)) is the strongest empirical anchor for prioritizing LangGraph-style orchestration in `lab.platform.composition`. Star/chain/tree are beaten *empirically*, not just on aesthetic grounds.
2. **τ²-Bench** ([sierra-research/tau2-bench](https://github.com/sierra-research/tau2-bench)) is the closest match to the lab's "deployable local agent" target; reporting `avg@8`/`avg@16` aligns with ADR-004's N≥8 seeds discipline almost exactly.
3. The contamination caveat — "5–15 point inflation" — is precisely what the 2026-06-17 contamination-probe amendment guards against. External evidence supports keeping that gate strict.

## Sources

- [QubitTool — 2026 AI Agent Framework Showdown](https://qubittool.com/blog/ai-agent-framework-comparison-2026)
- [Medium / ATNO — 10 AI Agent Frameworks 2026](https://medium.com/@atnoforgenai/10-ai-agent-frameworks-you-should-know-in-2026-langgraph-crewai-autogen-more-2e0be4055556)
- [Pooya Blog — LangGraph vs CrewAI vs AutoGen 2026](https://pooya.blog/blog/ai-agents-frameworks-local-llm-2026/)
- [Alice Labs — Best AI Agent Frameworks 2026](https://alicelabs.ai/en/insights/best-ai-agent-frameworks-2026)
- [OpenAgents — CrewAI vs LangGraph vs AutoGen 2026](https://openagents.org/blog/posts/2026-02-23-open-source-ai-agent-frameworks-compared)
- [Pe Collective — Framework Comparison 2026](https://pecollective.com/blog/ai-agent-frameworks-compared/)
- [arXiv 2503.01935 — MultiAgentBench](https://arxiv.org/abs/2503.01935) ([ACL 2025 long paper](https://aclanthology.org/2025.acl-long.421/), [code: MARBLE](https://github.com/ulab-uiuc/MARBLE))
- [arXiv 2503.16416 — Survey on Evaluation of LLM-based Agents](https://arxiv.org/html/2503.16416v2)
- [arXiv 2308.00352 — MetaGPT (ICLR 2024)](https://arxiv.org/html/2308.00352v6)
- [arXiv 2307.07924 — ChatDev](https://arxiv.org/html/2307.07924v5)
- [decodethefuture — AI Agent Benchmarks 2026](https://decodethefuture.org/en/ai-agent-benchmarks-2026/)
- [MarkTechPost — Top 7 Benchmarks for Agentic Reasoning 2026](https://www.marktechpost.com/2026/04/26/top-7-benchmarks-that-actually-matter-for-agentic-reasoning-in-large-language-models/)
- [Benchmarking Agents Leaderboard 2026](https://benchmarkingagents.com/benchmarks-list/)
- [sierra-research/tau2-bench](https://github.com/sierra-research/tau2-bench)
- [Latenode — LangGraph MCP Integration Guide 2025](https://latenode.com/blog/langgraph-mcp)
- [n1n.ai — MCP Tools 2026 Guide](https://explore.n1n.ai/blog/mcp-tools-2026-model-context-protocol-guide-2026-05-12)
- [dev.to / Saplin — Microsoft Autogen Has Split](https://dev.to/maximsaplin/microsoft-autogen-has-split-in-2-wait-3-no-4-parts-2p58)
- [Meta Intelligence — A2A and MCP Protocol Integration](https://www.meta-intelligence.tech/en/insight-a2a-mcp)
