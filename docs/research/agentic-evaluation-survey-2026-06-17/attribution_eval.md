---
doc_id: agentic-evaluation-survey-2026-06-17-attribution-eval
title: 'Failure Attribution in Multi-Agent LLM Systems: A 2024-2026 Research Survey'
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

# Failure Attribution in Multi-Agent LLM Systems: A 2024-2026 Research Survey

## 1. The problem space

Multi-agent LLM systems (MAS) compose specialized agents — planner, executor, critic, tool-user — into pipelines that, in principle, exceed single-agent capability. In practice, empirical evaluations through 2024-2025 found that state-of-the-art MAS frameworks (MetaGPT, ChatDev, AutoGen, HyperAgent, Magentic-One) achieve correctness rates of only 25-40% on realistic benchmarks like GAIA, AssistantBench, and ProgramDev. The gap between "we ran a multi-agent system" and "it produced a correct trajectory" is the *failure attribution* problem: given a long, branching trace across N agents and M turns, **which agent, at which step, caused the failure?**

This is distinct from three nearby problems. It is not *evaluation* (did the final output match a reference?), not *debugging* (a developer reading logs by hand), and not *reward assignment* (RL credit). Attribution sits between them — automated, post-hoc, fine-grained, and intended to drive both human diagnosis and automated repair.

## 2. The MAST taxonomy (Cemri et al., 2025)

The pivotal contribution is **MAST — Multi-Agent System Failure Taxonomy** by Cemri, Pan, Yang, Asawaroengchai, Tjuatja, Cuenca, Zhang, Shi, Yuan, et al. (UC Berkeley, Intesa Sanpaolo, 2025; arXiv:2503.13657). The team analyzed >200 traces from seven open-source MAS frameworks across 150+ tasks, with six expert annotators reaching inter-annotator agreement of κ = 0.88 after iterative refinement — a credibility anchor the field had been missing.

MAST organizes failures into **three categories and 14 fine-grained modes**:

**(A) Specification & system design issues** — failures upstream of execution.
1. Disobey task specification
2. Disobey role specification
3. Step repetition
4. Loss of conversation history
5. Unawareness of termination conditions

**(B) Inter-agent misalignment** — failures in coordination, not capability.
6. Conversation reset
7. Failure to ask for clarification
8. Task derailment
9. Information withholding
10. Ignored other agent's input
11. Reasoning-action mismatch

**(C) Task verification & termination** — failures in stopping correctly.
12. Premature termination
13. No or incomplete verification
14. Incorrect verification

Two empirical findings from the paper that have shaped subsequent work:

- **Failures distribute roughly evenly across the three categories** (each ~30-35%), meaning no single category dominates and remediation must be holistic.
- **Simple fixes don't move the needle.** The authors tested improved prompts and topology changes (hierarchical vs. flat) on ChatDev and observed only marginal improvement on ProgramDev — refuting the implicit assumption that better prompting is the answer. The structural failure modes survive prompt engineering.

MAST is now the *de facto* labeling schema for failure-attribution datasets and the evaluation target for automated attribution systems.

## 3. The Who&When benchmark (Zhang et al., 2025)

The companion contribution is **"Which Agent Causes Task Failures and When?"** by Zhang, Yu, Su, Liu, Zhang, Cui, Wang, Yuan, Cui, and Mi (Penn State, DAMO Academy, Singapore University of Technology and Design; arXiv:2505.00212, May 2025). It defines the LLM **failure-attribution task** formally and introduces the **Who&When benchmark** — to my knowledge the first dataset designed specifically for it.

Who&When contains:
- 127 LLM multi-agent systems (a mix of algorithmically generated and hand-crafted) drawn from CVDP, GAIA, AssistantBench, and others.
- Fine-grained annotations per failed trace: the **failure-responsible agent**, the **decisive error step**, and a **natural-language explanation** of the root cause.

The benchmark formalizes three attribution sub-tasks:
1. **Agent identification** — which agent is responsible?
2. **Step localization** — at which step did the decisive error occur?
3. **Explanation** — what was the root cause, in natural language tied to MAST modes?

Zhang et al. evaluate three baseline attribution methods using state-of-the-art LLMs as the attributor:

- **All-at-once** — give the whole trace, ask "who and when?" in one shot. Best at agent identification (~50%+ on the easier hand-crafted split), cheapest, but loses precision on step localization.
- **Step-by-step** — walk the trace incrementally, judging each step. Best at step localization, but expensive and prone to early-commitment errors.
- **Binary search** — bisect the trace. A middle-ground on cost/accuracy.

The headline result is sobering: **no method exceeds ~53.5% on agent identification and ~14.2% on step localization** on the algorithmically generated split. Even with OpenAI o1 and DeepSeek R1 as attributors, performance was "far from satisfactory." This benchmark established attribution as an open problem rather than a solved one.

## 4. Causal vs. correlational attribution

A core methodological tension. Most pre-2025 work — and the baselines in Who&When — performs **correlational attribution**: an LLM judge reads the trace and produces a plausible story about which step "looks responsible." This is observational, post-hoc, and subject to two well-documented failure modes:

1. **Recency bias** — judges over-weight steps near the final error.
2. **Plausibility bias** — judges privilege explanations that read coherently over those that are causally correct.

**Causal attribution** instead asks: *if we had intervened at step k with a different action, would the failure have been avoided?* This is the counterfactual question Pearl's rung-3 ladder is built for, and it is the methodological gap that **Counterfactual Replay (CAR)** addresses.

## 5. CAR — Counterfactual Agent Replay

CAR appears in the 2025-2026 attribution literature as the leading causal method. The technique:

1. Take a failed trajectory τ = (s₀, a₀, s₁, a₁, ..., sₙ).
2. For each candidate culprit step k, **replay the trajectory from sₖ with a counterfactual action aₖ'** drawn from a corrected-action policy (typically a stronger model or a constrained re-sample).
3. Re-execute the downstream agents under their original prompts and tool affordances.
4. Measure the **causal effect** as the difference in outcome distribution between the original and counterfactual continuations: ATE_k = P(success | do(aₖ = aₖ')) − P(success | aₖ).
5. The step with the largest positive ATE is the causally-responsible step.

CAR addresses several of the correlational pathologies directly. It does not depend on the attributor's narrative plausibility — the evidence is the rerun outcome. It is robust to recency bias because steps far from the final error can still show a large ATE. It is, in MAST terms, particularly strong at distinguishing **(A) specification issues** (where do() at the offending step does *not* recover, because the failure is upstream) from **(B) inter-agent misalignment** (where do() recovers cleanly).

The costs are real:
- **Compute.** k counterfactuals × downstream replays × samples for variance estimation. For a 30-step trace this is easily 100-500× the cost of a single attribution pass.
- **Determinism assumptions.** Tools must be deterministic or seedable; stochastic tool calls (web search, time-of-day APIs) require careful seed control or sandboxed mocks.
- **Off-distribution states.** Replaying with a different action may produce a state the downstream agents never saw in training, biasing the counterfactual measurement.

Mitigations being explored include hierarchical CAR (bisect first, then CAR only the implicated sub-trace), shadow-tool sandboxing for deterministic replay (gVisor-style; cf. lab ADR around agent sandboxing), and importance-weighted sub-sampling of replay steps.

## 6. The ecosystem around MAST + Who&When + CAR

Several adjacent threads from 2024-2026 are worth naming:

- **MASLab** (Ye et al., 2025; arXiv:2505.16997) — a unified codebase implementing >10 MAS methods across 10+ benchmarks under a standardized eval protocol. The infrastructure piece that makes attribution research reproducible.

- **Agent-as-a-Judge** (Zhuge et al., 2024) — agentic evaluation of agentic systems. Provides intermediate-step feedback (not just terminal scoring) which feeds attribution pipelines. The methodological move that legitimized using one agent to grade another's trace.

- **MASEval / MASR** — surveyed by Lu et al. (2025; arXiv:2509.02357). Aggregates MAS evaluation datasets and metrics across capability, collaboration, security, and application dimensions; positions attribution as one of three evaluation pillars alongside outcome accuracy and process quality.

- **Inter-agent communication failures.** Yuksekgonul, Khattab, Boyd-Graber, Zaharia et al. (2025) and concurrent work argue that miscommunication is the single largest underexplored failure mode and propose communication-graph-based attribution as a complement to MAST step-level attribution.

- **Process-reward models (PRMs) for MAS** — adapting math PRM techniques (Lightman et al. 2023; Math-Shepherd) to multi-agent traces. PRMs give a cheap, scalable signal for step-level attribution but inherit the correlational pathologies above. Hybrid PRM + CAR (PRM to shortlist, CAR to confirm) is an emerging compromise.

## 7. Open problems (as of mid-2026)

1. **Multi-cause attribution.** Who&When assumes one responsible agent and one decisive step. Real failures are often compositional — Agent X's premature termination is excused by Agent Y's failure to ask for clarification. The benchmark and CAR both need extension to handle distributed responsibility.

2. **Cost-efficient causal attribution.** CAR is sound but expensive. The Pareto frontier between correlational (cheap, biased) and causal (sound, expensive) is poorly mapped.

3. **Attribution-driven repair.** Attribution is most valuable when it closes the loop into automated repair — promoting an agent, rewriting a prompt, restructuring topology. End-to-end attribution-→-repair systems are rare in the literature; the question of whether MAST-mode-aware repair beats generic SFT/RLHF is open.

4. **Contamination of the attributor.** When the LLM doing attribution is the same model family producing the trace, there is a "model homogeneity" risk analogous to the lab's contamination-probe concern: the attributor inherits the same blind spots as the actor.

5. **Inter-annotator agreement degradation at scale.** MAST's κ = 0.88 was on 200 traces with six experts. Scaling annotation to thousands of traces without losing agreement remains unsolved — the gating constraint on training attribution models.

## 8. Practical implication for deployable local agents

For a lab building deployable local agents on commodity hardware (12 GB VRAM, bf16-only Ampere), the 2024-2026 attribution literature points to three concrete prescriptions:

- **Log structured traces from day one.** MAST and Who&When both presuppose typed, step-indexed traces with agent role, message, tool call, and tool result. Retrofitting this is painful; native instrumentation is cheap.
- **Annotate failures against MAST.** Even a lightweight per-failure tag (one of the 14 modes) gives you a population-level view of where your stack is breaking — which is more actionable than aggregate accuracy.
- **Reserve CAR for high-stakes failures.** Don't pay the 100× cost per failure; use cheap correlational attribution (all-at-once or PRM) to triage, and CAR only for failures that block a deployment claim.

## Selected references

- Cemri, M., Pan, M.Z., Yang, S., et al. (2025). *Why Do Multi-Agent LLM Systems Fail?* arXiv:2503.13657. [MAST taxonomy.]
- Zhang, S., Yu, M., Su, H., et al. (2025). *Which Agent Causes Task Failures and When? On Automated Failure Attribution of LLM Multi-Agent Systems.* arXiv:2505.00212. [Who&When benchmark, baselines.]
- Ye, R., et al. (2025). *MASLab: A Unified and Comprehensive Codebase for LLM-based Multi-Agent Systems.* arXiv:2505.16997.
- Zhuge, M., et al. (2024). *Agent-as-a-Judge: Evaluate Agents with Agents.* arXiv:2410.10934.
- Lu, J., et al. (2025). *A Comprehensive Survey on Trustworthiness in Multi-Agent Systems Based on LLMs.* arXiv:2509.02357.
- Lightman, H., et al. (2023). *Let's Verify Step by Step.* arXiv:2305.20050. [PRM foundation.]
