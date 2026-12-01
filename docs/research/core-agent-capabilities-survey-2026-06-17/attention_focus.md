---
doc_id: core-agent-capabilities-survey-2026-06-17-attention-focus
title: 'Attention and Focus for Agents: Context Distillation, Salience, and Dynamic Context Pruning (2024-2026)'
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

# Attention and Focus for Agents: Context Distillation, Salience, and Dynamic Context Pruning (2024-2026)

## The Core Problem

As LLM-based agents have grown more capable, their context windows have ballooned from 4K to 1M+ tokens. But raw capacity doesn't equal effective use. Empirical work in 2024-2025 has consistently shown that agents suffer from a "lost-in-the-middle" effect, where information buried in the center of long contexts is recalled poorly, and from "context rot," where performance degrades as irrelevant material accumulates across multi-turn interactions. The research frontier has shifted from "how do we fit more in the window?" to "what should the model actually attend to, and when?"

## Context Distillation: Compressing What Matters

Context distillation refers to techniques that compress, summarize, or rewrite the working context so the model carries forward only what is load-bearing for the next step.

**LLMLingua and LongLLMLingua (Microsoft, 2023-2024)** remain foundational. LLMLingua-2 (2024) trained a small classifier to score per-token informativeness against a teacher's preserved-vs-dropped signal, achieving 2-5x compression with minimal task degradation. The 2024 update generalized this to long-form RAG by reordering and budget-allocating across retrieved chunks based on a question-conditioned salience score.

**RECOMP (ICLR 2024)** introduced extractive and abstractive compressors trained specifically for RAG, where the compressor learns to drop retrieved passages that don't help the downstream task — an early signal that learned salience beats heuristic top-k.

**Self-distillation for context** emerged in 2024-2025 as a recurring pattern: have the model itself produce a compressed summary of prior turns, then feed the summary back in place of the raw history. Anthropic's published guidance on agent memory in 2025 describes this as "context editing" — periodically rewriting the working set rather than letting it grow monotonically. Claude's own long-running agents use a variant where the model summarizes completed subtasks and removes their intermediate tool-call traces, keeping only the conclusion.

**Activation-level distillation** appeared in late 2024 with works like **In-Context Distillation** and **Generative Context Distillation (GCD, 2024)**, which compress a long prompt into a much shorter "soft prompt" or a set of KV-cache tensors. This trades flexibility (the compressed form is task-specific) for dramatic latency and quality wins on repeated workloads.

## Focus-of-Attention Prompting

Focus-of-attention prompting refers to explicit techniques that tell the model what to weight, not just what to read.

**Attention steering** matured in 2024 with **PASTA (Prompted Attention Steering, ICLR 2024)**, which lets users mark spans the model should "pay attention to" with explicit markup. PASTA modifies attention heads at inference time to upweight tokens in marked spans, with the head-selection learned per task. Reported gains of 22% on instruction-following benchmarks made this a practically deployed technique by mid-2025.

**System 2 Attention (S2A, Meta, 2024)** had the model first rewrite the input to remove irrelevant or distracting context, then answer based on the rewritten version. The two-pass structure costs latency but consistently improves robustness on adversarial-context benchmarks. The pattern was extended in 2025 work on **Chain-of-Verification** and **Reflection-based pruning**, where the model produces a "what matters here" summary before reasoning.

**Anthropic's "thinking blocks"** released throughout 2024-2025 give models structured space to mark, restate, and prioritize the relevant parts of context before producing output — effectively making focus-of-attention an explicit reasoning step rather than an implicit byproduct.

A 2025 line of work on **anchor tokens** found that LLMs heavily attend to a small set of structural tokens (BOS, delimiters, recent positions). Methods like **StreamingLLM (ICLR 2024)** and follow-ups exploit this by always preserving these anchors when evicting context, dramatically improving long-context generation stability.

## Salience: What Should the Model Care About?

Salience research splits into two camps: *measuring* salience (what is the model already attending to?) and *imposing* salience (what should it attend to?).

**Measurement side**, the most influential recent work is **attention sink analysis** (Xiao et al., 2024) and the broader observation that a few tokens carry disproportionate attention mass. **Needle-in-a-Haystack** evaluations (popularized by Greg Kamradt in 2023 and now standard) systematically probe whether models retrieve a fact placed at varying depths in long contexts. By 2025 these became multi-needle, multi-hop, and adversarial — culminating in **RULER (NVIDIA, 2024)** and **LongBench-v2 (2025)**, which expose that even "1M-token" models often have an effective working span an order of magnitude smaller.

**Imposing salience** is where agent-systems work has concentrated. Frameworks like **MemGPT (2023-2024)** treat context like an OS memory hierarchy: a small "main context" held in attention, with larger "external context" the model can page in via tool calls. The model itself decides what's salient enough to keep resident. **LangChain's memory abstractions** and **OpenAI's Assistants/Threads API** generalize this pattern.

The **CRAG (Corrective RAG, 2024)** and **Self-RAG (ICLR 2024)** lines added an explicit retrieve-grade-rewrite loop where the model labels retrieved passages as relevant/irrelevant/ambiguous before answering. This adds a salience-judgment step that protects against polluted retrieval.

A particularly notable 2025 result: **ProLong** and **Context-Cite** showed that asking models to *cite which context spans they used* — and training them to do so — substantially improves both salience and faithfulness. The training signal "point to what you used" turns out to be a strong regularizer for attention quality.

## Dynamic Context Pruning

Dynamic context pruning is the runtime-side counterpart: at inference, the system decides which tokens to keep in the KV cache, which to evict, and which to recompute from a summary.

**H2O (Heavy Hitter Oracle, NeurIPS 2023)** observed that during generation, a small fraction of tokens are attended to heavily across all queries — the "heavy hitters." Keeping just these plus the recent window matches full-attention quality at a fraction of the KV-cache cost. This sparked a 2024 wave of refinements:

- **SnapKV (2024)** clusters attention patterns in a calibration window to choose what to keep, with strong long-context retention.
- **PyramidKV (2024)** allocates KV budget non-uniformly across layers, since attention sparsity varies by depth.
- **Quest, Keyformer, Scissorhands** all attack the same axis with different scoring rules.

By 2025 these merged into hybrid strategies in production inference engines (**vLLM, SGLang, TensorRT-LLM**). The 2025 consensus is that **chunked prefill + dynamic eviction** lets you serve effective 200K+ contexts with KV memory closer to 32K.

**At the agent level**, dynamic pruning takes a different shape: pruning *messages* or *tool-call traces* rather than tokens. Anthropic's 2025 cookbook on long-running agents describes a **scratchpad+summary** pattern where intermediate tool results are stored externally, the model holds only a brief reference, and detailed content is paged in on demand. **Cognition's Devin** and **Cursor's agent mode** independently converged on similar patterns: aggressive summarization of completed subtasks, externalization of large tool outputs to disk with the model holding only a pointer and a one-line description.

The **Letta** framework (2025, descendant of MemGPT) makes this explicit with a typed memory hierarchy: core memory (always visible), recall memory (vector-searchable conversation history), and archival memory (long-term knowledge). The model emits explicit commands to move information between tiers.

## Patterns Specific to Agents

Several agent-specific patterns crystallized in 2025:

1. **Tool-result truncation with handles.** Rather than dumping a 50KB API response into context, return a 1KB summary plus a handle the agent can use to query subfields. Anthropic's tool-use documentation explicitly recommends this; OpenAI's Responses API enables it via structured tool outputs.

2. **Subagent isolation.** Spawning a subagent with a clean context for a bounded task, then returning only the result, is the dominant pattern for keeping the parent agent's context clean. This is the explicit design of Anthropic's Task tool and Claude Code's subagents.

3. **Retrieval over recall.** For multi-session agents, the model retrieves relevant past memories per turn rather than holding them all in context. The cost of a vector lookup beats the cost of attending across 500K tokens of history every step.

4. **Salience as a planning step.** Modern agent prompts often include an explicit "what is relevant to this step?" reasoning move before tool selection. ReAct's "Thought" step has evolved into a more structured "given goal G and context C, the relevant facts are F1, F2, F3."

5. **Context budgets as first-class objects.** Frameworks now expose explicit token budgets per context section (system, memory, retrieval, history) and apply per-section eviction policies when budgets are exceeded.

## Open Questions Going Into 2026

The 2025 NeurIPS and ICLR submissions converge on a few open frontiers:

- **Learned salience policies.** Most current pruning uses heuristics (recency, attention scores). RL-trained policies that learn what to keep for downstream task performance are an active area — **AttentionTuner** and **LearnableKV** are early examples.
- **Cross-step memory.** What does the model carry between tool calls when each call resets the working set? Persistent attention sinks, learned task-embeddings, and external memory all compete here.
- **Interpretable focus.** Can we produce a faithful "this is what the model attended to" trace that humans can audit? Mechanistic interpretability work on attention patterns is starting to feed back into pruning policy design.
- **Multi-modal salience.** When the context contains images, audio, code, and natural language, what governs cross-modal attention allocation? Very little public work yet.

## Takeaway for Local-Agent Builders

For a deployable local agent on constrained hardware:

- Treat context as an active resource. Don't grow it monotonically. Summarize completed subtasks and evict their traces.
- Externalize large tool outputs. Hold handles in context, not contents.
- Use focus-of-attention prompting explicitly: a "what matters here" step before each tool selection costs tokens but pays back in correctness.
- For long-running agents, build a typed memory hierarchy (working / recall / archival) from day one, rather than retrofitting it.
- Measure with multi-needle and adversarial-context benchmarks; single-needle haystack tests overstate effective context.
- KV-cache eviction (H2O, SnapKV class methods) is now table stakes in inference engines; choose an engine that supports it for 200K+ effective context on 12GB VRAM.

The shift from "bigger window" to "better attention" is the dominant trend of 2024-2026, and the agent-frameworks story has moved in lockstep: explicit salience, explicit budgets, explicit eviction.
