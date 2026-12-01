---
doc_id: rag-survey-2026-06-17-critique-gaps-and-overlaps
title: 'rag-survey-2026-06-17: critique-gaps-and-overlaps'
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

## Gaps

### Multimodal RAG
No dedicated coverage of multimodal retrieval despite being a major 2025-2026 frontier. Missing:
- ColPali / ColQwen2 (late-interaction over document page images, ICLR 2025)
- VisRAG (Yu et al., 2024) — embed page screenshots directly
- M3DocRAG, MMRAG benchmarks
- Vision-language embedders: Cohere Embed v4 multimodal mode, voyage-multimodal-3, Nomic Embed Vision
- Table/figure extraction pipelines (Unstructured, LlamaParse, Docling, Marker)
- Audio/video RAG (Whisper + chunked transcripts, scene-aware video chunking)

### Conversational / Multi-turn RAG
Almost entirely absent. Missing:
- Query rewriting from dialog history (CONQRR, conversational dense retrieval)
- ConvFinQA, TopiOCQA, QReCC benchmarks
- Co-reference resolution in follow-up queries
- Conversation-aware retrieval state management

### Domain-specific RAG verticals
Only glancing mentions. Missing dedicated treatment of:
- **Code RAG**: repo-level retrieval, AST-aware chunking, CodeRAG-Bench, RepoCoder, repo-grokking, Aider's repo-map, Cursor/Cody architectures
- **Legal RAG**: LegalBench-RAG, contract clause retrieval
- **Biomedical RAG**: MedRAG, BioASQ pipelines, PubMedQA setups
- **Enterprise/SQL-hybrid**: Text-to-SQL + RAG, semantic layer routing (e.g., Cube, dbt)

### Security & adversarial robustness
Entirely missing. Should cover:
- Prompt injection through retrieved content (indirect prompt injection)
- PoisonedRAG (Zou et al., USENIX Security 2024) corpus poisoning
- Membership inference / data extraction from RAG indexes
- PII leakage, access-control-aware retrieval (row/column/document ACLs at retrieval time)
- Jailbreaks via crafted retrieval payloads

### Privacy
No coverage of:
- Differentially private RAG
- Federated retrieval
- On-device / encrypted vector search (homomorphic, SGX/TEE-based)
- Tenant isolation patterns in multi-tenant indexes

### Training-time integration (deep RAG)
Underweighted. The sota_2026 doc mentions RAFT briefly but missing:
- REALM (Guu et al., 2020) — the foundational paper
- RETRO / RETRO++ (DeepMind) — retrieval at pretraining
- Atlas (Izacard et al., 2022)
- kNN-LM (Khandelwal et al., 2020)
- In-Context RALM (Ram et al., 2023)
- FiD / Fusion-in-Decoder lineage

### Context compression / prompt compression
No dedicated section. Missing:
- LLMLingua / LongLLMLingua (Microsoft, EMNLP 2023/2024)
- RECOMP (Xu et al., ICLR 2024)
- xRAG, AutoCompressors
- Selective context pruning before generation

### Specific reasoning-heavy RAG techniques
- IRCoT (Trivedi et al., ACL 2023) — interleaved retrieval with CoT
- FLARE (Jiang et al., EMNLP 2023) — forward-looking active retrieval
- ITER-RETGEN (Shao et al., 2023)
- DRAGIN (Su et al., ACL 2024)
These predate but ground the agentic_rag treatment and are not covered.

### Multilingual / cross-lingual RAG
Almost no treatment. Missing MIRACL, mMARCO, cross-lingual retrieval patterns, multilingual reranker choices beyond a passing BGE-m3 mention.

### Benchmarks (consolidated)
Scattered mentions but no dedicated benchmark survey. Missing or under-covered:
- CRAG benchmark (Meta, NeurIPS 2024) — distinct from the CRAG technique
- FreshQA / FreshLLMs (time-sensitive QA)
- HotpotQA, 2WikiMultiHopQA, MuSiQue (multi-hop)
- BEIR-specific breakdowns (already mentioned but no unified table)
- KILT, NQ, TriviaQA baselines

### Production observability / lifecycle
Cost/latency doc is solid but missing:
- Continuous eval (online judge sampling, shadow evals)
- Drift detection on retrieval distributions
- A/B testing patterns for RAG (per-component vs end-to-end)
- Telemetry / tracing standards (OpenTelemetry GenAI semantic conventions, Phoenix, Langfuse, Arize)

### Frameworks / orchestration comparison
No survey of LlamaIndex vs Haystack 2 vs LangGraph vs DSPy vs txtai vs Cognita as architectural choices.

### Open governance / data provenance
- Citation faithfulness verifiers (separate from RAGAS faithfulness)
- License-aware retrieval (filtering by source license)
- Right-to-be-forgotten / index deletion patterns

### Specific 2025-2026 papers not cited anywhere
- **Searching for Best Practices in RAG** (Wang et al., EMNLP 2024) — only cited once in query_transform; deserves cross-cutting reference
- **MemGPT / Letta** — memory-as-retrieval
- **GraphReader, HippoRAG, HippoRAG 2** — neurobiologically-inspired graph RAG (graph_rag doc covers MS GraphRAG but misses HippoRAG entirely)
- **Speculative RAG** (Wang et al., NeurIPS 2024)
- **RankRAG** (Yu et al., NeurIPS 2024) — unified retriever-reranker-generator

## Overlaps

### Long-context discussion duplicated
`when_rag`, `when_not_rag`, and `long_context_vs_rag` all argue the LC-vs-RAG tradeoff. `when_rag` and `when_not_rag` should defer to `long_context_vs_rag` and only cite the decision rule, not re-derive it. Merge or cross-reference explicitly.

### Self-RAG / CRAG covered twice
`agentic_rag` has full treatment of Self-RAG and CRAG. `sota_2026` re-summarizes both in Section 2 ("RAFT and the Training-Time Story"). Consolidate into `agentic_rag` and have `sota_2026` link rather than restate.

### Failure modes split across `when_not_rag` and `evaluation`
The "73% of RAG fails in production" / silent retrieval-quality collapse material in `when_not_rag` overlaps with what `evaluation` should be diagnosing. The failure taxonomy belongs in `evaluation`; `when_not_rag` should reference it.

### Chunking referenced in three places
`chunking` is the canonical doc, but `sota_2026` (Section 4, late chunking) and `embeddings` (MRL/long-context implications) both re-discuss chunking choices. Late chunking specifically appears in both `chunking` (implied) and `sota_2026`. Pick one home — probably `chunking` — and have `sota_2026` reference it.

### Hybrid retrieval discussed in `retrieval_techniques`, `vector_db`, and `cost_latency`
Three independent treatments of dense+sparse fusion / RRF. Consolidate the mechanism into `retrieval_techniques`, keep `vector_db` to what each system supports, keep `cost_latency` to the cost model.

### HyDE in both `query_transform` and implicitly in `sota_2026`
`sota_2026` mentions HyDE-style hypothetical-question generation under "contextualization at index time" without referencing the `query_transform` deep dive. Cross-link.

### Reranker latency numbers in both `rerankers` and `cost_latency`
Same per-model latency data appears in both. `cost_latency` should defer to `rerankers` for absolute numbers and focus on the budget allocation.

### Embedding model leaderboard partially duplicated in `retrieval_techniques` and `embeddings`
Both discuss BGE/E5/Voyage/Cohere lineage. Have `retrieval_techniques` cover the dense-retrieval architecture story (bi-encoder, contrastive training) and `embeddings` own the model catalog + MTEB table. Currently they overlap on lineage prose.

### "Modular RAG" framing in `sota_2026` overlaps `agentic_rag`
The DAG-of-modules framing in `sota_2026` Section 3 is the architectural envelope around what `agentic_rag` describes. Make `sota_2026` the framing doc and have `agentic_rag` slot in as the control-loop instantiation.
