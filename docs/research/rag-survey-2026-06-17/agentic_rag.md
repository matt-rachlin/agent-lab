---
doc_id: rag-survey-2026-06-17-agentic-rag
title: 'Agentic RAG: Multi-Step Retrieval, Self-Correction, and Adaptive Reasoning'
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

# Agentic RAG: Multi-Step Retrieval, Self-Correction, and Adaptive Reasoning

## 1. From Vanilla RAG to Agentic RAG

Vanilla retrieval-augmented generation follows a fixed retrieve-then-generate pipeline: a single dense or hybrid retrieval call returns top-k passages, which are stuffed into the prompt for one generation pass. This pattern is brittle in three known ways: it retrieves even when the model already knows the answer (wasting context and adding noise), it cannot recover when the retrieved passages are irrelevant, and it cannot decompose multi-hop questions whose evidence is split across documents.

Agentic RAG replaces the fixed pipeline with a control loop. The LLM (or a controller around it) decides *whether* to retrieve, *what* to retrieve, *when to stop*, and *whether the retrieved evidence is good enough to answer*. The retrieval system becomes a tool the agent invokes, possibly multiple times, possibly with rewritten queries, possibly interleaved with reasoning steps. The four canonical families are: self-reflective RAG (Self-RAG), corrective RAG (CRAG), adaptive routing (Adaptive-RAG), and ReAct-style interleaved retrieval. Production systems in 2025-2026 increasingly compose all four.

## 2. Self-RAG (Asai et al., ICLR 2024)

Self-RAG (Asai, Wu, Wang, Sil, Hajishirzi) trains a single LLM to emit special **reflection tokens** that gate retrieval and critique its own outputs. Four token families are introduced:

- `[Retrieve]` — `yes / no / continue` — decides whether retrieval is needed for the current segment.
- `[IsRel]` — `relevant / irrelevant` — judges each retrieved passage.
- `[IsSup]` — `fully supported / partially supported / no support` — judges whether the generated claim is grounded.
- `[IsUse]` — a 1-5 utility score on the final answer.

Training uses a critic model (GPT-4 distilled into Llama-2-7B) to label a 150K-instance corpus with reflection tokens; the generator is then fine-tuned to predict both content and reflection tokens jointly. At inference, when `[Retrieve=yes]` fires, the model retrieves K passages, generates a candidate continuation for each, scores them with `[IsRel]`/`[IsSup]`, and selects the highest-utility segment. The procedure runs segment-by-segment so long generations can re-retrieve mid-stream.

**Benchmarks reported in the paper:** Self-RAG (Llama-2-13B) beats ChatGPT and Llama-2-chat baselines on PopQA, TriviaQA, PubHealth, ARC-Challenge, and ALCE-ASQA. On PopQA, Self-RAG-7B hits 54.9 accuracy vs vanilla RAG-Llama-2-13B at 45.7. On ALCE-ASQA citation precision (whether cited passages actually support the claim), Self-RAG reaches 71.3 vs vanilla RAG at ~50.

**Why it matters:** Self-RAG was the first widely-adopted demonstration that *retrieval is a decision* and *grounding is a verifiable property* — not background plumbing. The reflection-token vocabulary became a de facto interface that downstream systems extended.

**Known weaknesses:** training the critic is expensive and produces a fixed policy frozen at fine-tune time; the retrieval decisions don't adapt to new domains without re-training; and the per-segment beam search inflates inference cost roughly K×.

## 3. CRAG — Corrective RAG (Yan et al., 2024)

CRAG (Yan, Gan, Jiao, Lin, Jiang, Liu, Vlachos) targets the failure mode Self-RAG handles implicitly but not robustly: *what if the retrieved passages are wrong?* CRAG adds a lightweight **retrieval evaluator** (a T5-large fine-tuned ~770M-param scorer) that classifies each retrieved document into one of three confidence buckets:

- **Correct** — at least one passage is highly relevant. Apply *knowledge refinement*: a decompose-then-recompose strip that splits passages into strips, scores each, and keeps only relevant strips.
- **Incorrect** — all passages are below threshold. Discard internal retrieval and trigger **web search** (the paper uses a search-engine API with query rewriting) to fetch fresh evidence.
- **Ambiguous** — between thresholds. Combine refined internal passages *and* web results.

CRAG is **plug-and-play**: the evaluator and the corrective flow sit outside the generator, so any RAG stack — including Self-RAG — can be wrapped with it. The paper reports gains across PopQA, Biography, PubHealth, and ARC-Challenge. On PopQA, CRAG + LLaMA2-hf-7b improves accuracy from 26.0 (vanilla RAG) to 54.3; Self-CRAG (Self-RAG composed under CRAG) reaches 49.0 vs Self-RAG 7B at 45.5. The bigger win is on long-form generation: CRAG significantly reduces fabrication on Biography because the web search corrects retrieval failures that would otherwise force the model to confabulate.

**Production reality (2025-2026):** CRAG-style evaluators are the dominant pattern in shipped agentic RAG, because the evaluator is small, cheap, and orthogonal to the generator. The web-search escape hatch is also commercially attractive — it gives a clean answer to "what about queries outside the corpus?"

## 4. Adaptive-RAG (Jeong et al., NAACL 2024)

Self-RAG and CRAG both pay a per-query cost regardless of question difficulty. Adaptive-RAG (Jeong, Baek, Ko, Park, Hwang) observes that real workloads are heavy-tailed: most queries are simple enough that *no* retrieval is needed, some need a single retrieval, and a minority need multi-hop iterative retrieval. The paper trains a small **complexity classifier** (DistilBERT-scale) that routes each query to one of three strategies:

- **No retrieval** — answer from parametric memory directly.
- **Single-step RAG** — one retrieval + generate.
- **Multi-step RAG** — interleaved retrieve-reason-retrieve until the agent produces a final answer (typically using an IRCoT or self-ask backbone).

Training data is bootstrapped: run all three strategies on a labeled QA mix, label each question by the cheapest strategy that produces the correct answer, then train the classifier on that mapping. Adaptive-RAG matches or beats always-multi-step systems on accuracy across SQuAD, NaturalQuestions, TriviaQA (single-hop) and MuSiQue, HotpotQA, 2WikiMultiHopQA (multi-hop), while cutting average inference cost 2-4× because most queries route to the cheap path. Specifically, on the open-domain QA mix the paper reports comparable F1 to multi-step IRCoT at ~40% of the latency.

**Why this matters:** Adaptive-RAG operationalizes the insight that *retrieval policy is itself a learned function* and the natural baseline for any agentic RAG system is "first, decide if you need to retrieve at all."

## 5. ReAct + RAG and Iterative Refinement

ReAct (Yao et al., ICLR 2023) interleaves Thought / Action / Observation traces, where Action can be a retrieval call. When the Action vocabulary is RAG-shaped (`search[query]`, `lookup[entity]`, `finish[answer]`), the agent naturally decomposes multi-hop questions: it reasons about what it still doesn't know, issues a targeted query, observes results, and either answers or queries again. This is the architectural basis for most production agentic RAG.

Related variants:

- **IRCoT** (Trivedi et al.) — interleaves CoT reasoning steps with retrieval, using each reasoning step as the next query. Strong on multi-hop QA.
- **Self-Ask** (Press et al.) — explicit follow-up question decomposition. The model asks itself sub-questions, retrieves for each, and composes.
- **FLARE** (Jiang et al., EMNLP 2023) — forward-looking active retrieval: generates the next sentence speculatively, retrieves if any token has low confidence, regenerates with the new context. The original "retrieve only when uncertain" pattern.
- **Iter-RetGen** (Shao et al.) — alternates retrieval and generation, using the partial generation as the next query.

The unifying abstraction is a **retrieval loop with a stopping criterion** — uncertainty, evaluator confidence, hop budget, or an explicit `finish` action.

## 6. MRAG and Multi-Vector / Multi-Modal Variants

"MRAG" is overloaded in the 2024-2026 literature. The dominant usages:

- **Multi-head RAG (MRAG)** — Besta et al., 2024. Uses the *multi-head attention activations* across the last decoder layer as multiple parallel embedding views of the query, retrieving K passages per head and aggregating. Substantially improves retrieval on multi-aspect questions (a single query asking about two unrelated facets) where single-vector retrieval averages out one aspect.
- **Modular RAG** — Gao et al. — a framework rather than a model: RAG decomposed into routing, scheduling, fusion, and memory modules that can be rearranged into Self-RAG, CRAG, Adaptive-RAG, etc., as instantiations.
- **Multimodal RAG** — retrieval over text + image + table + audio embeddings. ColPali (Faysse et al., 2025) treats document pages as images and uses late-interaction visual embeddings, eliminating the OCR/chunking pipeline entirely; widely adopted in 2025-2026 production stacks for PDF-heavy corpora.

## 7. 2025-2026 Advancements

Several directions matured between Self-RAG/CRAG (2024) and now:

**Long-context RAG and the "is RAG dead?" debate.** With Gemini 1.5 / 2.0 and Claude 3.5/4 hitting 1M-2M token windows, the question recurred: just stuff the corpus into context. Empirically, long-context-only loses to RAG on (a) corpora bigger than the window, (b) retrieval-precision-sensitive tasks (citation accuracy, attribution), and (c) cost — even when the window fits. The 2025-2026 consensus is "RAG + long context," where RAG does coarse selection and long context handles the kept evidence without aggressive chunking.

**LLM-as-evaluator inside the loop.** CRAG's T5-large evaluator gave way to small specialist judges (1-3B distilled scorers) that classify (relevance, support, citation) at sub-100ms latency. ConstitutionalRAG, RAGAS, and TruLens production evaluators have converged on a stable schema of `context_precision`, `context_recall`, `faithfulness`, `answer_relevance` — the same four signals Self-RAG's reflection tokens encoded, externalized.

**GraphRAG and structured retrieval.** Microsoft's GraphRAG (Edge et al., 2024) extracts an entity-relation graph from the corpus offline, then routes queries through graph traversal + community-summary retrieval for "global" questions ("what are the main themes across these documents?") that vector RAG handles poorly. LightRAG (Guo et al., 2024) followed with cheaper dual-level (local + global) retrieval. By late 2025, hybrid GraphRAG + vector RAG is standard for any corpus where entity relationships matter.

**Self-improving retrieval.** RA-DIT (Lin et al.), REPLUG, and follow-ups train the retriever *on the generator's signal* — the retriever learns which passages the generator actually finds useful, rather than what an off-the-shelf relevance model predicts. RankRAG (NVIDIA, 2024) extends this to a single model that does retrieval ranking and answer generation jointly, beating two-stage pipelines on KILT.

**Reasoning models change the calculus.** DeepSeek-R1, OpenAI o1/o3, and Claude 3.7+ extended thinking models internalize the loop: the model "thinks" about whether retrieval is needed and what to retrieve, then issues tool calls. This collapses the Self-RAG fine-tune into prompting + tool use over a strong reasoning base, and the 2025-2026 trend is replacing custom-trained agentic RAG controllers with reasoning-model + tool-loop wrappers.

**Sub-second multi-hop.** Speculative retrieval and KV-cached shared prefixes (SGLang, vLLM prefix caching) have driven multi-hop agentic RAG from 5-10s per query in 2024 to sub-second in well-tuned 2026 stacks for 3-5 hop questions, removing the latency objection that previously pushed teams toward single-shot RAG.

## 8. Benchmarks: Agentic vs Vanilla RAG (Summary)

| System | PopQA acc | HotpotQA EM | 2WikiMQA EM | Cost vs vanilla |
|---|---|---|---|---|
| Vanilla RAG (Llama2-13B) | 45.7 | ~25 | ~22 | 1× |
| Self-RAG (13B) | 55.8 | — | — | ~3-5× (per-segment beam) |
| CRAG + Llama2-7B | 54.3 | — | — | ~1.5× (evaluator + maybe web) |
| Self-CRAG (13B) | 49.0 | — | — | ~4-6× |
| Adaptive-RAG | comparable to multi-step | matches IRCoT | matches IRCoT | ~0.4× of always-multi-step |
| IRCoT (multi-step) | — | ~45-50 | ~50-55 | 3-6× |

(Numbers paraphrased from the original Self-RAG, CRAG, and Adaptive-RAG papers; exact figures depend on retriever choice and corpus.)

Headline pattern: **vanilla RAG is dominated on accuracy by every agentic variant on every benchmark**, but only Adaptive-RAG is dominated on cost-adjusted accuracy. The accuracy ceiling is set by retrieval quality and reasoning ability; the cost floor is set by the routing/evaluator policy.

## 9. Practical Synthesis

A reasonable 2026 production agentic RAG stack composes these patterns:

1. **Adaptive router** (small classifier) decides no-retrieve / single / multi-hop.
2. **Hybrid retrieval** (dense + BM25 + optional graph) per hop.
3. **CRAG-style evaluator** classifies each hop's results; on low confidence, rewrite query and retry, then fall back to web search.
4. **Reasoning model** (R1-class or extended-thinking Claude/GPT) drives the ReAct loop and decides when to stop.
5. **Self-RAG-style grounding check** on the final answer; reject and re-retrieve if support score is low.
6. **Citation enforcement** at decode time (constrained decoding to passage IDs).

Each of these six pieces can be ablated and measured independently, which is the deliverable an agentic RAG system should ship with — not just an accuracy number, but a *policy* whose components can be audited, swapped, and re-evaluated as retrievers, evaluators, and base models improve. The shift from "RAG is a pipeline" to "RAG is a policy" is the actual content of the 2024-2026 agentic-RAG transition.
