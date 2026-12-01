---
doc_id: rag-context-survey-2026-06-20-05-cross-encoder-rerankers
title: 'Cross-encoder reranking (Qwen3-Reranker, BGE, Cohere rerank 3)'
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
- reranker
- cross-encoder
depends_on: []
depends_on:
- kind: doc
  target: rag-context-survey-2026-06-20-index
---

# Cross-encoder reranking (Qwen3-Reranker, BGE, Cohere rerank 3)

## What it is

Cross-encoder rerankers take a (query, document) pair through a single
transformer pass and emit a relevance score. They are slower than bi-encoders
(no precomputable doc embeddings — one forward pass per candidate per query),
but typically lift nDCG@10 by 5-15 points when applied as a second stage on
top of retrieved top-K candidates. The 2025 generation diverges along two
axes: pointwise scoring (BGE-reranker-v2-m3, Cohere rerank 3, Cohere rerank
3.5) vs causal-LM yes/no logit (Qwen3-Reranker). Cohere rerank 3.5 (Dec 2024)
is the closed-source SoTA on most enterprise benchmarks; Qwen3-Reranker-4B
(June 2025) is the open-weight contender.

## Strongest published numbers

- [Qwen3-Reranker-4B](https://qwenlm.github.io/blog/qwen3-embedding/): **MTEB-R 69.76**;
  Qwen3-Reranker-8B: CMTEB-R 77.45, MTEB-Code 81.22. Beats
  BGE-reranker-v2-m3 by 2-8 points across the suite (June 2025 paper +
  blog post).
- [BGE-reranker-v2-m3](https://huggingface.co/BAAI/bge-reranker-v2-m3):
  Strong multilingual baseline, ~568M params, MTEB-R 64.5. Still the workhorse
  in the open-source community as of mid-2025.
- [Cohere rerank 3.5](https://cohere.com/blog/rerank-3pt5): closed API, claims
  SoTA on long-context (4K tokens/doc) and multilingual retrieval. No public
  weight or paper; trust the benchmark page only.
- [Reranker benchmark roundup (aimultiple.com)](https://aimultiple.com/rerankers)
  has head-to-head latency/quality across 8 rerankers on MS MARCO.

## Applicable on a 3080 Ti L1/L2 setup?

Yes — Qwen3-Reranker-0.6B or -4B fits comfortably on the 3080 Ti.

- **0.6B** at fp16: ~1.5 GB VRAM, ~50-100 docs/s reranking at 512 tokens.
- **4B** at AWQ-int4: ~3 GB VRAM, ~15-30 docs/s. Significant quality lift.
- Drop into our hybrid stack as a second stage after Qwen3-Embedding-0.6B
  retrieves top-100. Adds ~50-200ms per query at top-20 final.
- Latency budget: if the user-facing budget is <500ms, only 0.6B fits;
  for batch / offline eval pipelines, 4B is the right pick.

## Caveats

- **The lab spine currently says "NO reranker"** in the CLAUDE.md sketch.
  Adopting a reranker would need an ADR and a F-035-compliant paired
  orig/perturbed eval n≥100 to ground the claim.
- Qwen3-Reranker's yes/no logit head is *not* a drop-in replacement for
  SequenceClassification BGE-style; wrapper code is needed.
- MTEB scores are confounded by training-set overlap; treat the 69.76 as
  ceiling, not transferable lift on Mathlib or our codebase corpora.
- Cross-encoders evaluated on long documents (>2K tokens) plateau or
  regress vs late-interaction (ColBERTv2). For Mathlib theorem chunks
  (typically <300 tokens), this isn't a concern.

## Sources

- [Qwen3-Embedding/Reranker blog post (June 2025)](https://qwenlm.github.io/blog/qwen3-embedding/)
- [Qwen3-Embedding tech report (arXiv 2506.05176)](https://arxiv.org/abs/2506.05176)
- [BGE-reranker-v2-m3 model card](https://huggingface.co/BAAI/bge-reranker-v2-m3)
- [Reranker benchmark — 8 models compared (aimultiple)](https://aimultiple.com/rerankers)
