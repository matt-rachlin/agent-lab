---
doc_id: rag-context-survey-2026-06-20-03-graph-rag
title: 'Graph RAG (Microsoft GraphRAG, LazyGraphRAG)'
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
- graph-rag
depends_on: []
depends_on:
- kind: doc
  target: rag-context-survey-2026-06-20-index
---

# Graph RAG (Microsoft GraphRAG, LazyGraphRAG)

## What it is

[Microsoft GraphRAG (Edge et al., 2024)](https://arxiv.org/abs/2404.16130) is
a two-stage indexer: (1) an LLM extracts an entity-relationship knowledge
graph from the corpus; (2) the graph is partitioned by Leiden community
detection, and each community gets a hierarchical LLM-generated summary.
Query time, the system does map-reduce over relevant community summaries
rather than retrieving raw chunks. The motivating problem is *global*
sensemaking questions ("what are the main themes?") that conventional chunk-RAG
fundamentally can't answer because no single chunk contains the answer.

[LazyGraphRAG (Microsoft Research blog, Nov 2024)](https://www.microsoft.com/en-us/research/blog/lazygraphrag-setting-a-new-standard-for-quality-and-cost/)
inverts the indexing/query cost tradeoff: do **no** LLM work at index time
(cheap NLP entity extraction only), do the heavy synthesis at query time. It
reports matching GraphRAG quality at 0.1% of the indexing cost.

## Strongest published numbers

- GraphRAG vs naive vector RAG on the [Edge et al. 2024 eval](https://arxiv.org/abs/2404.16130)
  (podcast transcripts + news articles, ~1M tokens each): substantial wins
  on *comprehensiveness* and *diversity* judged by GPT-4 LLM-as-judge.
  Specific win-rates: GraphRAG preferred in 72-83% of head-to-head judgements
  for global queries.
- LazyGraphRAG: ~700× cheaper to index than GraphRAG with equivalent quality
  on local queries, and matches GraphRAG quality on global queries at 4%
  of the *query* cost. Source: Microsoft Research blog (not yet a peer-reviewed
  paper).
- [GraphRAG-Bench (arXiv 2506.02404, 2025)](https://arxiv.org/abs/2506.02404)
  benchmarks ~5 GraphRAG variants on domain-specific reasoning; results are
  mixed — graph methods dominate on multi-hop and global questions, lose on
  simple factoid retrieval.

## Applicable on a 3080 Ti L1/L2 setup?

Conditionally. **Not** for our current Mathlib retrieval (factoid, lemma-by-name
queries). **Worth piloting** if we add corpora where global structure matters
(arXiv papers by topic, our own daily logs by theme, multi-paper synthesis).

- Indexing cost is the blocker for vanilla GraphRAG — an L2-tier cloud model
  (kimi-k2.6-cloud) at \~\$5/M tokens means a 50M-token corpus costs ~\$250
  to index. LazyGraphRAG would cut this to single-dollars.
- Query-time synthesis can run on L1 (Qwen3-32B-AWQ) for cost; L2 for quality.
- Real friction: building and maintaining the graph store. nano-graphrag and
  graphrag-python implementations exist, but ops overhead is real.

## Caveats

- Strong tendency in 2025 benchmarks: **GraphRAG underperforms hybrid dense+BM25
  on factoid QA**, even with full community summaries available. The win is
  narrow to global / multi-hop / sensemaking.
- The LLM-as-judge eval methodology is contested — wins on "comprehensiveness"
  partly reflect that GraphRAG's hierarchical summary just produces longer
  answers.
- F-035 paired orig/perturbed eval applies: needs n≥100 stratified before any
  finding from a GraphRAG pilot can ground importance ≥7.

## Sources

- [From Local to Global: A Graph RAG Approach (Edge et al., arXiv 2404.16130)](https://arxiv.org/abs/2404.16130)
- [LazyGraphRAG — Microsoft Research blog (Nov 2024)](https://www.microsoft.com/en-us/research/blog/lazygraphrag-setting-a-new-standard-for-quality-and-cost/)
- [GraphRAG-Bench: domain-specific reasoning benchmark (arXiv 2506.02404)](https://arxiv.org/abs/2506.02404)
