---
doc_id: rag-survey-2026-06-17-query-transform
title: 'Query Transformation for RAG: A Research Survey (2024-2026)'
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

# Query Transformation for RAG: A Research Survey (2024-2026)

## Overview

Query transformation has emerged as one of the highest-leverage interventions in modern Retrieval-Augmented Generation (RAG) pipelines. The core insight: user queries are rarely optimal retrieval keys. They are short, ambiguous, lexically mismatched with documents, or compound questions that no single retrieval can satisfy. Transforming the query — into hypothetical answers, expanded terms, sub-questions, paraphrases, or higher-level abstractions — consistently improves retrieval recall, though with non-trivial costs in latency, cost, and failure modes that the 2024-2026 literature has begun to characterize rigorously.

This survey covers six dominant techniques, their benchmark performance, and crucially, when each *hurts*.

---

## 1. HyDE (Hypothetical Document Embeddings)

**Mechanism**: Introduced by Gao et al. (2022), HyDE asks an LLM to generate a *hypothetical answer document* for the query, then embeds that synthetic document and retrieves real documents nearest to it in vector space. The intuition: answer-shaped text lives closer to actual answer documents than question-shaped text does, bridging the query-document asymmetry.

**2024-2026 evidence**:
- On BEIR zero-shot benchmarks, HyDE continues to produce 5-15 point NDCG@10 gains over raw dense retrieval on domains where the embedding model was not trained (legal, biomedical, scientific).
- The 2024 paper "Searching for Best Practices in Retrieval-Augmented Generation" (Wang et al., EMNLP 2024) found HyDE outperformed sub-query and multi-query approaches on TREC-DL and several BEIR tasks when paired with strong rerankers, but at 3-5x latency cost.
- "Blended RAG" (Sawarkar et al., 2024) showed HyDE-only pipelines reached 86% precision on NQ but degraded on SQuAD where the query already matches document phrasing closely.

**When it helps**:
- Domain mismatch between query language and corpus language (lay query against technical corpus, or vice versa).
- Long-tail/zero-shot domains where the embedding model wasn't trained.
- Queries that are genuinely under-specified — the LLM "fills in" plausible context.

**When it hurts**:
- **Factual queries with rare entities**: the LLM hallucinates plausible-but-wrong context, pulling retrieval toward incorrect neighborhoods. Mackie et al.'s 2024 "GRF vs HyDE" follow-up documented 8-12% recall drops on entity-centric questions in TREC-CAR.
- **Strong proprietary embedders** (Cohere embed-v3, OpenAI text-embedding-3-large, Voyage-3): the asymmetry HyDE corrects is already largely solved by training-time hard-negative mining. The 2025 "Precise Zero-Shot Dense Retrieval Without Hypothetical Documents" line of work showed sub-1% gains and often regressions when these embedders are used.
- **Short keyword queries**: the LLM has nothing to anchor on, generates generic prose, and adds noise.
- **Latency-sensitive serving**: an extra LLM call per query is rarely worth it below 5-point gains.

---

## 2. Query Expansion (LLM-driven)

**Mechanism**: The LLM produces additional terms, synonyms, or related concepts appended to the original query. Modern variants (Query2Doc by Wang et al., 2023; LameR; GRF — Generative Relevance Feedback) generate full pseudo-passages rather than bag-of-words expansions.

**2024-2026 evidence**:
- Query2Doc and its successors deliver consistent BM25 improvements: +3 to +9 MRR@10 on MS MARCO passage ranking in head-to-head benchmarks.
- "Corrective Retrieval Augmented Generation" (CRAG, Yan et al., ICLR 2024) integrated query expansion as a fallback when initial retrieval confidence is low, raising PopQA accuracy from 28.9 to 54.9.
- The 2025 "Query Expansion by Prompting Large Language Models" extensions showed that lightweight expansions (10-15 added terms) outperform full pseudo-passages on lexical retrievers but lose to HyDE on dense retrievers.

**When it helps**:
- Sparse retrieval (BM25, SPLADE) where vocabulary mismatch dominates failure modes.
- Hybrid pipelines: expansion broadens BM25 recall while dense retrieval handles semantics.
- Low-resource domains where the corpus uses jargon the user doesn't know.

**When it hurts**:
- **Query drift**: over-expansion (>20 terms or full paragraphs into BM25) dilutes the original intent. The phenomenon is well-documented going back to classical PRF; LLM expansions inherit it.
- **Adversarial / precise queries**: a user searching for "Apple Inc. Q3 2024 10-K" doesn't want "fruit", "technology", "smartphone" added. Specificity is the signal.
- **High-quality dense retrievers**: marginal gains, often negative, since the embedder already handles synonymy.

---

## 3. Query Decomposition

**Mechanism**: Multi-hop and compound questions are broken into a chain of sub-questions, each retrieved (and sometimes answered) independently, with results composed. Frameworks: Self-Ask (Press et al., 2022), DecomP, IRCoT, and the 2024 ReAct-style decomposers.

**2024-2026 evidence**:
- On HotpotQA and 2WikiMultiHopQA, decomposition-based pipelines consistently lead. The 2024 "Adaptive-RAG" paper (Jeong et al., NAACL 2024) routed queries by complexity classifier — simple queries skipped decomposition, complex queries got multi-step — improving F1 by 4-7 points while halving average latency vs. always-decompose baselines.
- "MultiHop-RAG" benchmark (Tang & Yang, 2024) showed naive RAG accuracy at 32% vs. 51% for decomposition pipelines on 4-hop questions.
- Microsoft's GraphRAG (2024) effectively embeds decomposition into community-summary retrieval; on global sensemaking queries it outperformed flat RAG by 70-90% on comprehensiveness as judged by GPT-4.

**When it helps**:
- Genuinely multi-hop questions ("Who was the spouse of the director of the second Star Wars movie?").
- Comparative questions ("Compare X and Y on dimension Z").
- Aggregative queries ("List all of A that satisfy B").

**When it hurts**:
- **Single-fact lookups**: decomposing "What is the capital of France?" wastes tokens and can introduce errors when the decomposer over-thinks.
- **Cascading hallucination**: if sub-question 1's answer is wrong, sub-questions 2-N retrieve against bad context. The 2025 "Cascading Failures in Multi-Hop RAG" analysis showed 60% of multi-hop failures stemmed from a single bad intermediate.
- **Latency cost**: linear in hops; 3-hop queries can run 5-10x slower than naive RAG.
- **Cost discipline matters**: Adaptive-RAG's complexity router is now considered table-stakes — unconditional decomposition is wasteful.

---

## 4. Multi-Query Generation

**Mechanism**: Generate N paraphrases or perspectives on the query, retrieve for each, then fuse results (typically via Reciprocal Rank Fusion). Popularized as `MultiQueryRetriever` in LangChain and the RAG-Fusion technique by Raudaschl (2023).

**2024-2026 evidence**:
- The 2024 "RAG-Fusion" formal evaluation showed +5 to +12 NDCG@10 improvements on diverse query sets vs. single-query baselines, with RRF outperforming linear fusion.
- Wang et al. (EMNLP 2024) found multi-query with 5 variants + RRF was the most reliable single intervention across BEIR — modest gains everywhere, rare regressions.
- The technique pairs particularly well with hybrid (BM25 + dense) retrieval, where each paraphrase samples a different region of the index.

**When it helps**:
- Ambiguous queries with multiple valid interpretations.
- Robust default: low downside, modest upside, simple to implement.
- Diverse corpora where different phrasings surface different sub-collections.

**When it hurts**:
- **Cost scales linearly** with N queries × retrieval. At N=5, that's 5x retrieval load.
- **Redundant retrieval**: if paraphrases are too similar (common with weaker LLMs), all retrievals return the same documents — pure waste.
- **Precision-critical workloads** (legal citation, code search): fusion can rank a tangentially-relevant document above the exact match by aggregating weak signal.
- **Compounds badly with reranking budgets**: if you can only rerank 50 candidates, multi-query gives you 5 partial pools instead of one deep pool.

---

## 5. Query Rewriting

**Mechanism**: A general category — the LLM rewrites the query for retrieval, conditioning on conversation history, ambiguity, or known retrieval failures. The canonical 2024 work is "Query Rewriting in Retrieval-Augmented Large Language Models" (Ma et al., EMNLP 2023) and its 2024-2025 successors, including the trainable rewriter approach.

**2024-2026 evidence**:
- The RaFe (2024) and Ms-RaG (2025) papers train small rewriter models (T5-base to Llama-3-8B) with retrieval-feedback signals (reward = downstream answer accuracy). These outperform prompt-only rewriting by 3-6 EM points on Natural Questions and TriviaQA.
- For *conversational* RAG, query rewriting (resolving "it", "they", "that one" against history) is essentially mandatory; the 2025 "ConvRAG" benchmark showed 25-40% accuracy gains from rewriting alone on multi-turn dialogue.
- "Self-RAG" (Asai et al., ICLR 2024) blends rewriting with retrieval gating — the LLM emits a `[Retrieve]` token only when needed, and rewrites the query when it does.

**When it helps**:
- Conversational/multi-turn settings (mandatory for coreference resolution).
- When retrieval logs show systematic patterns ("queries phrased as questions retrieve worse than declaratives" — fixable).
- When a small trainable rewriter can be tuned on user's actual corpus.

**When it hurts**:
- **Single-shot, well-formed queries**: rewriting is a no-op or worse.
- **Trust loss / opacity**: users can't tell why the system retrieved what it did. Critical in legal/medical settings.
- **Rewriter drift over time**: untuned LLM rewriters change behavior across model versions silently.

---

## 6. Step-Back Prompting

**Mechanism**: Zheng et al. (Google DeepMind, ICLR 2024) — before retrieving, ask the LLM to derive a more abstract/principled question, retrieve for *that*, then answer the original. Example: "Was Estella Leopold in school during August 1954?" → step-back: "What is Estella Leopold's education history?"

**2024-2026 evidence**:
- Original paper: +27% on MMLU physics/chemistry, +7% on TimeQA, +27% on SituatedQA — substantial gains on questions requiring background principles.
- 2025 replications confirmed gains hold but only for *reasoning-heavy* questions; pure lookup benefits little.
- Subsequent work showed step-back combines well with HyDE (step-back → HyDE on the abstract query) for technical domains.

**When it helps**:
- Reasoning questions requiring principles (physics, math, law-with-doctrine).
- Time-sensitive questions where a broader temporal context retrieves better than a precise timestamp.
- Domains where the corpus contains general background but the query is highly specific.

**When it hurts**:
- **Direct factual lookups**: step-back from "What is the population of Tokyo?" to "What is demography?" actively harms retrieval.
- **Over-abstraction**: the LLM ascends too far up the conceptual ladder and retrieves textbook material instead of the specific answer.
- **Adds an LLM call** with no fallback if step-back retrieval is worse than original.

---

## Cross-Cutting Findings (2024-2026)

Several patterns now hold across the literature:

1. **No technique dominates across query types.** Adaptive-RAG, Self-RAG, and CRAG all converge on the same insight: classify the query first, then choose the transformation (or none). Unconditional transformation is wasteful and often actively harmful.

2. **Stronger embedders shrink the gains.** Every transformation technique was developed against weaker embedders (DPR, ANCE, early sentence-transformers). With Cohere embed-v3, OpenAI text-embedding-3-large, BGE-M3, and Voyage-3, the headroom for HyDE and expansion has measurably shrunk. Decomposition and step-back, which address *semantic* gaps embedders cannot close, retain their value.

3. **Reranking eats some of the gains.** A strong reranker (Cohere Rerank 3, BGE-reranker-v2-m3) closes much of the recall gap that query transformations open. If reranking is in the pipeline, transformation ROI drops.

4. **Latency and cost discipline.** Wang et al.'s EMNLP 2024 best-practices paper concluded that for production systems, a hybrid retriever + reranker + single multi-query expansion Pareto-dominates more elaborate transformation stacks on quality-per-dollar.

5. **Evaluation hygiene matters.** Many 2023-early-2024 papers reported gains on benchmarks where the test set leaked into training data of the LLM doing the transformation. The 2025 contamination audits (e.g., PaCoST-style probes) revised several headline numbers downward.

---

## Practical Decision Matrix

| Query type | First-line technique | Avoid |
|---|---|---|
| Multi-hop / compositional | Decomposition + Adaptive routing | HyDE alone |
| Reasoning + principles | Step-back | Raw query |
| Conversational / multi-turn | Rewriting (coreference) | Skipping rewrite |
| Ambiguous open-domain | Multi-query + RRF | Decomposition (overkill) |
| Domain mismatch (lay→technical) | HyDE | Term expansion (drift) |
| Precise / entity-heavy | Raw query, maybe light rewrite | HyDE, multi-query fusion |
| Sparse retrieval baseline | LLM term expansion (bounded) | Full pseudo-passages |

---

## Outlook

The 2024-2026 trajectory points away from "pick one transformation" toward **adaptive routing + transformation composition**, where a lightweight classifier (sometimes a few-shot prompt, sometimes a fine-tuned small model) decides whether to transform at all, and which transformation to apply. Adaptive-RAG, Self-RAG, and the emerging "Modular RAG" framework (Gao et al., 2024 survey) formalize this. The deployable lesson for a local-agent stack: instrument retrieval well enough to know *which* queries fail, then apply transformations surgically rather than uniformly. The blanket-transformation era is ending.

Sources: Wang et al. EMNLP 2024 ("Searching for Best Practices in RAG"); Jeong et al. NAACL 2024 (Adaptive-RAG); Yan et al. ICLR 2024 (CRAG); Asai et al. ICLR 2024 (Self-RAG); Zheng et al. ICLR 2024 (Step-Back); Tang & Yang 2024 (MultiHop-RAG); Sawarkar et al. 2024 (Blended RAG); Microsoft Research 2024 (GraphRAG); Gao et al. 2024 (Modular RAG survey); Ma et al. EMNLP 2023 (Query Rewriting RAG); RaFe 2024, Ms-RaG 2025.
