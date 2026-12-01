---
doc_id: llmops-agentops-survey-2026-06-17-agentops-overview
title: 'AgentOps Overview 2024-2026: The Operational Discipline for Autonomous Agents'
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

# AgentOps Overview 2024-2026: The Operational Discipline for Autonomous Agents

## 1. Definition and Distinction from LLMOps

**AgentOps** is the emerging operational discipline for building, deploying, monitoring, and governing LLM-powered autonomous agents in production. The term solidified through 2024-2025 as practitioners realized that the abstractions and tooling built for LLMOps — which itself extended MLOps — were insufficient for systems where models *act* rather than merely *predict*.

The distinction matters because the failure modes are different in kind, not just degree:

| Dimension | MLOps | LLMOps | AgentOps |
|---|---|---|---|
| Unit of work | Model prediction | Prompt → completion | Multi-step trajectory (plan → tool calls → observations → revisions) |
| State | Stateless inference | Mostly stateless; some session memory | Persistent memory, evolving plans, tool side effects |
| Failure surface | Drift, accuracy regression | Hallucination, prompt injection, cost spike | Cascading errors, infinite loops, unsafe tool use, goal drift, emergent multi-agent failures |
| Determinism | Deterministic given input | Stochastic but bounded | Stochastic + path-dependent + environment-coupled |
| Evaluation | Held-out test set | Eval suites, LLM-as-judge | Trajectory evals, task completion, safety along the path |
| Cost model | $/prediction (fixed) | $/token (predictable per call) | $/task (unbounded — agents can loop) |
| Observability primitive | Metrics + logs | Traces of prompts | Traces of plans, tool calls, agent-to-agent messages, memory mutations |

The crisp framing that took hold in 2025: LLMOps treats the model as a function; AgentOps treats the model as a process. The process has a lifecycle, consumes external resources, mutates state outside itself, and can fail in ways that are only legible at the trajectory level.

## 2. The Agent Lifecycle

Production agent systems in 2024-2026 converge on a recognizable lifecycle, which AgentOps tooling instruments at every stage:

**Design and specification.** Agent role, allowed tools, memory schema, safety constraints, success criteria. Increasingly captured as version-controlled artifacts (system prompt + tool schema + policy YAML) rather than buried in code.

**Construction.** Composing the agent from a model, a tool/skill registry, a memory backend (vector store, episodic memory, knowledge graph), and an orchestration framework (LangGraph, AutoGen, CrewAI, Anthropic's MCP-based runtimes, OpenAI's Assistants/Responses API, custom).

**Pre-deployment evaluation.** Trajectory-level evals on task suites (SWE-bench, τ-bench, WebArena, OSWorld, BFCL for tool calling, AgentBench). Pass^k metrics — the probability the agent succeeds k independent times — became standard in 2025 because single-pass success masks brittleness.

**Deployment.** Versioned rollout of the *whole agent definition*, not just the model. Canary, shadow mode, percentage rollouts gated on trajectory-quality SLIs.

**Runtime operation.** Live traffic. The agent plans, calls tools, observes, revises. Memory grows. Costs accrue per task, not per call.

**Monitoring and incident response.** Continuous trajectory inspection, anomaly detection on plan shape, cost/latency alerts, safety/policy violation triage.

**Improvement loop.** Failed trajectories become eval seeds; successful trajectories become few-shot examples or fine-tuning data; tool schemas evolve based on misuse patterns.

**Decommissioning.** Memory retention/deletion, audit log archival, tool credential revocation — non-trivial because agents accumulate state and entitlements.

## 3. Observability Needs Unique to Agents

The defining observability challenge: a single user request produces a tree (or DAG) of LLM calls, tool invocations, sub-agent delegations, and memory reads/writes. Logging individual completions, the LLMOps default, loses the structure that makes the system legible.

Concretely, AgentOps observability stacks instrument:

**Trajectories as first-class objects.** A trajectory is the full ordered sequence of (state, action, observation, reasoning) tuples for one task. Modern tooling (LangSmith, Langfuse, Arize Phoenix, Helicone, Braintrust, Weights & Biases Weave, AgentOps.ai, Logfire) stores this as a tree of spans with semantic types — `plan`, `tool_call`, `tool_result`, `reflection`, `handoff` — not just generic LLM spans. OpenTelemetry's GenAI semantic conventions, which moved through working-group iteration in 2024-2025, codify span attributes for tool calls, agent identity, and conversation/session IDs so traces are portable across vendors.

**Tool-call telemetry.** Per-tool latency, error rates, argument validity, schema-conformance failures, output size, downstream side effects. A tool that returns malformed JSON 5% of the time will cause the agent to loop, blowing up cost — observable only at the tool-telemetry layer.

**Memory operations.** Reads from and writes to vector stores, episodic memory, knowledge graphs. Retrieval quality (was the right chunk surfaced?), staleness, contention, leakage across sessions.

**Plan and reasoning telemetry.** Captured plan steps, deviations from plan, self-correction count, "I should reconsider" markers. The shape of the reasoning trace is a leading indicator: an agent that suddenly generates 3× more reflection tokens before tool use is degrading.

**Cost per task, not per token.** Token cost rolled up to task completion, with the task's success/failure outcome attached. The right business metric is dollars per successfully completed task; tokens-per-call hides the loops.

**Inter-agent messages.** In multi-agent systems, the message bus between agents is its own observability surface — who said what to whom, how often delegation happened, where consensus failed.

**Human-in-the-loop signals.** Approval requests, overrides, edits. These are evaluation data, not just UI events.

## 4. Monitoring Trajectories: What "Healthy" Looks Like

The hard problem isn't capturing trajectories — it's deciding which ones to look at. A production agent fleet generates millions per day. Practices that solidified in 2025-2026:

**Trajectory-level SLIs.** Task success rate (from explicit user feedback, auto-eval, or downstream signal), steps-to-completion distribution, tool-call success rate, plan revisions per task, time-to-first-tool-call. These get SLO targets the way request latency does in classical SRE.

**Anomaly detection on trajectory shape.** Embedding-based clustering of trajectories surfaces "this kind of task is suddenly taking 4× the steps it did yesterday" before users complain. Outlier detection on step count, depth, branching factor, and reflection-to-action ratio is more sensitive than per-call error rate.

**LLM-as-judge as a runtime monitor.** Sampled trajectories scored by a judge model on completion, faithfulness, tool-use appropriateness, and safety. Judge calibration against human labels became a recognized prerequisite — uncalibrated judges generate the worst kind of alert fatigue. Pairwise/preference scoring is often more reliable than absolute scoring; rubric-based judges with structured outputs outperform free-form scoring.

**Replay and counterfactual analysis.** A failed trajectory is replayed with a patched system prompt, a new tool schema, or a different model to see whether the candidate fix would have helped. Deterministic replay requires capturing seeds, tool stubs, and retrieval snapshots — non-trivial infrastructure that mature stacks now provide natively.

**Safety overlays.** Real-time classifiers for prompt-injection attempts, exfil patterns, policy-violating tool arguments, jailbreak indicators. Different from generic content moderation because the relevant evidence is across the *trajectory*, not within a single message — exfiltration looks innocuous on any single step.

**Cost guardrails.** Per-task budget caps with circuit breakers; alerting on tasks that exceed p99 token usage by >3×. Agents are uniquely capable of generating runaway costs because loops are an emergent failure mode.

## 5. The 2024-2026 Tooling Landscape

The category went from non-existent to crowded in roughly 18 months:

**Trace-and-eval platforms.** LangSmith (LangChain), Langfuse (open source, self-hostable), Arize Phoenix (open source), Braintrust, Helicone, Weights & Biases Weave, Logfire (Pydantic), AgentOps.ai, Honeycomb's GenAI features. They converged on a similar feature set — traces, datasets, eval runs, prompt/version management — but differ on whether they prioritize developer-loop velocity (Braintrust, Weave) versus production observability (Langfuse, Arize, Helicone).

**Agent frameworks with built-in ops.** LangGraph, CrewAI, AutoGen, Microsoft's Semantic Kernel, OpenAI's Assistants/Responses APIs, Anthropic's MCP-aligned runtimes. Each ships its own tracing primitives; OpenTelemetry GenAI is the common-denominator export format people actually use to escape lock-in.

**Specialized layers.** Tool servers exposed over MCP (Model Context Protocol, which became the de facto standard for tool/resource exposure in 2025), with their own access logs and audit trails. Memory systems (Mem0, Zep, LangMem) with separate observability for retrieval quality. Sandboxing layers (E2B, Modal, Daytona, gVisor-based custom runtimes) for tool execution isolation.

**Eval infrastructure.** Inspect AI (UK AISI, now a default for agentic safety evals), Anthropic's Claude evals, OpenAI's evals framework, Promptfoo, DeepEval. The trajectory-eval gap — most eval frameworks were per-call until late 2024 — is closing.

## 6. Failure Modes AgentOps Has to Catch

Concrete failures that pure LLMOps misses:

- **Goal drift.** Agent starts pursuing a sub-goal that no longer serves the original task. Visible only across steps.
- **Tool thrashing.** Agent alternates between two tools without making progress (e.g., search → read → search → read).
- **Hallucinated tool calls.** Agent invents tool names or arguments not in its schema. Schema-validation telemetry catches this.
- **Retrieval echo chambers.** RAG returns the same chunk that produced the query, agent reinforces its own assertion.
- **Memory poisoning.** A prior session's incorrect "fact" written to long-term memory is retrieved on future tasks, contaminating them. AgentOps stacks now version memory and trace retrievals back to their write origin.
- **Cascading multi-agent failure.** Agent A's confident wrong answer becomes Agent B's input; B refines it without questioning. Multi-agent observability has to capture *which sibling's claim* a downstream agent acted on.
- **Sandbox escape attempts.** Captured at the runtime layer, but the *intent* to escape is detectable in the trajectory's reasoning trace earlier.
- **Indirect prompt injection.** A web page or document the agent reads contains instructions that hijack it. The injection vector is visible only if tool-result content is itself instrumented.

## 7. Where the Field is Heading (2026)

A few trajectories visible from mid-2026:

- **OpenTelemetry GenAI conventions** are stabilizing into the portable layer; vendor traces are converging on the same span shapes. Lock-in is shifting from telemetry format to eval-data network effects.
- **Eval-driven CI/CD for agents** is normalizing — every agent-definition PR runs trajectory evals before merge, the way every code PR runs unit tests. Pass^k with bootstrap CIs is becoming the table-stakes metric, not best-of-k.
- **Agent-as-a-product governance.** SOC2/ISO controls explicitly mention agent audit logs; some regulated industries now require trajectory retention.
- **Online learning loops.** Failed trajectories auto-routed into fine-tuning sets or skill-library updates, gated on judge agreement and human spot-check. This is where AgentOps closes the loop with MLOps proper.
- **Cost models maturing.** Per-task cost SLOs are showing up in vendor contracts; "$X per resolved support ticket" replaces "$Y per million tokens" as the unit of accountability.
- **Safety eval integration.** AISI-style harm evals (CBRN, cyber, autonomy) and capability evals are being pulled into mainstream AgentOps stacks for high-stakes deployments, not just frontier labs.

## Bottom Line

AgentOps is what you need when the model stops being the product and the *agent* — model plus tools plus memory plus orchestration — becomes the product. The discipline is roughly two years old in any recognizable form, the tooling is consolidating rapidly around traces, trajectory evals, and OpenTelemetry GenAI semantics, and the open problems sit at the intersection of long-horizon evaluation, cost containment, and multi-agent observability. For a small lab running deployable local agents on constrained hardware, the practically-relevant pieces are: instrument trajectories from day one (even if the stack is just OTel + Langfuse self-hosted), make pass^k with CIs your headline metric, and treat memory and tool registries as versioned artifacts with their own observability — because that's where the failures the model can't fix originate.
