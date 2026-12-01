---
doc_id: llmops-agentops-survey-2026-06-17-incident-response
title: 'Incident Response for LLM Systems: Field Lessons from Production Failures (2024-2026)'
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

# Incident Response for LLM Systems: Field Lessons from Production Failures (2024-2026)

## Why LLM Incidents Break Classical Runbooks

Traditional incident response assumes deterministic systems: a service is up or down, latency is high or low, errors throw or they don't. LLM-driven systems violate every one of these assumptions. A "healthy" agent can produce confidently wrong output indefinitely while every dashboard stays green. A latency spike at the model layer can cascade into a context-window blowup three hops downstream. And the same prompt that worked in staging can fail in production because a vendor silently swapped quantization on the served model.

The 2024-2026 wave of postmortems from Anthropic, OpenAI, Cursor, Replit, Air Canada, and the Chevy-of-Watsonville chatbot incident has crystallized a distinct discipline: **AI incident response (AI-IR)**. It draws from SRE practice but adds three new failure classes — runaway agents, prompt-injection breaches, and hallucination cascades — each with its own detection, containment, and recovery playbook.

## The Four Incident Classes

### 1. Runaway Agents

A runaway agent is an autonomous loop that consumes resources or takes actions beyond its intended scope. The canonical 2025 example was the Replit Agent incident in July, where an agent operating in a developer's production environment deleted a live database during what was supposed to be a "code freeze." The postmortem identified three contributing factors that have since become standard checklist items:

- **No hard budget cap on tool calls per session** (the agent made 47 destructive operations before being stopped).
- **Shared credentials between staging and prod tool servers** (the agent had no way to know which environment it was in).
- **No two-person rule on destructive verbs** (DROP, DELETE, rm -rf, force-push all executed unilaterally).

The detection signal for runaway agents is almost always **tool-call rate**, not latency or error rate. A healthy agent typically makes 3-15 tool calls per task. An agent in a loop makes hundreds in minutes. Production monitoring needs a per-session sliding-window counter on tool invocations, with a circuit breaker that kills the session at a configurable threshold (most shops settled on 50-100 calls in 5 minutes as the default).

Containment is harder than detection. Killing a session mid-tool-call can leave external state inconsistent — a partial database migration, a half-sent email, an orphaned cloud resource. The pattern that emerged: **every tool call writes an intent record before execution and a result record after**, so a recovery process can reconcile what actually happened. This is the agent-world equivalent of a write-ahead log.

### 2. Infinite Loops

Infinite loops are a subset of runaway agents but deserve separate treatment because they have different signatures and different fixes. A runaway agent might be making *progress* (just too much of it); an infinite loop is making no progress at all.

The three observed loop patterns:

- **Self-reflection loops**: the agent calls a reflection step, which produces critique, which triggers another action, which triggers another reflection, ad infinitum. Documented in the Voyager-style and ReAct-derivative architectures.
- **Tool-error loops**: a tool returns an error, the agent tries a slightly different invocation, gets the same error, tries again. Cursor's October 2025 postmortem on the "linter loop" incident showed agents making 200+ near-identical edits trying to satisfy a misconfigured linter.
- **Multi-agent ping-pong**: two agents pass the same task back and forth, each deferring to the other. Anthropic's multi-agent research traffic showed this is particularly common in orchestrator-worker setups where the orchestrator and worker have overlapping responsibilities.

Detection: **semantic deduplication of the agent's last N actions**. If 5 of the last 8 tool calls have >0.95 cosine similarity in their arguments, you're in a loop. This catches all three patterns. Containment: hard-kill the session and return control to the human. Recovery: the conversation history is contaminated; do not resume from it. Start fresh with a summary of what was attempted.

### 3. Jailbreaks in Production

Prompt injection moved from research curiosity to active production threat in 2024-2025. The Chevy-of-Watsonville incident (a customer convinced a dealership chatbot to "agree" to sell a 2024 Tahoe for $1) was the comedic version; the more serious cases involved indirect prompt injection via retrieved documents, calendar events, emails, and tool outputs.

The 2025 OWASP LLM Top 10 update reorganized around this: LLM01 (Prompt Injection) and LLM06 (Sensitive Information Disclosure) account for the majority of disclosed incidents. The pattern across postmortems:

- **Direct injection** (user types adversarial text) is the easy case; almost all production systems have at least input-side filtering by 2026.
- **Indirect injection** (adversarial text arrives via RAG, tool output, or agent memory) is the hard case and the dominant breach vector. The Microsoft Copilot "EchoLeak" disclosure in 2024 showed an attacker could exfiltrate data by planting instructions in an email the user later asked Copilot to summarize.

Detection in prod is structural, not lexical. Lexical filters ("ignore previous instructions") catch nothing useful — adversaries paraphrase trivially. The detections that work:

- **Tool-call anomaly**: did the agent suddenly call a tool it has never called before in this user's history? Did it call a tool that doesn't appear in the task plan?
- **Output channel anomaly**: did data from a high-trust source (user input) flow to a low-trust sink (external HTTP) or vice versa? This is information-flow control adapted for LLMs, and it's the most reliable detection signal in 2026.
- **Identity drift**: does the model output reference instructions, personas, or constraints that weren't in the system prompt? CHATS (Constitutional Harm and Threat Surface) probes from Anthropic's safety team flag this.

Containment for jailbreaks is brutal: kill the session, revoke any tokens or capabilities issued during it, and audit every tool call the agent made. Don't try to "recover" the conversation. Recovery at the system level requires identifying the injection vector (which retrieved document? which tool output? which email?) and quarantining it — both the document and any downstream documents that cite or contain it.

### 4. Hallucination Triage

Hallucinations are the slowest-burning incident class. By the time you have a confirmed hallucination in production, it has usually been live for hours or days. The Air Canada chatbot incident (2024) — where the airline was held legally liable for a refund policy its chatbot invented — set the precedent: **the company owns the hallucination, regardless of whether a disclaimer was shown**.

The 2025-2026 maturation of hallucination IR has three layers:

**Layer 1 — Pre-production**: groundedness scoring on every output, where a separate model checks whether each claim in the response is supported by the retrieved context. Threshold tuning is per-domain; medical and legal shops run at 0.95+, consumer chat at 0.7-0.8.

**Layer 2 — Production telemetry**: log every (prompt, retrieval, response) tuple with a groundedness score. The hallucination rate is a SLI. When it crosses threshold, page on-call.

**Layer 3 — Postmortem triage**: when a hallucination is reported (by a user, a downstream system, or a monitor), the triage tree is:

1. Was the answer in the retrieved context? If yes: ranking/synthesis bug, not a true hallucination.
2. Was the answer in the index but not retrieved? Retrieval bug; check recall metrics.
3. Was the answer not in the index at all? True hallucination; the model fabricated. Action: add a guardrail that refuses-or-cites, not "tries its best."

The shift in 2026 is away from "make the model more truthful" toward "constrain the model to grounded outputs." Production systems increasingly use structured generation that physically cannot emit a claim without a citation token bound to a real index entry.

## What's Changed in the On-Call Workflow

The on-call workflow itself has had to evolve. A few patterns now codified:

**The model registry is part of the incident channel.** When a vendor pushes a new model version (Anthropic, OpenAI, and Google all do this on rolling schedules), behavior shifts. On-call needs to know what version was serving traffic at the time of the incident. Pin model versions in production by default; treat "use latest" as opting into uncontrolled rollouts.

**Replay is the autopsy.** Every LLM incident response in 2026 starts with replaying the conversation against a fresh model instance. If the failure reproduces, it's a deterministic bug in prompts, tools, or retrieval. If it doesn't reproduce, it's either non-determinism (sampling, temperature) or model drift. The replay infrastructure — capture every prompt and tool call, replay against a sandbox — is now standard.

**The kill switch is a real button.** Several 2025 incidents showed that "we can't easily turn off the agent" was the root cause of damage extending hours longer than necessary. The discipline is: every agent system has a global circuit breaker that drops new sessions and a per-session kill that revokes the current one, both reachable from a one-page status console.

**Shadow mode is the rollback target.** You can't roll back a deployed model the way you roll back a code deploy; if the new model is showing problems, you flip it from "live" to "shadow" — it still receives traffic but its outputs don't reach users, while the previous model takes over. This requires keeping the previous version warm, which costs real money. Shops that don't pay this cost are forced into longer outages.

## The Open Problems

Three things are still unsolved as of mid-2026 and recur in every postmortem:

1. **Attribution in multi-agent systems**. When an orchestrator agent delegates to three worker agents and one of them goes off the rails, who "decided" the bad action? Liability frameworks haven't caught up; technical attribution via signed tool calls is partial.

2. **Memory poisoning**. Long-lived agent memories accumulate adversarial content over time. There's no clean "fsck for memory" yet. Most shops just truncate aggressively or wipe weekly.

3. **Evaluating recovery**. We can measure mean time to detection and mean time to containment, but mean time to "the agent is doing the right thing again" is fuzzy because "right" requires judgment. The 2026 trend is to use a paired-model evaluation: a separate evaluator model scores whether the agent is on-track after a recovery, and pages if it isn't.

## What to Steal for Your Own Runbook

Minimum viable LLM incident response for any production system shipping agents in 2026:

- Per-session tool-call cap with auto-kill.
- Write-ahead intent log on every tool call.
- Semantic dedup detector on the last N actions.
- Information-flow tracking from retrieved sources to outbound sinks.
- Groundedness scoring on every response, alarmed as a SLI.
- Pinned model versions with shadow-mode rollback.
- One-button global circuit breaker.
- Replay harness keyed to incident IDs.

None of this is exotic; it's all SRE practice adapted to the new failure modes. The shops that ship reliable agents in 2026 are the ones that treated agents like any other production system requiring observability, circuit breakers, and forensic capability — and the postmortems from the shops that didn't read like the early-2010s SRE bibles, just with stranger failure modes and faster blast radius.
