---
doc_id: mas-survey-2026-06-17-communication-patterns
title: 'Agent Communication Patterns in LLM Multi-Agent Systems (2024-2026)'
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

# Agent Communication Patterns in LLM Multi-Agent Systems (2024-2026)

## Overview

The explosion of LLM-based multi-agent systems (MAS) between 2024 and 2026 forced a rapid maturation of agent communication infrastructure. Where early frameworks like AutoGen (2023) and CAMEL relied on ad-hoc string passing in conversation buffers, the field has converged on more structured patterns drawn from three sources: classical MAS literature (FIPA ACL, KQML, blackboard architectures), modern service-mesh thinking (pub/sub, schemas, contracts), and new LLM-native protocols (MCP, A2A). This survey covers the dominant patterns, their tradeoffs, and where the standards landscape is converging.

## Direct Messaging (Point-to-Point)

The default in most LLM MAS frameworks remains direct messaging: one agent addresses another by name or role, the receiver processes the message and emits a reply. AutoGen's `ConversableAgent.send()`, CrewAI's task handoffs, and LangGraph's edge-based state passing all instantiate this pattern.

The 2024-2025 refinement was moving from "message is a string in a chat log" to "message is a typed payload with metadata." AutoGen 0.4 (late 2024) restructured around a `core` runtime with explicit `TopicId`/`AgentId` addressing and serializable message types. LangGraph adopted typed state schemas (Pydantic / TypedDict) where each node receives and returns a structured update rather than free-form text.

The main failure mode of direct messaging at scale is the N² conversational complexity: as the agent count grows, the orchestrator (or "manager" agent) becomes a coordination bottleneck and a context-window choke point. This drove much of the move toward indirect patterns below.

## Blackboard Architectures

The blackboard pattern - agents read from and write to a shared workspace rather than addressing each other - reappeared prominently in 2024-2025. The model fits LLM agents well because:

- Agents are stateless w.r.t. each other; state lives in the shared store.
- New agents can join without renegotiating point-to-point connections.
- The blackboard becomes a natural audit log and context source.

Notable instances:

- **MetaGPT** (Hong et al., refined through 2024) uses a shared message pool with subscription filters - each role reads only the artifacts relevant to it (PRDs for the architect, designs for the engineer). This is blackboard with publish-subscribe semantics layered on.
- **ChatDev** uses a shared codebase + chat log as the blackboard.
- **AutoGen GroupChat** is effectively a blackboard with a turn-selection policy.
- **LangGraph's state object** is a typed blackboard; nodes read/write reducer-merged channels.

The 2025 critique of blackboards in LLM MAS, surfaced in papers like "Agents Are All You Need? Lessons from Multi-Agent Failures" (various groups, NeurIPS/ICLR 2025 workshops), is context bloat: every agent pulls the full blackboard into its context window, costing tokens and degrading attention. Counter-patterns include filtered views, RAG-over-blackboard (the agent queries the blackboard semantically rather than reading it whole), and explicit "summarize and rotate" lifecycle for blackboard entries.

## Publish-Subscribe and Event-Driven Patterns

Pub/sub decouples producers from consumers via topics. In LLM MAS this is increasingly the substrate for "society of agents" architectures where the set of participants is dynamic.

AutoGen 0.4's core runtime is built around topic-based pub/sub with the explicit goal of supporting distributed, async, fault-tolerant agent populations - a major departure from 0.2's synchronous chat loop. The model maps cleanly onto Kafka, NATS, or Redis Streams as the transport, and several production deployments through 2025 placed Kafka under their agent fleet for durability and replay.

Microsoft's Semantic Kernel "Process Framework" (2025) and the Agent Framework that consolidated SK + AutoGen (announced late 2025) both lean on event-driven orchestration as the scaling story. The lab's own `code/packages/lab-platform/` composition module reflects this thinking.

The tradeoff: pub/sub gains decoupling but loses the implicit "who is talking to whom" context that direct messaging provides. Observability tooling (LangSmith, Langfuse, OpenTelemetry GenAI semantic conventions ratified in 2025) had to catch up to reconstruct conversation traces from pub/sub event streams.

## Structured Protocols: FIPA ACL and KQML Revivals

FIPA ACL (Foundation for Intelligent Physical Agents Agent Communication Language) and KQML (Knowledge Query and Manipulation Language) are 1990s-era standards that define **performatives** - typed speech acts like `inform`, `request`, `propose`, `accept-proposal`, `refuse`, `query-if`, `subscribe`. Each message carries a performative + content + ontology + conversation-id.

The 2024-2025 revival is real but partial. Several papers (e.g., work from groups at Università di Bologna and TU Delft, ICAART 2025, AAMAS 2025) proposed LLM-MAS protocols that adopt FIPA performatives as a structured envelope around LLM-generated content. The argument: performatives give a small, well-understood typology of intent that's easier for both LLMs and humans to reason about than free-form text, and they enable formal interaction protocols (Contract Net, English auction, request-reply with negotiation) that have decades of literature behind them.

The reality check: pure FIPA ACL adoption has been limited because (1) the ontology requirement is heavy for general-purpose agents, (2) LLMs already do speech-act selection implicitly, and (3) the new protocols (MCP, A2A - see below) carved out the design space before FIPA could re-emerge as a standard. What survived is the *idea* of typed performatives, often re-encoded as enum fields in JSON message schemas.

KQML's `tell`/`ask`/`achieve`/`subscribe` semantics show up similarly - more as conceptual ancestor than implementation target. Papers framing LLM agents as "speech-act-typed" continue, but the implementations use modern serialization.

## Message Schemas

The unambiguous winner of 2024-2026 is **schema-validated structured messages**. The pattern:

```
{
  "sender": "agent_id",
  "recipient": "agent_id | topic",
  "conversation_id": "uuid",
  "performative": "request | inform | propose | ...",
  "content_type": "application/json",
  "content": { ...domain-specific schema... },
  "in_reply_to": "message_id | null",
  "trace_id": "otel_trace_id"
}
```

Variations of this envelope appear in AutoGen 0.4, LangGraph's checkpointer messages, OpenAI's Assistants/Responses message format, Anthropic's tool-use message blocks, and the A2A protocol. Pydantic / JSON Schema / Protobuf are the validation layers; the field has effectively standardized on JSON-as-wire-format with typed schemas at both ends.

Two important refinements landed in 2025:

1. **Content blocks, not flat strings.** Anthropic's content-block model (text / tool_use / tool_result / thinking / image), adopted in spirit by OpenAI's Responses API, treats a message as a list of typed parts rather than a single string. This generalizes cleanly to multi-modal and tool-augmented agents.

2. **Provenance + signing.** As multi-agent systems started executing real workflows, message authenticity became load-bearing. The lab's ADR-022 (agent identity + message signing) reflects an industry pattern - cryptographic agent identity, signed messages, and a verifier component are appearing in production deployments where agents act with elevated privilege.

## Agent-to-Agent Protocols: MCP and A2A

The two protocol-level developments that define 2024-2026:

### MCP (Model Context Protocol) - Anthropic, Nov 2024

MCP is, despite the name, primarily a **tool/resource access protocol** rather than an inter-agent protocol. It defines how an LLM client connects to a "server" that exposes tools, resources, prompts, and (in 2025 extensions) sampling and elicitation. Wire format is JSON-RPC 2.0 over stdio, HTTP+SSE, or streamable HTTP.

The 2025 trajectory was rapid: OpenAI, Google DeepMind, and Microsoft all announced MCP support during 2025; the registry of community MCP servers exceeded 5,000 by late 2025. Specification revisions added OAuth-based auth (June 2025 spec), elicitation (server-to-client structured input requests), and improved transport semantics.

MCP's role in agent communication is foundational rather than direct: it's how agents talk to *tools and data*, not how they talk to *each other*. But because every tool-call is functionally a message exchange, MCP has become the de facto serialization layer underneath much agent infrastructure.

### A2A (Agent2Agent) - Google, April 2025

A2A is the explicit agent-to-agent protocol. Announced by Google in April 2025 with 50+ launch partners, transferred to the Linux Foundation in mid-2025 with broad industry sponsorship. Design pillars:

- **Agent Cards** - JSON manifests at `/.well-known/agent.json` declaring an agent's capabilities, supported skills, auth requirements, and endpoints. This is the discovery layer.
- **Tasks** - the unit of work. A2A models agent interaction as task creation, status updates, and artifact production rather than chat turns.
- **Messages and Artifacts** - typed content (text, file, data) attached to tasks.
- **Streaming** - SSE-based incremental updates so long-running tasks emit progress.
- **Auth and identity** - OAuth/OIDC bearer tokens, explicit auth schemes per agent card.

A2A and MCP are complementary by design: an agent uses MCP to talk to its tools and uses A2A to talk to other agents. The 2025 framing of "MCP for tools, A2A for peers" has stuck. Combined adoption is real: AWS Bedrock AgentCore, Microsoft Copilot Studio, LangChain/LangGraph, CrewAI, and Salesforce Agentforce all shipped A2A integration during 2025.

### Other protocols worth knowing

- **ACP (Agent Communication Protocol)** - IBM Research, 2025. REST-native alternative emphasizing simplicity; partially merged ideas into A2A discussions.
- **ANP (Agent Network Protocol)** - 2025 proposal for cross-organization agent networks with W3C DID-based identity, more peer-to-peer than A2A's client-server framing.
- **AGNTCY** (Cisco-led, 2025) and **Microsoft NLWeb** target overlapping discovery/identity problems.

The proliferation prompted a "protocol wars" framing in late-2025 commentary, but A2A's Linux Foundation governance and big-vendor adoption made it the most likely durable standard at the agent-to-agent layer.

## Cross-cutting themes

**Trust and verification.** As MAS moved from demos to deployment, the question of "did this message actually come from that agent, and did the upstream agent verify the previous step?" became central. ADR-style trust-chain models (the lab's ADR-008 `result_trust` lifecycle is one instance) are appearing across the field. Signed messages, attested execution environments, and verifier agents are early production patterns.

**Observability.** OpenTelemetry's GenAI semantic conventions (ratified 2025) gave the field a standard for tracing agent communication. Conversation-id and trace-id became required envelope fields. Tools like Langfuse, LangSmith, Arize Phoenix, and W&B Weave converged on similar trace models.

**Schema evolution.** Hard lesson from 2025: agent messages live longer than the agents that wrote them (in logs, replay queues, training data). Schema versioning - explicit `schema_version` fields, backward-compatible additions, deprecation cycles - moved from afterthought to required practice.

**Context economy.** The most expensive resource in LLM MAS is context window. Communication patterns that minimize redundant context (filtered blackboard views, RAG-over-history, summarization checkpoints) outperform pure broadcast or full-log replay. This is reshaping pattern choice: pub/sub with selective subscription beats blackboard-with-full-read, and direct messaging with structured summaries beats long conversational histories.

## Where things stand, mid-2026

The architectural picture that emerged:

- **Within a single MAS:** typed direct messaging or filtered pub/sub, with a structured envelope (sender, recipient, performative-like type, content blocks, conversation/trace ids), validated by JSON Schema or Pydantic.
- **Within a process:** in-memory message buses (AutoGen core, LangGraph state) with the same schema model.
- **Across processes / hosts:** A2A for agent-to-agent, MCP for agent-to-tool, with OAuth-based auth and signed artifacts.
- **Persistence and replay:** Kafka/NATS/Redis Streams under high-throughput deployments.
- **Observability:** OTel GenAI conventions, trace-id propagation through the envelope.
- **Speech acts:** FIPA's conceptual contribution survives as the `type`/`performative` enum on the envelope; full FIPA ACL stacks did not return.

The unresolved frontiers are cross-organizational agent discovery and trust (W3C DID-based agent identity is a candidate, not yet a standard), formal interaction protocols (Contract Net and its descendants for negotiating LLM agents - active research at AAMAS), and the economics of agent-to-agent communication when both sides are paid LLM calls (which is reshaping when and how often agents should talk at all).
