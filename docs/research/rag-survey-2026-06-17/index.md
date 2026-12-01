---
doc_id: rag-survey-2026-06-17-index
title: 'RAG domain survey 2026-06-17 — parallel-agent research'
zone: lab
kind: guide
status: active
owner: m
created: '2026-06-17'
last_updated: '2026-07-10'
last_verified: '2026-06-17'
tags:
- lab
- research
- rag
- survey
depends_on:
- kind: doc
  target: rag-survey-2026-06-17-agentic-rag
- kind: doc
  target: rag-survey-2026-06-17-chunking
- kind: doc
  target: rag-survey-2026-06-17-cost-latency
- kind: doc
  target: rag-survey-2026-06-17-critique-gaps-and-overlaps
- kind: doc
  target: rag-survey-2026-06-17-embeddings
- kind: doc
  target: rag-survey-2026-06-17-evaluation
- kind: doc
  target: rag-survey-2026-06-17-graph-rag
- kind: doc
  target: rag-survey-2026-06-17-long-context-vs-rag
- kind: doc
  target: rag-survey-2026-06-17-query-transform
- kind: doc
  target: rag-survey-2026-06-17-rerankers
- kind: doc
  target: rag-survey-2026-06-17-retrieval-techniques
- kind: doc
  target: rag-survey-2026-06-17-sota-2026
- kind: doc
  target: rag-survey-2026-06-17-vector-db
- kind: doc
  target: rag-survey-2026-06-17-when-not-rag
- kind: doc
  target: rag-survey-2026-06-17-when-rag
---

# RAG domain survey 2026-06-17

Produced by a 14-agent parallel research workflow (run id `wf_7553c9fc-5a6`)
plus one completeness critic. Each agent ran live web search and returned a
~13-15k char markdown document with inline citations. Total subagent tokens
~990k; wall clock 167s.

## Documents

| # | topic | file | size |
|--:|---|---|--:|
| 1 | When to use RAG (decision criteria vs FT / long-context / tools) | [when_rag.md](when_rag.md) | 13.6k |
| 2 | When NOT to use RAG (antipatterns, failure modes) | [when_not_rag.md](when_not_rag.md) | 13.4k |
| 3 | Retrieval techniques (BM25 / dense / hybrid / ColBERT / SPLADE) | [retrieval_techniques.md](retrieval_techniques.md) | 15.2k |
| 4 | Chunking strategies (contextual, late chunking, semantic) | [chunking.md](chunking.md) | 14.4k |
| 5 | Embedding models (MTEB SOTA 2025-2026) | [embeddings.md](embeddings.md) | 11.7k |
| 6 | Query transformation (HyDE, expansion, decomposition) | [query_transform.md](query_transform.md) | 14.4k |
| 7 | Vector databases + indexing infra | [vector_db.md](vector_db.md) | 13.6k |
| 8 | Rerankers (cross-encoder / LLM / Cohere v3.5) | [rerankers.md](rerankers.md) | 13.1k |
| 9 | Long context vs RAG (2M-context era) | [long_context_vs_rag.md](long_context_vs_rag.md) | 12.9k |
| 10 | Agentic RAG (Self-RAG, CRAG, adaptive) | [agentic_rag.md](agentic_rag.md) | 13.7k |
| 11 | Evaluation (RAGAS, RGB, MultiHop-RAG, FreshQA) | [evaluation.md](evaluation.md) | 14.2k |
| 12 | Graph RAG (Microsoft GraphRAG, LightRAG, HippoRAG) | [graph_rag.md](graph_rag.md) | 13.6k |
| 13 | Cost / latency engineering | [cost_latency.md](cost_latency.md) | 13.7k |
| 14 | SOTA 2026 specifically (last 12 months) | [sota_2026.md](sota_2026.md) | 14.0k |
| – | Completeness critic — gaps + overlaps | [critique-gaps-and-overlaps.md](critique-gaps-and-overlaps.md) | 7.1k |

Total: ~190k chars of cited research.

## Notable gaps named by the critic

The completeness critic identified several topics under-covered or absent in
this first pass:

- **Multimodal RAG** — ColPali / VisRAG / Cohere Embed v4 multimodal
- **Conversational / multi-turn RAG** — query rewriting from dialog history
- **Domain verticals** — code RAG, legal RAG, biomedical RAG, SQL+RAG hybrids
- **Security & adversarial robustness** — PoisonedRAG, indirect prompt
  injection through retrieved content, access-control-aware retrieval
- **Privacy** — differentially private RAG, federated retrieval,
  on-device / encrypted vector search
- **Training-time integration** — REALM, RETRO, Atlas, kNN-LM,
  In-Context RALM, FiD lineage
- **Context compression** — LLMLingua / LongLLMLingua / RECOMP / xRAG
- **Reasoning-heavy patterns** — IRCoT, FLARE, ITER-RETGEN, DRAGIN
- **Multilingual / cross-lingual** — MIRACL, mMARCO
- **Benchmark consolidation** — CRAG benchmark, FreshQA, KILT
- **Production observability** — drift detection, A/B patterns,
  OpenTelemetry GenAI semantic conventions

A v2 survey would dispatch ~10 more agents to cover these.

## How this feeds the lab

The immediate uses for these documents:

1. **Inform F-028 — RAG integration posture**: a finding that maps each
   research target's recommendations against the lab's current
   `lab.rag` stack and `kb_query` tool.
2. **Inform the four unblock candidates** named in the user's earlier
   "RAG integration posture" reply: add `kb_query` to the researcher
   body's default tools; build a lab-self KB; add a `retriever` stage
   to STAGE_REGISTRY; re-run EXP-003b on current models.
3. **Inform new EXPs** if any of the patterns surface as worth
   measuring on the lab's task suite (e.g. contextual retrieval at
   chunking-time, ColBERT late-interaction, Self-RAG vs vanilla).
