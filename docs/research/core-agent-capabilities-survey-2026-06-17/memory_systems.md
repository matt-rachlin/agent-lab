---
doc_id: core-agent-capabilities-survey-2026-06-17-memory-systems
title: 'memory_systems'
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

# memory_systems

All major claims verified with multiple sources. I have enough to synthesize. Writing the report now.

---

# Memory Systems for AI Agents: A Field Report (2024-2026)

An LLM call is stateless. An agent isn't. Everything in between — how an agent remembers what it just did, what it learned last week, what its user prefers, what worked the last time it tried this — is the memory-systems problem. Over the past two years this has gone from a research curiosity to one of the most active subfields in applied AI, with a recognized taxonomy, half a dozen production frameworks, and the beginnings of an evaluation discipline.

## The taxonomy everyone uses

The reference frame for the field is **CoALA** (Cognitive Architectures for Language Agents) by Sumers, Yao, Narasimhan, and Griffiths, published in TMLR ([arXiv:2309.02427](https://arxiv.org/abs/2309.02427)). CoALA imports the cognitive-psychology distinctions into LLM-agent design and partitions memory into four functional roles:

- **Working memory** — short-term scratchpad in the active context window. Holds the current observation, intermediate reasoning steps, tool outputs, and the running plan. This is the part chain-of-thought operates on.
- **Episodic memory** — instance-specific traces: "on May 12 the user asked me to book a flight, I called search_flights, it returned X." Context is preserved.
- **Semantic memory** — abstracted, generalized facts: "the user prefers aisle seats," "the API returns timestamps in UTC." Stripped of specific episode context.
- **Procedural memory** — skills and routines: code, tool definitions, reusable plans, fine-tuned weights themselves.

Every memory framework released since — Letta, Mem0, A-MEM, LangMem, the Stanford Generative Agents stack — slots into this taxonomy ([atlan.com overview](https://atlan.com/know/types-of-ai-agent-memory/), [CoALA explainer](https://www.cognee.ai/blog/fundamentals/cognitive-architectures-for-language-agents-explained)). A second axis cuts across these: retention (short-term vs. long-term) and a third increasingly-discussed axis is *parametric vs. non-parametric* — whether the memory lives in weights (after fine-tuning) or outside them (in a vector store, graph, or text file).

## Working memory and the scratchpad lineage

The simplest non-trivial memory is the scratchpad — write intermediate steps into the context, read them back. Nye et al.'s 2021 "show your work" paper and Wei et al.'s chain-of-thought work proved that letting a model externalize intermediate state into its own context dramatically improves multi-step reasoning. By 2024 this had generalized into agent scaffolding: ReAct interleaves Thought/Action/Observation, Tree-of-Thoughts branches the scratchpad, and reasoning-trained models (o1-style) push the same idea into the training distribution.

Mechanistic interpretability work in 2025 ([OpenReview: Scratchpad Thinking](https://openreview.net/forum?id=EV30qkZXrR)) found structured patterns in how latent-reasoning models actually use their scratchpads — alternating "storage" and "computation" steps, with even-numbered tokens encoding numerical state and odd-numbered tokens performing operations. The scratchpad isn't just a log; it's working memory in a strong sense, holding state across compute steps.

For agent design the operational lesson is: working memory is cheap (it's just tokens), it dominates reasoning quality, and any longer-term memory system has to feed it the *right* slice of the right size. That last problem is what every framework below is really solving.

## MemGPT and Letta — virtual memory for context windows

**MemGPT** ([Packer et al., arXiv:2310.08560](https://arxiv.org/pdf/2310.08560)) framed the bounded context window as an OS virtual-memory problem. The LLM is the CPU; the context window is RAM; an external store is disk. Function calls let the agent *page* information between tiers — `read_memory`, `write_memory`, `search_archival`. Two benchmarks anchored the paper: Document Memory Retrieval (DMR) for long-document QA and Multi-Session Chat (MSC) for persistent dialogue. MemGPT outperformed naive truncation and RAG baselines on both.

**Letta** is the production successor — same team, full agent runtime around the MemGPT idea ([letta.com/blog/agent-memory](https://www.letta.com/blog/agent-memory/)). The architecture has three tiers:

- **Core memory** — blocks pinned into context (persona, user profile), self-editable by the agent
- **Recall memory** — full searchable conversation history, automatically persisted
- **Archival memory** — explicit external knowledge in vector/graph DBs, accessed via tools

Letta's main departure from the original paper is *sleeptime agents* — separate background agents that reorganize memory asynchronously, so the foreground conversation isn't blocked by memory housekeeping. The v1 architecture also splits "thinking" from "speaking" threads, an explicit design move for reasoning models ([leoniemonigatti.com/blog/memgpt](https://www.leoniemonigatti.com/blog/memgpt.html)).

Tradeoff: Letta is a *platform commitment*. The agent lives in Letta's runtime; the memory model is wired to its server. The [Vectorize comparison](https://vectorize.io/articles/mem0-vs-letta) flags real architectural lock-in. The flip side is integrated state persistence, visual debugging, and self-editing memory you don't have to hand-wire.

## Mem0 — pluggable memory layer

**Mem0** takes the opposite design stance: a memory *service*, not a runtime. You keep your agent framework (LangChain, CrewAI, plain SDK) and call `add()` / `search()` from outside. Storage is automatic — Mem0 decides what's worth keeping when you submit a turn ("passive extraction"), versus Letta's "self-editing" model where the agent calls memory functions deliberately.

The performance numbers are where Mem0 has pushed hardest. On the **LoCoMo** benchmark Mem0 reports a 26% LLM-as-judge improvement over OpenAI's built-in memory at substantially lower token cost ([mem0.ai/research-2](https://mem0.ai/research-2)). Their 2026 token-optimization writeup reports 92.5 on LoCoMo, 94.4 on LongMemEval, and 64.1/48.6 on BEAM (1M/10M context) at <7K tokens per retrieval — versus 25K+ for full-context baselines ([State of AI Agent Memory 2026](https://mem0.ai/blog/state-of-ai-agent-memory-2026)). These are vendor-reported numbers on benchmarks the vendor co-evaluated, so worth replicating before betting a system on them, but the relative shape — large quality lifts at dramatically lower token cost — matches independent observations ([guptadeepak.com benchmark](https://guptadeepak.com/the-ai-memory-wars-why-one-system-crushed-the-competition-and-its-not-openai/)).

LongMemEval itself (ICLR 2025, [github.com/xiaowu0162/LongMemEval](https://github.com/xiaowu0162/longmemeval)) is becoming the de facto benchmark for long-term interactive memory — five core abilities tested over multi-session chat. It's the right thing to point at when someone claims their memory system "works."

## A-MEM — Zettelkasten for agents

**A-MEM** ([Xu et al., NeurIPS 2025, arXiv:2502.12110](https://arxiv.org/abs/2502.12110)) is the most architecturally distinctive recent system. Instead of fixed slots and fixed retrieval, it treats memory the way humans organize knowledge in a Zettelkasten: each note carries structured attributes (contextual description, keywords, tags), and the system *dynamically generates links* between notes as new ones arrive. Critically, adding a new memory can **trigger updates to existing memories' contextual representations** — memory evolves in place rather than just accumulating.

This addresses a real failure mode of prior systems: fixed operations and fixed structures don't generalize across tasks. Empirical results on six foundation models reportedly beat SOTA baselines (the abstract doesn't enumerate, but the [OpenReview thread](https://openreview.net/forum?id=FiM0M8gcct) and [agiresearch GitHub](https://github.com/agiresearch/a-mem) carry the full numbers). For deployable agents the A-MEM idea matters because it's the cleanest implementation of *consolidation* — the human-memory process by which raw episodes get reorganized into stable semantic structure.

## The Stanford generative-agents lineage

Park et al.'s **Generative Agents** (Smallville, 2023) is the ancestor of much of this. Twenty-five agents in a sandbox town, each with a memory stream (chronological log of observations, plans, reflections), a *reflection* module that periodically summarizes recent entries into higher-level insights, and a planning module that decomposes goals ([github.com/joonspk-research/generative_agents](https://github.com/joonspk-research/generative_agents)). The famous Valentine's Day party emerged from memory-driven planning across two simulated days. The reflection mechanism — periodically asking the model "what are the most important things from your recent memories?" and writing the answer back as new memories — is now standard. Letta's sleeptime agents, Mem0's automatic extraction, and A-MEM's note evolution are all descendants of that loop.

## Consolidation, reflection, and "sleeptime"

A 2025-2026 theme is moving memory work *off the critical path*. Three convergent approaches:

- **Reflective Memory Management (RMM)** — prospective summaries that compress sessions, retrospective reflections that refine retrieval policies via RL ([arXiv survey 2603.07670](https://arxiv.org/html/2603.07670v1)).
- **TiMem** — temporal-hierarchical consolidation for long-horizon dialogue ([arXiv 2601.02845](https://arxiv.org/pdf/2601.02845)).
- **MemAgent / AtomMem** — frame memory operations (add/update/delete/retrieve) as atomic RL actions optimized against long-term task reward.

The unifying claim, surveyed in [Anatomy of Agentic Memory](https://arxiv.org/html/2602.19320v1) and [Memory in the Age of AI Agents](https://github.com/Shichun-Liu/Agent-Memory-Paper-List), is that *static memory is a dead end*. Production systems need policy-driven, self-refining memory.

## Evaluation: still the weak link

**LongMemEval** (ICLR 2025) is the most-cited interactive benchmark. **LoCoMo** is what Mem0 uses. **MemBench** distinguishes factual from reflective memory and tracks effectiveness, efficiency (operation count), and capacity (degradation as store grows). **BEAM** stresses million- and ten-million-token contexts. The honest summary: no single benchmark yet captures all four memory types from CoALA together, and vendor numbers should be replicated.

## Design tradeoffs

| Axis | Options | What to pick when |
|------|---------|-------------------|
| Storage form | Vector / graph / text-flat / hybrid | Graph beats vector when relationships matter (entity-heavy domains); vector wins on raw recall |
| Write trigger | Passive (Mem0) / self-editing (Letta) / scheduled-reflection (Generative Agents) | Self-editing for high-stakes, passive for throughput |
| Update model | Append-only / mutate-in-place (A-MEM) / RL-policy | Mutable is more powerful but harder to audit |
| Retrieval | Pure semantic / agentic / GraphRAG / hybrid | Agentic retrieval costs more tokens but handles ambiguity better |
| Runtime coupling | Service (Mem0) / runtime (Letta) | Service for incremental adoption, runtime for greenfield |

## What's actually deployable on a 12 GB local box

For a single RTX 3080 Ti box running local agents, the practical stack:

- **Working memory**: just the context window — pick a model with usable context (Qwen-32B at Q4, Llama-3.3-70B-Q4 with offload, etc.).
- **Episodic + recall**: SQLite or LanceDB for the conversation log. Both run trivially on CPU; LanceDB is the right call when embedding-search is the primary access pattern.
- **Semantic / archival**: vector store on the box (LanceDB, Qdrant, Chroma) plus a small reranker. GraphRAG adds capability but operational cost; only worth it for entity-heavy domains.
- **Memory layer**: Mem0 is the lowest-friction add-on if you want to keep your own agent loop. Letta if you want the runtime to own state. Roll-your-own A-MEM-style notes if you need the evolution behavior and don't mind the engineering.
- **Consolidation**: a nightly or sleeptime reflection job. Even a small local model running summary-and-link passes against the day's memory stream materially improves next-day retrieval — this is the highest-leverage thing most home setups skip.

The frontier problems — multi-agent shared memory, mnemonic-sovereignty / memory-injection attacks ([arXiv 2604.16548](https://arxiv.org/html/2604.16548v1)), governance of evolving memory ([SSGM, arXiv 2603.11768](https://arxiv.org/html/2603.11768v1)) — are real but not gating for a single-user local deployment. The gating constraint there is still the same one MemGPT identified in late 2023: the context window is a bottleneck, and somebody has to decide what goes in it. The 2026 answer is: not the developer, and not the LLM mid-conversation — a separate, asynchronous, policy-driven memory agent.

## Sources

- [CoALA: Cognitive Architectures for Language Agents (Sumers et al., TMLR)](https://arxiv.org/abs/2309.02427)
- [MemGPT: Towards LLMs as Operating Systems (Packer et al.)](https://arxiv.org/pdf/2310.08560)
- [A-MEM: Agentic Memory for LLM Agents (Xu et al., NeurIPS 2025)](https://arxiv.org/abs/2502.12110)
- [A-MEM GitHub (agiresearch)](https://github.com/agiresearch/a-mem)
- [Letta blog: Agent Memory](https://www.letta.com/blog/agent-memory/)
- [Mem0 vs Letta (Vectorize)](https://vectorize.io/articles/mem0-vs-letta)
- [Mem0 Research — 26% accuracy boost](https://mem0.ai/research-2)
- [State of AI Agent Memory 2026 (Mem0)](https://mem0.ai/blog/state-of-ai-agent-memory-2026)
- [LongMemEval (ICLR 2025) GitHub](https://github.com/xiaowu0162/longmemeval)
- [Generative Agents (Park et al.) GitHub](https://github.com/joonspk-research/generative_agents)
- [Memory for Autonomous LLM Agents — survey](https://arxiv.org/html/2603.07670v1)
- [Anatomy of Agentic Memory — survey](https://arxiv.org/html/2602.19320v1)
- [Memory in the Age of AI Agents — paper list](https://github.com/Shichun-Liu/Agent-Memory-Paper-List)
- [TiMem — temporal-hierarchical consolidation](https://arxiv.org/pdf/2601.02845)
- [SSGM: Governing Evolving Memory in LLM Agents](https://arxiv.org/html/2603.11768v1)
- [Mnemonic Sovereignty — security of long-term memory](https://arxiv.org/html/2604.16548v1)
- [Scratchpad Thinking — mechanistic analysis (OpenReview)](https://openreview.net/forum?id=EV30qkZXrR)
- [Types of AI Agent Memory (Atlan)](https://atlan.com/know/types-of-ai-agent-memory/)
- [Virtual context management with MemGPT and Letta (Monigatti)](https://www.leoniemonigatti.com/blog/memgpt.html)
- [AI Memory Systems Benchmark (guptadeepak)](https://guptadeepak.com/the-ai-memory-wars-why-one-system-crushed-the-competition-and-its-not-openai/)
