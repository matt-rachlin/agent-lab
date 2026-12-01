---
doc_id: llmops-agentops-survey-2026-06-17-agent-memory-ops
title: 'Operating Agent Memory in Production: A Practitioner''s Survey (2024–2026)'
zone: lab
kind: guide
status: active
owner: m
created: '2026-06-17'
last_updated: '2026-06-20'
tags:
- lab
- research
- survey
---

# Operating Agent Memory in Production: A Practitioner's Survey (2024–2026)

## 1. Why "memory" became an operational concern

Through 2024 the dominant pattern was retrieval-augmented generation over a static corpus. By late 2024 production agents started writing back: tool results, user preferences, summarized prior sessions, and inter-agent messages. The MemGPT paper (Packer et al., 2023) and its 2024 follow-on Letta cemented the OS-style framing of "tiered memory" — small working context, larger archival store, page faults between them — and most production stacks shipped in 2025-2026 are variants of that pattern. By mid-2026 every serious agent platform (Letta, LangGraph, LlamaIndex, CrewAI, OpenAI's Assistants/Responses, Anthropic's MCP-based stacks) exposes a memory abstraction with at least three tiers: short-term scratch, session-scoped working memory, and long-term cross-session memory. The operational questions — *where to put it, when to evict, how to consolidate, how to defend, how to delete* — are now first-class.

## 2. Backend choices and what actually shipped

The store choice is driven by three orthogonal access patterns: vector similarity over chunks, structured filtered queries over metadata, and low-latency key/recency lookups. No single backend wins all three, so real deployments compose two or three.

**LanceDB** (and its Lance columnar format) became the default embedded vector store for single-node agents in 2025. The pitch is "SQLite for vectors": no server, file-backed, supports filtered ANN with predicate pushdown, and the columnar format means metadata scans don't blow the cache. Letta's local mode and most lab-style deployments (including this one) use LanceDB for episodic memory tables. Operational notes from the field: compaction is mandatory if you append continuously (the IVF index degrades), and the Python client's transaction story is weaker than SQLite's, so concurrent writers need an external lock or a small write-coordinator process. LanceDB Cloud landed in 2025 with multi-tenant isolation for teams that outgrew the embedded form.

**Postgres + pgvector** remains the safest production default when an organization already runs Postgres. pgvector 0.7 (mid-2024) added HNSW with iterative scans, and 0.8 (late 2024) added halfvec/sparse and better filtering; this closed most of the gap with dedicated vector DBs for corpora up to ~50M vectors per index. The operational advantage is overwhelming: existing backup, PITR, replication, RLS for tenant isolation, transactional writes alongside structured agent state. Supabase, Neon, and AWS Aurora all market pgvector-first agent memory templates. The known cliff is past ~50–100M vectors per index where HNSW build time and memory cost push teams to either partitioned tables or a dedicated store (Qdrant, Milvus, Pinecone) for the hot vector workload while keeping Postgres as the system of record. ParadeDB and pg_search add BM25 for hybrid retrieval without leaving Postgres.

**Redis / Valkey** is the universal short-term tier. Redis 8 shipped a native vector index (HNSW + flat) in 2024 and made it free under the Valkey fork, which removed the licensing reason to avoid it. In agent stacks Redis owns three jobs: (1) the *working memory* the agent reads at each step (current plan, tool results, recent turns) — TTL'd lists and streams; (2) inter-agent messaging via pub/sub or streams; (3) a recency cache in front of LanceDB/Postgres for "last N writes by this user." TTL semantics, LRU/LFU eviction, and stream trimming (`MAXLEN`) are the whole reason it's in the path — you get eviction policy as a config knob, not a cron job.

The pragmatic 2026 stack for a single-node agent is **Redis (working) + LanceDB (episodic) + Postgres (semantic / system of record)**. Multi-node production tends to be **Redis + Postgres+pgvector** when corpus < 50M vectors, or **Redis + Postgres + Qdrant/Milvus** above that. Letta's own deployment guide reflects this split.

## 3. Eviction policies

Naive TTL on a single store fails because different memory classes have different value functions. The literature converged in 2024-2025 on multi-signal scoring; the seminal "generative agents" paper (Park et al., 2023) defined the canonical formula — `score = recency + importance + relevance` — and almost every production system is a variant. Concretely:

- **Recency**: exponential decay, half-life tuned per memory class (hours for working, days for episodic, never for semantic).
- **Importance**: an LLM-assigned 1–10 score at write time, or a heuristic (was this memory cited in a later turn? did the user thumb-up the response that used it?).
- **Relevance**: vector similarity to the current query at read time. Used for ranking, not eviction.
- **Access frequency**: LFU-style counter incremented on retrieval. Letta's recent work and several MemGPT forks promote frequently-recalled episodes into a "semantic" tier rather than evicting them.

Common production eviction policies in 2026:

1. **Tiered TTL with promotion**: working memory expires in hours; episodic memory expires in 30–90 days *unless* it has been retrieved ≥k times, in which case it is consolidated into the semantic tier (more on this below) and the raw episode is dropped.
2. **Score-based eviction under budget**: each memory class has a token or row budget. When the budget is hit, evict by composite score. Letta calls this "memory pressure"; LangGraph's BaseStore exposes a similar knob.
3. **Conversation summarization at the boundary**: when a conversation closes (or a sliding window fills), the agent summarizes it and writes the summary as a single semantic memory, dropping the raw turns. This is the "rolling summary" pattern from LangChain's `ConversationSummaryMemory`, productized and now standard.
4. **Cost-aware eviction**: for OpenAI Assistants and other hosted agents where you pay per stored token, eviction is driven by a hard budget cap with FIFO on the oldest unimportant items.

The pitfall everyone hits once: pure recency eviction destroys preference memory. A user telling the agent "I'm vegetarian" in turn 3 of a long conversation will be evicted before the agent ever uses it. The fix is the importance score, written at the same time as the memory, with preference/identity statements scored high.

## 4. Episodic → semantic consolidation

The 2024–2026 thread of work that matters most operationally is **memory consolidation**: turning many specific episodes ("user asked about X on date Y") into compact general claims ("user works on X"). The biology analogy (hippocampal → neocortical) is more than rhetoric — the operational pattern mirrors it.

The pattern that won is a periodic *consolidation job*, run async (often nightly per-user, sometimes after every N turns):

1. Cluster recent episodic memories by topic (vector k-means, or HDBSCAN over embeddings).
2. For each cluster, prompt an LLM to extract durable claims, preferences, and entity relations. Throw away anything that's a one-off observation.
3. Write the extracted claims to the semantic tier with provenance pointers back to the source episodes.
4. Either delete the source episodes or mark them low-priority for eviction.

This is essentially what A-MEM (2024), MemoryBank (2024), Mem0 (2024), and Zep's Graphiti (2024-2025) implement, each with a different storage substrate — Mem0 uses a vector store + graph hybrid; Zep uses a temporal knowledge graph (Graphiti) and reports strong gains on the LoCoMo long-conversation benchmark. Letta calls the same job "self-editing memory" and runs it inline rather than as a batch job, at the cost of higher per-turn latency.

Two practical lessons from running these in 2025-2026:

- **Provenance is non-negotiable.** Semantic claims must point back to the episodes they were extracted from, or you cannot debug a wrong belief, and you cannot honor a deletion request that asks you to forget a specific conversation (see §6). Graphiti and Mem0 both store this; homegrown consolidators usually forget to.
- **Consolidation is the most common source of memory drift.** The LLM extractor will hallucinate claims the user never made. Pin the extractor model, version the extraction prompt, and keep a sample of (episodes → claims) for offline regression testing. Treat the extraction prompt as code under review.

## 5. Memory poisoning defenses

By 2025 memory poisoning was an active attack surface, not a hypothetical. Two academic papers framed the field: **MINJA** (Memory INJection Attack, 2025) showed an attacker who can only talk to the agent (no privileged access) can plant durable false memories that flip the agent's behavior for *other* users; **AgentPoison** (NeurIPS 2024) showed RAG-style memory backdoors that survive across sessions. OWASP added LLM07 — *System Prompt and Memory Leakage* — to the 2025 Top 10. Microsoft's threat-modeling team published a public taxonomy for agent memory attacks in mid-2025.

The defense stack that's become standard:

- **Source-of-trust tagging.** Every memory has a `source` field: `user_direct`, `tool_result`, `derived`, `inter_agent`. Memories from less-trusted sources require higher confidence thresholds before being read into the prompt, and are never used to override `user_direct` memories.
- **Write-time validation.** Before persisting a memory, the agent runs a small classifier (or LLM judge) to detect (a) prompt injection patterns, (b) policy violations, (c) sudden claims that contradict existing high-trust memories. Inconsistencies get flagged, not silently merged.
- **Quarantine and shields-up.** New memories from cross-agent channels land in a quarantine tier and need explicit promotion: any agent receiving messages from another agent should treat them as suggestions, not authority.
- **Tenant isolation in the store.** RLS in Postgres, per-namespace tables in LanceDB, per-user keyspaces in Redis. Cross-tenant memory leakage is the failure mode that ends a product; the embedded-store ergonomics of "one big vectors table" makes this easy to get wrong on day one.
- **Honeypot memories.** A canary memory the agent should never reveal; an evaluator periodically probes for it. If it surfaces, the agent's memory has been read out of band.
- **Read-time grounding.** When a high-stakes action is about to run (refund, send-email, code-write), the agent must re-derive the supporting memory from a *fresh* retrieval and confirm it against a verifiable source, not trust an in-context paraphrase.

The honest assessment in 2026: there is no proven defense against a determined attacker who can shape user inputs over long horizons. Quarantine + provenance + read-time grounding raises the cost; eliminating the attack class is open research.

## 6. GDPR and right-to-be-forgotten

This is the one area where "we'll figure it out later" is becoming actively dangerous. The EU AI Act's general-purpose-AI provisions took effect August 2025; GDPR Article 17 (erasure) and Article 15 (access) apply to any personal data the agent stores about an EU data subject, which includes nearly every long-term memory in a B2C product. CNIL (France) and the Hamburg DPA published 2024–2025 guidance specifically on conversational AI memory; the UK ICO followed in early 2025. The U.S. side is patchier — CCPA/CPRA, Colorado AI Act, the Texas TRAIGA effective 2026 — but converging on the same access/deletion primitives.

What's actually required:

- **Per-user namespacing**, end to end. You must be able to enumerate every byte of memory associated with a data subject and produce it (Art. 15) or delete it (Art. 17) within statutory windows (usually 30 days). This rules out designs where user memories are co-mingled in a single vector index without per-user filters.
- **Cascading deletion**. Deleting an episodic memory must cascade to any semantic claims derived from it, or the system is non-compliant: the user asked you to forget, you "forgot" the episode but kept the abstraction. This is why provenance pointers in consolidation (§4) matter — without them, true erasure is impossible. Mem0 and Zep advertise this; most homegrown stacks don't have it.
- **Model un-memorization is the open problem**. If the memory was used to fine-tune a model, deletion of the source row does not delete the influence on the weights. The defensible 2026 posture for production is: don't fine-tune on user memory at all (use RAG instead), or fine-tune only on consented, retained corpora with documented retention periods. "Machine unlearning" research (SISA, influence functions, gradient-based unlearning) is not yet production-ready for transformer-scale models.
- **Logging and audit**. Every read and write of personal memory should be logged with subject, purpose, and retention class. DPAs are asking for this in audits; OpenAI and Anthropic both expose it on their enterprise tiers.
- **Embeddings are personal data.** This was clarified by EDPB guidance in 2024–2025: an embedding of a user statement is not anonymized data, because it can be inverted (vec2text attacks were demonstrated in 2023 and have only gotten better). Treat vector indices like any other PII store.

The operational pattern that scales: every memory row carries `(subject_id, retention_class, source, expires_at, derived_from[])`. A nightly job enforces retention and runs deletion queue work. Access requests resolve via `subject_id` filter across every store. Consolidation respects `derived_from`. None of this is hard, but it must be in the schema from day one — retrofitting it onto a "memory just works" abstraction is the expensive path.

## 7. Sources and pointers

- Packer et al., *MemGPT* (2023) and Letta (2024–2026) — tiered memory OS framing.
- Park et al., *Generative Agents* (2023) — recency + importance + relevance scoring.
- A-MEM (2024), MemoryBank (2024), Mem0 (2024), Zep / Graphiti (2024–2025) — consolidation patterns; LoCoMo benchmark.
- MINJA (2025), AgentPoison (NeurIPS 2024) — memory poisoning attack surface.
- OWASP LLM Top 10 (2025), Microsoft agent memory threat taxonomy (2025).
- pgvector 0.7 / 0.8 release notes; Lance/LanceDB design docs; Redis 8 / Valkey vector index.
- EDPB guidance on AI and personal data (2024–2025); CNIL conversational AI guidance; EU AI Act GPAI provisions (Aug 2025); Colorado AI Act; Texas TRAIGA (2026).
