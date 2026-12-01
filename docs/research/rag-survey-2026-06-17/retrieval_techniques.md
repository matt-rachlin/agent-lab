---
doc_id: rag-survey-2026-06-17-retrieval-techniques
title: 'Retrieval Techniques for RAG: A 2025-2026 Survey'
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

# Retrieval Techniques for RAG: A 2025-2026 Survey

Retrieval is the rate-limiter for RAG quality. A generator can only be as good as the passages it sees, and the gap between "naive retrieval" and "well-tuned retrieval" is routinely 10-20 nDCG@10 points on out-of-domain benchmarks. This survey walks the modern stack — lexical baselines, dense bi-encoders, learned sparse, late-interaction, hybrid fusion, and the multi-vector / instruction-tuned frontier — and compares them empirically on BEIR and MTEB.

---

## 1. BM25: the stubborn baseline

BM25 (Robertson & Zaragoza, 2009) remains the lexical baseline because it is cheap, exact-match, and embarrassingly hard to beat out-of-domain. The scoring function combines TF saturation and IDF weighting with length normalization (`k1≈1.2`, `b≈0.75`). On BEIR (Thakur et al., NeurIPS 2021 D&B), BM25 averages nDCG@10 ≈ 0.428 across 18 zero-shot tasks and outperforms most early dense models on niche corpora (BioASQ, Touché, Trec-COVID).

Practical notes:
- **Pyserini** and **Anserini** (Lucene-backed) are the reference implementations. **bm25s** (Lù, 2024) gives a ~500× speedup in pure Python.
- BM25 is the canonical first-stage retriever in two-stage pipelines and the lexical leg of hybrid retrieval. In 2025, BM25 + a strong reranker still wins on enterprise corpora with rare entities and acronyms — the signal a dense encoder smears away.

The lesson the field re-learns every year: do not skip BM25.

---

## 2. Dense retrieval: bi-encoders

A bi-encoder embeds query and passage independently into a shared vector space; relevance is inner product or cosine. Training is contrastive — InfoNCE loss with in-batch negatives plus mined hard negatives.

**Lineage:**
- **DPR** (Karpukhin et al., EMNLP 2020) — BERT-base bi-encoder trained on NQ; established the recipe.
- **ANCE** (Xiong et al., ICLR 2021) — asynchronous hard-negative mining from the index itself.
- **Contriever** (Izacard et al., TMLR 2022) — unsupervised contrastive pretraining; first dense model competitive with BM25 in true zero-shot.
- **GTR / Sentence-T5** (Ni et al., 2022) — encoder-only T5 backbones, scaling to 4.8B params helped OOD.
- **E5** (Wang et al., 2022) and **BGE** (Xiao et al., 2023) — weakly-supervised pretraining on web text pairs + supervised finetuning. BGE-large-en-v1.5 hit MTEB ≈ 64.2 and was the open-source default through mid-2024.

**2024-2026 frontier — instruction-tuned and LLM-decoder encoders:**
- **E5-Mistral-7B-Instruct** (Wang et al., 2024) — synthetic-data instruction tuning of Mistral-7B as an embedder; MTEB ≈ 66.6, top of leaderboard for most of 2024.
- **NV-Embed-v2** (Lee et al., NVIDIA, 2024) — Mistral-7B with latent-attention pooling, two-stage contrastive instruction tuning; MTEB ≈ 72.3, held #1 into 2025.
- **Stella, GTE-Qwen2, SFR-Embedding-2_R, Linq-Embed-Mistral, gte-Qwen2-7B-instruct** — all push the 7B-decoder-as-encoder pattern; MTEB now clusters at 70-73 for top models.
- **Voyage-3, Cohere Embed v3, OpenAI text-embedding-3-large, Gemini embedding-001** — closed-source leaders; Voyage-3-large and Gemini text-embedding sit at the top of MTEB v2 in early 2026.
- **Matryoshka Representation Learning** (Kusupati et al., 2022; productionized in `text-embedding-3-*` and `nomic-embed-text-v1.5`) trains nested dimensions (e.g., 64 / 128 / 256 / 512 / 1024 / 1536) so a single model serves both cheap coarse search and high-fidelity rerank.

**The MTEB v2 caveat (Enevoldsen et al., 2025):** the original MTEB has been heavily over-fit. MTEB v2 (MMTEB) covers 1000+ tasks across 250+ languages and shows the leaderboard reshuffles substantially — many "leaders" on the old benchmark fall 5-10 ranks. Treat any single number as a noisy estimate.

Costs: a 7B bi-encoder is ~14 GB in bf16 just for the encoder. For a 12 GB GPU like the Ampere 3080 Ti, this means quantized inference (Q4/Q5 GGUF) or staying on the 110M-560M tier (bge-large, gte-large, snowflake-arctic-embed). On the Ampere class, `bge-m3` (568M) and `snowflake-arctic-embed-l-v2.0` are the practical sweet spot — multilingual, instruction-aware, and they fit comfortably.

---

## 3. Learned sparse retrieval: SPLADE, uniCOIL

Sparse learned retrieval keeps the inverted-index efficiency of BM25 but learns the term weights with a transformer. Each token in the vocabulary gets a (mostly zero) weight; the score is a sparse dot product.

- **uniCOIL** (Lin & Ma, 2021) — distills DeepImpact into a single weight per token via BERT; runs on a standard inverted index.
- **SPLADE / SPLADE-v2 / SPLADE++** (Formal, Lassance, Piwowarski, Clinchant, SIGIR 2021-2022) — uses BERT's MLM head with log-saturation and FLOPS regularization to produce sparse expansions. SPLADE++ (`naver/splade-cocondenser-ensembledistil`) was the first sparse model to clearly beat BM25 across all of BEIR (≈ 0.50 average nDCG@10 vs BM25's 0.428).
- **SPLADE-v3** (Lassance et al., 2024) and **SPLADE-Doc** (asymmetric — query encoded cheaply, doc encoded once at index time) push latency down further.
- **Pisa** and **Seismic** (Bruch et al., SIGIR 2024) make sparse retrieval scale: Seismic gives sub-millisecond latency on MS MARCO-scale sparse indexes by clustering posting lists.

Why sparse remains compelling in 2026:
- **Interpretability** — you can read off which tokens carried the score.
- **Index reuse** — drops into Elasticsearch / Pisa / Qdrant's hybrid mode.
- **Zero-shot transfer** — SPLADE++ generalizes better than DPR-style dense on truly out-of-domain BEIR slices.
- **Hybrid robustness** — when fused with a dense model, the lexical-precise leg catches the long-tail terms the dense model averages away.

Limitation: SPLADE's FLOPS regularizer trades effectiveness for sparsity; on web-scale, the regularization hyperparameters are finicky and require periodic retraining as the corpus drifts.

---

## 4. ColBERT and late-interaction

**ColBERT** (Khattab & Zaharia, SIGIR 2020) and **ColBERTv2** (Santhanam et al., NAACL 2022) keep one vector per token rather than collapsing to a single document vector. Scoring is MaxSim: for each query token, take the max cosine over all document tokens, then sum.

This *late interaction* preserves fine-grained term matching that bi-encoders smear, while staying offline-precomputable (unlike full cross-encoders). On BEIR, ColBERTv2 averages nDCG@10 ≈ 0.499, comfortably above DPR-class single-vector models and competitive with much larger 7B bi-encoders.

**Engineering reality:**
- A naive ColBERTv2 index is ~100-200 bytes/token vs ~3-4 bytes/token for a quantized single-vector index. ColBERTv2's residual compression brings it to ~36 bytes/token; PLAID (Santhanam et al., 2022) further centroidizes for fast ANN.
- **Stanford ColBERT** + **RAGatouille** (Clavié, 2024) made this stack genuinely accessible — RAGatouille is the de-facto wrapper.
- **JaColBERTv2.5** (Clavié, 2024) and **JinaColBERT-v2** (2024) extend the recipe multilingual and to longer contexts (8K).
- **ColPali** (Faysse et al., 2024) and **ColQwen2** (2025) apply late interaction to *visual documents* — embed page screenshots directly, MaxSim over visual patches. State-of-the-art on the ViDoRe benchmark and one of the most consequential 2024-2025 developments for document RAG. Replaces the brittle OCR → chunk → embed pipeline.

Late interaction is the default choice when (a) the corpus is small-to-medium (≤ tens of millions of docs), (b) precision matters more than recall, or (c) the documents are visually structured (forms, scientific papers, slide decks).

---

## 5. Hybrid retrieval

Empirically the single most reliable win is to combine a lexical leg (BM25 or SPLADE) and a dense leg, then fuse.

**Fusion methods, ranked by how often they win in practice:**
1. **Reciprocal Rank Fusion (RRF)** (Cormack et al., SIGIR 2009) — `score = Σ 1/(k + rank_i)`, `k≈60`. No score normalization, no tuning. Boring and excellent.
2. **Weighted score sum** — needs min-max or z-score normalization per leg; gives ~1-2 nDCG@10 over RRF when tuned per task, but tuning across BEIR splits rarely transfers.
3. **Learned fusion** (CombSUM + per-query weights, or a small reranker over the union) — best ceiling, most operational overhead.

The Thakur et al. (2024) reproducibility study on BEIR confirms: BM25 + a strong dense model with RRF beats either alone on 15/18 datasets. The same paper finds hybrid + reranker is the BEIR Pareto frontier through 2024.

**Two-stage with reranker** is the production default in 2026:
- Stage 1: hybrid retrieve top-100 (BM25/SPLADE + dense, RRF-fused).
- Stage 2: cross-encoder rerank to top-10.
- Top open rerankers (early 2026): `bge-reranker-v2-m3`, `mxbai-rerank-large-v2`, `Qwen3-Reranker-8B`, `jina-reranker-v2-base-multilingual`. Closed: Cohere Rerank v3.5, Voyage rerank-2.

A 350M cross-encoder reranker on top-100 typically adds 3-6 nDCG@10 over the retriever alone and is the highest-leverage single component in a RAG stack.

---

## 6. DRAGON and distillation-as-a-recipe

**DRAGON** (Lin et al., EMNLP 2023) — *Diverse Augmentation towards Generalizable Dense Retrieval* — is the dense-retrieval recipe that closed much of the OOD gap without scaling parameters. Two ingredients:

1. **Diverse query augmentation** — generate paraphrased queries via a mix of techniques (cropping, T5 doc2query, LLM rewriting) so the model sees many surface forms per relevant pair.
2. **Progressive distillation** — distill from an ensemble of teachers (cross-encoder + ColBERT + sparse) rather than a single one, with hard-negative mining from each teacher.

DRAGON-RoBERTa-base matches or beats much larger models on BEIR (avg ≈ 0.466) and was the cleanest demonstration that *data recipe > parameter count* for dense retrieval at the 100M scale. The lineage is visible in BGE, GTE, Snowflake Arctic, and most 2024-2025 open embedders — diverse queries plus multi-teacher distillation is now table stakes.

The 2025 successor pattern (visible in Snowflake Arctic Embed v2.0, NV-Embed-v2, gte-Qwen2): an LLM (often the same backbone) synthesizes hundreds of millions of diverse query-document pairs and labels them with relevance, then a contrastive student distills. The training mix is now dominated by synthetic data — closer to instruction tuning than to traditional IR supervision.

---

## 7. Empirical comparison (BEIR nDCG@10, illustrative)

Numbers averaged across the 13-18 public BEIR tasks; "official" scores from each paper plus the BEIR-leaderboard reproductions. Take any single number ±0.01.

| Method | Params | BEIR avg | Notes |
|---|---:|---:|---|
| BM25 (tuned) | — | 0.428 | Stubborn baseline |
| DPR (single-domain NQ) | 110M | 0.295 | Catastrophic OOD |
| ANCE | 110M | 0.405 | First competitive dense |
| Contriever-FT | 110M | 0.466 | Unsupervised pretrain helps |
| DRAGON+ | 110M | 0.466 | Distillation recipe |
| ColBERTv2 | 110M | 0.499 | Late interaction wins |
| SPLADE++ ED | 110M | 0.500 | Sparse beats single-vector dense |
| BGE-large-en-v1.5 | 335M | 0.541 | 2023 open SOTA |
| GTE-large-v1.5 | 434M | 0.557 | |
| E5-Mistral-7B-instruct | 7B | 0.566 | First LLM-as-encoder |
| NV-Embed-v2 | 7B | 0.591 | Latent attention pooling |
| Hybrid (BM25 + BGE) + RRF | 335M | ~0.57 | Cheap operational win |
| Hybrid + cross-encoder rerank | +350M | ~0.60-0.62 | Production default |

A few caveats worth being explicit about: BEIR is now contaminated for any model whose training data includes MS MARCO-derived synthetic pairs, which is most 2024+ embedders; MTEB v2 / MMTEB (Enevoldsen et al., 2025) is a better current yardstick; and the relative ordering on a specific enterprise corpus is often very different from the leaderboard.

---

## 8. The 2025-2026 SOTA picture

The frontier is converging on a few patterns:

1. **LLM-decoders as embedders.** 7B Mistral / Qwen2 / Llama-3 base, with instruction prefixes, latent-attention or last-token pooling, and contrastive instruction tuning on hundreds of millions of synthetic pairs. NV-Embed-v2, gte-Qwen2-7B-instruct, SFR-Embedding-2_R, Linq-Embed-Mistral, Voyage-3-large, Gemini embedding-001. MTEB v2 leaders cluster at 70-73.
2. **Matryoshka everywhere.** Single model serves 64-d coarse and 1024-d fine; no need to maintain separate indexes for cost tiers.
3. **Multi-vector / late interaction for vision.** ColPali, ColQwen2, vDR-rerank — embed document screenshots, MaxSim retrieve, no OCR. This is genuinely new and is replacing OCR pipelines in production.
4. **Long context retrievers.** 8K-32K token chunks (BGE-M3, Jina-v3, Snowflake Arctic-L-v2) reduce the chunk-size tax. Combined with late-chunking (Günther et al., 2024) — embed the full doc once, pool per chunk afterward — context loss across chunk boundaries is much reduced.
5. **Reasoning retrievers.** Models like ReasonIR (2025) finetuned to reward multi-step reasoning over surface similarity. Help on BRIGHT (a deliberately reasoning-heavy benchmark where BM25 still beats most dense models — a sobering result).
6. **Agentic / iterative retrieval.** Self-RAG (Asai et al., 2024), CRAG (Yan et al., 2024), GraphRAG (Edge et al., Microsoft, 2024), HippoRAG (Gutiérrez et al., NeurIPS 2024), and HippoRAG 2 (2025). The retriever is no longer a single query → top-k; it's a loop with verification, query rewriting, and graph traversal. For knowledge-intensive multi-hop QA (MuSiQue, HotpotQA-multi-hop), graph-augmented retrieval beats flat dense by 10-20 EM points.

For the Ampere-class 12 GB GPU practical default in early 2026:

- **Index:** Qdrant or LanceDB, hybrid (dense + SPLADE).
- **Dense leg:** `bge-m3` (568M, multilingual, 8K context, multi-vector capable) or `snowflake-arctic-embed-l-v2.0`.
- **Sparse leg:** `splade-v3` or BM25 via `bm25s`.
- **Fusion:** RRF, `k=60`.
- **Rerank:** `bge-reranker-v2-m3` on top-100.
- **For visual docs:** ColQwen2 + RAGatouille.

This stack reproducibly hits BEIR ≈ 0.60-0.62 with a single GPU and is the right defensible default. The marginal nDCG from chasing a 7B encoder is rarely worth the 5-10× index + serving cost on this hardware.

---

## References (selected)

- Robertson & Zaragoza (2009). *The Probabilistic Relevance Framework: BM25 and Beyond.*
- Karpukhin et al. (EMNLP 2020). *Dense Passage Retrieval for Open-Domain Question Answering.*
- Khattab & Zaharia (SIGIR 2020). *ColBERT.* Santhanam et al. (NAACL 2022). *ColBERTv2.*
- Formal et al. (SIGIR 2021, 2022). *SPLADE / SPLADE++.* Lassance et al. (2024). *SPLADE-v3.*
- Thakur et al. (NeurIPS 2021 D&B). *BEIR.* Thakur et al. (2024). *BEIR Reproducibility.*
- Izacard et al. (TMLR 2022). *Contriever.*
- Xiao et al. (2023). *BGE / C-Pack.* Wang et al. (2022, 2024). *E5 / E5-Mistral.*
- Lin et al. (EMNLP 2023). *DRAGON.*
- Lee et al. (2024). *NV-Embed-v2.*
- Kusupati et al. (2022). *Matryoshka Representation Learning.*
- Cormack et al. (SIGIR 2009). *Reciprocal Rank Fusion.*
- Faysse et al. (2024). *ColPali.*
- Enevoldsen et al. (2025). *MMTEB / MTEB v2.*
- Asai et al. (2024). *Self-RAG.* Edge et al. (2024). *GraphRAG.* Gutiérrez et al. (NeurIPS 2024). *HippoRAG.*
- Bruch et al. (SIGIR 2024). *Seismic.*
- Günther et al. (2024). *Late Chunking.*
