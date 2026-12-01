---
doc_id: rag-context-survey-2026-06-20-12-compositional-patterns
title: 'Compositional patterns (sub-agents, plan-then-execute, ReAct vs Act)'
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
- multi-agent
- plan-then-execute
- react
depends_on: []
depends_on:
- kind: doc
  target: rag-context-survey-2026-06-20-index
---

# Compositional patterns (sub-agents, plan-then-execute, ReAct vs Act)

## What it is

Four widely-deployed single-agent and multi-agent patterns, by structure:

- **Act**: model emits one action, runs it, emits final answer. No
  reasoning between observation and next action. Lowest tokens.
- **ReAct** ([Yao et al., 2022](https://arxiv.org/abs/2210.03629)):
  interleave `Thought → Action → Observation` in a closed loop.
  Best general-purpose pattern for unknown-difficulty tasks.
- **Plan-and-Execute**
  ([LangChain blog](https://blog.langchain.dev/planning-agents/)):
  separate "planner" produces a full plan upfront, "executor"
  walks the plan step-by-step. Token-efficient but brittle to
  dynamic feedback.
- **Orchestrator/sub-agents** (Anthropic research system, doc 9): a
  lead agent delegates to specialized sub-agents that run in parallel
  with isolated contexts and report back synthesized results.

[ReWOO (Xu et al., 2023)](https://arxiv.org/abs/2305.18323) splits the
plan-then-execute pattern into Planner / Worker / Solver to decouple
reasoning from observation tokens. [Reflexion (doc 7)](https://arxiv.org/abs/2303.11366)
adds an outer learning loop on top of any of the above.

## Strongest published numbers

- **ReAct vs Plan-and-Execute**
  ([dev.to systematic comparison, 2025](https://dev.to/jamesli/react-vs-plan-and-execute-a-practical-comparison-of-llm-agent-patterns-4gh9)):
  ReAct's pass rate is generally higher (closed-loop adaptation), but
  consumes ~35% more input tokens due to accumulating observation
  history.
- **Plan-and-Execute** has known robustness failure under dynamic
  feedback — when an early step fails, the precomputed plan is wrong
  for all subsequent steps. Mitigation: replanning triggers
  ([Architecting Resilient LLM Agents, arXiv 2509.08646](https://arxiv.org/abs/2509.08646)).
- **Orchestrator/sub-agents** (Anthropic): "demonstrably better than
  single-agent for parallelizable research tasks"; specific lift not
  published but the team kept it as their architecture for research.
- **Gradientsys** ([arXiv 2507.06520](https://arxiv.org/html/2507.06520v1))
  evaluates ReAct-orchestrated multi-agent on GAIA (466 tasks);
  scheduler-driven parallel sub-agent execution outperforms sequential
  single-agent baseline.

## Applicable on a 3080 Ti L1/L2 setup?

All four patterns are in scope. Recommendation per task class:

- **Math/code verification tasks** (Mathlib, lab.bodies.verifier_battery):
  ReAct with the verifier as the observation. The verifier provides hard
  feedback signal, so the closed-loop nature pays off. Reflexion outer
  loop on top is well-motivated.
- **Multi-source research synthesis** (this very survey!):
  orchestrator + parallel sub-agents. Each sub-agent gets its own
  context budget and tool set.
- **Predictable workflows** (export a PDF, build a binder):
  Plan-and-Execute or even pure Act. Don't pay for closed-loop tokens
  on a known sequence.
- **High-stakes one-shot** (debugging a sweep failure):
  ReAct + CoVe (doc 7) for the answer, no replanning needed.

Lab fleet (`.claude/agents/lab-*.md`) per the spine is the
orchestrator/sub-agent pattern in concrete form. ADR-039 containerization
applies to every sub-agent.

## Caveats

- Multi-agent patterns multiply container, dispatch, and memory cost.
  The MEMORY.md note (`feedback_autonomous_dispatch_committer_pattern.md`)
  about >3 parallel agents and pre-commit auto-stash races is the
  classic real-world failure.
- Plan-and-Execute is overrepresented in tutorials, underused in production.
  Most agents that look like "plan-execute" are actually replan-on-failure
  loops dressed up.
- ReAct's per-turn token cost compounds. Combine with trajectory
  compression (doc 10) if turn count >20.

## Sources

- [ReAct: Synergizing Reasoning and Acting (Yao et al., 2022)](https://arxiv.org/abs/2210.03629)
- [ReWOO: Decoupling Reasoning from Observations (Xu et al., 2023)](https://arxiv.org/abs/2305.18323)
- [LangChain Plan-and-Execute Agents blog](https://blog.langchain.dev/planning-agents/)
- [ReAct vs Plan-and-Execute practical comparison (2025)](https://dev.to/jamesli/react-vs-plan-and-execute-a-practical-comparison-of-llm-agent-patterns-4gh9)
- [Gradientsys: Multi-Agent LLM Scheduler with ReAct Orchestration (arXiv 2507.06520)](https://arxiv.org/abs/2507.06520)
- [Architecting Resilient LLM Agents: Secure Plan-then-Execute (arXiv 2509.08646)](https://arxiv.org/abs/2509.08646)
