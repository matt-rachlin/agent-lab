---
doc_id: rag-context-survey-2026-06-20-08-mipro-dspy
title: 'MIPRO / DSPy compile-time optimization'
zone: lab
kind: note
status: active
owner: m
created: '2026-06-20'
last_updated: '2026-06-20'
last_verified: '2026-06-20'
tags:
- lab
- research
- rag
- dspy
- mipro
- prompt-optimization
depends_on: []
depends_on:
- kind: doc
  target: rag-context-survey-2026-06-20-index
---

# MIPRO / DSPy compile-time optimization

## What it is

[DSPy (Khattab et al.)](https://dspy.ai) treats an LLM application as a
program of `Signature`s and `Module`s, and an *optimizer* fits the prompts
(and optionally few-shot demos) to a training set just like an ML model.
[MIPROv2 (Opsahl-Ong et al., EMNLP 2024 / arXiv 2406.11695)](https://arxiv.org/abs/2406.11695)
is the workhorse optimizer: it bootstraps few-shot candidates, generates
candidate instructions that are *grounded* in the program's data flow and
task description, and uses Bayesian optimization over a stochastic mini-batch
evaluator to pick the best instruction + demo combination per Module.

The "compile-time" framing is the key insight: prompt search runs offline,
once. Inference cost at deploy time is the same as a hand-written prompt —
you just get a better prompt.

## Strongest published numbers

- [MIPROv2 paper](https://arxiv.org/abs/2406.11695) (Llama-3-8B base):
  beats baseline optimizers on **5 of 7** multi-stage LM programs, by up
  to **13% absolute accuracy** — programs spanned classification,
  multi-hop QA, chain-of-thought reasoning.
- The DSPy team's reported community benchmarks: **10-40% quality lift**
  vs hand-written prompts on structured tasks
  ([MIPROv2 docs](https://dspy.ai/api/optimizers/MIPROv2/)).
- Lab-internal F-033 already shows MIPRO/DSPy-compiled critics measurably
  improve over hand-written critics on our property-correctness tier
  (see `code/docs/findings/F-033-*.md`).

## Applicable on a 3080 Ti L1/L2 setup?

Yes — this is a non-negotiable workhorse for any agent the lab ships.

- Compile-time search is L2-cloud-friendly: use kimi-k2.6-cloud as the
  "teacher" / proposer, and a smaller L1 Qwen3 as the student that gets
  the compiled prompt at deploy time. The MIPROv2 Bayesian search needs
  ~20-200 candidate evaluations per Module — cost scales with the eval
  set size, not with deployment volume.
- Combines with everything else in this survey: CoVe questions can be
  compiled; agentic-RAG planner prompts can be compiled; tool-description
  ordering (doc 10) can be optimized.
- The big practical caveat is **eval set quality**. MIPRO is only as good
  as the metric. For Mathlib/code tasks we have real verifiers (Lean, Z3,
  SymPy, Hypothesis) — use those as the metric, not LLM-as-judge.

## Caveats

- F-036/F-037 implication: if you're compiling prompts for a reasoning model
  (deepseek-r1, kimi-k2.6) the optimizer can find a prompt that drives the
  model out of its trained surface. Always re-evaluate the compiled prompt
  with a separate held-out set and a separate decoding configuration before
  shipping.
- MIPROv2's instruction-proposer LLM matters: a small model can find
  surface-cue prompts that overfit the eval set. Use an L2 model for the
  proposer.
- DSPy is a framework with its own API and abstractions. There's a real
  buy-in cost; the win shows up only when you have ≥3 Modules in a pipeline
  worth optimizing jointly.

## Sources

- [Optimizing Instructions and Demonstrations for Multi-Stage LM Programs (Opsahl-Ong et al., arXiv 2406.11695)](https://arxiv.org/abs/2406.11695)
- [MIPROv2 API docs (dspy.ai)](https://dspy.ai/api/optimizers/MIPROv2/)
- [stanfordnlp/dspy GitHub](https://github.com/stanfordnlp/dspy)
- Lab finding F-033 (compiled prompts improve critic quality) — `code/docs/findings/F-033-*.md`
