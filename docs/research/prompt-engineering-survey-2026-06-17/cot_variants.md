---
doc_id: prompt-engineering-survey-2026-06-17-cot-variants
title: 'Chain-of-Thought Reasoning and Its Variants: A 2024-2026 Survey'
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

# Chain-of-Thought Reasoning and Its Variants: A 2024-2026 Survey

## Introduction

Chain-of-Thought (CoT) prompting has become the foundational technique for eliciting multi-step reasoning from large language models. Since its introduction by Wei et al. (2022), a rapidly proliferating family of variants has extended the basic linear-trace paradigm into branching, graph-structured, parallel, and iterative reasoning schemes. This survey covers the core methods through mid-2026, focusing on their mechanisms, empirical comparisons, and the trade-offs that govern when each is worth its cost.

## Chain-of-Thought (CoT)

The original CoT technique (Wei et al., 2022) prompts the model with few-shot exemplars that demonstrate intermediate reasoning steps before producing a final answer. By eliciting an explicit reasoning trace, CoT substantially improves performance on arithmetic, commonsense, and symbolic reasoning tasks — for PaLM 540B, GSM8K accuracy jumped from 17.9% (standard prompting) to 56.9% with CoT. The mechanism is hypothesized to allow the model to allocate more "computation tokens" per problem and to keep partial results in context.

Limitations surfaced quickly: CoT is a single linear trace, so a wrong early step usually propagates to a wrong answer; quality depends heavily on exemplar selection; and the technique offers no recovery or backtracking. A 2024 study by Sprague et al. ("To CoT or not to CoT?") found that CoT helps primarily on math and symbolic logic — gains on knowledge and commonsense tasks are often within noise, complicating the assumption that CoT is universally useful.

## Zero-shot CoT

Kojima et al. (2022) showed that appending the trigger phrase "Let's think step by step" to a question elicits reasoning traces without any exemplars. This is operationally simpler than few-shot CoT and removes the exemplar-selection problem, at some accuracy cost on hard math tasks. By 2024-2026, zero-shot CoT had been largely absorbed into base model training: frontier models (Claude 3.5+, GPT-4o, Gemini 1.5+) emit reasoning traces by default, making the explicit trigger redundant for most tasks. The technique remains useful for smaller or older models and for forcing reasoning on tasks where the model would otherwise jump to an answer.

A notable refinement is Auto-CoT (Zhang et al., 2023), which clusters questions and auto-selects diverse exemplars, partially closing the gap between zero-shot and manually-curated few-shot CoT.

## Self-Consistency

Self-Consistency (Wang et al., 2022; widely adopted by 2024) replaces greedy decoding with sampling K independent CoT traces and taking a majority vote over final answers. The intuition is that correct answers tend to be reachable via multiple distinct reasoning paths, while errors are idiosyncratic. Empirically, Self-Consistency at K=40 lifts PaLM 540B's GSM8K from 56.9% to 74.4% — among the largest single-technique gains in the CoT literature.

The cost is linear in K. Adaptive-Consistency variants (Aggarwal et al., 2023) stop sampling early once a confident majority emerges, typically reducing the sample budget by 30-50% at near-equal accuracy. By 2025, Self-Consistency had become the default ensembling layer beneath nearly every other CoT variant in serious empirical comparisons — when a paper reports "ToT+SC" or "GoT+SC," that's why.

A subtle failure mode documented in 2024-2025: on tasks where the model is systematically biased toward a wrong answer (e.g., certain combinatorial puzzles), majority voting amplifies the bias rather than correcting it. Self-Consistency works when errors are random, not when they are correlated.

## Tree of Thoughts (ToT)

Yao et al. (2023) introduced Tree of Thoughts, generalizing CoT to a tree-structured search over intermediate "thought" states. At each node, the LM proposes multiple candidate next-thoughts; a value function (LM-as-judge or task-specific heuristic) scores them; a search algorithm (BFS or DFS with backtracking) explores promising branches.

The headline result was Game of 24: GPT-4 with CoT solved 4% of instances; with ToT (BFS, breadth=5), it solved 74%. Comparable gains were shown on Mini Crosswords and Creative Writing. The mechanism is genuinely different from Self-Consistency — ToT can recover from a bad mid-trace step by backtracking, while SC discards the entire trace.

ToT's costs are substantial: a single 24-game instance can cost 50-100× a CoT call due to the proposal/evaluation/expansion cycle. The value function is the central design decision; LM self-evaluation introduces a second source of error, and miscalibrated value estimates collapse the search to a noisy linear walk. By 2024-2025, ToT became the reference baseline for "deliberate reasoning" methods, and its core insight — explicit search over partial reasoning states — anchors most subsequent variants.

## Graph of Thoughts (GoT)

Besta et al. (2023, refined through 2024) generalized the tree to a directed graph: thoughts become vertices, dependencies become edges, and graph operations (aggregate, refine, merge) let the system combine partial solutions and reuse intermediate results. The motivating example is sorting — GoT can decompose a sort into sub-sorts, solve each, then aggregate via merge operations the LM proposes.

GoT outperforms ToT on tasks with natural decomposition-then-aggregation structure (sorting, set operations, document merging), reporting ~62% quality improvement over ToT on sorting at lower token cost in the original benchmarks. On tasks without obvious aggregation structure (Game of 24, crosswords), the advantage shrinks or reverses — the graph machinery imposes overhead that pure search doesn't repay.

The major practical issue documented in 2024-2025 empirical work: the "graph of operations" must be hand-designed per task class, which limits generality. Attempts to have the LM itself propose the graph topology (meta-GoT) have shown promise but inflate costs further and inherit the same calibration problems as ToT's value function.

## Skeleton of Thought (SoT)

Ning et al. (2023) targeted a different axis: latency. SoT first prompts the model to produce a short "skeleton" — a numbered list of points the answer should cover — then expands each point in parallel via batched LM calls. The combined output is the final answer.

SoT delivers 1.5-2.4× wall-clock speedup on Vicuna-style open-ended generation benchmarks with negligible (sometimes slightly positive) quality change on tasks where the answer naturally decomposes into independent points (lists, comparisons, multi-aspect explanations). It explicitly does not help — and can hurt — on tasks requiring sequential reasoning where later steps depend on earlier ones (math, logic chains).

By 2025, SoT-style parallel expansion had been integrated into several production agent frameworks as an optional "fan-out" decoding mode. It is not a reasoning-quality technique; it is a latency technique that happens to keep quality stable on decomposable tasks.

## Algorithm of Thoughts (AoT)

Sel et al. (2024) proposed Algorithm of Thoughts, which embeds an algorithmic structure (e.g., a search procedure with backtracking semantics) directly into the prompt as in-context exemplars. Rather than running an external search loop with many LM calls (ToT), AoT teaches the model to *simulate* the search internally in a single (or few) generation passes.

Reported results: AoT matches ToT on Game of 24 (~71% solved) using roughly 1/20th the LM-call budget, by leveraging the model's ability to internalize search dynamics from in-context demonstrations. The trade-off is that the model must be capable enough to track the simulated search state coherently in a single context — smaller models degrade sharply, and very deep searches exceed practical context windows.

A subsequent line of work in 2024-2025 (Boost-of-Thoughts, Buffer-of-Thoughts) built on AoT's insight that meta-reasoning patterns can be cached in-context, with Buffer-of-Thoughts (Yang et al., 2024) reporting strong cross-task gains by maintaining a library of reusable "thought templates" indexed by problem type.

## Cumulative Reasoning (CR)

Zhang et al. (2023, expanded 2024) framed reasoning as the iterative accumulation of verified intermediate propositions. Three roles (proposer, verifier, reporter) operate in a loop: the proposer suggests a next step, the verifier accepts or rejects it, and the reporter assembles accepted steps into the final answer. Rejected steps are discarded; accepted steps become inputs for subsequent proposals.

CR's structural distinction from ToT is that it commits to verified steps rather than exploring alternatives — closer to forward-only theorem proving than to search. On the FOLIO logic benchmark, CR with GPT-4 reached 87.7% versus CoT's 74.5%, with the gap widening on harder subsets. On Game of 24, CR achieved 98% solve rate (highest reported by any prompting technique through 2025), though at substantial sample cost.

The verifier is the load-bearing component. With a well-calibrated verifier (often a separately-prompted LM or a symbolic checker for tasks like logic), CR's accuracy is excellent; with a miscalibrated verifier, CR accepts errors and locks them in. By 2025-2026, CR-style "verify-then-commit" loops had become a standard scaffold in agent frameworks where intermediate steps must be auditable.

## Empirical comparisons (2024-2026)

Several surveys and direct comparisons shaped the field's understanding through this period:

**Sprague et al. 2024** ("To CoT or not to CoT?") meta-analyzed 100+ papers and ran controlled experiments: CoT delivers large gains on math (avg +12 points) and formal logic (+11), modest gains on symbolic tasks, and near-zero gains on knowledge-heavy tasks. The conclusion — increasingly accepted — is that CoT is a tool for tasks where the answer is computable from the input via explicit intermediate states, not for tasks that are recall-bound.

**LLM reasoning surveys** (Plaat et al. 2024, Chu et al. 2024) consolidated taxonomies and consistently found that on hard search problems (Game of 24, BlocksWorld, complex planning) the ordering is roughly CR ≈ AoT ≥ ToT > GoT > Self-Consistency > CoT > direct prompting, with cost ordering nearly reversed.

**Reasoning-model era (late 2024-2026)**: o1, o3, Claude 3.7+ with extended thinking, Gemini 2.0/2.5 with deliberate reasoning, and DeepSeek R1 internalized much of what these prompting techniques externalized. On GSM8K, AIME, and similar benchmarks, a frontier reasoning model with no prompting scaffold often matches or exceeds CoT+SC over a non-reasoning model of similar parameter count. This has shifted the practical role of CoT variants: they remain valuable (a) for smaller / cheaper / locally-deployed models, (b) for tasks where the reasoning trace must be inspectable or auditable, and (c) as outer-loop scaffolds around reasoning models (e.g., Self-Consistency over o1 calls, ToT with reasoning-model expansion nodes).

**Cost-per-correct-answer comparisons** in 2025 (e.g., the "Inference-Time Compute" line from various labs) showed that for many tasks, scaling test-time compute via Self-Consistency over a strong base model is more cost-effective than ToT/GoT, while ToT/GoT/CR pay off on tasks with discrete verifiable substructure (puzzles, theorem proving, code with tests).

## Practical guidance

The 2024-2026 consensus, informed by both empirical work and the rise of native reasoning models:

- **For math/logic with frontier models**: rely on the model's built-in reasoning; add Self-Consistency (K=5-20) if budget permits and accuracy is critical.
- **For tasks with branching/backtracking structure** (puzzles, planning) and where you need transparency: ToT or CR with a domain-appropriate verifier.
- **For decomposable open-ended generation** where latency matters: SoT.
- **For tasks with natural aggregation structure**: GoT, accepting the hand-design cost.
- **For smaller/local models** where every call is cheap but quality is the bottleneck: AoT-style in-context algorithmic exemplars, or CoT+SC.
- **For knowledge-bound tasks**: skip CoT machinery; invest in retrieval instead.

The deeper lesson the field absorbed by 2026 is that these variants are not competing answers to the same question. They are different decompositions of the reasoning workload — across samples (SC), across branches (ToT/GoT), across parallel sub-problems (SoT), across in-context algorithmic state (AoT), or across verified incremental commits (CR) — and the right choice depends on which decomposition matches the task's structure.
