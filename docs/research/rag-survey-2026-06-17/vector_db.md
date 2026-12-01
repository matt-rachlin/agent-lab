---
doc_id: rag-survey-2026-06-17-vector-db
title: 'Vector Database & Indexing Infrastructure for Production RAG: A 2025-2026 Survey'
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

# Vector Database & Indexing Infrastructure for Production RAG: A 2025-2026 Survey

The vector database landscape has matured significantly through 2025 and into 2026, with hybrid search becoming table stakes, sparse-dense fusion now standard, and the conversation shifting from "which is fastest" to "which fits your operational profile." This survey covers nine systems spanning managed services, self-hosted OSS, embedded libraries, and database extensions, with an emphasis on what actually matters when shipping RAG to production.

## The Field

### Pinecone

Pinecone remains the reference managed offering. The serverless tier (GA mid-2024, now mature) decouples storage from compute and bills on actual usage, which collapsed costs by 10-50x for sparse workloads versus the legacy pod-based model. Their 2025 architecture introduced cascading retrieval: a learned sparse model (pinecone-sparse-english-v0) runs alongside dense vectors, with reranking via their hosted bge-reranker-v2-m3 endpoint. Hybrid search is first-class — you store sparse and dense in the same index and query both in one round-trip.

Operationally, Pinecone is the lowest-burden option in this list. There's no cluster to babysit, no shard rebalancing, no compaction tuning. The flip side: you're locked into their cost curve, which scales roughly with read units + write units + storage. For a 10M-vector index serving ~50 QPS with reranking, expect $500-1500/month. Latency at p99 sits around 60-120ms including network for serverless; pod-based gets you to 15-30ms but costs 5-10x more.

The 2025-2026 limitations worth flagging: no native BYO encryption keys until Q1 2026, metadata filter cardinality remains capped (per-namespace limits hit teams with multi-tenant designs), and there's no on-prem option even at enterprise tier.

### Weaviate

Weaviate's pitch has always been "vector DB with a real query engine." Their 2025 release cadence delivered named vectors (multiple vector spaces per object), MUVERA-style multi-vector support for ColBERT-style late interaction, and a substantially improved HNSW implementation with async indexing. Hybrid search uses BM25F + dense with RRF or relative score fusion — both well-tuned.

The hosted "Weaviate Cloud" service competes directly with Pinecone but consistently lands 30-50% cheaper at equivalent scale per the Aug 2025 benchmark roundup from ANN-Benchmarks contributors. Self-hosted is genuinely viable: a 3-node cluster on commodity hardware handles 100M vectors with sub-50ms p99 latency. The Kubernetes operator is solid, though you'll spend a week tuning HNSW parameters and learning their schema system.

Weaviate's modular embedder integration is unique — you can configure the cluster to call OpenAI/Cohere/Voyage at index time, which simplifies pipelines but couples your DB to a specific embedding API. Most production deployments I've seen disable this and embed externally.

### Qdrant

Qdrant has emerged as the developer-favorite OSS option through 2025. Written in Rust, it's the fastest single-node OSS vector DB by a meaningful margin — independent benchmarks (qdrant.tech/benchmarks, validated against ANN-Benchmarks 2025 results) put it ahead of Weaviate, Milvus, and Chroma on QPS-per-dollar across most workload shapes. The scalar/binary quantization implementation is best-in-class; binary quantization with rescoring delivers 30-40x memory reduction with <2% recall loss on most embedding spaces.

Qdrant's hybrid search added native sparse vector support in late 2024 and has been refined through 2025. The query API is clean: you submit a "prefetch" stage (sparse or dense) then a "query" stage (the other modality) with fusion. Multi-stage retrieval pipelines compose naturally.

Qdrant Cloud exists but the self-hosted story is what people use it for. Distributed mode (raft-based) works but requires care — split-brain scenarios during network partitions still cause occasional issues per their GitHub issues through Q1 2026. For most teams under 500M vectors, run it single-node with replicas and you'll be fine.

Filtering is Qdrant's other standout: payload-indexed filters compose with vector search inside the HNSW traversal rather than as a post-filter, which is the only correct way to do filtered ANN at scale. Pinecone and Milvus both do this now too; Chroma and PGVector do not.

### Milvus

Milvus is the heavyweight option — a distributed system designed from day one for billion-scale workloads. The 2.4 → 2.5 transition through 2025 brought GPU index support (CAGRA via cuVS), substantially improved hybrid search, and the ability to mix index types per collection. Zilliz, the company behind Milvus, runs the managed offering (Zilliz Cloud).

Milvus's architecture (separate query/data/index nodes, with Pulsar or Kafka for the message queue, plus etcd and object storage) is powerful but operationally heavy. A production deployment has 8-12 moving parts. Below 100M vectors this overhead isn't justified versus Qdrant or Weaviate. Above 1B vectors, it becomes the obvious choice.

GPU acceleration is the real 2025-2026 differentiator. CAGRA on Ampere-class hardware delivers 5-10x indexing speedup and 2-3x query throughput versus CPU HNSW at equivalent recall. For our single-3080Ti hardware profile this isn't directly applicable (12 GB VRAM is too thin for large CAGRA indexes), but A100/H100 deployments benefit substantially. Zilliz Cloud's "Cardinal" engine adds proprietary optimizations on top.

The Milvus Lite mode (in-process, single-file) shipped in 2024 and provides a viable embedded option for dev/prototype, though LanceDB is generally better for that role.

### LanceDB

LanceDB had the biggest mindshare jump in 2025. The premise — a columnar storage format (Lance) optimized for vector + tabular hybrid workloads, with versioning, time-travel, and zero-copy reads — turns out to be exactly what RAG pipelines want. It's embedded (no server), backed by S3/object storage, and integrates cleanly with PyArrow / Polars / DuckDB.

The 2025 v0.20+ releases added proper hybrid search, IVF-PQ + HNSW indexes, and full-text BM25 via tantivy. Performance is competitive with Qdrant for read-heavy workloads under 100M vectors and substantially better for the "occasional large rewrites" pattern that RAG pipelines have.

LanceDB's killer feature is operational: there is no database to operate. You write Lance files to object storage and read them from your app. Multi-writer is handled via optimistic concurrency on a manifest file. For the lab's local-first workflow this is what we use for the `lab-rag` package. The tradeoff is that high-QPS serving (>200 QPS sustained) wants a real server in front of it; LanceDB Cloud (their hosted offering, GA in 2025) addresses this but is early.

### Chroma

Chroma was the LangChain-era default for prototypes. The 2024 → 2025 trajectory has been a serious attempt to grow up: the distributed Rust rewrite ("Chroma 1.0") shipped in Q3 2025, the hosted Chroma Cloud went GA in Q4 2025, and they finally have credible hybrid search.

That said, Chroma remains the weakest option in this list for production. Indexing performance lags, the query planner doesn't optimize filtered ANN well, and the Python-centric design shows in operational rough edges. The use case where Chroma still makes sense: small prototypes (under 1M vectors) that will get replaced before they hit real scale, especially when the team is Python-only and wants the simplest possible API.

### FAISS

FAISS is a library, not a database, and it remains the foundation that most other systems benchmark against. Meta's 2025 releases focused on the RaBitQ quantization scheme (better than PQ at equivalent compression) and improved GPU support. The new "Fast Scan" routines for PQ indexes deliver 2-4x throughput on AVX-512 hardware.

You don't deploy FAISS directly to production for RAG anymore — you deploy something built on FAISS (older Milvus, custom systems) or alongside FAISS for batch indexing. The library is essential for offline index construction, evaluation, and when you need exotic index types (IVF-PQ-HNSW composites, OPQ rotation) that databases don't expose. Knowing FAISS deeply pays dividends when tuning any of the systems above.

### ScaNN

Google's ScaNN remains the highest-recall-per-QPS option on CPU for the index types it supports (anisotropic vector quantization + tree-based partitioning). It is not a database — it is a research-grade library that's painful to operate but unmatched on certain benchmark cells.

The 2025 update integrated ScaNN as an index option inside AlloyDB and Vertex AI Vector Search, which is the most realistic way to use it in production. Outside Google's ecosystem, the rough edges (Bazel build, narrow platform support, limited filtering) keep it off most production shortlists. If you're already on GCP and serving high-QPS retrieval, AlloyDB-ScaNN is genuinely competitive with Pinecone on latency and substantially cheaper.

### PGVector

PGVector remains the most boring and most pragmatic choice. The 0.7 → 0.8 progression through 2025 added HNSW improvements, halfvec (fp16) and bit vectors, and iterative index scans that fixed the filtered-ANN pathology of earlier versions. PGVector + pg_search (BM25 via tantivy bindings) gives you hybrid search inside Postgres with one transaction model, one backup story, one access control layer.

Performance ceiling: PGVector handles tens of millions of vectors comfortably and hundreds of millions with care. Above ~300M vectors on a single node, you're fighting Postgres's architecture, not PGVector. Latency is 2-3x worse than dedicated systems at equivalent recall, but the absolute numbers (sub-100ms p99 at 10M vectors) are fine for most RAG.

The reason to pick PGVector is operational: if your team runs Postgres, adding pgvector is a `CREATE EXTENSION` away. No new system to monitor, backup, secure, or page on. For the lab profile (single box, mixed workloads, valuing operational simplicity over peak QPS), PGVector + pg_search is the default unless there's a clear reason otherwise.

## Comparison

| System | Hybrid search | Scaling ceiling | Approx. cost @ 10M vec, 50 QPS | p99 latency (10M vec) | Ops burden |
|---|---|---|---|---|---|
| Pinecone | Native, mature | Effectively unlimited | $500-1500/mo serverless | 60-120ms | Minimal |
| Weaviate | Native (BM25F + dense) | ~1B vec self-hosted | $300-900/mo cloud; $200-400/mo self | 20-50ms | Medium |
| Qdrant | Native sparse + dense | ~500M single-node | $50-200/mo self-hosted box | 15-40ms | Low-medium |
| Milvus | Native, mature | 10B+ vec distributed | $200-500/mo cloud; high self-host fixed cost | 20-60ms | High |
| LanceDB | Native (BM25 + dense) | ~100M practical | S3 storage only ($10-50/mo) | 30-80ms | Minimal (embedded) |
| Chroma | Recent, weaker | ~100M post-rewrite | $100-400/mo cloud | 50-150ms | Low |
| FAISS | DIY | Library only | Compute only | Variable | High (DIY) |
| ScaNN | Limited filtering | Library / AlloyDB | AlloyDB pricing | 10-30ms via AlloyDB | High raw / Low via AlloyDB |
| PGVector | Via pg_search | ~300M practical | Your existing Postgres | 50-150ms | None (if you already run PG) |

## 2025-2026 benchmark notes

ANN-Benchmarks remains the standard reference but is increasingly criticized for not testing filtered ANN, hybrid search, or update-heavy workloads — exactly the patterns RAG requires. Two more relevant 2025 benchmarks:

- **VectorDBBench** (Zilliz, updated quarterly through 2025) covers filtered queries and concurrent writes. Qdrant and Milvus consistently top this for self-hosted; Pinecone serverless does well on the managed cell.
- **BEIR-RAG** (proposed in a March 2025 paper) measures retrieval quality end-to-end on RAG-specific corpora rather than synthetic ANN tasks. Hybrid search systems (Weaviate, Qdrant with sparse, PGVector + pg_search) consistently beat dense-only setups by 5-15 nDCG points.

The headline finding across 2025 benchmarks: at production-realistic recall (95%+ at top-10 with filtering), the performance spread between Qdrant, Weaviate, Milvus, and Pinecone is smaller than the spread between embedding model choices. Picking a better embedding model (e.g., Voyage-3, bge-large-en-v1.5, mxbai-embed-large) moves retrieval quality more than picking a "faster" database.

## Decision framework

- **Prototyping / under 1M vectors**: LanceDB (embedded) or Chroma. LanceDB is the better long-term bet.
- **Single-team production, under 50M vectors, already on Postgres**: PGVector + pg_search. The boring choice is the right choice.
- **Self-hosted, want best performance, 1M-500M vectors**: Qdrant. The Rust foundation and filter-during-search architecture pay off.
- **Self-hosted, need rich query engine + schema**: Weaviate. The pricier ops burden buys you a real query language.
- **Distributed, 1B+ vectors, have ops headcount**: Milvus or Zilliz Cloud. Nothing else competes at this scale.
- **Want to outsource ops entirely, willing to pay**: Pinecone serverless. Still the lowest-burden managed option.
- **Already on GCP, high-QPS retrieval**: AlloyDB with ScaNN index.
- **Building your own indexing layer**: FAISS as a library.

For the lab's profile — single RTX 3080 Ti, mixed workloads, operational simplicity valued over peak QPS, with `lab-rag` already on LanceDB for the embedded path — the natural production graduation when scale demands a server is Qdrant, with PGVector as the fallback if the workload stays modest and the operational simplicity of "it's just Postgres" outweighs the peak performance gap.
