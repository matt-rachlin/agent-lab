---
doc_id: rag-context-survey-2026-06-20-04-agentic-self-querying-rag
title: 'Agentic / self-querying RAG (LangChain, LlamaIndex)'
zone: lab
kind: note
status: active
owner: m
created: '2026-06-20'
last_updated: '2026-06-20'
last_verified: '2026-06-20'
tags:
- lab
- research
- rag
- agentic-rag
- self-query
depends_on: []
depends_on:
- kind: doc
  target: rag-context-survey-2026-06-20-index
---

# Agentic / self-querying RAG (LangChain, LlamaIndex)

## What it is

Agentic RAG moves retrieval from a fixed first step into a tool the LLM
*decides* when and how to call. The model can issue multiple retrieval calls,
filter by metadata, decompose the query, re-query on failure, and stop early.
The two reference implementations are LangChain's
[LangGraph](https://langchain-ai.github.io/langgraph/) workflows (`Retrieve →
GradeDocs → Rewrite → Retrieve` loops) and LlamaIndex's
[AgentQueryEngine + SubQuestionQueryEngine](https://developers.llamaindex.ai/python/framework-api-reference/query_engine/retriever/).
Self-querying is a narrow specialization where the LLM converts a natural
language query into a structured metadata filter plus a semantic query —
e.g., "papers about RLHF from 2024" → `filter=year:2024 AND topic:rlhf;
semantic="RLHF training"`.

The academic line is Self-RAG ([Asai et al., ICLR 2024](https://arxiv.org/abs/2310.11511))
which trains the model to emit reflection tokens deciding when to retrieve,
and CRAG ([Yan et al., 2024](https://arxiv.org/abs/2401.15884)) which adds a
retrieval evaluator that triggers web-search fallback.

## Strongest published numbers

- Self-RAG (Llama2-7B/13B): +20 points on PubHealth, +6 on PopQA over vanilla
  RAG ([paper](https://arxiv.org/abs/2310.11511)).
- CRAG: 2-15 point gains on multiple QA benchmarks (PopQA, Biography, PubHealth,
  ARC-Challenge) at the cost of one extra retrieve+evaluate round.
- 2025 industry benchmarks (Toloka, Vellum) on enterprise RAG report
  ~10-20% answer-accuracy lift from agentic loops over single-shot RAG, with
  ~3× latency.

## Applicable on a 3080 Ti L1/L2 setup?

Yes for **L2 cloud models** (kimi-k2.6-cloud has the tool-calling reliability
needed). Skeptical for our **L1 Qwen3 local** until per-model decoding-surface
calibration (F-036/F-037) is done — Reasoning-trained models can collapse
when the agentic loop drives them out of their training surface.

- Pattern works well as: small Qwen3 plans the queries, hybrid retriever
  (already in the lab) executes, MIPRO-compiled critic (F-033) grades.
- The 2025 contrarian take ([MindStudio](https://www.mindstudio.ai/blog/llm-frameworks-replaced-by-agent-sdks))
  is that LangChain/LlamaIndex abstractions are now overkill — modern models
  with native tool calling do it with ~50 LOC. For us, the native-tool-call
  path is cleaner because of our containerization invariant (ADR-039).
- Self-querying specifically: useful when we add metadata-rich corpora
  (papers with year/venue/author, code with repo/file/lang). Mathlib doesn't
  benefit much.

## Caveats

- Loops eat tokens and can fail to converge. Need a hard step-budget and
  a fallback to single-shot RAG.
- Multi-step agentic systems require eval harnesses, not just RAGAS-style
  per-turn scoring. See doc 13 (agent eval harnesses) — GAIA is the
  closest match for end-to-end agentic RAG.
- Per ADR-039 any agent giving the model `lab.agent.tools.*` must run in
  a container — agentic RAG is no exception.

## Sources

- [Self-RAG: Learning to Retrieve, Generate, and Critique (Asai et al., ICLR 2024)](https://arxiv.org/abs/2310.11511)
- [Corrective Retrieval-Augmented Generation (Yan et al., 2024)](https://arxiv.org/abs/2401.15884)
- [LangGraph agentic RAG tutorial (LangChain docs)](https://langchain-ai.github.io/langgraph/tutorials/rag/langgraph_agentic_rag/)
- [LlamaIndex retriever query engine reference](https://developers.llamaindex.ai/python/framework-api-reference/query_engine/retriever/)
