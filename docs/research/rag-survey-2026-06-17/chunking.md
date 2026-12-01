---
doc_id: rag-survey-2026-06-17-chunking
title: 'Chunking Strategies for RAG: A Research Survey'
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

# Chunking Strategies for RAG: A Research Survey

## 1. Why Chunking Is the Hidden Lever

Retrieval-augmented generation (RAG) systems live or die on what the retriever puts in front of the generator. The chunk is the atomic unit of retrieval — too large and recall degrades because embeddings average away the relevant signal; too small and chunks lose the context needed to be interpretable. Empirical work through 2024-2026 has converged on a sharper claim: chunking is not preprocessing, it is a core architectural decision that interacts with embedding choice, reranker behavior, and the generator's context window. The Chroma "Evaluating Chunking Strategies for Retrieval" technical report (Smith & Troynikov, 2024) showed that chunking choice can swing nDCG@10 by 9-15 points on the same corpus and same embedding model, dwarfing the gap between mid-tier embedders.

This survey covers six families: fixed-size, recursive/semantic, hierarchical, Anthropic's contextual retrieval, late chunking, and propositional chunking. For each we cover mechanism, empirical evidence, cost, and when to use it.

## 2. Fixed-Size Chunking

**Mechanism.** Split text every N tokens (or characters), often with a fixed overlap (e.g., 10-20%). LangChain's `CharacterTextSplitter` and LlamaIndex's `SentenceSplitter` with hard token caps are the canonical implementations.

**Why it persists.** It is deterministic, embarrassingly parallel, and decouples chunking time from corpus size. For homogeneous corpora (web crawl, transcripts, customer support tickets) it is competitive — the Chroma report found fixed-size at 400-800 tokens with 100-token overlap was within 2 nDCG points of recursive splitting on three of five corpora.

**Failure modes.** Boundaries fall inside sentences and equations. Tables get sliced across chunks. Code blocks get split mid-function. For dense technical content (papers, contracts, source code) the degradation is severe — Chroma reported a 7-11 point nDCG drop versus recursive splitting on the academic-papers corpus.

**Heuristics.** Default to 512 tokens with 64-token overlap for general English prose with a modern long-context embedder (text-embedding-3-large, voyage-3, BGE-M3). Drop to 256 tokens if you are stuck with a 512-token-context embedder and need overlap headroom. Never go below 128 tokens — embeddings of very short spans collapse toward a "topic centroid" and lose discriminative power.

## 3. Recursive and Semantic Chunking

**Recursive.** Split on a priority list of separators — `\n\n`, `\n`, `. `, ` `, `` — falling through to finer separators only when a chunk exceeds the size budget. LangChain's `RecursiveCharacterTextSplitter` is the reference implementation. It respects paragraph structure while still bounding chunk size.

**Semantic.** Replace fixed boundaries with embedding-similarity boundaries. Greg Kamradt's "5 Levels of Text Splitting" (2024) popularized the approach: embed each sentence, compute cosine distance between adjacent sentences, place a break where distance exceeds a percentile threshold (typically the 95th). LlamaIndex's `SemanticSplitterNodeParser` and LangChain's experimental `SemanticChunker` ship this.

**Empirical picture.** Semantic chunking sounds principled but is unreliable in practice. Qu et al., "Is Semantic Chunking Worth the Computational Cost?" (NAACL 2025) ran controlled comparisons across three retrieval tasks (document retrieval, evidence retrieval, answer-span retrieval) and found semantic chunking did not significantly outperform fixed-size chunking, while costing 10-30× more compute per document. The Chroma report agrees — semantic chunking won on one corpus (legal contracts with abrupt clause changes) and lost on the rest.

**Heuristics.** Use recursive splitting as the default. Reach for semantic only when boundaries genuinely matter and recursive misses them — long-form interviews, narrative documents without paragraph structure, code with mixed prose and snippets. Tune the percentile threshold; 95th is a starting point, not a law.

## 4. Hierarchical (Parent-Child / Multi-Granularity)

**Mechanism.** Maintain multiple chunk sizes from the same document. Embed and retrieve over small chunks (e.g., sentences or 128-token spans) for precision, then return the parent chunk (paragraph or 1024-token span) or the full document section to the generator for context. LlamaIndex calls this `AutoMergingRetriever`; LangChain calls it `ParentDocumentRetriever`. A common variant: retrieve at 256 tokens, expand to 1024-token windows.

**Why it works.** Decouples the embedding objective (find the right sentence) from the generation objective (give the model enough context to answer). It is the highest-leverage cheap improvement most RAG systems can make — Pinecone's 2024 production benchmark (their public "RAG eval harness" post) showed parent-child retrieval lifting answer accuracy 6-9 points over flat chunking with the same embedder.

**Cost.** ~1.2-1.5× storage (you embed small chunks but store parent text). Negligible query-time cost since expansion is a lookup, not a re-embed.

**Heuristics.** Default to small=256, parent=1024 with paragraph-aligned parents. For corpora with strong document structure (manuals, API docs, legal contracts), align parents to natural sections (H2 headings, contract articles) rather than fixed sizes. Pair with reranking — hierarchical retrieval inflates recall, and a reranker recovers precision.

## 5. Contextual Retrieval (Anthropic, 2024)

**Mechanism.** Before embedding each chunk, prepend a 50-100 token "situating context" generated by an LLM that explains where the chunk sits in the larger document. Anthropic's September 2024 release ("Introducing Contextual Retrieval", anthropic.com/news) ships the prompt:

> "Here is the chunk we want to situate within the whole document <document>{WHOLE_DOC}</document>. Here is the chunk to situate <chunk>{CHUNK}</chunk>. Please give a short succinct context to situate this chunk within the overall document for the purposes of improving search retrieval of the chunk."

The chunk is then stored as `{context}\n\n{chunk}` and both the contextualized form is embedded (Contextual Embeddings) and indexed by BM25 (Contextual BM25).

**Empirical results.** Anthropic reported, on a 9-domain internal eval (codebases, scientific papers, fiction, etc.):
- Contextual Embeddings alone: 35% reduction in retrieval failures (top-20) vs. plain embeddings.
- Contextual Embeddings + Contextual BM25: 49% reduction.
- Add reranking (Cohere Rerank or Voyage Rerank): 67% reduction.

These numbers have largely held up in third-party replications. Voyage's December 2024 technical note replicated the 35-49% range on FinanceBench and LegalBench. Weaviate's blog post (Dec 2024) showed smaller but consistent gains (18-30% failure reduction) on enterprise wiki corpora — the gap closes when documents are already well-structured with headers.

**Cost.** This is the elephant in the room. Contextualizing every chunk requires one LLM call per chunk over a long-document context. Anthropic's claim that prompt caching brings the cost to ~$1.02 per million document tokens depends on caching the full document across all its chunks within the 5-minute TTL. In practice this requires batching all chunks of a document into one ingestion job and accepting that re-indexing a document is expensive. For a 10M-token corpus with ~100k chunks the one-time ingestion cost is real but not prohibitive (~$10-15 with Haiku 3.5 + caching).

**Heuristics.** Contextual retrieval is the single biggest empirical lever published in 2024 for hard corpora (codebases, scientific papers, contracts). Use it when chunks are not self-describing in isolation — when "the function" or "this clause" requires document context to disambiguate. Skip it when chunks are already self-contained (FAQ entries, product descriptions, news article paragraphs). Always pair with a reranker; the 49% → 67% jump from adding rerank is larger than most other interventions.

## 6. Late Chunking (Jina AI, 2024)

**Mechanism.** Invert the usual order. Instead of chunk → embed, do embed-the-whole-document-first → chunk. Specifically, pass the entire document (up to the embedder's context limit — 8k or 32k tokens for late-chunking-friendly models) through the embedder, retain the token-level embeddings, then mean-pool the embeddings within each chunk boundary. The resulting chunk embedding has seen the full document context during attention, so each chunk's vector encodes its surrounding context implicitly.

**Empirical results.** Günther et al., "Late Chunking: Contextual Chunk Embeddings Using Long-Context Embedding Models" (arXiv 2409.04701, Sept 2024) reported 5-15% nDCG@10 improvements over naive chunking on BEIR subsets (NFCorpus, SciFact, TREC-COVID), with the largest gains on tasks where pronoun resolution and cross-sentence references matter. The Jina v3 and BGE-M3 embedders both natively support the long contexts needed.

**Comparison with contextual retrieval.** Late chunking is cheaper at ingestion (one embedder pass, no LLM call) and gets you most of the way for short-to-medium documents (≤8k tokens). Anthropic's contextual retrieval can handle arbitrarily long documents and produces lexically-explicit context that BM25 can also exploit. For codebases or legal corpora with documents in the 50k-200k token range, contextual retrieval is the stronger choice; for typical web documents in the 2k-8k range, late chunking is the better cost/quality tradeoff.

**Heuristics.** Pick late chunking when (a) your documents fit in your embedder's context (8k for most modern embedders, 32k for jina-embeddings-v3 / bge-m3), (b) you do not need BM25-visible context, and (c) you want to skip the LLM-ingestion step.

## 7. Propositional Chunking

**Mechanism.** Use an LLM to decompose each paragraph into a list of standalone factual propositions, then embed each proposition. Introduced in Chen et al., "Dense X Retrieval: What Retrieval Granularity Should We Use?" (EMNLP 2024). A proposition is a self-contained atomic claim — pronouns resolved, references inlined.

Example. Input paragraph: "Anthropic released Claude 3 in March 2024. The Opus tier scored 86.8 on MMLU." Propositions: ["Anthropic released the Claude 3 model in March 2024.", "Claude 3 Opus scored 86.8 on MMLU."]

**Empirical results.** Chen et al. reported 8-15 point EM gains on open-domain QA (NQ, TriviaQA) when retrieving at proposition granularity versus sentence or passage. Critically, propositions outperformed both finer-grained (token n-grams) and coarser-grained (paragraph) units — a non-monotonic result that argues against "just chunk smaller."

**Cost and limits.** Like contextual retrieval, this is LLM-at-ingestion. Worse, propositions explode chunk count 3-10× per document, inflating index size. Propositions are also lossy — narrative flow, hedges, and uncertainty markers disappear, which hurts retrieval for opinion/analysis questions.

**Heuristics.** Propositional chunking shines on fact-extraction QA (closed-book QA, knowledge-base population). It is a poor fit for summarization, comparison, or any task where coherent prose context matters at generation time. Pair with a hierarchical lookup that surfaces the proposition's source paragraph at generation time to recover coherence.

## 8. Comparative Summary

| Strategy | Ingest cost | Quality lift (typical) | Best for |
|---|---|---|---|
| Fixed-size | Trivial | Baseline | Homogeneous prose, prototyping |
| Recursive | Trivial | +2-5 nDCG vs fixed | General default |
| Semantic | 10-30× recursive | +0-3 nDCG (unreliable) | Narrative, abrupt-boundary docs |
| Hierarchical | 1.2-1.5× storage | +6-9 answer accuracy | Almost everything |
| Contextual retrieval | 1 LLM call/chunk + cache | 35-67% failure reduction | Codebases, legal, papers |
| Late chunking | 1 embedder pass | +5-15 nDCG | Documents ≤8-32k tokens |
| Propositional | 1 LLM call/paragraph | +8-15 EM (fact QA) | Closed-book QA |

## 9. Practical Stack Recommendations

For a new RAG system in 2026, the strong baseline is:

1. **Recursive splitting** at 512 tokens, 64 overlap, paragraph-aware separators.
2. **Hierarchical** parent-child: embed 256-token children, return 1024-token parents.
3. **Contextual retrieval** if documents are large or chunks are not self-describing — codebases, contracts, scientific papers. Use Haiku 3.5 + prompt caching for ingestion. Skip if your chunks are already self-contained.
4. **BM25 in parallel** with dense retrieval, fused via reciprocal rank fusion (k=60). Hybrid retrieval is essentially free and recovers 5-10 points on out-of-distribution queries.
5. **Reranker** on top-50 → top-10 (Cohere Rerank 3, Voyage Rerank 2, or BGE-reranker-v2-m3 for local). The reranker step is the highest-leverage cheap addition after chunking is set.

For local-first setups on a single GPU (RTX 3080 Ti class), the stack is: recursive splitting → BGE-M3 embeddings (supports late chunking natively, 8k context) → LanceDB or Qdrant → BGE-reranker-v2-m3. This is competitive with hosted equivalents and the ingestion fits comfortably in 12 GB VRAM.

## 10. What to Measure

Stop reporting only "the embedder we picked." Report your chunking config — strategy, target size, overlap, boundary rule. Run an ablation: fixed-size baseline vs. your strategy, on the same corpus, same embedder, same reranker. The chunking choice often matters more than the embedder swap people obsess over, and without the ablation you cannot tell whether your retrieval system is good or merely lucky. The 2024-2026 literature has made this measurable — there is no longer an excuse to skip the ablation.

## Sources

- Anthropic. "Introducing Contextual Retrieval." anthropic.com/news, September 2024.
- Chen, T. et al. "Dense X Retrieval: What Retrieval Granularity Should We Use?" EMNLP 2024.
- Günther, M. et al. "Late Chunking: Contextual Chunk Embeddings Using Long-Context Embedding Models." arXiv:2409.04701, September 2024.
- Qu, R. et al. "Is Semantic Chunking Worth the Computational Cost?" NAACL 2025.
- Smith, B. and Troynikov, A. "Evaluating Chunking Strategies for Retrieval." Chroma technical report, 2024.
- Kamradt, G. "The 5 Levels of Text Splitting for Retrieval." 2024.
- Voyage AI. "Contextual Retrieval Replication on FinanceBench / LegalBench." Technical note, December 2024.
