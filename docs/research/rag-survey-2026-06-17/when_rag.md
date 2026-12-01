---
doc_id: rag-survey-2026-06-17-when-rag
title: 'RAG survey: when_rag'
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

# RAG survey: when_rag

I have enough material. Let me compile the document.

# When to Use RAG: A 2025-2026 Decision Guide

## Introduction

Retrieval-Augmented Generation (RAG) has graduated from "the default way to add data to an LLM" into one of three or four competing patterns — alongside fine-tuning, long-context-only prompting, and tool-use/agentic retrieval. The 2025-2026 literature now provides concrete evidence about which problem shapes each pattern fits, and the central finding is consistent: **there is no silver bullet**. Choosing RAG is a decision about data freshness, attribution requirements, corpus size relative to context windows, and the cost/latency budget of the deployed system.

This guide synthesizes 2025-2026 benchmark studies (LaRA, ICML 2025; "Long Context vs. RAG for LLMs" 2025; "When Retrieval Succeeds and Fails" 2025) and enterprise practice reports to produce concrete decision rules for picking RAG over the alternatives.

## What RAG is Good For

RAG injects retrieved passages into the model's context at inference time. Its core competence is **grounding generation in a corpus that the model did not memorize**, with citations preserved.

The strongest fit signals are:

1. **The knowledge base changes faster than you can retrain.** Enterprise policies, product docs, SOPs, pricing, and regulatory guidance shift weekly. RAG treats retrieval as a real-time layer — the index is updated, the model is not. [Should You Be Using RAG in 2026?](https://dev.to/riddhesh/should-you-be-using-rag-in-2026-28ef) frames this bluntly: "the information that matters is the information that changed last Tuesday, not last year."

2. **Source attribution and auditability are required.** Regulated domains (legal, medical, finance) need to point to the source paragraph that grounded a claim. Fine-tuning destroys provenance; RAG preserves it. [Atlan's decision guide](https://atlan.com/know/fine-tuning-vs-rag/) and the [Meilisearch comparison](https://www.meilisearch.com/blog/fine-tuning-vs-rag) both list traceability as the deciding factor when explainability is non-negotiable.

3. **The corpus is private and large.** Customer history, internal research, contract repositories — content that "will never be absorbed into a foundation model," per the [Techment 2026 enterprise survey](https://www.techment.com/blogs/rag-in-2026/). If the corpus is also too big to fit in any reasonable context window, retrieval is the only viable shape.

4. **Hallucination cost is high.** RAG reduces fabrication by constraining generation to retrieved evidence — though, as we'll see, this is not automatic.

## RAG vs. Fine-Tuning

Fine-tuning bakes knowledge or behavior into weights. The 2025 consensus is that fine-tuning and RAG solve different problems and are increasingly used together rather than as substitutes.

**Choose fine-tuning when:**
- The target output is a **style, format, or structured-task behavior** (tone, JSON schema adherence, classification, sentiment) rather than a fact lookup. [Kuldeep Paul's 2025 data-driven guide](https://medium.com/@kuldeep.paul08/fine-tuning-vs-rag-which-is-right-for-your-application-a-data-driven-guide-05847e4d4375) emphasizes "consistent response style and brand voice" as the canonical fine-tune signal.
- The underlying knowledge is **stable** (>6 months between meaningful changes) and the cost of a periodic re-tune is bounded.
- **Latency is tight** — every retrieval round-trip is overhead you can't afford in some inference paths.

**Choose RAG when:**
- Knowledge changes more often than your retraining cadence.
- You need explainability and source citations.
- Governance/compliance demands point-in-time auditability over what the system "knew."

**The hybrid pattern is now the enterprise default.** AWS's published guidance, summarized in the [Scalacode 2026 decision guide](https://www.scalacode.com/blog/rag-vs-fine-tuning/), recommends "monthly fine-tuning with sub-weekly RAG updates." Lightly fine-tune for domain style and task shape; layer RAG for current facts.

**Decision rule:** if the question "what is the right answer?" depends on a document that exists, use RAG. If the question is "how should the answer be shaped/formatted/toned?", use fine-tuning. Most production systems need both.

## RAG vs. Long-Context-Only

The 2024 prediction that 1M-token context windows would "kill RAG" did not survive 2025 benchmarking. The most rigorous comparison is the **LaRA benchmark** (Li et al., ICML 2025, [arXiv:2502.09977](https://arxiv.org/abs/2502.09977)), with 2,326 test cases across four QA task categories and three long-context types, evaluated on seven open-source and four proprietary LLMs.

LaRA's headline conclusion is in its title: **"No Silver Bullet for LC or RAG Routing."** The optimal choice depends on model parameter size, long-text capability, context length, task type, and retrieval-chunk characteristics. [The ICML poster summary](https://icml.cc/virtual/2025/poster/46069) and [Alibaba-NLP's reference implementation](https://github.com/Alibaba-NLP/LaRA) provide reproducible results.

Complementary findings from ["Long Context vs. RAG for LLMs: An Evaluation and Revisits" (arXiv:2501.01880)](https://arxiv.org/pdf/2501.01880) show that **when the data fits in the window**, top-tier 1M-context models (GPT-4.1, Gemini 2.5 series) beat naive RAG by ~10.9% and agentic RAG by ~4.4% on average.

But "fits in the window" is doing heavy lifting in that sentence. The [Redis production trade-offs analysis](https://redis.io/blog/rag-vs-large-context-window-ai-apps/) and [Sitepoint's 1M-token comparison](https://www.sitepoint.com/long-context-vs-rag-1m-token-windows/) document the cost structure clearly:

- **RAG pays for embedding the query + retrieving ~3-10 chunks + generating ~2-4K tokens.**
- **Long-context pays for every token in the window on every request** — a 500K-token prompt at modern per-million pricing is dollars per call, not cents.

**Concrete decision rules (RAG vs. long-context-only):**

| Condition | Choose |
|---|---|
| Corpus > model context window | **RAG** (only option) |
| Corpus < window, interactive latency budget < 2s | **RAG** (long-context prefill dominates TTFT) |
| Corpus < window, batch/analytical workload, high-quality model | **Long-context** (fewer retrieval failure modes) |
| Tens of thousands of similar queries against the same corpus | **RAG** (per-query cost wins by 10-100×) |
| One-shot deep analysis of a single large document | **Long-context** |
| Queries are multi-hop and require synthesis across distant passages | **Long-context** (or agentic RAG) |

The [RAGFlow 2025 year-end review](https://ragflow.io/blog/rag-review-2025-from-rag-to-context) frames the shift as "from RAG to context": both patterns coexist, and routing between them is itself becoming a system component. ["Route Before Retrieve" (arXiv:2605.10235)](https://arxiv.org/html/2605.10235) explores using the LLM itself as the router.

## RAG vs. Tool-Use / Agentic Retrieval

Tool-use — letting the model call a function, search engine, SQL endpoint, or API — overlaps RAG but is not the same. Static RAG retrieves once based on the user query; tool-use lets the model decide when, what, and how to look up information, iteratively.

The performance gap is large. [Survey on Reasoning Agentic RAG (arXiv:2506.10408)](https://arxiv.org/pdf/2506.10408) and the [Agentic RAG survey (arXiv:2501.09136)](https://arxiv.org/abs/2501.09136) document cases where static RAG achieves ~34% accuracy and agentic patterns reach ~89% on the same task — described as "a categorical capability gap" rather than incremental improvement.

**Prefer plain RAG over agentic/tool-use when:**
- Queries are **single-hop fact lookups** with clear retrieval targets.
- Latency budget cannot absorb 2-5 extra LLM round-trips.
- The user-facing failure mode of an extra wrong tool call is worse than a missed-but-honest "I don't know."
- The corpus is text-only and well-chunked.

**Prefer agentic/tool-use retrieval when:**
- The query is **underspecified or multi-hop** (needs decomposition before retrieval makes sense).
- The corpus is **heterogeneous**: text + SQL + APIs + live data. ["Fishing for Answers" (arXiv:2509.04820)](https://arxiv.org/pdf/2509.04820) shows iterative strategies dominate on multi-source tasks.
- The system needs **conditional retrieval** — sometimes the model already knows the answer and a forced retrieval injects noise.
- **Live state** is involved (current prices, stock levels, weather, calendar). Pure RAG over a stale index can't compete with a tool call.

The 2026 enterprise pattern, per [Techment's "10 RAG Architectures in 2026"](https://www.techment.com/blogs/rag-architectures-enterprise-use-cases-2026/), is to use plain RAG as the **default retrieval primitive** and wrap it in an agentic shell only when query complexity justifies the cost — not by default.

## When NOT to Use RAG

RAG's failure modes are well-documented in 2025 literature and should inform the negative decision:

- **Retrieval noise.** ["Classifying Errors in RAG Systems" (arXiv:2510.13975)](https://arxiv.org/pdf/2510.13975) finds incorrect outputs persist even when the retrieved passage contains the answer — evidence presence ≠ faithful integration. If your evaluation can't separate retrieval errors from generation errors, RAG will produce hard-to-debug failures.
- **Over-chunking.** [Arman Shirzad's late-2025 practical insight](https://medium.com/@armanshirzad/retrieval-augmented-generation-in-late-2025-a-practical-insight-89e5ce2ccb88) catalogs the "tiny-chunk noise" failure: shredded documents lose long-range cues, especially in code and structured text.
- **Stylistic or behavioral tasks.** RAG cannot teach a model a new tone; it only injects facts. Use fine-tuning.
- **The corpus is small enough to fit in context.** The infrastructure cost of an index + reranker + eval loop is not worth it for <100K tokens of stable reference material — just paste it in the system prompt.
- **No reliable ground truth for evaluation.** Without RAGAS-style eval loops, RAG drift in production goes undetected. ["When Retrieval Succeeds and Fails" (arXiv:2510.09106)](https://arxiv.org/pdf/2510.09106) argues this evaluation gap is the dominant cause of RAG project failures.

## The Composite Decision Rule

Walk this checklist top-to-bottom; stop at the first match.

1. **Is the corpus < 50K tokens and stable?** → Paste it in the prompt. Don't build RAG.
2. **Is the task about output style, format, or behavior?** → Fine-tune (and stop, unless you also need fresh facts).
3. **Does the corpus exceed the model's context window?** → RAG is required.
4. **Does the query involve live state, multi-hop reasoning, or heterogeneous sources?** → Agentic RAG / tool-use.
5. **Does the corpus fit in context, is the workload batch/analytical, and is per-query cost not a constraint?** → Long-context-only is viable.
6. **Otherwise (corpus fits, but high query volume, interactive latency, or attribution needed)** → Plain RAG.
7. **Production reality:** most enterprise systems land on **fine-tuned base + RAG retrieval layer**, with an agentic wrapper for the top 10-20% of queries that warrant it.

## References

- Li et al. (2025). [LaRA: Benchmarking Retrieval-Augmented Generation and Long-Context LLMs — No Silver Bullet for LC or RAG Routing](https://arxiv.org/abs/2502.09977). ICML 2025. [Code](https://github.com/Alibaba-NLP/LaRA).
- [Long Context vs. RAG for LLMs: An Evaluation and Revisits (arXiv:2501.01880)](https://arxiv.org/pdf/2501.01880).
- [When Retrieval Succeeds and Fails: Rethinking Retrieval-Augmented Generation for LLMs (arXiv:2510.09106)](https://arxiv.org/pdf/2510.09106).
- [Reasoning RAG via System 1 or System 2: A Survey (arXiv:2506.10408)](https://arxiv.org/pdf/2506.10408).
- [Agentic Retrieval-Augmented Generation: A Survey (arXiv:2501.09136)](https://arxiv.org/abs/2501.09136).
- [Fishing for Answers: One-shot vs. Iterative Retrieval (arXiv:2509.04820)](https://arxiv.org/pdf/2509.04820).
- [Classifying and Addressing Errors in RAG Systems (arXiv:2510.13975)](https://arxiv.org/pdf/2510.13975).
- [Route Before Retrieve (arXiv:2605.10235)](https://arxiv.org/html/2605.10235).
- [RAGFlow: From RAG to Context — 2025 Year-End Review](https://ragflow.io/blog/rag-review-2025-from-rag-to-context).
- [Atlan: Fine-Tuning vs RAG Decision Guide](https://atlan.com/know/fine-tuning-vs-rag/).
- [Meilisearch: Fine-tuning vs RAG](https://www.meilisearch.com/blog/fine-tuning-vs-rag) and [RAG vs Long-Context LLMs](https://www.meilisearch.com/blog/rag-vs-long-context-llms).
- [Scalacode: RAG vs Fine-Tuning in 2026](https://www.scalacode.com/blog/rag-vs-fine-tuning/).
- [Kuldeep Paul: Fine-Tuning vs RAG — A Data-Driven Guide (Oct 2025)](https://medium.com/@kuldeep.paul08/fine-tuning-vs-rag-which-is-right-for-your-application-a-data-driven-guide-05847e4d4375).
- [Redis: RAG vs Large Context Window Trade-offs](https://redis.io/blog/rag-vs-large-context-window-ai-apps/).
- [Sitepoint: Long Context vs RAG with 1M Token Windows](https://www.sitepoint.com/long-context-vs-rag-1m-token-windows/).
- [Techment: RAG in 2026](https://www.techment.com/blogs/rag-in-2026/) and [10 RAG Architectures in 2026](https://www.techment.com/blogs/rag-architectures-enterprise-use-cases-2026/).
- [Should You Be Using RAG in 2026? (dev.to)](https://dev.to/riddhesh/should-you-be-using-rag-in-2026-28ef).
- [Arman Shirzad: RAG in Late 2025 — A Practical Insight](https://medium.com/@armanshirzad/retrieval-augmented-generation-in-late-2025-a-practical-insight-89e5ce2ccb88).
