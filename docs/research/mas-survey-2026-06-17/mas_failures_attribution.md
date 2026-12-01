---
doc_id: mas-survey-2026-06-17-mas-failures-attribution
title: 'Multi-Agent System Failure Modes and Attribution (2024–2026)'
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

# Multi-Agent System Failure Modes and Attribution (2024–2026)

## Overview

Multi-agent systems (MAS) built on large language models promise to decompose complex tasks across specialized agents, but empirical evidence from 2024–2026 shows they frequently underperform single-agent baselines. This research synthesizes the emergent taxonomy of MAS failures (MAST), the first attribution benchmarks (Who&When), and the methods — particularly counterfactual replay — being developed to localize which agent and which step caused a system-level failure.

## The MAST Taxonomy (Cemri et al., 2025)

Cemri et al.'s "Why Do Multi-Agent LLM Systems Fail?" (NeurIPS 2025) is the foundational paper. The authors conducted the first systematic empirical study of MAS failures, analyzing seven popular open-source frameworks (MetaGPT, ChatDev, HyperAgent, AppWorld, AG2, Magentic-One, and others) across more than 200 task traces. Six expert annotators applied open coding followed by axial coding to ground failure categories in data rather than intuition. Inter-annotator agreement reached Cohen's kappa of 0.88, validating the resulting taxonomy.

The Multi-Agent System Failure Taxonomy (MAST) identifies **14 failure modes organized into three top-level categories**:

**1. Specification and System Design Failures (~37% of failures)**
- Disobeying task specification (e.g., ignoring formatting or constraint requirements)
- Disobeying role specification (an agent acting outside its defined scope)
- Step repetition (loops without progress)
- Loss of conversation history (context dropout between turns)
- Unaware of termination conditions (failure to stop when done)

**2. Inter-Agent Misalignment (~31% of failures)**
- Conversation reset (state lost mid-dialogue)
- Failure to ask for clarification
- Task derailment (drift from the original goal)
- Information withholding (one agent fails to share critical context)
- Ignored other agent's input
- Reasoning-action mismatch (agent reasons correctly but acts inconsistently)

**3. Task Verification and Termination (~31% of failures)**
- Premature termination
- No or incomplete verification
- Incorrect verification (verifier signs off on a wrong result)

A central empirical claim: MAS failures are **not primarily caused by weak base models**. They stem from organizational and coordination problems — agent role overlap, brittle handoffs, and verifier collusion. The paper argues that simply swapping in a stronger LLM does not fix these failures; structural redesign of communication protocols and verification stages is required.

The MAST framework has been operationalized as an **LLM-as-a-judge annotator with ~94% agreement against expert humans**, enabling scaled diagnosis across new frameworks without re-running the manual coding loop.

## Who&When Benchmark (Zhang et al., 2025)

The Who&When benchmark (Zhang et al., "Which Agent Causes Task Failures and When? On Automated Failure Attribution of LLM Multi-Agent Systems," ICML 2025) introduced the first dataset purpose-built for **automated failure attribution** in LLM MAS — distinct from failure detection or taxonomy classification.

**Dataset construction.** The authors collected failure logs from 127 LLM-based multi-agent systems, including both algorithm-generated systems (from frameworks like CaptainAgent) and hand-crafted systems built by human researchers. Each failed trace carries **fine-grained annotations**:

- **Who** — which agent in the team is responsible for the failure
- **When** — the specific step at which the decisive error occurred
- **Why** — a natural-language explanation of the failure cause

Annotations were produced by trained annotators with cross-validation, and the benchmark covers both adversarially injected errors and naturally occurring failures.

**Three attribution methods evaluated.**

1. **All-at-once** — The judge LLM receives the full trace plus task description and answers "which agent and which step" in a single forward pass. Highest token cost; most context but most distraction.

2. **Step-by-step** — The judge walks the trace incrementally, deciding at each step whether the failure has occurred yet. Resembles a chain-of-thought localization. Lower per-call cost but compounding errors across steps.

3. **Binary search** — The judge bisects the trace, repeatedly asking "did the failure happen in the first half or the second half?" Lowest token cost; relies on the assumption that the failure is monotonically detectable, which the paper shows is often violated.

**Headline results.** Even the best method — all-at-once with strong frontier models — achieves only **~53.5% accuracy on identifying the responsible agent and ~14.2% accuracy on pinpointing the exact failure step**. State-of-the-art reasoning models (OpenAI o1, DeepSeek R1) produce only modest gains. The authors conclude that automated failure attribution remains an open problem and propose it as a "new research area" rather than a solved one.

A key finding: **no single method dominates**. Hybrid approaches — for instance, binary search to narrow the window followed by step-by-step within the window — outperform any pure strategy, suggesting that attribution itself benefits from a small multi-stage pipeline.

## Counterfactual Replay and CAR

The Who&When results made clear that judge-only attribution is fundamentally limited: the judge sees only what happened, not what would have happened under different decisions. This motivated a wave of **counterfactual replay** methods in late 2025 and into 2026.

**Counterfactual Agent Replay (CAR)** is the most cited of these. The core idea: given a failed trace, intervene at each agent step by replacing that agent's output with a counterfactual (either drawn from a known-good distribution, sampled from a stronger model, or replaced with the ground-truth action), re-execute the downstream agents under the modified state, and measure whether the failure still occurs. The step whose intervention most reliably "saves" the run is identified as the causal locus of failure.

This framing treats MAS failure attribution as a **causal inference problem rather than a classification problem**. Compared to judge-based methods on Who&When, replay-based methods report substantial gains on the "when" subtask — the step localization that pure judges struggled with — because they substitute observational reasoning with interventional evidence.

Variants include:

- **Single-step counterfactual** — intervene at exactly one step, measure outcome change. Cheap; assumes a single decisive failure.
- **Subset counterfactual** — intervene at a small subset of steps simultaneously (Shapley-style attribution). More expensive but handles compound failures where no single step is solely responsible.
- **Branching replay** — fork the trace at the intervention point and continue with the original downstream agents under modified upstream state. Captures cascading effects but introduces stochasticity that requires multiple replay seeds to average out.

The main cost is compute: each intervention requires re-running an arbitrary suffix of the agent system. For long traces with many tool calls, full counterfactual sweeps can cost more than the original run by an order of magnitude. Practical implementations use **importance-weighted step selection** — concentrating interventions on steps the judge already flagged as plausibly causal — to keep cost tractable.

## Related Methods and Cross-Cutting Findings

**Process reward models for MAS.** Several 2026 papers (e.g., MAS-PRM lines of work) train process reward models specifically on MAS traces, scoring each agent step for likely contribution to eventual failure. These can serve both as attribution tools post-hoc and as training signals for agent-level RL. The reward models inherit the Who&When ceiling: they perform well when failures are localized to single agents but struggle with diffuse, coordination-driven failures.

**The verifier-collusion problem.** A recurring finding across MAST, Who&When, and replay studies: when MAS architectures include a verifier or critic agent, that verifier frequently endorses wrong answers from peer agents — not adversarially, but because the same biases and gaps that produced the wrong answer also produce the wrong verification. This is the largest single bucket within the "verification" MAST category and is partially responsible for the gap between agent-level attribution accuracy (~53%) and step-level accuracy (~14%): when the verifier is the proximate failure, the decisive *step* is often much earlier than the verifier turn.

**Communication topology matters more than agent count.** Empirically, hierarchical and star-topology MAS underperform mesh topologies on coordination-heavy tasks, but mesh topologies fail more often on termination and consensus. There is no universally dominant topology; MAST distributes failure modes differently across them, which is itself an attribution signal.

**Single-agent ablations frequently win.** Across Cemri et al.'s analysis and follow-up replications, naive single-agent ReAct baselines match or beat MAS systems on 40–60% of benchmark tasks at lower cost. This grounds the field's pivot away from "more agents = better" toward systematic engineering of inter-agent protocols, verifier design, and explicit termination logic.

## Open Problems (as of mid-2026)

1. **Step-level attribution remains <20% accurate** on Who&When; no published method has substantially closed this gap.
2. **Compound failure attribution** — when no single step is decisive — is largely unaddressed. Shapley-style replay is the most principled approach but is compute-prohibitive at scale.
3. **Online attribution** during execution (rather than post-hoc) is nascent; preliminary work on streaming process reward models suggests promise but lacks Who&When-equivalent benchmarks.
4. **Cross-framework transfer** of attribution models is poor: a judge trained on MetaGPT traces underperforms on AppWorld traces by 15–25 points, suggesting attribution is partially framework-specific.
5. **Trust and gating** — how attribution should feed into MAS trust lifecycles (e.g., agent suspension, role demotion) is policy work that the technical literature has barely begun.

## Implications for Lab Work

For the lab's deployable-local-agent thesis, the MAST + Who&When + CAR triad suggests three concrete disciplines:

- **Pre-register the verifier**, not just the agents. MAST shows the verifier is the failure mode in roughly a third of cases; trust gating downstream of a colluding verifier is worse than no verifier.
- **Log traces in a form replay can consume.** Counterfactual replay is the most promising attribution method, but it requires deterministic, replayable agent states (tool call IDs, seeds, frozen prompts). Retrofitting this onto an existing MAS is painful; building it in from day one is cheap.
- **Run single-agent baselines.** If a MAS configuration does not beat its single-agent ablation by a margin that survives the ADR-004 bootstrap CI, the additional agents are paying a coordination tax for no benefit. MAST predicts this will be common.

## Key References

- Cemri, M. et al. (2025). *Why Do Multi-Agent LLM Systems Fail?* NeurIPS 2025. [MAST taxonomy, 14 failure modes, 200+ traces, 7 frameworks.]
- Zhang, S. et al. (2025). *Which Agent Causes Task Failures and When? On Automated Failure Attribution of LLM Multi-Agent Systems.* ICML 2025. [Who&When benchmark, all-at-once / step-by-step / binary-search methods, 53.5% / 14.2% ceiling.]
- Counterfactual Agent Replay and follow-on causal-attribution work (2025–2026), positioning attribution as interventional rather than observational.
- MAS Process Reward Model line (2026), bridging post-hoc attribution and online step scoring.
