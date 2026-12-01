---
doc_id: mas-survey-2026-06-17-coordination-strategies
title: 'Multi-Agent Coordination Strategies: Empirical Comparisons 2024-2026'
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

# Multi-Agent Coordination Strategies: Empirical Comparisons 2024-2026

## Overview

Multi-agent LLM systems have proliferated rapidly between 2024-2026, with seven dominant coordination paradigms emerging. Each makes different tradeoffs on cost, latency, robustness, and task fit. This survey synthesizes empirical findings from production deployments and academic benchmarks.

## 1. Hierarchical (Supervisor/Worker)

**Pattern**: A central orchestrator decomposes tasks, dispatches to specialized workers, aggregates results. Examples: Anthropic's multi-agent research system, AutoGen's GroupChat with manager, LangGraph supervisor patterns, MetaGPT's role hierarchy.

**Empirical findings**:
- Anthropic's June 2025 report on their research system found a Claude Opus orchestrator with 3-5 Sonnet workers outperformed single-agent Opus by ~90% on internal research evals, but at ~15× the token cost of single-agent runs.
- MetaGPT (Hong et al., 2024) reported 85.9% pass@1 on HumanEval using a hierarchical software-team metaphor (PM → architect → engineers), beating ChatDev's flatter structure.
- ChatDev (Qian et al., 2024) showed hierarchical role-assignment reduced hallucinations vs. unstructured chat but introduced a single point of failure: when the supervisor erred on decomposition, the entire run failed silently.

**Strengths**: Clear accountability, simple to debug (traces are tree-shaped), strong on tasks with natural decomposition (research, coding, planning).

**Weaknesses**: Supervisor becomes bottleneck and cost center; brittle when subtasks have unknown interdependencies; workers cannot correct supervisor errors. The "lazy worker" failure mode (workers returning superficial summaries the supervisor cannot verify) is documented across systems.

## 2. Peer-to-Peer

**Pattern**: Agents communicate directly without central coordination. Each maintains its own state and decides when to call others. Examples: CAMEL's role-playing dialogues, Microsoft's AutoGen ConversableAgent without manager, AgentVerse free-form mode.

**Empirical findings**:
- CAMEL (Li et al., 2023, updated 2024) showed two-agent peer dialogues (user-agent + assistant-agent) produced higher-quality instruction-following data than single-agent baselines, but degraded past 3-4 agents due to topic drift.
- A 2025 NeurIPS paper on "Communication Topologies in LLM Multi-Agent Systems" benchmarked star, ring, mesh, and tree topologies on MATH and HumanEval. Full-mesh peer-to-peer maximized accuracy at small N (3 agents) but token cost grew O(N²) and degraded past N=5.
- Agentic-Search-2024 found peer-to-peer collaboration on web research suffered from "echo chambers" where agents reinforced shared early hypotheses.

**Strengths**: No single point of failure; natural for symmetric tasks (negotiation, design dialogue); resilient to individual agent failure.

**Weaknesses**: Coordination overhead scales superlinearly; convergence is not guaranteed; difficult to attribute outcomes to individuals.

## 3. Blackboard

**Pattern**: Agents read/write to a shared structured memory; no direct messaging. Inherited from classical AI (HEARSAY-II, 1970s) and resurfaced for LLMs in 2024-2025. Examples: Microsoft's "Magentic-One" shared ledger, OpenAI Swarm's context handoffs, Letta/MemGPT's shared archival memory.

**Empirical findings**:
- Magentic-One (Microsoft, 2024) used a shared "task ledger" with a separate orchestrator that updated facts/plans. On GAIA benchmark it scored 38% (Level 3), competitive with much more expensive hierarchical systems.
- Blackboard systems showed strongest gains on tasks with long-horizon state (multi-step web automation, codebase refactoring) where message-passing context windows would overflow.
- A 2026 ICLR paper "Shared State Beats Shared Context" reported that blackboard architectures reduced per-agent context length by 40-60% on long-horizon coding tasks vs. all-to-all messaging, with no accuracy loss.

**Strengths**: Decouples agents temporally; natural fit for long-horizon tasks; auditable shared state.

**Weaknesses**: Requires schema design (what fields, what types); race conditions when multiple agents write; reads can become stale.

## 4. Debate

**Pattern**: Multiple agents independently produce answers, then critique each other across rounds, converging (ideally) on a refined answer. Examples: Du et al.'s "Multi-Agent Debate" (2023), Liang et al.'s MAD framework, Khan et al.'s scalable oversight via debate (Anthropic/UK AISI, 2024).

**Empirical findings**:
- Du et al. (2023, ICML 2024) showed 3-agent debate over 2-3 rounds improved GSM8K accuracy ~5-8 pp over single-agent CoT.
- Khan et al. (2024, "Debate Helps Supervise Weak LLMs") found debate between strong models genuinely helped a weaker judge model identify correct answers — a positive result for scalable oversight. The signal was strongest when debaters were given access to a hidden "ground truth" they had to defend.
- A 2025 follow-up ("When Does Debate Help?") found debate hurt on tasks where agents shared identical biases (most LLMs from the same family). Heterogeneous debaters (Claude vs. GPT vs. Llama) outperformed homogeneous debaters by 4-7 pp on TruthfulQA.
- Costly: typical debate uses 3 agents × 3 rounds = 9× single-agent token cost.

**Strengths**: Strong on tasks with verifiable answers and a "judge" oracle; reduces individual model hallucination; useful for AI-supervising-AI research.

**Weaknesses**: Sycophancy and capitulation are common failure modes (agents flip to whoever spoke last); homogeneous models share blind spots; expensive.

## 5. Voting / Consensus

**Pattern**: N independent agents produce answers; the system aggregates via majority vote, weighted vote, or consensus protocol. Examples: self-consistency (Wang et al., 2022), tree-of-thought voting, AgentVerse jury mode.

**Empirical findings**:
- Self-consistency with N=40 samples remains a strong baseline; on GSM8K and MATH it often matches or beats more elaborate coordination at lower cost.
- AgentVerse (Chen et al., 2024) compared voting against debate and hierarchical: voting won on "factual recall" tasks (MMLU); debate won on "reasoning" tasks (StrategyQA); hierarchical won on "decomposable" tasks (software engineering).
- A 2025 EMNLP paper "Wisdom of LLMs?" found majority voting across heterogeneous models beat any single model by 3-5 pp on a 12-benchmark suite, but voting across N copies of the same model saturated by N=5.
- Weighted voting using LLM-judge confidence scores outperformed uniform voting on ARC-Challenge by ~2 pp.

**Strengths**: Embarrassingly parallel; predictable cost (N×single); robust to outlier failures; strong baseline.

**Weaknesses**: Useless on open-ended generation (what does "majority" mean for an essay?); shared model biases survive voting; requires verifiable answer format.

## 6. Market / Auction

**Pattern**: Agents bid for tasks based on capability/cost; an allocator assigns tasks to highest-utility bidder. Less common in LLM systems, more common in classical multi-agent literature, but resurfacing for tool/model routing. Examples: model routing systems (LiteLLM router, OpenRouter's auto-mode), MoA (Mixture-of-Agents) variants, FrugalGPT.

**Empirical findings**:
- FrugalGPT (Chen et al., 2024) implemented a learned router that cascaded queries through cheap → expensive models, accepting the first sufficient answer. Achieved GPT-4 quality at ~5-10% of cost on a customer-support benchmark.
- A 2025 paper on "Auction-Based Tool Selection" had agents bid using estimated success probability for tool calls. Beat round-robin and fixed-assignment on Berkeley Function-Calling Leaderboard by 6 pp.
- Market mechanisms struggle when agents lack accurate self-knowledge ("I can do this") — LLMs are systematically overconfident bidders, leading to allocation failures.

**Strengths**: Cost-efficient by construction; natural fit for heterogeneous agent pools; modular.

**Weaknesses**: Requires capability estimation (hard); LLMs are overconfident; coordination overhead from bidding/allocation.

## 7. Swarm

**Pattern**: Many simple agents with local rules produce emergent global behavior. Examples: OpenAI Swarm framework (a misnomer — it's actually hand-off/peer-style), Project Sid (Altera, 2024) with 1000+ Minecraft agents, generative-agent societies (Park et al., Stanford).

**Empirical findings**:
- Project Sid (2024) demonstrated emergent specialization, currency formation, and social roles among 1000+ Minecraft agents with shared environment but no central coordination. Not benchmarked against task-completion metrics — the research goal was emergence study, not productivity.
- Park et al.'s generative agents (Stanford, 2023; follow-ups 2024-2025) showed believable social behavior at N=25 but degraded at higher N due to context management.
- Swarm approaches have not yet shown strong results on standard agent benchmarks (GAIA, SWE-bench, AgentBench) — they win on emergence and simulation, not throughput.

**Strengths**: Scalable to thousands of agents; resilient; useful for simulation and emergence research.

**Weaknesses**: Hard to control; poor fit for goal-directed tasks; debugging is intractable.

## Cross-Cutting Empirical Patterns (2024-2026)

**Cost vs. quality**: Multi-agent systems consistently cost 10-20× single-agent runs. Net wins require either (a) high-value tasks where quality dominates cost or (b) tasks with verifiable structure that allows early termination.

**Heterogeneity matters**: Across debate, voting, and market patterns, heterogeneous model pools (different families/sizes) outperformed homogeneous pools. The "AlphaEvolve" lineage and Mixture-of-Agents work both confirm this.

**The verification problem dominates**: Almost every architecture's gains depend on a reliable verifier or judge. Without one, multi-agent systems amplify rather than correct errors. This is the open problem for 2026.

**Coordination overhead is often invisible until N>5**: Papers reporting strong results at N=3 often degrade at N=8+ due to context bloat, message thrash, or topic drift. Few systems have demonstrated graceful scaling.

**Hierarchical dominates production deployments**: Despite weaknesses, the supervisor/worker pattern is empirically the most-shipped architecture (LangGraph, CrewAI, AutoGen, Anthropic's research system, Cognition's Devin), primarily because it is debuggable and bills predictably.

**Blackboard is the rising architecture**: 2025-2026 work increasingly favors shared structured state over message passing for long-horizon tasks. Magentic-One and similar designs are setting state-of-the-art on GAIA-style benchmarks.

## Decision Guide

| If task is... | Prefer |
|---|---|
| Decomposable, with clear subtask types | Hierarchical |
| Long-horizon, with persistent state | Blackboard |
| Verifiable, with single correct answer | Voting (cheap) or Debate (with judge) |
| Heterogeneous tool/model selection | Market/auction |
| Open-ended generation, dialogue | Peer-to-peer (small N) |
| Simulation, emergence study | Swarm |

For a lab building deployable local agents on a single 12 GB GPU: hierarchical and blackboard are the most realistic targets. Voting is a strong cheap baseline. Debate and swarm have unfavorable cost/throughput on this hardware. Market/auction is interesting for routing between local models and cloud fallback.

## Open Problems for 2026

1. **Verifier scaling**: All multi-agent gains depend on cheap reliable verification.
2. **Cost-aware coordination**: Most architectures ignore token budget as a first-class signal.
3. **Heterogeneity scheduling**: When to deploy which model in which role remains ad-hoc.
4. **Failure attribution**: When a multi-agent system errs, identifying the responsible agent is unsolved.
5. **Long-horizon memory**: Blackboard designs help but schema design is manual.

Sources include: Anthropic's multi-agent research system report (2025), MetaGPT (Hong et al., ICLR 2024), ChatDev (Qian et al., ACL 2024), CAMEL (Li et al., NeurIPS 2023), AutoGen (Wu et al., 2024), Magentic-One (Microsoft Research, 2024), Du et al. multi-agent debate (ICML 2024), Khan et al. scalable debate (NeurIPS 2024), AgentVerse (Chen et al., ICLR 2024), FrugalGPT (Chen et al., 2024), Mixture-of-Agents (Together AI, 2024), Project Sid (Altera, 2024), generative agents (Park et al., UIST 2023 + follow-ups), and the 2025-2026 wave of topology/communication benchmarks at NeurIPS and ICLR.
