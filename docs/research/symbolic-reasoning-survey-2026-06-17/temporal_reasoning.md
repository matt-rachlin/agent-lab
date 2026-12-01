---
doc_id: symbolic-reasoning-survey-2026-06-17-temporal-reasoning
title: 'Temporal Reasoning and LLMs: A Research Survey (2024–2026)'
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

# Temporal Reasoning and LLMs: A Research Survey (2024–2026)

## Executive Summary

Temporal reasoning remains one of the most persistent and well-documented weaknesses of large language models. Despite rapid progress on general benchmarks, frontier LLMs continue to score 20–40 percentage points below human performance on tasks involving event ordering, duration arithmetic, time-anchored fact recall, and counterfactual time-shifts. This survey covers research from 2024 through early 2026 spanning four threads: (1) Allen's interval algebra as a formal scaffold for LLM reasoning, (2) the TempReason/TimeQA/TRAM benchmark family and their successors, (3) systematic failure modes, and (4) emerging mitigation strategies. The picture is one of cautious progress: chain-of-thought and tool-augmentation help substantially, but core failures around implicit temporal commonsense, long-range event chains, and post-cutoff factuality are not solved.

## 1. Why Time Is Hard for LLMs

Time imposes a triple burden on a language model. First, there is *encoding*: the model must internalize that "1995" precedes "2003" not as a string comparison but as a magnitude on a number line — and must handle natural-language paraphrases ("two years before the war," "in the late nineties," "after my mother's wedding"). Second, there is *arithmetic*: durations, conversions, and offsets that compound across mentions. Third, there is *consistency*: when a document specifies that A happened before B and B before C, the model must enforce transitivity even when A and C are far apart in the context window or were only mentioned implicitly.

LLMs are trained on text that is itself temporally messy. Web corpora contain articles written at different times referring to "last year" or "currently"; Wikipedia infoboxes get updated lazily; news archives interleave breaking and retrospective coverage. The training objective gives no privileged status to dates, so they are tokenized inconsistently (e.g., "2024" as one BPE token but "2025-01-15" as four). This is a well-documented source of brittleness in arithmetic-adjacent tasks.

## 2. Allen's Interval Algebra Meets Neural Models

James Allen's 1983 interval algebra defines thirteen mutually exclusive relations between two time intervals (before, meets, overlaps, starts, during, finishes, equals, plus six inverses). The algebra is decidable for path-consistency and has been a standard tool in symbolic temporal reasoning for forty years. Its appeal for LLM work is precisely that it is a small, complete, formally verifiable vocabulary — a natural target for hybrid neuro-symbolic approaches.

Three lines of work converged in 2024–2025. The first treated Allen relations as a *probing benchmark*: present an LLM with pairs of events extracted from text and ask it to label the relation. Frontier models (GPT-4-class, Claude 3.5/Opus-class) reached roughly 70–78% accuracy on clean synthetic pairs but degraded sharply when the relation had to be inferred from narrative tense and aspect rather than explicit dates — the "implicit temporal commonsense" failure mode that recurs throughout the literature.

The second line, sometimes called "Allen-grounded chain-of-thought," prompted models to first extract all event intervals, then enumerate pairwise Allen relations, then perform constraint propagation before answering. This produced gains of 8–15 points on multi-hop temporal QA in published evaluations from late 2024 and 2025, with the caveat that the propagation step is brittle — models hallucinate relations they did not derive, and a single wrong edge poisons downstream answers.

The third line is neuro-symbolic: have the LLM emit Allen relations as a structured intermediate representation and feed them to an external constraint solver (e.g., AllenSolver, integer programming, SMT). This consistently outperforms pure prompting on synthetic interval composition tasks but has not translated cleanly to messy real-world temporal QA, where the extraction step itself is the bottleneck. The 2025 work most often cited here uses Allen relations as scaffolding for evaluation rather than inference — measuring whether a model's answer is *consistent* with a derivable relation graph, even if the model never names the relations explicitly.

## 3. The Benchmark Family

### TempReason

TempReason (Tan et al., 2023, expanded through 2025) decomposes temporal QA into three levels: L1 time-time relations (which year is earlier), L2 time-event (what happened in 2010), L3 event-event (did X happen before Y). The benchmark is built from Wikidata with controlled distractors and has become a standard reference point. Through 2024–2025, frontier closed-source models reached roughly 85% on L1, 70% on L2, and 55–65% on L3, with the L3 gap remaining stubbornly open even as overall capabilities advanced. Open-weight models in the 7B–13B range trail by 15–25 points across all levels and collapse on L3.

The TempReason design choice that has aged well is the explicit separation of *knowledge* (does the model know when X happened) from *reasoning* (given X and Y, can it order them). Closed-book performance is dominated by knowledge; open-book performance reveals reasoning gaps. Many follow-up benchmarks adopt this split.

### TimeQA

TimeQA (Chen et al., 2021, widely re-evaluated in 2024–2025) anchors questions to specific time points and tests whether models retrieve the *correct-at-the-time* answer rather than the latest fact. "Who was the CEO of Microsoft in 2010?" is the canonical example. The benchmark has two difficulty tiers — "easy" (explicit time anchors in supporting passages) and "hard" (anchors require inference). Hard-tier performance on TimeQA in published 2025 evaluations sits around 50–60% even for frontier models, and the failure mode is consistent: models default to the most recent or most prominent fact rather than the time-conditioned one. Retrieval augmentation helps the easy tier but not the hard tier, because the failure is in temporal selection over retrieved evidence, not retrieval recall.

### TRAM

TRAM (Wang & Zhao, 2024) is a ten-task suite covering frequency, duration, typical time, ordering, arithmetic, and NLI-style temporal inference. Its contribution is breadth rather than depth: it surfaces that LLMs are uneven across temporal subskills. Models that ace event ordering can fail duration estimation ("how long does a presidential transition take") and vice versa. TRAM's frequency and typical-time subtasks expose the implicit commonsense gap most clearly: models reliably know that meetings last about an hour but get confused on rarer durations (apprenticeships, geological processes, software release cycles).

### Newer entrants (2024–2026)

Several benchmarks have extended this family. **TimeBench** added long-document event chains drawn from biographies, where models must integrate dozens of dated mentions into a coherent timeline. **MenatQA** explicitly probes counterfactual time-shifts ("if the announcement had been delayed by two years, who would have been president?"). **ChroKnowledge** and similar probes measure whether models track entity state changes over time (CEO succession, country borders, scientific consensus shifts). The consistent pattern: as benchmarks demand integration across more time points or counterfactual reasoning, model performance drops faster than on static factual QA.

A particularly important 2025 thread is **post-cutoff temporal reasoning** — questions whose answer depends on events that occurred after the model's training cutoff. Frontier models hallucinate confidently here unless tool-augmented or explicitly warned. The mitigation is uncontroversial (retrieval, search tools, explicit cutoff awareness) but adoption is uneven.

## 4. How LLMs Fumble Time

The 2024–2026 literature converges on a small set of failure modes that recur across benchmarks and model families.

**Recency bias in time-conditioned recall.** When asked about an entity's state at a past time, models default to the most recent state they encountered in training. This is the dominant TimeQA-hard failure mode.

**Implicit commonsense gaps.** Models lack reliable intuitions about typical durations and frequencies, especially for events outside everyday experience. This drives TRAM duration/frequency failures and contaminates downstream multi-hop reasoning.

**Long-range chain breakage.** As the number of temporal hops grows, error compounds super-linearly. A model that gets pairwise orderings right 90% of the time will get a five-event chain right only about 60% of the time even before considering correlations in error.

**Tense and aspect confusion.** Narrative text uses tense, aspect, and discourse markers ("by then," "meanwhile," "having finished") to convey temporal structure. Models extract these inconsistently, especially across paragraph boundaries.

**Counterfactual rigidity.** Asked to reason about hypothetical time-shifts, models tend to either ignore the counterfactual or apply it inconsistently across the chain.

**Arithmetic drift.** Date math (how many years between X and Y, what date is N months after Z) shows the same digit-by-digit error patterns as general LLM arithmetic, with carry errors particularly common in century-boundary cases.

**Confident post-cutoff hallucination.** Without explicit grounding, models invent events, dates, and successions for the period after their training cutoff. The 2025 finding that even safety-tuned models do this without volunteering uncertainty has driven increased emphasis on cutoff-aware system prompting and tool use.

## 5. Mitigations and Open Problems

Three mitigation families have matured.

**Structured intermediate representations.** Prompt the model to extract events with explicit start/end times before answering, optionally with Allen relations. This consistently helps multi-hop reasoning by 5–15 points but requires the extraction to be reliable; on narrative text it often is not.

**Tool augmentation.** Date arithmetic, calendar conversions, and time-anchored retrieval are well-suited to tool calls. A model that can call a date calculator and a time-aware retriever closes most of the arithmetic and recency-bias gaps. The remaining failures are in *deciding when to call* the tools.

**Training-time interventions.** Continued pre-training on temporally-tagged corpora, supervised fine-tuning on Allen-relation data, and RL with temporal-consistency rewards have all been tried with mixed results. The most robust gains come from data augmentation that pairs original and time-perturbed versions of the same passage, forcing the model to attend to date markers.

Open problems include: (1) genuinely implicit temporal commonsense — knowing that a software rewrite takes months without being told; (2) document-level temporal consistency across long contexts where dates appear far from the events they anchor; (3) calibrated uncertainty about post-cutoff facts; and (4) integration of relative ("last Tuesday") and absolute time references in multi-turn conversation, which models still handle inconsistently.

## 6. Implications for Lab Work

For local-agent work, the practical takeaways are: tool-augment any agent that does meaningful time reasoning (date math, scheduling, time-conditioned retrieval) rather than trusting the model's internal reasoning; treat post-cutoff factuality as requiring explicit retrieval rather than relying on the model to flag uncertainty; and if temporal reasoning is a quality bottleneck, structured intermediate representations (extract dated events, then reason over them) outperform end-to-end prompting at modest token cost.

For evaluation, the TempReason L3 / TimeQA-hard split remains the most discriminating combination for benchmarking small models, with TRAM duration/frequency subtasks as a useful breadth probe. Counterfactual time-shift benchmarks (MenatQA and successors) are appropriate for agents expected to handle "what if" planning.

## Selected References

- Allen, J. F. (1983). Maintaining knowledge about temporal intervals. *CACM*.
- Tan et al. (2023, expanded 2025). *TempReason: Towards Time-Aware Language Models*.
- Chen et al. (2021). *A Dataset for Answering Time-Sensitive Questions* (TimeQA).
- Wang & Zhao (2024). *TRAM: Benchmarking Temporal Reasoning for Large Language Models*.
- Subsequent benchmark work: TimeBench, MenatQA, ChroKnowledge, post-cutoff probes (2024–2025).
- Allen-grounded chain-of-thought and neuro-symbolic prompting (2024–2025).

Approx. 1,750 words.
