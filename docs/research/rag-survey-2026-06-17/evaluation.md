---
doc_id: rag-survey-2026-06-17-evaluation
title: 'Evaluating RAG Systems: A 2024-2026 Practitioner''s Survey'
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

# Evaluating RAG Systems: A 2024-2026 Practitioner's Survey

Retrieval-Augmented Generation (RAG) has become the default architecture for grounding LLMs in domain knowledge, but evaluating these systems remains genuinely hard. A RAG pipeline has at least two failure modes — retrieval misses and generation hallucinations — that interact in non-obvious ways, and the metrics that worked for either component alone don't compose cleanly. This survey covers the major evaluation frameworks (RAGAS, TruLens, ARES), the metrics that have emerged as standard, the public benchmarks that 2024-2026 research now cites, and the pitfalls that trip up practitioners shipping production RAG.

## The decomposition problem

The foundational insight underlying modern RAG evaluation is that end-to-end answer quality conflates too many sources of error. The dominant framing — popularized by RAGAS (Es et al., EACL 2024) and now standard — decomposes evaluation along the **RAG triad**: the question, the retrieved context, and the generated answer. Each pair of vertices yields a distinct metric:

- **Faithfulness** (answer ↔ context): Does the answer only make claims that are supported by the retrieved context? This catches hallucination conditional on retrieval.
- **Answer relevance** (answer ↔ question): Does the answer actually address what was asked, or does it drift?
- **Context precision** (question ↔ context, ranking): Are the relevant chunks ranked high in what was retrieved?
- **Context recall** (question ↔ context, coverage): Did retrieval pull in everything needed to answer?

This decomposition matters because a system can score well end-to-end on easy questions while being catastrophically broken on the hard ones. A retriever that pulls 20 chunks where the right answer is buried at rank 15 will often still produce correct answers (the LLM is good at finding needles), but it's a brittle system — switch to a shorter context window or a less capable generator and quality collapses. Context precision surfaces this where end-to-end accuracy hides it.

## RAGAS

[RAGAS](https://github.com/explodinggradients/ragas) operationalized the triad as a reference-free evaluation library. Its key contribution was showing you could compute faithfulness, answer relevance, and context relevance using only an LLM judge and the artifacts the RAG system already produces — no human-labeled ground truth required for the core metrics. Faithfulness is computed by extracting atomic claims from the answer and asking the judge whether each is entailed by the context. Answer relevance is computed by having the LLM generate hypothetical questions from the answer and measuring embedding similarity to the original.

The 2024-2026 evolution of RAGAS has been toward **richer evaluation primitives**: aspect-critic metrics (does the answer satisfy a stated rubric like "uses formal tone"), multi-turn metrics for conversational RAG, and tighter integration with synthetic test set generation. The synthetic test set generator builds question-answer pairs from a corpus using an evolutionary approach (simple → reasoning → multi-context → conditional), which addresses one of the biggest practical problems: most teams don't have labeled eval sets for their domain.

The caveats are well-known. Faithfulness scores depend heavily on the judge model — GPT-4-class judges agree with humans roughly 80-85% on factual entailment but degrade on technical domains. The claim-extraction step is itself a source of error; if a claim gets split awkwardly, faithfulness can flag a faithful answer.

## TruLens

[TruLens](https://www.trulens.org/) (Snowflake/TruEra) takes a more instrumentation-first approach. Where RAGAS is a metrics library you call after the fact, TruLens wraps the application and records every LLM call, retrieval, and tool invocation as a trace. The "feedback functions" — TruLens's term for what RAGAS calls metrics — run against these traces, so you get the triad scores plus the ability to define custom feedback over arbitrary spans of the trace.

The practical advantage is **debugging**. When a faithfulness score drops, you can drill into the trace, see which chunk was retrieved, which prompt was sent, and what the judge flagged. This matters because aggregate scores tell you what's broken but not why. TruLens also ships honesty/harmlessness/helpfulness feedback functions out of the box, addressing the safety axis that pure RAG-quality metrics miss.

The trade-off is operational weight. RAGAS is a one-line `evaluate()` over a dataframe; TruLens wants you to instrument the app and stand up its tracking server. For ad-hoc evaluation RAGAS wins; for production observability TruLens is the better fit.

## ARES

[ARES](https://github.com/stanford-futuredata/ARES) (Saad-Falcon et al., NAACL 2024) is methodologically the most rigorous of the three. The motivation: LLM-as-judge metrics like RAGAS's are uncalibrated — you don't know whether a faithfulness score of 0.85 corresponds to 85% of answers being actually faithful, and the gap can be large and direction-unknown.

ARES addresses this by **fine-tuning lightweight classifiers** (DeBERTa-v3 scale) on synthetically generated training data, then using **prediction-powered inference (PPI)** to combine the cheap classifier predictions with a small set of human labels. PPI gives you a confidence interval on the true score that's tighter than what you'd get from the human labels alone, while remaining unbiased even when the classifier is wrong. The framework targets the same triad — context relevance, answer faithfulness, answer relevance — but its scores carry statistical guarantees.

The practical cost is the human labeling step (~150-300 labels per metric to get useful PPI intervals) and the classifier-training pipeline. ARES is the right tool when you need defensible numbers — vendor comparisons, ship/no-ship gates, paper results — and overkill for daily development iteration.

## Benchmarks 2024-2026

The benchmark landscape has matured significantly since the early NaturalQuestions/HotpotQA era. The benchmarks that 2024-2026 RAG papers actually cite:

**RGB** (Chen et al., AAAI 2024) — The Retrieval-Augmented Generation Benchmark probes four specific failure modes: noise robustness (irrelevant chunks mixed with relevant), negative rejection (correct answer is "I don't know" because context lacks it), information integration (answer requires combining multiple chunks), and counterfactual robustness (context contradicts the LLM's parametric knowledge). The last is the most interesting — it measures whether the system trusts retrieval over the model's priors, which is essentially the entire point of RAG.

**CRUD-RAG** (Lyu et al., 2024) — Frames evaluation by the CRUD verbs: Create (open-ended generation grounded in context), Read (QA), Update (modifying text with retrieved knowledge), Delete (summarization that removes redundancy). The contribution is that CRUD-RAG captures use cases — translation, summarization, content rewriting — that pure QA benchmarks miss but represent a large fraction of real RAG deployments.

**MultiHop-RAG** (Tang & Yang, COLM 2024) — Targets the multi-hop reasoning failure mode that single-step retrieval handles poorly. Questions require chaining facts across multiple documents (e.g., "Which of the companies that reported earnings on Monday had a higher P/E ratio than X's average?"). Most production RAG systems perform 30-50 points worse on multi-hop than single-hop, and MultiHop-RAG quantifies this gap. It's now a standard evaluation for agentic / iterative-retrieval systems.

**FreshQA** (Vu et al., 2024) — Tests temporal robustness. Questions whose correct answers change over time, with explicit categorization (never-changing, slow-changing, fast-changing, false-premise). This benchmark exposed that even top-tier LLMs were getting ~80% of fast-changing questions wrong without retrieval, and that naive retrieval often made things worse by surfacing outdated cached content. The follow-up FreshLLMs work showed search-augmented prompting closing most of the gap.

**Others worth knowing**: KILT (legacy, knowledge-intensive benchmark suite still used for retrieval evaluation), MIRAGE for medical RAG, LegalBench-RAG for legal domain, and CRAG (Meta KDD Cup 2024) which became a de facto industry benchmark with its emphasis on dynamic, multi-source, multi-modal questions. The 2025 BEIR-NeuCLIR extensions added cross-lingual retrieval coverage that prior benchmarks lacked.

## LLM-as-judge for RAG

The dominant evaluation engine across all three frameworks is LLM-as-judge. The 2024-2026 literature has converged on several findings worth internalizing:

**Position bias is real and persistent.** When asking a judge to compare two answers, the one shown first wins roughly 55-60% of the time on coin-flip cases. Mitigation: always score with both orderings and average, or use pointwise scoring instead of pairwise.

**Self-preference bias.** Judges prefer outputs from their own model family. GPT-4 judges rate GPT-4 generations higher than equivalent Claude generations, and vice versa. For vendor-comparison evaluations, use a judge from a third model family, or use ARES-style calibration with human labels.

**Verbosity bias.** Longer answers get higher scores even controlling for content quality. This is particularly nasty for faithfulness scoring on summarization-style tasks. Mitigation: include length normalization in the rubric, or use claim-level rather than answer-level scoring (RAGAS's approach).

**Judge-model capability matters more than judge prompt.** A weak model with a sophisticated rubric underperforms a strong model with a simple rubric. The 2025 follow-on work on Prometheus-2 and JudgeBench established that domain-specialized judges trained on rubric-following data can match GPT-4-class judges at smaller scale, which matters for cost when evaluating thousands of traces.

**Chain-of-thought helps for entailment, hurts for relevance.** Asking the judge to reason before scoring improves faithfulness judgments (where the reasoning step grounds the verdict in specific spans) but degrades relevance scoring (where the judge talks itself into spurious justifications). Use CoT selectively.

## Common pitfalls

A composite list of the failure modes that bite RAG evaluation in practice:

1. **Evaluating retrieval and generation as one number.** End-to-end QA accuracy can mask a broken retriever that the generator is compensating for. Always report context precision/recall separately.

2. **Synthetic-eval-set contamination.** If you generate your eval questions from the same corpus the RAG system retrieves over, and especially with the same embedding model, the questions encode the chunking/embedding choices you're trying to test. This inflates retrieval metrics. Hold out documents, or use distributionally distinct question generators.

3. **Judge contamination of metric choice.** Using GPT-4 both as the generator (in your RAG app) and the judge gives you a metric that scores GPT-4 highly. Use a different judge family for any comparison evaluation.

4. **Ignoring "I don't know" as a correct answer.** Many benchmarks (and most production systems) treat refusal as failure. RGB's negative-rejection axis is the corrective — a system that confidently answers when context is insufficient is worse than one that abstains.

5. **Chunk-level vs document-level retrieval evaluation mismatch.** If your retriever returns chunks but your ground truth labels documents, recall@k is artificially inflated (you only need one chunk from the right doc). Be explicit about granularity.

6. **Static benchmarks for a non-stationary problem.** RAG systems are deployed against changing corpora. A benchmark frozen in 2024 doesn't tell you about behavior in 2026 when the underlying knowledge has drifted. FreshQA is the canonical example; in domain deployment, periodically refresh the eval set.

7. **Context length as a confound.** Long-context models (1M+ tokens) make naive retrieval look better than it is — they recover from poor retrieval by brute-forcing more chunks. The 2025 RULER and NoLiMa benchmarks showed that effective context length is often 10-20% of advertised, so this safety net is thinner than it appears.

8. **Faithfulness ≠ correctness.** An answer can be perfectly faithful to retrieved context that is itself wrong. Faithfulness without context-correctness gives you a system that confidently parrots bad sources. Pair faithfulness with context-source-quality metrics, or with separately-grounded correctness checks.

9. **No latency/cost axis.** A RAG system that scores 5 points higher but costs 10x more and adds 2s of latency is worse for most deployments. Report quality alongside p50/p95 latency and per-query cost.

10. **Ignoring failure-mode taxonomy.** Aggregate scores don't tell you whether your system fails on multi-hop, on temporal questions, on adversarial context, or on out-of-domain queries. Stratify evaluation by question type — RGB's four-axis split is a reasonable starting taxonomy.

## What to actually do

For a team standing up RAG evaluation today, a defensible minimum is: RAGAS for the daily-iteration loop (cheap, decomposed, fast); ARES or human spot-checks for ship-gates and vendor decisions (calibrated, defensible); MultiHop-RAG plus a domain-specific held-out set for benchmarking (covers the hard cases plus your actual distribution); and TruLens-style tracing if you're past prototype stage (you'll need it for debugging). Reserve LLM-as-judge metrics for components where you've verified judge-human agreement on a calibration set — don't trust the numbers to within fewer percentage points than your judge's noise floor, which is usually 3-5 points.

The deepest lesson from the 2024-2026 literature is that RAG evaluation is increasingly converging with agent evaluation. As systems iterate retrieval, use tools, and self-critique, the static "question → context → answer" triad gives way to evaluating trajectories — which is harder, less standardized, and where the next two years of benchmarks will focus.
