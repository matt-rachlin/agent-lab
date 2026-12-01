---
doc_id: rag-survey-2026-06-17-embeddings
title: 'Current State-of-the-Art Embedding Models for RAG (2025-2026)'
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

# Current State-of-the-Art Embedding Models for RAG (2025-2026)

## Executive Summary

The embedding landscape in 2025-2026 has consolidated around three dominant paradigms: (1) frontier closed-source models from Cohere, OpenAI, Voyage, and Google; (2) open-weight Chinese-origin models (Qwen3-Embedding, BGE) that now top the MTEB leaderboard; and (3) compact open models (Nomic, mxbai, GTE) optimized for local/on-device deployment. Matryoshka Representation Learning (MRL) and late-interaction (ColBERT-style) architectures have moved from research to production defaults. For most RAG builds, the practical choice has narrowed to: Voyage-3-large or Cohere Embed v4 for managed quality, Qwen3-Embedding-8B or BGE-M3 for self-hosted, and nomic-embed-text-v2 or bge-small for cost-bound edge cases.

## MTEB Leaderboard Snapshot (MTEB v2 / MMTEB, late 2025 - mid 2026)

The Massive Text Embedding Benchmark has been substantially expanded into MMTEB (Massive Multilingual Text Embedding Benchmark) with 250+ languages and over 500 tasks. The "old" MTEB v1 leaderboard is widely regarded as saturated and partially contaminated; serious comparison now uses MMTEB or the BEIR-13 / NanoBEIR subsets.

Approximate leaders on MMTEB English retrieval (nDCG@10 averages, drawn from leaderboard snapshots through Q2 2026):

| Model | Params | Dim | Avg | Notes |
|---|---|---|---|---|
| Qwen3-Embedding-8B | 8B | 4096 | ~74 | Open-weight Apache-2.0; current top open model |
| voyage-3-large | proprietary | 1024 (MRL) | ~73 | Anthropic-recommended; strongest closed |
| Cohere embed-v4.0 | proprietary | 1536 (MRL) | ~72 | Multimodal + multilingual |
| NV-Embed-v2 | 7B | 4096 | ~72 | Nvidia, non-commercial license |
| Qwen3-Embedding-4B | 4B | 2560 | ~71 | Best size/quality trade-off open |
| gemini-embedding-001 | proprietary | 3072 (MRL) | ~71 | Google, generally available 2025 |
| BGE-multilingual-gemma2 | 9B | 3584 | ~70 | BAAI, gemma-2 base |
| stella_en_1.5B_v5 | 1.5B | 8192 | ~69 | Long-context, strong English |
| text-embedding-3-large | proprietary | 3072 (MRL) | ~64 | OpenAI; now mid-tier on MMTEB |

The drop from Qwen3-8B (~74) to text-embedding-3-large (~64) is real and represents about two years of OpenAI not refreshing their embedding stack. OpenAI is reportedly preparing text-embedding-4 but as of mid-2026 it has not shipped.

## Closed-Source Frontier

### Voyage AI (Voyage-3 family, Voyage-3.5, voyage-code-3)

Voyage is Anthropic's recommended embedding provider and the de-facto choice for Claude-based RAG. The Voyage-3 family released late 2024 and was iterated through 2025:

- **voyage-3-large**: 1024-dim with MRL down to 256, 32K context, strong on legal/finance/code domains
- **voyage-3.5**: smaller/cheaper tier introduced 2025, near-parity with voyage-3 on retrieval
- **voyage-code-3**: code-specialized; substantially beats general models on CodeSearchNet, SWE-Bench retrieval
- **voyage-law-2**, **voyage-finance-2**: domain variants
- **voyage-multimodal-3**: text + image joint embedding

Pricing (2026): voyage-3-large ~$0.18/M tokens, voyage-3.5 ~$0.06/M, code-3 ~$0.18/M. The free tier is 200M tokens to start.

### Cohere Embed v4

Cohere shipped Embed v4 in 2025 as a single multimodal multilingual model replacing the v3 family. Key properties: 100+ languages, Matryoshka dims (256/512/1024/1536), 128K context window, image embeddings in the same space as text. Strong on enterprise/document retrieval benchmarks. Pricing ~$0.12/M tokens. The "embed-english-v3.0" and "embed-multilingual-v3.0" remain available at ~$0.10/M.

### OpenAI text-embedding-3

Released January 2024 and unchanged through mid-2026. Two SKUs:

- **text-embedding-3-small**: 1536-dim (MRL to 512), $0.02/M tokens — still the cost leader among managed APIs
- **text-embedding-3-large**: 3072-dim (MRL to 256/1024), $0.13/M tokens

The 3-small is excellent value for cost-sensitive RAG when you don't need top-tier retrieval. 3-large is now outperformed on MMTEB by every other frontier vendor and most strong open models.

### Google gemini-embedding-001

Generally available in 2025, 3072-dim with MRL, 8K context. Pricing ~$0.15/M. Competitive with Cohere v4 on multilingual; Google has more aggressive batch pricing through Vertex.

## Open-Weight Models

### Qwen3-Embedding (Alibaba, mid-2025)

The current open-source state of the art. Three sizes: 0.6B, 4B, 8B. All Apache-2.0. Built on Qwen3 base, trained with both contrastive and instruction-tuned objectives. The 8B model is the top open-weight scorer on MMTEB and competitive with closed frontier on English retrieval. Supports MRL down to 768.

Why it matters: this is the first open model where self-hosting a 4B/8B embedder is unambiguously better quality than calling OpenAI's API. On a 3080 Ti the 4B model runs at ~2000 docs/sec batched in bf16 (it does fit — 4B params at bf16 is 8 GB plus activations).

### BGE family (BAAI, ongoing)

BGE-M3 (multilingual, multi-functional: dense + sparse + multi-vector in one model, 8K context) remains the most-deployed open embedder of 2024-2026, especially for hybrid search. BGE-multilingual-gemma2 (9B) pushes higher on quality but is heavier. BGE-EN-ICL adds in-context learning for few-shot retrieval. The small/base/large English variants (bge-small-en-v1.5 at 33M params, 384-dim) remain best-in-class for CPU/edge.

### Nomic Embed

nomic-embed-text-v1.5 (137M, 768-dim, 8K context, MRL) is the open-source reproducible baseline — fully open training data, code, and weights. nomic-embed-text-v2-moe (475M total, 305M active, 768-dim, multilingual, MRL) shipped 2025 with MoE architecture for efficient multilingual coverage. Strong default for self-hosted RAG when you want auditability and Apache-2.0.

### Mixedbread (mxbai)

mxbai-embed-large-v1 (335M, 1024-dim, MRL) is a small but strong English embedder. The 2025 mxbai-embed-2d-large-v1 introduces 2D MRL (truncate both layers and dimensions). Strong on BEIR; popular in retrieval-augmented finetuning pipelines.

### GTE (Alibaba, predecessors to Qwen3)

gte-Qwen2-7B-instruct held the MTEB top spot through 2024. gte-large-en-v1.5 (434M, 1024-dim, 8K context) is still a strong mid-size choice. Largely superseded by Qwen3-Embedding within Alibaba's own lineup.

### Stella & Jina

stella_en_1.5B_v5 with up to 8192-dim and very long context remains competitive. jina-embeddings-v3 (570M, multilingual, task-specific LoRAs at inference) is well-engineered for multi-task RAG where the same embedder serves classification, retrieval, and clustering.

## Multilingual Options

For non-English or multilingual RAG, the realistic options are:

- **BGE-M3** — 100+ languages, dense+sparse+multi-vector, 8K context, the workhorse
- **Cohere embed-v4** — strongest managed multilingual, 100+ languages
- **Qwen3-Embedding (any size)** — strong on Chinese/English/Arabic/code
- **nomic-embed-text-v2-moe** — Apache-2.0, ~100 languages, MoE efficiency
- **multilingual-e5-large-instruct** (intfloat, 560M) — solid open baseline
- **gemini-embedding-001** — Google's multilingual is competitive with Cohere

OpenAI text-embedding-3 is *technically* multilingual but underperforms all of the above on non-English; avoid for serious multilingual work.

## Dimension Trade-Offs and Matryoshka

Matryoshka Representation Learning is now table stakes — almost every 2025+ model supports truncation. The practical guidance from production deployments:

- **3072-dim full**: only justifiable if you have evidence your retrieval is dimension-bound. Mostly wasteful.
- **1024-1536 dim**: the sweet spot for most RAG. Voyage and Cohere both default here.
- **768 dim**: BERT-era standard; works well with bge/nomic and pgvector HNSW
- **512 dim**: MRL-truncated 3-small or voyage-3-large; ~95% of full quality at 1/3 the storage
- **256 dim**: aggressive truncation; usable with reranking on top; halves storage from 512
- **<256 dim**: int8 / binary quantization territory; ~3-5% quality loss but 32× storage win

For pgvector specifically: HNSW indexing degrades past 2000 dimensions in PG 16 and earlier (the index works but recall drops); PG 18 with the new vector ops handles 3072 better. If you're on a 3080 Ti running local embeddings into pgvector, target 1024 dim and use HNSW with m=16, ef_construction=64.

Binary quantization (Cohere supports natively, others via post-processing) gives 32× compression with ~3% MRR loss when paired with re-scoring of the top-100 candidates.

## Late Interaction & Hybrid

For high-stakes RAG (legal, medical, long documents) the 2025-2026 production pattern is:

1. Dense retrieval with a single-vector embedder (Voyage/BGE/Qwen3) — top-100
2. BM25 sparse retrieval merged via RRF — adds 1-3% recall, almost free
3. Late-interaction rerank with ColBERTv2 or a cross-encoder (Cohere Rerank v3.5, BGE-reranker-v2-m3, Voyage rerank-2) — top-10

ColBERT-style models (jina-colbert-v2, answerai-colbert-small) have matured. The compute cost is real but for production RAG over thousands of queries/day it's the dominant quality lever.

## Domain Adaptation

The 2025 consensus: don't fine-tune the embedder unless you have ≥10K labeled query/document pairs. Better paths:

1. **Instruction prefixes** — Most modern models (Qwen3, BGE, nomic, Voyage) accept task-specific instructions ("Represent this legal contract for retrieval: ..."). 2-5% improvement, zero training cost.
2. **Domain-specific managed models** — voyage-law-2, voyage-finance-2, voyage-code-3 outperform general models by 5-10% on their domains.
3. **LoRA on the last layers** — for true domain shift (e.g., genomics, patents). Use sentence-transformers + PEFT; needs careful negative mining.
4. **Hard negative mining + contrastive finetune** — only with ≥50K pairs; otherwise you'll overfit.

Synthetic data for domain adaptation: generate query/doc pairs with a strong LLM, filter with an LLM judge, then contrastive train. This works but be aware of the contamination risk noted in the lab CLAUDE.md — you cannot evaluate the adapted embedder on data derived from itself.

## Costs at Realistic Scale

For a RAG corpus of 10M documents averaging 500 tokens, indexed once and queried 100K times/month at 50 tokens/query:

- **Indexing (5B tokens)**: text-embedding-3-small $100, voyage-3.5 $300, Cohere v4 $600, voyage-3-large $900, gemini-001 $750
- **Query traffic (5M tokens/mo)**: text-embedding-3-small $0.10, voyage-3.5 $0.30, others proportionally
- **Self-hosted Qwen3-Embedding-4B** on the 3080 Ti: electricity-bound (~$5/mo at 100% duty cycle, realistically <$1)

The break-even for self-hosting versus voyage-3-large is around 1-2M indexed documents if you already have the GPU. Below that, managed APIs win on engineering time alone.

## Practical Recommendations

For the lab's deployable local agent thesis:

- **Default local embedder for RAG packages (lab-rag)**: Qwen3-Embedding-4B at 1024-dim truncated, or BGE-M3 if you need hybrid dense+sparse in one model
- **Lightweight / edge**: bge-small-en-v1.5 or nomic-embed-text-v1.5
- **Multilingual**: BGE-M3 or nomic-embed-text-v2-moe
- **Code retrieval**: voyage-code-3 (managed) or Qwen3-Embedding-4B with code-specific instruction prefix
- **When latency matters more than nuance**: text-embedding-3-small at 512-dim truncated

The retrieval quality ceiling moved up about 8-10 nDCG points on BEIR between 2024 and mid-2026, driven mostly by Qwen3, Voyage-3, and Cohere v4. The cost floor stayed flat — OpenAI's 3-small is still $0.02/M and nothing managed undercuts it. Choose accordingly: pay for quality at the frontier or self-host Qwen3/BGE for free quality, but stop defaulting to text-embedding-3-large — it's no longer competitive on either axis.
