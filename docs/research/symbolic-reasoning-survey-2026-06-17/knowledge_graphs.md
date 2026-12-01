---
doc_id: symbolic-reasoning-survey-2026-06-17-knowledge-graphs
title: 'Knowledge Graphs and LLMs: 2024-2026 Research Synthesis'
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

# Knowledge Graphs and LLMs: 2024-2026 Research Synthesis

The integration of knowledge graphs (KGs) with large language models has matured rapidly between 2024 and 2026, evolving from rudimentary retrieval pipelines into sophisticated reasoning architectures with measurable robustness properties. This synthesis covers the four dominant research threads: KG-augmented retrieval (KG-RAG), LLM-driven KG construction, KG-enhanced reasoning, and entity linking — with attention to where the field has converged, where it remains brittle, and what benchmarks now adjudicate progress.

## 1. KG-Augmented Retrieval (KG-RAG)

The KG-RAG subfield has consolidated around a recognizable design space. A 2025 pilot empirical study by Xu et al. (arXiv:2502.20854) reimplemented six representative KG-RAG methods across nine datasets and seventeen LLMs, decomposing the pipeline into configurable components: query understanding, retrieval form (triples vs. subgraphs vs. paths), and prompt strategy. Their "Pilot" framework lifted accuracy from 61% to 80% on CMB-Exam-Postgraduate, and a metacognition-augmented variant ("Meta") reached 98.79% on CMB-Exam-Pharmacy — outperforming commercial closed-source models. The empirical headline: KG-RAG substantially helps open-source LLMs in domain-specific single-round diagnostic and examination tasks, but offers limited benefit in open-domain conversational scenarios. Configuration must be task-driven, not method-driven.

The dominant architectural families that emerged in 2024-2025 are:

- **Path-traversal methods** — ToG (Sun et al., 2024) and PoG (Chen et al., 2024) walk the KG via LLM-guided beam search, evaluating candidate relations at each hop.
- **Reasoning-on-Graphs (RoG)** — Luo et al. (2024) train a planner to generate relation paths that are then instantiated against the KG.
- **Subgraph-retrieval methods** — G-Retriever (He et al., 2024) and GNN-RAG (Mavromatis & Karypis, 2024) use GNN encoders to score subgraph candidates by embedding similarity to the query.
- **Schema-tool methods** — StructGPT (Jiang et al., 2023) and KERAG (EMNLP-Findings 2025) treat the KG as a tool-augmented environment, retrieving broader subgraphs and then summarizing them with chain-of-thought fine-tuning. KERAG reportedly beats SOTA by ~7% in quality and exceeds GPT-4o (Tool) by 10-21% on CRAG and Head2Tail.

A consequential 2025-2026 development is **robustness under KG incompleteness**. Two papers — "Evaluating KG-RAG Methods under Knowledge Incompleteness" (arXiv:2504.05163) and the EACL 2026 paper "What Breaks Knowledge Graph based RAG?" — introduce the BRINK benchmark, applying random triple deletion (5/10/20%) and reasoning-path disruption to WebQSP and CWQ. The empirical finding: all six tested methods degrade noticeably, with reasoning-path disruption causing the largest drops. G-Retriever uniquely stays flat (because text-similarity retrieval is insensitive to specific missing triples), but at a low ceiling. Training-based methods exposed to indirect reasoning paths during fine-tuning generalize best — suggesting that the path to robust KG-RAG runs through training-time exposure to incomplete-graph trajectories, not through retrieval-time tricks alone.

Benchmarking has also broadened from single-hop QA. **EcoRAG** (NLDB 2025, Khorashadizadeh et al.) introduces 4-7 hop reasoning over economic KGs with linear, converging, and divergent subgraph structures — 3,114 QA pairs from 62 sources. Their result: ReRank RAG dominates converging paths (MRR up to 0.75 at 5 hops), Hybrid RAG is most consistent on divergent paths, while pure KG-RAG struggles with deep reasoning. **mmRAG** (arXiv:2505.11180) unifies text, table, and KG retrieval into a modular benchmark with component-level relevance annotations, addressing the opacity of end-to-end evaluation. The RAGE-KG 2025 workshop at ISWC consolidated the subcommunity with contributions like HyP-KGRAG (hypothetical-path retrieval) and legal-domain KG-RAG case studies.

## 2. KG Construction with LLMs

LLM-driven KG construction has moved from naive triple prompting to multi-stage pipelines with explicit canonicalization. The canonical 2024 reference is Zhang & Soh's **EDC (Extract-Define-Canonicalize)** at EMNLP 2024 — a three-phase pipeline that performs open information extraction, then schema definition, then post-hoc canonicalization. EDC's key innovation is operating with or without a target schema; when one isn't available, EDC self-generates it. The trained Schema Retriever (EDC+R) feeds back relevant schema elements RAG-style on subsequent passes, addressing the LLM context-window bottleneck that plagued single-prompt approaches.

**iText2KG** (arXiv:2409.03284) extends this with incremental, topic-independent construction across three scenarios (scientific papers, CVs, websites), using a Document Distiller, incremental entity and relation extractors with similarity-based deduplication, and a Neo4j-backed integrator.

**KGGen** (NeurIPS 2025, Mo et al.) addresses the sparsity problem that has long plagued LLM-extracted KGs — too many synonymous-but-distinct entities, yielding KGs with poor embedding quality under TransE/RotatE. KGGen's resolution stage uses S-BERT clustering (k=128), BM25+semantic top-k retrieval (k=16), and LLM-based de-duplication that selects a canonical representative per cluster — Wikidata-alias-style. On a 20M-chunk corpus, KGGen consolidates "Olympic Winter Games" / "Winter Olympics" / "winter Olympic games" into a single node.

**GPTKB** (arXiv:2411.04920) takes the most ambitious extraction stance — materializing the latent knowledge of GPT-4o-mini itself into 105M triples over 2.9M entities at ~1/100th the cost of prior KB projects, via iterative graph expansion with LLM-only canonicalization (no external KB used as reference).

**RAKG** (arXiv:2504.09823) is a document-level retrieval-augmented KG construction framework that extracts pre-entities, then uses them as RAG queries — directly attacking the long-context-forgetting and coreference problems. On their MINE benchmark, RAKG reports 95.91% accuracy, +6.2 points over GraphRAG.

**ODKE+** (arXiv:2509.04696) addresses three production deficiencies in prior work: batch-only operation (staleness), missing corroboration (hallucination), and lack of ontology-guided prompting. ODKE+ has reportedly been deployed in production, with ontology snippets generated offline to constrain LLM outputs to schema-aligned facts, and hybrid pattern+LLM extraction.

**Wikontic** (arXiv:2512.00590) closes the loop with Wikidata ontology — integrating a Wikidata-derived ontology directly into the extraction pipeline rather than using it only for evaluation. The six-component framework (ontology DB, candidate-triplet extraction with qualifiers, ontology-aware refinement, entity name refinement, KG storage, multi-hop QA retrieval) enforces domain/range constraints at extraction time and preserves ontology-misaligned triplets with an alignment score for downstream filtering.

The cross-cutting trend: 2024 was the year of "can we get LLMs to extract triples at all"; 2025-2026 is the year of *canonicalization, schema fidelity, and incremental updates* as first-class concerns.

## 3. KG-Enhanced Reasoning

KG-enhanced reasoning has bifurcated into two camps. The **retrieval-time reasoning** camp (RoG, ToG, PoG) uses the KG to scaffold the LLM's chain of thought — the LLM reasons over retrieved subgraphs without parameter changes. The **training-time injection** camp (KG-Llama, GLaM, KG-augmented continued pretraining) fine-tunes the LLM to internalize graph-structured reasoning patterns.

KG-Llama-family work (2024-2025) frames KG completion and KGQA as instruction-tuning problems: the LLM is fine-tuned on (subgraph, question, answer) triples where the subgraph is serialized as a path or as a set of triples. The robustness benefit shows up under BRINK-style incompleteness — training-time exposure to alternative reasoning paths translates into retrieval-time resilience.

A consequential 2025 finding from BRINK's HHR (Hits Held under Removal) metric: even on the synthetic Family dataset where relation patterns are trivially recognizable, all tested KG-RAG methods drop sharply when forced to reason over alternative paths. This empirically supports the position that current KG-RAG systems are largely *direct-evidence retrievers* with thin reasoning on top, not graph reasoners. The implication for system designers: invest in path-diversification during retrieval (HyP-KGRAG's hypothetical-path approach is one response) and in reasoning-trajectory fine-tuning, not just better embedders.

## 4. Entity Linking

Entity linking — historically a separate IR subfield — has become a critical interior component of both KG-RAG and KG construction. **DBLPLink 2.0** (arXiv:2507.22811, July 2025) demonstrates the zero-shot LLM approach now ascendant: rather than training KG embeddings and re-rankers, it prompts the LLM with candidate triples and reads the log-probability of the "yes" token at the penultimate layer as a soft alignment score. Scores are mean-pooled across the candidate's neighborhood triples. This handles DBLP's new dblp:Stream entity type (venues — conferences, journals, series) introduced in 2024 without retraining any embedding or re-ranker.

The pattern recurs across KG-construction pipelines: Wikontic, RAKG, ODKE+, and KGGen all embed entity linking as an LLM-judged step over embedding-retrieved candidates, replacing the older NER-plus-disambiguation cascade. The trade-off — LLM cost and latency — is increasingly mitigated by small fine-tuned reranker models specialized for the linking subtask.

## Synthesis and Open Problems

Three throughlines define the 2024-2026 trajectory:

1. **From "KG as oracle" to "KG as scaffolding under incompleteness."** The field has internalized that real-world KGs are partial. BRINK and similar benchmarks now distinguish methods that degrade gracefully from those that collapse.
2. **Canonicalization is the ceiling.** Whether for construction (KGGen, EDC, Wikontic) or retrieval (KERAG's subgraph filtering), entity and relation canonicalization determines downstream embedding quality, reasoning faithfulness, and reusability. Naive extraction yields unusable KGs.
3. **Training-time and retrieval-time gains are complementary, not competitive.** The strongest 2025-2026 systems combine path-diverse retrieval, schema-guided extraction, and reasoning-trajectory fine-tuning.

Open problems for 2026 and beyond include: (a) joint training of KG construction and KG-RAG so that retrieval-time gaps inform extraction priorities; (b) dynamic, streaming KG maintenance with corroboration; (c) reasoning that is provably faithful to the graph rather than rationalized post hoc; and (d) benchmarks beyond Freebase/Wikidata derivatives that test genuinely novel domains where memorization can be excluded.

Sources:
- [Evaluating KG-RAG Methods under Knowledge Incompleteness (arXiv:2504.05163)](https://arxiv.org/html/2504.05163v1)
- [What Breaks KG-RAG? BRINK Benchmark (EACL 2026)](https://aclanthology.org/2026.eacl-long.114.pdf)
- [RAGE-KG 2025 Workshop Proceedings (ISWC)](https://ceur-ws.org/Vol-4079/)
- [EcoRAG: Multi-Hop Economic QA Benchmark (NLDB 2025)](https://link.springer.com/chapter/10.1007/978-3-031-97144-0_15)
- [mmRAG: Modular Multi-Modal RAG Benchmark (arXiv:2505.11180)](https://arxiv.gg/abs/2505.11180)
- [Pilot Empirical Study on When/How to Use KG-RAG (arXiv:2502.20854)](https://arxiv.org/html/2502.20854v3)
- [KERAG: Knowledge-Enhanced RAG (EMNLP Findings 2025)](https://aclanthology.org/2025.findings-emnlp.329.pdf)
- [KGGen (NeurIPS 2025)](https://papers.neurips.cc/paper_files/paper/2025/file/2b368455e832d2b1a60bcad8c4c6481f-Paper-Conference.pdf)
- [EDC: Extract-Define-Canonicalize (EMNLP 2024)](https://aclanthology.org/anthology-files/anthology-files/pdf/emnlp/2024.emnlp-main.548.pdf)
- [ODKE+ Ontology-Guided Open-Domain Extraction (arXiv:2509.04696)](https://arxiv.org/pdf/2509.04696)
- [RAKG Document-level Retrieval-Augmented KG Construction (arXiv:2504.09823)](https://arxiv.org/html/2504.09823)
- [GPTKB: Very Large KBs from LLMs (arXiv:2411.04920)](https://arxiv.org/html/2411.04920v1)
- [Wikontic: Wikidata-Aligned Ontology-Aware KGs (arXiv:2512.00590)](https://arxiv.org/html/2512.00590v2)
- [iText2KG Incremental KG Construction (arXiv:2409.03284)](https://arxiv.org/pdf/2409.03284)
- [DBLPLink 2.0 Zero-Shot LLM Entity Linker (arXiv:2507.22811)](https://arxiv.org/html/2507.22811v1)
