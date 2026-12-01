---
doc_id: rag-context-survey-2026-06-20-01-anthropic-contextual-retrieval
title: 'Anthropic Contextual Retrieval (2024)'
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
- retrieval
- contextual-embeddings
depends_on: []
depends_on:
- kind: doc
  target: rag-context-survey-2026-06-20-index
---

# Anthropic Contextual Retrieval (2024)

## What it is

Anthropic's [Contextual Retrieval](https://www.anthropic.com/news/contextual-retrieval) (Sept 2024)
prepends a 50-100 token LLM-generated context blurb to each chunk *before*
embedding and before BM25 indexing. The blurb situates the chunk inside its
parent document ("This section discusses ACME Corp's Q2 2023 revenue growth
in the context of the 10-K filing..."). The point is to fix a structural
chunking failure: a paragraph that says "the company grew 3%" is unscored
against a query like "ACME Q2 growth" because the chunk lost its referents.
Generated contexts can be cached via Anthropic's prompt caching so the
one-time cost is **\$1.02 per million document tokens**.

## Strongest published numbers

From Anthropic's own eval (24 codebases + technical docs + finance, Haiku
3.5 as the contextualizer):

- Contextual Embeddings alone: top-20 retrieval failure 5.7% → 3.7% (**-35%**).
- Contextual Embeddings + Contextual BM25: 5.7% → 2.9% (**-49%**).
- Above + Cohere/Voyage reranker on top-150 → top-20: 5.7% → 1.9% (**-67%**).

A subsequent ICLR 2025 evaluation
([Reconstructing Context, Chen et al.](https://arxiv.org/abs/2504.19754))
benchmarks contextual chunking against late-chunking, semantic-chunking, and
late-interaction on cross-domain corpora and broadly replicates the gain
ordering, though the absolute lift is corpus-dependent (single-digit % on
narrative text, double-digit on technical docs).

## Applicable on a 3080 Ti L1/L2 setup?

Yes — this is the single most leveraged change for our stack.

- The contextualizer runs **offline at index time** (no inference-time cost).
  An L2 cloud model (kimi-k2.6-cloud or minimax-m3-cloud) can do it at
  scale; a local Qwen3-32B-AWQ on the 3080 Ti can do it for smaller corpora.
- Combines cleanly with our existing hybrid (Qwen3-Embedding-0.6B + BM25
  via lancedb) — just preprocess chunks once.
- The mathlib4 KB at `~/db/kb/mathlib4/` is a high-leverage candidate: theorem
  statements often lose their namespace/import context after chunking.
- F-035 already requires paired orig/perturbed n≥100 stratified for any
  retrieval claim — that's the right gate for adopting this.

## Caveats

- Cost scales with corpus size. For Mathlib (~5M tokens) one-time cost is
  ~\$5; for a 100M-token codebase corpus it's ~\$100.
- The blurb is a one-shot LLM judgement; quality depends on the
  contextualizer model. Use the L2 tier, not the local 0.6B.
- Independent reproductions exist but are not yet a peer-reviewed
  citation — treat the 67% number as Anthropic's internal benchmark only.

## Sources

- [Anthropic — Introducing Contextual Retrieval (2024)](https://www.anthropic.com/news/contextual-retrieval)
- [Reconstructing Context: Evaluating Advanced Chunking Strategies for RAG (arXiv 2504.19754, 2025)](https://arxiv.org/abs/2504.19754)
- [AnalyticsVidhya implementation walkthrough (Dec 2024)](https://www.analyticsvidhya.com/blog/2024/12/contextual-rag-systems-with-hybrid-search-and-reranking/)
