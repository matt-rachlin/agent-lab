---
doc_id: rag-survey-2026-06-17-cost-latency
title: 'Cost and Latency Engineering for Production RAG'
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

# Cost and Latency Engineering for Production RAG

Retrieval-Augmented Generation (RAG) systems present a deceptively simple cost model: embed once, retrieve cheaply, generate against retrieved context. In practice, production RAG systems exhibit cost curves dominated by long-tail query patterns, reranker latency that consumes the bulk of p99 budgets, and embedding refresh cycles that quietly dominate compute spend. This report covers the engineering levers that matter, with attention to where the conventional wisdom misleads.

## 1. Embedding Caching: The First Lever

Embedding inference is the most cacheable component of a RAG pipeline. The query embedding is a deterministic function of input text and model version — making it a textbook fit for content-addressed caching. Production systems routinely report cache hit rates of 30-60% on user queries, driven by repeated common queries ("how do I reset my password"), agentic loops that re-issue similar retrievals, and sub-query decomposition where decomposed children frequently overlap.

The dominant patterns:

- **Exact-match caching** on a hash of `(model_id, normalized_text)`. Normalization (lowercasing, whitespace collapsing, stripping trailing punctuation) raises hit rate by 10-20 points but introduces semantic risk if the model is case-sensitive — verify before normalizing.
- **Semantic caching** via approximate nearest-neighbor lookup on cached query embeddings, with a similarity threshold (typically 0.95+ cosine for OpenAI-style embedders, calibrated empirically). GPTCache popularized this pattern; the tradeoff is that high thresholds buy safety at the cost of hit rate, and low thresholds occasionally serve stale or wrong context.
- **Tiered storage**: hot embeddings in Redis or Valkey (sub-millisecond), warm in a key-value store, cold in object storage. The hot tier handles the 80/20 of traffic.

For the document side, caching is even more impactful — documents change rarely, so embeddings should be computed once per `(doc_version, embedder_version)` tuple and persisted. The trap: embedder version bumps invalidate everything. Treat embedder upgrades as expensive migrations, not casual swaps. Maintaining dual-index reads during transition (read both, write new) is the standard pattern but doubles storage for the cutover window.

## 2. Hybrid Retrieval Cost

The dominant retrieval architecture in 2025-2026 production is hybrid: dense vector search (for semantic recall) fused with BM25 or SPLADE-style sparse retrieval (for keyword precision and rare-term coverage). The fusion is typically reciprocal rank fusion (RRF) or learned weighting.

Cost decomposition for a single retrieval:

- **Dense search** in a vector DB (Lance, Qdrant, Weaviate, pgvector): O(log n) with HNSW or IVF-PQ, dominated by network round-trip. Typical 5-20 ms at 1-10M vector scale on a single node.
- **Sparse search** (Elasticsearch, OpenSearch, Tantivy): O(query_terms * posting_list_length), typically 10-30 ms.
- **Fusion**: negligible compute, but adds a network hop unless co-located.

The economic question is whether sparse retrieval pays for itself. In domains with rare named entities (legal, medical, code), it absolutely does — pure dense retrieval misses literal matches. In conversational domains it adds latency without recall benefit. The honest answer requires measuring per-domain.

A subtler cost: hybrid retrieval requires maintaining two indexes. Storage roughly doubles. Re-indexing on document update doubles. For corpora in the 10s of millions, this is a real budget line, not a rounding error.

**SPLADE and learned sparse models** are an underappreciated middle ground — they produce sparse vectors via a learned mapping, retaining BM25's index compatibility while capturing semantic expansion. The compute cost shifts to embedding time (similar to dense), but inverted index serving stays fast.

## 3. Reranker Latency Budgets

Rerankers are where production RAG latency budgets get spent. The pattern: retrieve top-K (K=50-200) cheaply, then rerank with a cross-encoder to produce a final top-N (N=3-10) for the LLM.

Cross-encoders are expensive because they score each `(query, document)` pair jointly rather than via dot product. A bge-reranker-large or Cohere Rerank v3 scoring 100 passages adds 100-300 ms on GPU, 500-2000 ms on CPU. This is frequently the largest single latency component in the pipeline after LLM generation.

Levers to manage reranker cost:

- **Reduce K**: if your first-stage retrieval is well-tuned, K=20-50 often matches K=100 in downstream quality. Measure recall@K explicitly during sweep.
- **Smaller rerankers**: bge-reranker-base (or distilled variants) at 30-50% of the compute, with a measurable but often acceptable quality drop. The MTEB reranking leaderboard understates the gap on long-tail queries — evaluate on your domain.
- **Batched scoring**: cross-encoders are heavily batch-friendly. Rerankers serving multiple concurrent queries should batch across queries, not just within a query's candidate list. This is a meaningful throughput win underused outside dedicated inference platforms.
- **Cascaded reranking**: a cheap reranker (small bi-encoder) prunes K=100 to K=20, then an expensive cross-encoder handles K=20. Effective when the cheap stage has high recall@20.
- **Skip the reranker** for high-confidence retrievals (first-stage top score >> second-stage), which can cut p50 latency dramatically while keeping p99 quality.

For interactive applications (sub-second p95), the practical ceiling is around K=30 with a base-sized reranker. Anything richer belongs in offline or batch paths.

## 4. Distillation

Distillation pays off in two RAG components:

**Embedder distillation**: a large teacher (e.g., a 7B-parameter embedding model, or a proprietary API) supervises a small student (110M-300M params). The student loss is typically MSE on teacher embeddings, sometimes augmented with contrastive loss on hard negatives. The student runs 10-50× faster at inference with 90-95% of teacher quality on in-domain retrieval tasks. The catch: distilled embedders generalize less well to out-of-domain queries. If your corpus drifts (news, social, evolving products), the distilled student decays faster than the teacher would.

**Reranker distillation**: same pattern. A large cross-encoder (or even an LLM-as-judge pipeline) supervises a small cross-encoder. This is where the biggest production wins live, because reranking dominates latency. A distilled MiniLM-style reranker can capture 85-90% of large-reranker quality at 5-10× speedup.

The economic case for distillation strengthens dramatically once query volume exceeds ~100K/day. Below that, the engineering cost of maintaining a distilled model pipeline (training infra, evaluation harness, refresh cadence) outweighs the inference savings. Above it, distillation typically pays back in weeks.

## 5. Quantization of Embedders

Embedding models quantize well because:

- They are encoder-only (no autoregressive decoding to accumulate errors).
- Embedding outputs are used as inputs to similarity functions, which are themselves noisy.
- The output space (e.g., 768-d float vectors) tolerates significant precision loss.

Practical quantization options:

- **INT8 weight quantization** of the embedder itself: 2-4× speedup on CPU, near-zero quality loss on standard MTEB benchmarks. Trivial to deploy via ONNX Runtime or OpenVINO.
- **Binary / scalar quantization of stored embeddings**: this is the bigger win. Storing 768-d vectors as 1-bit binary cuts storage 32× and accelerates dot products via Hamming distance. Quality loss is real (5-15% recall@10 drop is typical) but recoverable via a re-scoring step on the top-K candidates using float vectors.
- **Matryoshka embeddings**: train (or use models trained) to produce nested embeddings where the first M dimensions are themselves a valid embedding. Lets you store full 1024-d for high-fidelity rescoring while serving 256-d for the first-stage ANN. This is one of the highest-leverage techniques to land in production embedders in the last two years.

On Ampere-class hardware (the 3080 Ti in this lab), bf16 is the natural inference dtype; FP8 is unavailable. INT8 via ONNX Runtime or TensorRT is the practical low-precision target.

## 6. Batching Strategies

Throughput on embedding and reranking models is dominated by batch size up to GPU saturation. Three regimes:

- **Offline indexing**: batch as large as memory allows (256-2048). Index a million documents in tens of minutes rather than hours.
- **Streaming ingestion**: micro-batch over a 50-200 ms window. Trades worst-case latency for 5-20× throughput.
- **Online queries**: continuous batching — accumulate requests from concurrent users into shared GPU calls. vLLM popularized this for LLMs; the same logic applies to embedders and rerankers. A serving layer like TEI (Text Embeddings Inference) or Infinity does this out of the box.

The trap with naive single-request serving: GPU utilization sits at 5-15%, costs scale linearly with QPS, and adding hardware is the first reach. Continuous batching often eliminates the need for the next GPU.

## 7. When RAG Is Cheaper — and When It Isn't

The reflexive assumption is that RAG saves money versus long-context or fine-tuning. This is true in narrow ranges and false in others.

**RAG wins when**:
- Corpus changes faster than the model refresh cadence.
- Per-query relevant context is small (≤10 chunks) vs. corpus size (millions).
- Auditability matters — citations require explicit retrieval.
- Query volume is high enough that amortized indexing cost is small per query.

**RAG loses when**:
- Corpus is small enough to fit in context (under ~200K tokens for current frontier models). At that point, prompt-caching beats retrieval economically, and the retrieval-induced quality loss disappears.
- Queries require synthesizing across most of the corpus — RAG's top-K assumption fails, and the LLM doesn't see what it needs.
- Throughput is low (under ~10K queries/day): retrieval infrastructure fixed costs dominate.
- Domain demands strict reasoning over structured relationships (where a knowledge graph or SQL-grounded approach outperforms vector retrieval).

The cost crossover between RAG and long-context-with-caching has shifted dramatically as prompt-caching pricing has dropped. For corpora under 1M tokens with high-cardinality query patterns, cached long context now often dominates a small RAG stack on both cost and quality. The cutoff moves every few months — measure rather than assume.

## 8. Production Case Studies

**Cohere on Rerank deployment patterns** (publicly discussed): Cohere reports that customers using Rerank typically retrieve K=100 candidates and rerank to top-10, with the reranking step adding 50-150 ms at their served latency. Cost-conscious customers have shifted to smaller K (25-50) with negligible quality impact for most workloads.

**Pinecone's production embedding deployments** consistently report that 50%+ of vector database cost is storage, not compute — driving the industry's pivot to binary and product quantization. Their published benchmarks show 32× storage reduction with 2-3% recall loss for binary embeddings with re-scoring.

**Anthropic's contextual retrieval** approach (published 2024) demonstrates that prepending a 50-100 token chunk-specific context summary to each chunk before embedding cuts retrieval failure rate by 35-49%. The cost is embedding-time only; query-time cost is unchanged. This is a high-leverage finding — quality improvements that don't add query latency are rare.

**OpenAI's announced embedding model deprecations** (ada-002 → text-embedding-3-small/-large) illustrate the migration cost problem: customers running production indexes had to dual-index for the cutover, doubling storage during transition.

**Notion's RAG-over-databases** architecture (described in engineering blog posts) shows the boundary case: when corpus structure is rich (databases, links, hierarchies), pure vector retrieval underperforms structured queries. Their hybrid leans heavily on filters and structured predicates, with vector search as a fallback rather than the primary path.

## 9. Practical Stack for a Local Lab

Given the hardware frame here (single RTX 3080 Ti, 12 GB VRAM), the realistic production-grade RAG stack:

- **Embedder**: bge-small-en or a distilled variant, served via TEI with continuous batching. INT8 weights, bf16 activations.
- **Vector store**: LanceDB (mentioned in this lab's package layout) — columnar, embedded, sufficient for low millions of vectors without external service.
- **Sparse**: Tantivy or a BM25 implementation co-located with Lance.
- **Reranker**: bge-reranker-base, with K=30 first-stage. Skip-reranker fast path when first-stage top score exceeds threshold.
- **Query cache**: Valkey, semantic threshold 0.97, TTL 1 hour for non-deterministic upstream content.
- **Embedding cache**: Postgres-backed for documents, Valkey for queries.

The whole pipeline fits comfortably alongside a generation LLM on the 3080 Ti, with the embedder and reranker swapped in via llama-swap on demand.

## Conclusion

The cost and latency of production RAG are dominated by the parts of the system that nobody talks about at the architecture level: embedding cache hit rates, reranker batch sizes, K-tuning at the first stage, and storage-side quantization. The model-selection conversations get the attention; the serving-layer engineering pays the bills. The systems that ship cheaply and respond fast are the ones that treat the retrieval pipeline as a distributed system to be measured and tuned — not a swappable component behind an LLM call.
