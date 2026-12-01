---
doc_id: mas-survey-2026-06-17-when-mas
title: 'when_mas'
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

# when_mas

I have enough material for a substantive piece. Let me write the report.

---

# When to Use a Multi-Agent System

Multi-agent LLM systems are seductive. Specialists with tight scopes feel cleaner than one giant prompt; parallel subagents feel like free throughput; "let agents collaborate" reads as natural problem decomposition. By mid-2025 this intuition has collided hard with measurement, and a useful decision rubric has emerged. The short version: **multi-agent is the right call for a narrow, identifiable class of problems — parallelizable, breadth-first information work where subtasks are genuinely independent — and it is the wrong call for almost everything else, especially anything that looks like collaborative coding or stateful problem-solving.** This report lays out the criteria, the signals to watch for, and what the 2024–2026 literature says about when the architecture pays off.

## Three architectures, not two

Anchor the decision around three options, not two ([Towards Data Science, 2025](https://towardsdatascience.com/a-developers-guide-to-building-scalable-ai-workflows-vs-agents/); [Augment Code, 2025](https://www.augmentcode.com/guides/single-agent-vs-multi-agent-ai)):

1. **Pipeline / workflow.** A structured LLM call graph with predetermined control flow. You wrote the flowchart; the LLM fills in nodes.
2. **Single agent.** One LLM loop with tools, deciding what to do next at each turn. The control flow emerges at runtime in one context window.
3. **Multi-agent system.** An orchestrator plus subagents with distinct system prompts, tool sets, and *separate context windows*. Routing decisions are themselves made by LLMs.

The practical first-cut test from the workflow-vs-agent literature: **can you draw the flowchart before the model runs?** If yes, build a pipeline — it will be deterministic, cheap, and debuggable. Pipelines dominate production for a reason ([IntuitionLabs, 2025](https://intuitionlabs.ai/articles/ai-agent-vs-ai-workflow)). Only escalate to an agent when the next step depends on what the model discovers at runtime, and only escalate to multi-agent when a single agent's context or tool budget is the binding constraint.

## The case for multi-agent — and how narrow it actually is

Anthropic's Research feature is the strongest production case study and worth reading carefully ([Anthropic, 2025](https://www.anthropic.com/engineering/multi-agent-research-system)). The system is orchestrator-worker: a lead Claude plans, spawns 3–5 subagents in parallel, each chases an independent thread with its own context window, and a separate pass stitches citations. On Anthropic's internal eval it beat single-agent Claude Opus 4 by **90.2%**, but at **~15× the tokens** of a normal chat.

The conditions that made this work, per Anthropic's own writeup, are unusually clean:

- **Breadth-first decomposition.** The question naturally splits into independent threads ("compare X across N companies", "find all papers on Y") where workers don't need to coordinate.
- **Total evidence exceeds one context window.** No amount of clever single-agent prompting fits the material.
- **Tasks tolerate parallelism without merge conflicts.** Each subagent writes to its own slice of the output.
- **Per-token economics support 15× spend.** Anthropic notes this explicitly — the architecture only pays for high-value queries.

Strip any one of those conditions and the cost-benefit collapses. This is the same conclusion [Claude's coordination-patterns post](https://claude.com/blog/multi-agent-coordination-patterns) reaches when discussing review and research workflows: specialized reviewers per domain work *because they don't need to coordinate*, each reads the same artifact independently.

## The case against — Cognition's "Don't Build Multi-Agents"

The most-cited counterweight is Cognition's June 2025 essay drawn from building Devin ([Cognition, 2025](https://cognition.ai/blog/dont-build-multi-agents)). The core argument is about **context**, not parallelism:

> "Share context, and share full agent traces, not just individual messages."

Cognition's Flappy Bird example is the canonical illustration: an orchestrator dispatches "build the background" to one subagent and "build the bird" to another. Subagent A produces a Super Mario-styled background; subagent B produces a photorealistic bird. Neither did anything *wrong* against its local prompt. The orchestrator is now stuck merging incompatible aesthetics, and there is no shared state in which the aesthetic decision was ever made.

The principle generalizes: **real tasks have layers of implicit nuance** that develop turn-by-turn through tool calls and intermediate observations. Splitting context across agents creates conflicting interpretations whenever those nuances aren't pre-serialized into the dispatch message. A long single-agent trace with summarization usually wins.

## What the 2025 research adds

The architectural intuitions above are now backed by measurement.

**Multi-agent systems fail at a high baseline rate.** The MAST study (Cemri et al., March 2025, [arXiv:2503.13657](https://arxiv.org/pdf/2503.13657)) analyzed 1,642 execution traces across 7 open-source multi-agent frameworks. Failure rates ranged from **41% to 86.7%**, and the single largest failure category — **36.9% of all failures** — was inter-agent coordination breakdowns, exactly the Flappy Bird problem.

**Apparent multi-agent gains often disappear under fixed compute.** Tran & Kiela's 2025 information-theoretic analysis (cited in [Medium / Mjgmario, 2026](https://medium.com/@mjgmario/single-agent-vs-multi-agent-systems-when-coordination-helps-hurts-and-pays-off-57735ee7916d)) argues single-agent systems should be more token-efficient under matched budgets, and the empirical comparison bears it out: when compute is controlled, single agents match or exceed multi-agent performance across multiple models. The 90.2% Anthropic number is real, but the comparison was *not* matched on tokens — at 15× the budget, you would expect *some* lift from any architecture.

**Unstructured agent networks amplify errors.** [The Multi-Agent Trap (Towards Data Science, 2025)](https://towardsdatascience.com/the-multi-agent-trap/) summarizes results showing free-form multi-agent communication amplifies errors **up to 17.2×** versus single-agent baselines — coordination overhead is not free, and each hop is a new failure surface.

## A decision rubric

Combining these sources, here are the concrete signals.

**Use a pipeline / workflow when:**
- You can draw the flowchart up front.
- Steps have stable types and clear handoffs.
- Determinism, latency, or cost matter more than flexibility.

**Use a single agent when:**
- The control flow depends on runtime discoveries (tool results, search hits).
- The task is collaborative or stateful — coding, debugging, ops work, anything where the *interpretation* of the goal evolves with each tool call.
- Total context fits in one window (with summarization if needed).
- You need a single accountable trace for debugging.

**Use multi-agent (orchestrator-worker) only when *all* of these hold:**

1. **The work is genuinely parallelizable.** Subtasks are *independent* — no subagent's output is an input to another's. Anthropic's [fan-out/fan-in description](https://www.anthropic.com/engineering/multi-agent-research-system) and [Truefoundry's pattern survey, 2025](https://www.truefoundry.com/blog/multi-agent-architecture) both flag "4+ tasks with no dependencies" as the threshold where the pattern earns its complexity.
2. **Context exceeds one window.** If a single agent with good summarization fits the material, you don't need separate context per worker.
3. **Subtasks are well-specified at dispatch time.** You can write a complete brief — objective, boundaries, output format, tool list — for each worker without needing to revise mid-flight. Anthropic emphasizes this: under-specified subagent prompts caused duplicated work and gaps.
4. **No shared aesthetic / style / consistency requirement across outputs.** This is the Flappy Bird test. If workers' outputs need to *match* each other beyond a schema, expect coordination failures.
5. **Per-query value supports ~10–20× the tokens.** [Anthropic's writeup](https://www.anthropic.com/engineering/multi-agent-research-system) is explicit that the architecture is for high-stakes queries; it is not a default.
6. **Breadth-first, not depth-first.** "Find all X about Y" parallelizes; "figure out *why* this bug happens" does not.

Failing any one of these pushes the decision back to single-agent.

## Concrete signals you've picked wrong

From the failure literature and engineering writeups, watch for:

- **Subagents producing inconsistent style, formatting, or assumptions.** Symptom of missing shared context (Cognition).
- **The orchestrator spends most of its tokens reconciling worker outputs.** You're paying multi-agent cost for single-agent value.
- **Coordination failures dominate your bug reports.** MAST found this is the modal failure mode at 36.9%.
- **You're routing what is essentially one decision through multiple LLM hops.** Each hop is a new error source ([Multi-Agent Trap, 2025](https://towardsdatascience.com/the-multi-agent-trap/)).
- **A single agent with the same total token budget would have done better.** Tran & Kiela's finding suggests this is common; matched-budget A/B tests are the diagnostic.

## A worked example: PR review

Two scenarios from [Claude's coordination-patterns blog, 2025](https://claude.com/blog/multi-agent-coordination-patterns) illustrate the distinction sharply:

- **Standard PR review** — a single agent with the full codebase in context outperforms multi-agent. The reasoning is stateful (one finding triggers another investigation), context fits, and there's no parallelism to exploit.
- **Security + perf + style review of a large PR** — multi-agent is appropriate because each reviewer is genuinely independent: same diff, distinct lenses, no need to coordinate. The orchestrator just gathers and presents.

Same task family, two different answers, driven by independence and breadth.

## Synthesis

The multi-agent hype cycle peaked in late 2024 around demos that showed agents "collaborating." The 2025 data is consistent and sobering: most of what looked like multi-agent magic was either (a) unmeasured compute scaling or (b) cases where the underlying task was secretly embarrassingly-parallel and would have admitted a much simpler fan-out/fan-in pipeline. The remaining genuinely-multi-agent wins — Anthropic's Research, domain-specialist review panels, large-corpus survey work — share the structural property that subagents don't need to *coordinate*, only to *report*.

The honest decision tree is small: pipeline if you can draw the flowchart; single agent if the task is collaborative or stateful; multi-agent only when breadth, context-window pressure, and worker-independence all hold simultaneously and the per-query value justifies a 10–20× token premium. Treat any other use of multi-agent as a hypothesis to disprove with a matched-budget single-agent baseline.

---

**Sources**

- [Anthropic Engineering — How we built our multi-agent research system (2025)](https://www.anthropic.com/engineering/multi-agent-research-system)
- [Cognition — Don't Build Multi-Agents (2025)](https://cognition.ai/blog/dont-build-multi-agents)
- [Claude — Multi-agent coordination patterns: Five approaches and when to use them (2025)](https://claude.com/blog/multi-agent-coordination-patterns)
- [Cemri et al. — Why Do Multi-Agent LLM Systems Fail? (MAST), arXiv:2503.13657 (March 2025)](https://arxiv.org/pdf/2503.13657)
- [The Multi-Agent Trap — Towards Data Science (2025)](https://towardsdatascience.com/the-multi-agent-trap/)
- [A Developer's Guide to Building Scalable AI: Workflows vs Agents — Towards Data Science (2025)](https://towardsdatascience.com/a-developers-guide-to-building-scalable-ai-workflows-vs-agents/)
- [AI Agents vs. AI Workflows: Why Pipelines Dominate in 2025 — IntuitionLabs](https://intuitionlabs.ai/articles/ai-agent-vs-ai-workflow)
- [Single-Agent vs Multi-Agent AI: When to Scale Your Dev Workflow — Augment Code (2025)](https://www.augmentcode.com/guides/single-agent-vs-multi-agent-ai)
- [Single-Agent vs Multi-Agent Systems: When Coordination Helps, Hurts, and Pays Off — Medium / Mjgmario (2026)](https://medium.com/@mjgmario/single-agent-vs-multi-agent-systems-when-coordination-helps-hurts-and-pays-off-57735ee7916d)
- [Multi Agent Architecture: Patterns, Use Cases & Production Reality — Truefoundry (2025)](https://www.truefoundry.com/blog/multi-agent-architecture)
- [Simon Willison — notes on Anthropic's multi-agent research system (June 2025)](https://simonwillison.net/2025/Jun/14/multi-agent-research-system/)
