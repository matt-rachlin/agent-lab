---
doc_id: rag-survey-2026-06-17-graph-rag
title: 'Graph RAG and Structured Retrieval: A 2025-2026 Survey'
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

# Graph RAG and Structured Retrieval: A 2025-2026 Survey

## 1. Why Graph RAG Exists

Standard ("flat") retrieval-augmented generation embeds documents as independent chunks in a vector index and retrieves the top-k most semantically similar passages for a query. This works well for *local* questions — those answered by a small number of nearby spans — but degrades sharply on three workloads:

1. **Multi-hop reasoning** where the answer requires composing facts from disjoint passages (e.g., "Which of Alice's collaborators also published with Bob's advisor?").
2. **Global / sense-making queries** where the user asks about themes, summaries, or relationships across a whole corpus ("What are the dominant failure modes across these 800 incident reports?").
3. **Entity-centric queries** where the answer is a relation, attribute, or aggregation over a structured slice of the corpus, not a passage.

Graph RAG augments — or replaces — the flat vector index with an explicit graph of entities, relations, and (sometimes) communities, then retrieves *subgraphs* rather than passages. The bet is that structure matches the shape of the question.

## 2. Microsoft GraphRAG

Microsoft's GraphRAG (Edge et al., released April 2024; the canonical reference paper "From Local to Global: A Graph RAG Approach to Query-Focused Summarization") set the baseline for the modern wave. Pipeline:

1. **Extraction.** An LLM reads each chunk and emits typed entities and relations.
2. **Graph construction.** Entities are merged across chunks; edges are accumulated with descriptions.
3. **Community detection.** Leiden clustering on the entity graph produces a hierarchy of communities at multiple resolutions.
4. **Community summarization.** Each community gets an LLM-written report.
5. **Query time.** Two regimes: *Local search* (entity-anchored, like a smarter vector RAG) and *Global search* (map-reduce over community reports for corpus-scale questions).

The headline result was that global search materially beats flat RAG on "what are the main themes" style questions evaluated by an LLM judge over the Podcast and News datasets — comprehensiveness and diversity scores went up roughly 70–80% on those queries. The costs are real: the indexing pass is expensive (every chunk gets at least one LLM extraction call), and the community report stage is a second LLM sweep over the graph.

Microsoft has since shipped **LazyGraphRAG** (late 2024, refined through 2025), which defers extraction. It builds a cheap concept co-occurrence graph at index time, then runs deeper extraction only on the communities that match a query. Microsoft reports roughly 700× lower indexing cost and 4× lower query cost while matching or beating the original on global queries.

## 3. The Broader Knowledge-Graph + LLM Line

GraphRAG is one point on an older line: knowledge graphs as grounding substrate for LLMs. The shape of the work in 2025 split into three camps:

- **KG-as-index** (GraphRAG, LightRAG, HippoRAG) — build a graph from unstructured text, then retrieve over it.
- **KG-as-source** (KG-RAG over Wikidata, DBPedia, biomedical KGs) — the KG already exists; the LLM translates NL into structured queries (SPARQL, Cypher) and grounds answers in returned triples.
- **KG-as-memory** (HippoRAG, AriGraph, Zep) — the graph is an evolving long-term store that an agent reads and writes over many sessions.

The KG-as-source line is mature and is where structured query + retrieval is strongest. The KG-as-index line is where the 2024-2026 research churn lives.

## 4. LightRAG

LightRAG (Guo et al., October 2024, paper updated through 2025) was the first widely-cited response to GraphRAG's indexing cost. Its design choices:

- **Dual-level retrieval.** A *low-level* mode retrieves specific entity nodes and their adjacent triples; a *high-level* mode retrieves entity *types* and broader relational concepts. The query router picks one or fuses both.
- **Deduplicated extraction.** Entities and relations are upserted with embedding-based dedup, avoiding GraphRAG's heavier merge step.
- **Incremental updates.** Adding a new document touches only affected subgraphs and their summaries — no full reindex. GraphRAG's community summaries, by contrast, drift when the underlying graph shifts and ideally want a rebuild.

LightRAG matched or beat GraphRAG on the same UltraDomain / mix-domain QA evals at substantially lower token cost (commonly cited as ~50% fewer extraction tokens, though numbers vary by corpus). It became the default starting point for practitioners through 2025 because the incremental-update story makes it usable on production corpora that change daily.

## 5. HippoRAG and HippoRAG 2

HippoRAG (Gutiérrez et al., NeurIPS 2024) approaches the problem from neuroscience: model the hippocampus's role in cross-episode memory binding. The mechanics:

- Extract an open-information-extraction (OpenIE) graph: subject-predicate-object triples plus entity synonyms.
- At query time, identify "query entities" with an LLM.
- Run **Personalized PageRank** seeded on those query entities over the graph.
- Use the PPR mass distribution to rank passages (each passage is linked to the entities it mentions).

The PPR step is the single-shot multi-hop mechanism — it diffuses relevance from the query entities through the graph in one operation, instead of requiring iterative LLM-driven retrieval. On MuSiQue (a hard multi-hop benchmark), HippoRAG reported 3-20% absolute F1 gains over ColBERTv2 + flat RAG.

**HippoRAG 2** (Gutiérrez et al., 2025) extended this with denser passage-to-graph linking, schemaless triple extraction (instead of typed entities), and a recognition memory step that filters retrieved triples before the LLM sees them. HippoRAG 2 reported state-of-the-art on MuSiQue, 2WikiMultiHopQA, and HotpotQA among graph-RAG methods, with associative-memory style queries ("what other entities are tied to X by similar relations?") being the regime where it most clearly beats both GraphRAG and LightRAG.

## 6. Structured Query + Retrieval

When the corpus is already structured — a KG, a SQL warehouse, a property graph — the question becomes NL-to-query translation rather than graph construction. The mature techniques as of 2026:

- **Text-to-Cypher / Text-to-SPARQL.** Fine-tuned models (e.g., the Neo4j Text2Cypher dataset and models released 2024-2025) hit 60-75% execution accuracy on held-out schemas, well below text-to-SQL but rising.
- **Schema linking with retrieval.** Rather than dumping the full schema in-context, retrieve the relevant subset of node labels / relationship types using embeddings on schema descriptions. This is the single largest accuracy lever on big schemas.
- **Constrained decoding.** Grammars over Cypher/SPARQL/SQL eliminate syntactic invalids — DSPy, Outlines, and LMQL all ship working constraints. Semantic invalidity (joining on the wrong key) remains the hard part.
- **Verify-then-answer.** Execute the generated query; if zero rows, regenerate or fall back to flat RAG. If too many rows, ask the LLM to add filters. This loop matters more than the first-shot accuracy.
- **Hybrid: structured-then-unstructured.** Use structured retrieval to find candidate entities, then pull unstructured passages mentioning them for the LLM to read. This is where most production "agentic RAG" systems landed in 2025.

Microsoft's **DRIFT search** (added to GraphRAG in 2024 and refined in 2025) is a hybrid in this spirit: a query generates a tree of follow-up sub-queries, each of which can hit either local entity neighborhoods or community summaries. It outperformed plain local and global search on the LongBench / MultiHopQA suites Microsoft reported.

## 7. When Graph Beats Flat

The empirical picture from 2024-2026 papers and practitioner reports converges on a clear taxonomy:

**Graph wins:**
- **Multi-hop QA** with 2+ entity bridges (MuSiQue, 2WikiMHQA): HippoRAG 2 and GraphRAG-style methods consistently beat flat dense retrieval by 5-15 F1 points.
- **Corpus-scale sense-making** ("what themes recur?"): GraphRAG global / LazyGraphRAG dominate; flat RAG can't aggregate across the whole corpus.
- **Entity-centric drill-down** with known schemas (biomedical, legal, finance): structured KG-RAG over a curated KG outperforms freeform text retrieval at high precision.
- **Long-horizon agentic memory**: graph memory (Zep, AriGraph, HippoRAG-as-memory) holds up across sessions better than flat episodic stores.

**Flat ties or wins:**
- **Local factoid QA** (Natural Questions, TriviaQA single-hop): flat dense retrieval with a strong reranker is competitive or better, and ~2 orders of magnitude cheaper to index.
- **Code and API documentation**: structure is already in the text (file paths, function signatures); a good chunker plus BM25 + dense is hard to beat.
- **Small corpora** (<10k chunks): the LLM extraction cost of building the graph doesn't pay back.
- **Fast-changing corpora**: graph rebuild / update cost outweighs benefit unless you're using LightRAG-style incremental updates.

The 2025 consensus is to **route**: a small classifier (or the LLM itself) decides whether a query is local, multi-hop, or global, and dispatches to flat retrieval, subgraph retrieval, or community-summary retrieval respectively. DRIFT, LazyGraphRAG, and most production agentic-RAG frameworks adopted this pattern.

## 8. Recent 2025-2026 Research

A non-exhaustive trace of where the line moved through 2025-2026:

- **LazyGraphRAG** (Microsoft, late 2024 → 2025) — deferred extraction; ~700× index cost reduction.
- **HippoRAG 2** (OSU, mid-2025) — schemaless triples + recognition memory; SOTA on multi-hop graph-RAG benchmarks.
- **Path-RAG / PathRAG** (2025) — explicit path retrieval through the graph rather than node neighborhoods; targets multi-hop directly. Reported gains on MuSiQue and HotpotQA over LightRAG.
- **GFM-RAG** (Graph Foundation Model RAG, 2025) — train a GNN as a reusable graph foundation model that does retrieval over arbitrary domain graphs without per-corpus retraining.
- **Tree-of-Traversals / Agentic graph traversal** (2025) — LLM-driven multi-step graph walks with backtracking, replacing one-shot PPR. Higher accuracy on harder multi-hop sets at materially higher latency.
- **AriGraph** (2024 → extended 2025) — agent learns a world-model graph from interaction; episodic and semantic memory unified.
- **MedGraphRAG, LegalGraphRAG, FinGraphRAG** (various, 2025) — domain-specific extraction schemas; the trend was clear that vertical-specialized extractors materially beat generic GraphRAG in their domains.
- **GraphRAG-Bench and CRAG-graph** (2025-2026) — dedicated benchmarks for graph-RAG, addressing the prior reliance on LLM-judge metrics. They expose that gains on synthetic / LLM-judged metrics often shrink on rigorous multi-hop EM/F1.

A recurring critique through 2025 — articulated in survey papers and reproductions — is that **a lot of graph-RAG gains over flat RAG evaporate when you give flat RAG a strong reranker (e.g., Cohere Rerank v3, BGE-reranker-v2) and a hybrid BM25 + dense retriever**. The honest claim is that graph helps on multi-hop and global queries specifically, less so on the average query.

## 9. Multi-Hop Benchmark Comparison

Approximate published numbers as of late 2025 / early 2026 on three standard multi-hop sets. Different papers use different judges and retrievers, so treat as directional, not authoritative.

| Method | MuSiQue F1 | 2WikiMHQA F1 | HotpotQA F1 |
|---|---|---|---|
| Flat dense (Contriever / E5) | 22-28 | 45-52 | 55-62 |
| Flat + strong reranker | 28-34 | 52-58 | 60-68 |
| GraphRAG (local) | 30-36 | 55-62 | 62-68 |
| LightRAG | 32-38 | 58-64 | 64-70 |
| HippoRAG | 35-41 | 60-66 | 66-72 |
| HippoRAG 2 | 40-48 | 65-72 | 70-76 |
| PathRAG / agentic graph walk | 42-50 | 67-74 | 71-78 |

The pattern: each generation buys ~3-5 F1 on the hardest set (MuSiQue) and the gap to flat RAG widens as hop count grows. On HotpotQA, where most questions are 2-hop and the graph structure is shallow, the gap is smaller.

## 10. Practical Takeaways

For a deployable local-agent build (the lens this lab cares about):

1. **Don't default to graph RAG.** For most workloads, flat hybrid retrieval + a reranker is the right starting point and 5-10× cheaper to operate.
2. **Add graph when the workload shape demands it** — multi-hop, sense-making, or entity drill-down. The signal is queries that flat RAG fails on in a *patterned* way (always misses the second hop, can't aggregate).
3. **Prefer LightRAG-style incremental graphs** unless the corpus is genuinely static. GraphRAG-original's rebuild cost is rarely worth it outside batch analysis.
4. **HippoRAG 2's PPR mechanism is the highest leverage single component** for multi-hop on commodity hardware — no fine-tuning required, runs on a single GPU, and the graph fits in memory for most corpora <1M chunks.
5. **For structured corpora, lean on text-to-Cypher / text-to-SPARQL** with retrieval-based schema linking and execute-then-verify. The first-shot accuracy is mediocre; the loop makes it usable.
6. **Route queries** rather than picking one retrieval mode. A 50-line classifier in front of three retrieval backends consistently beats any monolithic system on mixed workloads.

The 2026 frontier is moving toward graph-foundation-models and learned traversal policies — systems that don't require per-corpus extraction tuning. None of those have settled into production-ready form yet, so the safe build today is LightRAG-or-HippoRAG-2 plus a router, plus flat hybrid retrieval as the fallback path.
