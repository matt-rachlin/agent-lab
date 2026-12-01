---
doc_id: mas-survey-2026-06-17-when-not-mas
title: 'when_not_mas'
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

# when_not_mas

I have the full MAST taxonomy now. I have enough material to write the report.

---

# When NOT to Use Multi-Agent Systems: Antipatterns and Failure Modes

Multi-agent systems (MAS) are the default reach for many LLM engineering teams in 2025–2026, often before the question "would one agent work?" is seriously asked. The empirical record from the past 18 months is unkind to this default. Across the seven most-studied MAS frameworks, end-to-end success rates sit in the 25–60% range, single-agent baselines frequently beat orchestrated swarms on the same task, and the failure modes are structural rather than fixable with better prompts. This report synthesizes the evidence — anchored on the Cemri et al. (2025) MAST taxonomy — for when MAS is the wrong architecture.

## The empirical baseline: MAS fails about half the time

Cemri et al.'s *Why Do Multi-Agent LLM Systems Fail?* (arXiv:2503.13657, March 2025) is the first bottom-up failure study of MAS at scale. The authors built **MAST-Data**, a 1,642-trace corpus drawn from seven frameworks — ChatDev, MetaGPT, HyperAgent, AppWorld, AG2 (MathChat), Magentic-One, and OpenManus — annotated by six human experts (Cohen's κ = 0.88) and an LLM-as-a-judge pipeline (κ = 0.77, accuracy 94%). The headline result is a 14-mode taxonomy clustered into three categories with strikingly uneven weight:

- **FC1 — System Design Issues: 41.8% of failures.** Failures rooted in pre-execution decisions about roles, workflows, and prompt specifications.
- **FC2 — Inter-Agent Misalignment: 36.9% of failures.** Coordination breakdowns: task derailment, withheld information, ignored input, reasoning-action mismatch.
- **FC3 — Task Verification: 21.3% of failures.** Premature termination, missing or superficial verification.

The two largest individual modes are **step repetition (FM-1.3, 15.7%)** and **mismatch between reasoning and action (FM-2.6, 13.2%)** — both are pathologies that single-threaded agents are structurally less prone to. Crucially, the authors note that bolt-on interventions help only at the margins: a structural ChatDev fix (giving the CEO role final say) yielded only **+9.4%** task success, and explicit verifiers added to MetaGPT/ChatDev did not move overall success rates much. The paper's conclusion: "failures stem from system design issues, not just LLM limitations or simple prompt following, and require more than superficial fixes."

## Antipattern 1: Reaching for MAS on sequential, tightly-coupled tasks

The clearest cohort where single agents win is **linear, dependency-heavy work** — most coding, refactoring, and step-by-step reasoning. Anthropic's own engineering writeup of their multi-agent research system is explicit about this boundary: MAS is good for "research tasks that involve heavy parallelization, information that exceeds single context windows, and interfacing with numerous complex tools," but is a poor fit for "tasks that require all agents to share the same context or involve many dependencies between agents," explicitly calling out "most coding work" as having "fewer parallelizable components" than research.

Cognition AI's [*Don't Build Multi-Agents*](https://cognition.ai/blog/dont-build-multi-agents) (the Devin team's post-mortem) reduces this to two principles that MAS routinely violates: (1) **share context, and share full agent traces, not just individual messages**; (2) **actions carry implicit decisions, and conflicting decisions carry bad results.** Their canonical Flappy Bird example: a parent agent dispatches "build the background" to subagent A and "build the bird sprite" to subagent B; with only the original prompt as shared context, A produces a Mario-style background and B produces a mismatched bird sprite, and the parent inherits compounded errors it cannot resolve. The conclusion is structural: "single-threaded linear agents by default," with a compression layer (a summarizer LLM) rather than parallelism when context windows are exceeded.

This matches MAST's failure distribution. The largest FC2 mode, **task derailment (FM-2.3, 7.40%)**, and the second-largest, **proceeding with wrong assumptions instead of seeking clarification (FM-2.2, 6.80%)**, are direct consequences of dispersed decision-making. Adding agents to a task whose decisions cannot be cleanly partitioned multiplies the surface area for these failures without buying parallelism.

## Antipattern 2: Unstructured "bag of agents" topologies

A 2026 analysis of 17 multi-agent topologies (Wasowski) and subsequent industry surveys converge on a quantitative finding: **unstructured multi-agent networks amplify errors up to 17.2× compared to single-agent baselines**. The mechanism is compound reliability decay — at 95% per-step reliability, a 10-step agent chain achieves only 59.9% overall success, and a 20-step chain drops to 35.8%. Token cost scales with the same multiplier without the corresponding accuracy gain: a 4-agent workflow consumes roughly 3.5× the tokens of a single-agent run, and Anthropic reports their multi-agent research system uses ~15× the tokens of a chat interaction (vs ~4× for a single agent).

The practical heuristic that emerges across these sources: **coordination gains plateau beyond ~4 agents**, and below that count the marginal agent should justify itself with a demonstrably parallelizable subtask. A "bag of agents" topology — peer agents broadcasting to one another without a structured supervisor and trust gradient — is the cost/error worst case.

## Antipattern 3: MAS without verification gates (and verification as a silver bullet)

FC3 in MAST (21.3% of failures) is task verification, and its three modes are instructive. **Premature termination (FM-3.1, 6.2%)** — declaring done while the task is unfinished — is endemic to multi-agent orchestration because no single agent owns end-to-end success. **No or incomplete verification (FM-3.2, 8.2%)** and **incorrect verification (FM-3.3, 9.1%)** are also dominant. MAST documents a ChatDev case where a generated chess program passed compilation checks but contained runtime bugs because the verifier never executed it against real game rules.

The seductive fix is to add a verifier agent. MAST shows this is not enough: MetaGPT and ChatDev already include explicit verifier roles and still post low overall success rates. Adding a high-level task-objective verification step to ChatDev produced **+15.6%** on ProgramDev — a real but bounded improvement. The takeaway is not "skip verifiers" but: **if your task lacks a cheap, mechanical ground-truth check (compile + run, exact match, schema validation), MAS will not invent one for you.** Tasks without such gates are a poor MAS fit because the multi-agent system's most common failure category — verification — has no anchor.

## Antipattern 4: MAS to fix a flaky base model

A recurring industry pattern: a base model is unreliable on a task, so the team wraps it in 5 agents hoping ensembling buys reliability. MAST's Insight 1 directly rejects this: "MAS failure is not merely a function of challenges in the underlying model; a well-designed MAS can result in performance gain when using the same underlying model." The contrapositive is also true — a badly-designed MAS amplifies, rather than masks, the base model's weaknesses. Step repetition (FM-1.3) and reasoning-action mismatch (FM-2.6) — the two largest MAST modes — both *exacerbate* base-model unreliability by giving it more chances to compound errors.

If your base model fails 30% of the time on single-shot, building a 5-agent orchestrator around it does not get you to 95% reliability. It typically gets you a more expensive system that fails 40-60% of the time with harder-to-diagnose traces. The right move is to improve the per-call reliability (better prompts, smaller scope, fine-tune, retrieval) before adding agents.

## Antipattern 5: MAS where information cannot be cleanly partitioned

MAST's **information withholding (FM-2.4, 0.85%)** is rare on the absolute count but reveals a structural fragility. The paper's illustrative trace: a Phone Agent fails to communicate that the username field requires a phone number; the Supervisor Agent fails to seek clarification; the system loops on failed logins until task failure. This is the "theory of mind collapse" Cemri et al. describe — agents cannot accurately model what other agents need to know, because LLMs are not trained for nuanced inter-agent dynamics.

The practical rule: **if the only way for two subtasks to succeed is for each agent to have full context on the other's state, you have built a single task and should run it as a single agent.** Protocol standardization (MCP, Agent-to-Agent) helps with message format but not with the theory-of-mind problem; MAST observes these failures even within frameworks where agents communicate using the same natural-language protocol.

## Antipattern 6: MAS as a substitute for clear specification

FC1 (41.8%) is dominated by **failing to follow task requirements (FM-1.1, 11.8%)** and **not recognizing task completion (FM-1.5, 12.4%)**. These are specification failures, not coordination failures. The MAS pattern hides them: with a single agent and a vague spec, the failure is visible in one trace; with five agents, the failure diffuses across them and surfaces as "coordination problems" that better orchestration cannot fix.

If you cannot write a one-paragraph spec that a competent single agent could execute, decomposing the spec across five agents will not improve it. The MAST ChatDev intervention is instructive here: changing only the role specification (giving the CEO final say) recovered 9.4% of failures with no other architectural change.

## When MAS is the right call (the inverse heuristic)

The literature is consistent on the positive case: MAS earns its complexity when (a) the task is **breadth-first and parallelizable** — many independent investigations that fan out and combine, (b) **information exceeds a single context window** and partitioning is natural, (c) **tool surface is large enough to benefit from specialization**, and (d) **task value justifies a 10–15× token premium**. Anthropic's research orchestrator outperforms single Claude Opus 4 by 90.2% on open-ended research breadth, and similar parallel-research patterns post 25–45% process gains where the work is genuinely independent.

The inverse heuristic, stated as a checklist, is: **prefer a single agent when the task is sequential, when agents would need to share context to succeed, when no cheap ground-truth verifier exists, when the base model is already unreliable per-call, when the spec is fuzzy, or when token budget is constrained.** Each of those conditions independently predicts MAS will underperform; in combination they make MAS actively harmful.

## Bottom line

MAS adds noise — measurably, in error amplification up to 17.2×, in 41–86.7% failure rates across studied frameworks, in 3.5–15× token multipliers — whenever the underlying task is not natively parallel, partitionable, and verifiable. The Cemri et al. taxonomy makes the case empirically: more than 78% of MAS failures (FC1 + FC2) trace to design and coordination problems that a single well-specified agent does not have. Default to a single linear agent; reach for MAS only when the breadth-first/parallel structure of the task is so clear that you could describe each subagent's job to a stranger in one sentence and the sentences would not conflict.

Sources:
- [Cemri et al., *Why Do Multi-Agent LLM Systems Fail?* (arXiv:2503.13657, March 2025)](https://arxiv.org/abs/2503.13657)
- [MAST taxonomy GitHub + dataset](https://github.com/multi-agent-systems-failure-taxonomy/MAST)
- [Cognition AI, *Don't Build Multi-Agents*](https://cognition.ai/blog/dont-build-multi-agents)
- [Anthropic, *How we built our multi-agent research system*](https://www.anthropic.com/engineering/multi-agent-research-system)
- [Wasowski, *After Analyzing 17 Multi-Agent Topologies — 7 Anti-Patterns* (2026)](https://medium.com/@wasowski.jarek/after-analyzing-17-multi-agent-topologies-7-anti-patterns-that-will-burn-your-budget-28cc6909621c)
- [*The Multi-Agent Trap*, Towards Data Science](https://towardsdatascience.com/the-multi-agent-trap/)
- [Chan, *AI Agent Anti-Patterns: Architectural Pitfalls*](https://achan2013.medium.com/ai-agent-anti-patterns-part-1-architectural-pitfalls-that-break-enterprise-agents-before-they-32d211dded43)
