---
doc_id: symbolic-bdi-llm-architectures-survey-2026-06-17-memory-systems
title: 'Memory Systems for LLM-Based Agents: A Survey of Architectures and Methods (2024–2026)'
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

# Memory Systems for LLM-Based Agents: A Survey of Architectures and Methods (2024–2026)

## 1. Framing: Why memory became the bottleneck

By 2024, the limiting factor for LLM agents shifted from raw model capability to **state management across long horizons**. Context windows grew (Gemini 1.5/2.5 to 1M+ tokens, Claude 3.5/4 to 200K, GPT-4-class to 128K), but in-context recall remained lossy, expensive, and bounded. The agent research community converged on a roughly cognitive-science-flavored taxonomy borrowed from Tulving (1972, 1985):

- **Episodic memory** — autobiographical records of specific events ("on Tuesday the user said X, then tool Y returned Z").
- **Semantic memory** — distilled, decontextualized facts ("the user prefers TypeScript", "the API rate-limits at 60 RPM").
- **Procedural memory** — skills and routines, often encoded as cached reasoning traces, learned tool-use patterns, or system-prompt edits.

This taxonomy is now load-bearing in production frameworks. Letta, LangGraph's `Store`, Sparrow, MemGPT-derived systems, and Park-style generative agents all align (sometimes loosely) to these three categories, with the live research question being **how content moves between them**.

## 2. MemGPT and the OS metaphor (Packer et al., 2023; matured 2024–2025)

MemGPT (Packer et al., UC Berkeley, late 2023; ICML 2024 acceptance) reframed memory as a virtual memory system. The model is the CPU; the context window is RAM; external stores (vector DB, document store, archival memory) are disk. The LLM uses tool calls to page content in and out — `core_memory_replace`, `archival_memory_insert`, `conversation_search`. Two-tier structure:

- **Main context (RAM)** — system instructions, working memory blocks ("persona", "human"), conversation tail.
- **External context (disk)** — `recall_memory` (full conversation history, searchable) and `archival_memory` (general-purpose vector-indexed store).

The key contribution was demonstrating that a model could be trained or prompted to **self-manage** its context — recognize when something should be persisted, when to evict, when to retrieve. MemGPT-style "function-calling for memory" became the dominant interface.

## 3. Letta (2024–2026): MemGPT productionized

Letta (the company and open-source framework that grew out of MemGPT, founded by Charles Packer and Sarah Wooders) is now the most-cited concrete realization of this architecture. Releases through 2024–2026 added:

- **Memory blocks** as first-class typed objects (`persona`, `human`, custom user-defined blocks), each with a character budget the agent can rewrite via tool calls.
- **Shared memory blocks** across agents — multiple Letta agents can attach to the same block, giving organizations a way to share customer state across an agent fleet.
- **Sleep-time compute** (2025) — background processes that consolidate, summarize, and reorganize memory while the agent is idle. This is the architectural answer to "when does episodic become semantic?" — answer: not synchronously, but in a separate compute phase the agent doesn't pay latency for.
- **Letta Cloud + ADE** (Agent Development Environment) — observability for memory state, lets developers watch which blocks got rewritten and why.

Letta's bet is that memory is a **stateful service problem**, not a context-engineering problem. Agents live in Postgres + a vector store, not in conversation logs.

## 4. Generative Agents (Park et al., 2023; followups 2024–2026)

Park, O'Brien, Cai, Morris, Liang, and Bernstein's "Generative Agents: Interactive Simulacra of Human Behavior" (UIST 2023) is the most-cited memory-architecture paper in the LLM-agent literature, and its design is still the reference point for episodic+reflective systems. The architecture:

- **Memory stream** — a flat, append-only log of natural-language observations. Every event the agent perceives is written as a sentence with timestamp.
- **Retrieval** — scored on a weighted sum of **recency** (exponential decay), **importance** (LLM-rated 1–10 at write time), and **relevance** (embedding similarity to current query). The weighted-sum-of-three is now a default pattern.
- **Reflection** — a periodic background process. When accumulated importance scores exceed a threshold, the agent generates higher-level questions about its recent experience, retrieves relevant memories, and synthesizes them into **reflection nodes** that are themselves written back to the memory stream. Reflections can compound: reflections about reflections.
- **Planning** — top-down daily plans that decompose into hourly/minute-level actions, themselves retrievable as memories.

The reflection mechanism is the load-bearing answer to **episodic → semantic consolidation**. It does not require gradient updates; it's pure prompt-driven distillation, with the resulting abstractions stored in the same substrate as raw events.

2024–2026 followups (Park's "Generative Agent Simulations of 1,000 People", 2024; concordia from DeepMind; Smallville-style benchmarks) refined this: more aggressive reflection scheduling, hierarchical memory streams, importance-rating calibration, and the recognition that the **importance score is the single biggest knob** — miscalibrated importance ratings cascade into bad retrieval and bad reflection.

## 5. Sparrow and DeepMind's line of work

DeepMind's Sparrow (Glaese et al., 2022) predates the modern memory wave but its later iterations and the broader DeepMind line — including Concordia (multi-agent simulation framework, 2024) and the "Generative Agent Simulations" work — pushed on **dialogue-grounded memory** and **rule-following memory** (Sparrow's signature: 23 rules learned via human feedback, retrieved and applied conditionally). The Sparrow line is less about cognitive-science taxonomy and more about **safety constraints as a form of procedural memory**: rules the agent always retrieves and conditions on.

Concordia (Vezhnevets et al., DeepMind, 2024) explicitly implements a Park-style memory architecture with pluggable components, and has become a research substrate for studying how memory designs affect social simulation behavior at scale.

## 6. Episodic → semantic consolidation: the live problem

The 2024–2026 frontier is **automatic consolidation**. Three families have emerged:

**6a. Reflection (Park-style, prompt-driven).** Periodic LLM call generates abstractions from raw episodes. Cheap, model-agnostic, but quality depends on retrieval quality during reflection, and the abstractions are themselves just more text in the same stream.

**6b. Sleep-time compute (Letta, 2025).** Reflection-like processing performed asynchronously between user turns. Decouples consolidation latency from user-facing latency. Lets you spend GPT-class compute on memory hygiene without slowing chat. Generalizes to "anything the agent should think about but doesn't need to answer now".

**6c. Memory-as-fine-tune.** Less mature, but research lines including **MemoryBank** (Zhong et al., 2024), **A-MEM** (agentic memory with Zettelkasten-style linking, 2024), and **MemTree / MemoryOS** (hierarchical memory with policy networks, 2024–2025) push toward learned retrieval and learned consolidation policies. A separate strand explores **parametric memory editing** — actually changing model weights with episodic content (ROME, MEMIT, MEND, and more recent work on continual fine-tuning during agent operation). The honest assessment in mid-2026 is that **non-parametric (RAG-style) memory has won for now** because parametric editing is brittle, expensive, and hard to roll back. Letta's bet, the broader industry's bet, is that consolidation happens in the external store, not in weights.

**6d. Graph-based memory.** Notable systems: **MemGraph**, **Zep** (Graphiti, 2024–2025), **HippoRAG** (Princeton, 2024, NeurIPS), **HippoRAG 2** (2025). These build a knowledge graph from episodic input — entities, relations, temporal edges — and use graph traversal for retrieval. Zep's Graphiti is the most production-deployed example: temporal knowledge graphs where facts have validity intervals, contradictions get resolved by versioning rather than overwriting. HippoRAG borrows from neuroscience (hippocampal indexing theory) and uses Personalized PageRank over an entity graph for multi-hop retrieval. Graph approaches dominate when the user/world model has **lots of interrelated entities** (CRM, codebase memory, multi-party negotiations).

## 7. Procedural memory: the most under-developed leg

Procedural memory — learned skills, reusable plans, cached tool-use sequences — gets the least attention but is increasingly important for agents that do real work. Approaches:

- **Voyager** (Wang et al., NVIDIA, 2023, still the reference) — skill library where the LLM writes JavaScript functions for Minecraft tasks, retrieves them later by embedding similarity over docstrings. The skill library IS the procedural memory.
- **Cradle, OS-Copilot, and computer-use agents (2024–2026)** — extend Voyager's skill library to GUI automation. Anthropic's computer use, OpenAI's Operator, and similar systems implicitly need procedural memory ("how to log into this site", "where the export button is in this app") but mostly handle it via in-context examples or RAG over past trajectories rather than first-class skill stores.
- **CRITIC, Reflexion, Self-Refine families** — failed-attempt memory, where mistakes get stored and retrieved to avoid repeating. Procedural in the negative sense: "don't do this again."
- **Prompt/system-message evolution** — agents that rewrite their own system prompt based on experience. Letta's persona blocks edge into this. **DSPy** (Khattab et al., Stanford, 2024) makes prompt optimization explicit, which is procedural-memory-by-another-name.

The honest 2026 assessment: procedural memory in deployed agents is mostly **ad-hoc retrieval over past trajectories** plus **hand-curated skill libraries**. The clean theoretical separation between episodic, semantic, and procedural breaks down because real systems retrieve past trajectories as both episodic data ("what happened") and procedural data ("how to do it").

## 8. Production patterns and frameworks

State of practice in mid-2026:

- **LangGraph** ships a `Store` abstraction with namespaced key-value memory plus semantic search. The recommended pattern is short-term (thread-scoped, in checkpoint) + long-term (cross-thread, in Store), with explicit reflection/summary nodes in the graph.
- **mem0** (Mem0 Inc.) — a SaaS memory layer that wraps the Park-style pattern: extract facts from conversation, dedupe, store in vector DB, retrieve on next turn. Heavy adoption because it removes the engineering burden.
- **Letta** — covered above. Strongest "agent-as-stateful-service" framework.
- **Cognee, Zep, Graphiti** — graph-based memory layers.
- **OpenAI ChatGPT memory** (2024–2025) — opaque but reportedly summary-extraction over conversation history with user-visible memory entries.
- **Claude memory** (Anthropic, 2025–2026) — also summary-based, with explicit user controls.

The common shape across all of these: **(1) extract during conversation, (2) embed and store, (3) retrieve at next turn via hybrid sparse+dense+recency scoring, (4) periodically consolidate**. The differences are in how aggressive each step is and whether consolidation is sync or async.

## 9. Open problems as of 2026

- **Forgetting is harder than remembering.** Most systems accumulate indefinitely. Importance decay, contradiction resolution, and intentional forgetting (especially under GDPR-style deletion requests) are unsolved at scale.
- **Multi-agent shared memory.** Letta's shared blocks are a start, but conflict resolution, access control, and consistency across concurrent agents are open.
- **Evaluation.** LoCoMo (Long Conversation Memory benchmark, 2024), LongMemEval (2024), and MemGPT's own benchmarks measure narrow slices. There's no widely-accepted benchmark for "is this agent's memory system serving the user well over months". Park's simulacra are the closest thing to a holistic eval and they're expensive.
- **Consolidation triggers.** When to reflect, what to consolidate, how to budget compute for memory hygiene vs. user-facing work — all heuristic.
- **Memory poisoning / prompt injection through memory.** An adversarial input today becomes a persisted fact tomorrow. Largely unaddressed in deployed systems.

## 10. What's likely to matter most going forward

Three bets worth taking seriously:

1. **Async consolidation wins.** Letta's sleep-time compute, Park's reflection-during-downtime, and similar patterns are the right architectural answer. Synchronous memory updates during the user turn are too expensive and too latency-sensitive to do well.
2. **Hybrid graph + vector becomes default.** Pure vector RAG is too lossy for entity-heavy domains. Pure graphs are too brittle. HippoRAG 2 and Graphiti are showing what the hybrid looks like.
3. **Memory becomes a substrate, not a feature.** The Letta-style "agent = code + memory service" decomposition is winning over the "agent = giant prompt" view. This matters for our lab: deployable local agents need durable state, and that state needs to live somewhere queryable, auditable, and editable — not buried in conversation logs.

For a 12GB-VRAM local-first stack, the immediately practical implications are: (1) external memory store (Postgres + LanceDB) carries the burden, not the model; (2) reflection/consolidation runs as a separate compute phase, possibly on a smaller distilled model; (3) Park-style importance + recency + relevance retrieval is cheap and works; (4) graph layer (lightweight, maybe SQLite-backed) is worth adding before parametric memory editing is.
