---
doc_id: mas-survey-2026-06-17-mas-economics-cost
title: 'Multi-Agent System Economics: The Cost-Accuracy Frontier (2024-2026)'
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

# Multi-Agent System Economics: The Cost-Accuracy Frontier (2024-2026)

## The Core Problem: When Multi-Agent Systems Burn Money for Marginal Gains

Multi-agent systems (MAS) built atop large language models promise emergent capability through specialization, debate, and tool-use composition. The empirical record from 2024-2026 tells a more sobering story: cost scales dramatically with agent count and turn depth, while accuracy gains often plateau or even regress. The central tension — paying 10-100x more tokens for 1-3% accuracy improvements (or none at all) — has crystallized into what researchers now call the "cost-capability gap" and has driven a new research program around budget-aware orchestration.

## The HAL Leaderboard and the 100x-Cost Problem

Princeton's HAL (Holistic Agent Leaderboard) project, alongside the SAgE (Sample-Efficient Agent Evaluation) framework, has been the most influential empirical contribution to this debate. By systematically tracking dollar cost alongside accuracy across agentic benchmarks (SWE-bench, GAIA, AppWorld, CyBench, ColBench), HAL surfaced a pattern that the field had until then handwaved: agentic scaffolding frequently costs orders of magnitude more than direct prompting while delivering single-digit-percentage gains, and often the cost-accuracy Pareto frontier is dominated by simpler approaches.

A representative finding from HAL's 2025 analyses: on SWE-bench Verified, the spread between the cheapest and most expensive agents achieving comparable accuracy bands often exceeds 50x. On AppWorld, certain multi-agent scaffolds cost ~$20-50 per task while a well-prompted single model achieves similar or better resolution rates at <$1. Princeton's accompanying "Agents That Matter" position paper (Kapoor et al., 2024) argued that the agent benchmarking field had been systematically reporting accuracy without cost, producing leaderboards that incentivized expensive, brittle scaffolds with no deployment viability.

The 100x-cost-for-1%-accuracy framing is not hyperbole: on tasks like HotpotQA and HumanEval, the gap between cheap single-model baselines and expensive multi-agent debate frameworks (Du et al. 2024-style) often falls within statistical noise once N≥8 seeds and bootstrap CIs are computed. The HAL methodology explicitly recommends this kind of rigorous variance accounting — without it, MAS "wins" frequently disappear.

## Cost Decomposition: Where the Tokens Go

Multi-agent systems amplify token cost through three multiplicative axes:

1. **Agent count (k)**: Each specialist (planner, executor, critic, verifier) maintains its own context and produces its own output. A 5-agent debate scheme processes roughly 5x the input tokens per round vs a single agent.
2. **Turn depth (t)**: Iterative refinement, reflection, and debate rounds compound costs linearly. Most empirical MAS frameworks settle at t=3-5 rounds; beyond that, gains evaporate but spend continues.
3. **Context accumulation**: Shared scratchpads, message histories, and tool-call traces grow quadratically as agents read each other's outputs. This is the silent cost killer — by round 5 of a 5-agent debate, each agent may be processing 25x the original task tokens.

Anthropic's June 2025 engineering post on their multi-agent research system reported that their orchestrator-worker architecture used roughly **15x the tokens of a typical chat interaction**, with multi-agent variants using ~4x more than single-agent variants for the same query class. They framed this honestly: MAS is economically defensible only when "the value of the task is high enough to pay for the increased performance." Below that threshold, the math doesn't work.

## The Pareto Frontier and Cost-Per-Pass Metrics

A cleaner way to compare agents is the **cost-per-pass** curve: plot dollar (or token) spend on the x-axis, accuracy on the y-axis, and the Pareto-dominant frontier traces what is actually achievable. Three patterns have emerged from 2024-2026 work:

- **Dominated scaffolds**: Many published MAS frameworks (CAMEL, AutoGen-default, vanilla MetaGPT) lie strictly below the frontier — there exists a cheaper agent at equal accuracy and a more accurate agent at equal cost.
- **Frontier-shifting via routing**: Mixture-of-Agents (MoA) and similar approaches (Wang et al. 2024) initially appeared frontier-shifting on AlpacaEval, but follow-up analysis showed they are typically dominated by simpler self-consistency or best-of-N once cost is normalized.
- **Genuine frontier expansion**: A small set of approaches — primarily those that **adapt** compute to instance difficulty rather than spending uniformly — do expand the frontier. These are the AdaptiveMAS family.

The pass^k metric (ADR-004 in this lab's conventions) is closely related: it measures the probability of solving a task in k independent attempts, and when plotted against cumulative cost, it makes the diminishing-returns curve explicit. The shape is almost always concave — the first attempt buys most of the accuracy; attempts 3+ are mostly burning money.

## AdaptiveMAS and Budget-Aware Orchestration

The most economically meaningful research thread from 2025-2026 is **adaptive orchestration**: dynamically deciding how many agents to deploy, how many turns to run, and which model tier to invoke, based on per-instance difficulty signals. The argument is that uniform-spend MAS is the wrong baseline; the question isn't "should I use multiple agents?" but "should I use multiple agents *on this specific input*?"

Key entries in this space:

- **AdaptiveMAS / Dynamic-MAS** (mid-2025): Train a lightweight router (often a fine-tuned 7B or a learned policy on embedding features) to predict whether a query needs single-agent, multi-agent-debate, or full tool-augmented pipeline. Reported cost reductions of 40-70% at iso-accuracy on mixed benchmarks. The routing-cost overhead is small (<1% of inference cost) because the router is much smaller than the workers.
- **EcoAssistant** (Zhang et al. 2024, extended 2025): Hierarchical model cascade — try the cheap model first, escalate only on low-confidence outputs. Achieved >50% cost reduction on coding tasks at iso-accuracy. The principle generalizes: any system with a calibrated confidence signal can route adaptively.
- **FrugalGPT** (Chen et al., updated 2025): Cascade + score-based abstention. Established that 90%+ of GPT-4-level accuracy is recoverable at <20% of the cost on many benchmarks by routing easy queries to cheaper models.
- **Budget-aware tree search** (multiple groups, 2025-2026): Treat MAS execution as a tree (branching on agent choice, refinement decision, tool call) and prune branches when remaining budget can't justify expected gain. Closely related to Monte Carlo Tree Search with cost-aware UCB.
- **Self-consistency at adaptive sample count**: Rather than fixed k=40 samples for self-consistency, stop sampling when posterior agreement crosses a threshold. Roughly halves cost on math benchmarks with negligible accuracy loss.

The unifying insight: **uniform-spend MAS is irrational**. Easy queries don't need multiple agents; hard queries may benefit. A static MAS spends the same on both, which is why its average cost-per-correct-answer is so poor.

## Single-Agent Strong Baselines Keep Winning

A counter-current has gained force in 2025-2026: well-prompted, well-tooled **single agents** often match or exceed multi-agent setups at a fraction of the cost.

- **ReAct + good tools + good prompting** remains highly competitive on GAIA, BrowseComp, and SWE-bench. The accuracy gap to multi-agent scaffolds is frequently <5% and the cost gap often 5-20x.
- **Long-context single agents** (post-Claude 3.5 / GPT-4o / Gemini 1.5+ era) absorb the "specialist context" that MAS architectures used to distribute across agents. Putting all the context into one capable model often beats sharding it across specialists.
- **Tool-augmented single agents** (SWE-agent, OpenHands single-agent mode, Aider) hit the SWE-bench frontier with simple loops. The leaderboard's top entries are not predominantly multi-agent.

This has produced a working heuristic in the field: **before adopting MAS, demonstrate that a strong single-agent baseline cannot solve the task at acceptable cost.** Many MAS papers from 2023-2024 fail this test in retrospect, because they didn't compare against a properly-prompted single-agent baseline with the same tools and budget.

## When MAS Economics Actually Work

Despite the skepticism, there are task classes where MAS robustly beats single-agent on the cost-accuracy frontier:

1. **Embarrassingly parallel research/synthesis tasks**: Anthropic's deep-research-style architecture — orchestrator spawns N subagents to explore independent sub-questions in parallel — wins when the subqueries are genuinely independent and the bottleneck is breadth of retrieval, not depth of reasoning. The 15x token cost is justified when wall-clock latency matters and the task is decomposable.
2. **Long-horizon software tasks with verification loops**: Multi-agent setups with a coder + a critic + a test-runner can outperform single-agent on multi-file refactors. The critic's catch rate on subtle bugs justifies its token cost.
3. **Heterogeneous-tool tasks**: When the task requires genuinely distinct toolsets (e.g., browser + Python REPL + SQL + image analysis), specializing agents around tool clusters reduces prompt bloat and tool-confusion errors more than enough to offset coordination overhead.
4. **Asymmetric verification**: When checking is cheap and generation is expensive (or vice versa), splitting them across agents can be economically rational.

The common thread: MAS pays off when there's a **structural reason** for the decomposition (parallelism, verification asymmetry, tool heterogeneity), not just a vague hope that more agents = better.

## Practical Implications for Deployable Agents

For a lab whose mission is deployable local agents, the economics literature converges on a small set of operational principles:

- **Measure cost-per-pass, not accuracy alone.** Any agent comparison without dollar/token cost on the x-axis is missing half the picture.
- **Establish a single-agent strong baseline first.** A ReAct loop with the right tools and a well-tuned prompt is the floor MAS must clear by a meaningful margin.
- **Adapt compute to instance difficulty.** Routing, cascades, and adaptive sampling consistently beat fixed-spend MAS on cost-normalized accuracy.
- **Bound turn depth and agent count empirically.** Most benefits saturate at t≤3 and k≤3; defaults of t=5, k=5+ are usually waste.
- **Track Pareto dominance explicitly.** If a simpler agent dominates yours on cost-accuracy, that's the headline finding, not a footnote.
- **Variance is real.** N≥8 seeds with bootstrap CIs (per ADR-004) routinely collapse claimed MAS gains into the noise floor. Single-seed MAS comparisons are not credible.

The 100x-cost-1%-accuracy problem isn't a defect of multi-agent ideas in general — it's a defect of *uniform-spend* multi-agent systems compared against *budget-matched* single-agent baselines. The 2025-2026 frontier is moving toward adaptive, budget-aware orchestration where the system pays multi-agent prices only when there's instance-level evidence the multi-agent path is worth it. For local-deployment economics — where every token routed to a remote model has real dollar cost and every token routed to local hardware has real latency cost — this adaptive frame isn't an optimization, it's a precondition for shipping.
