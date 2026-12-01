---
doc_id: mas-survey-2026-06-17-mas-evaluation
title: 'mas_evaluation'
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

# mas_evaluation

I have sufficient material to write the report.

# Evaluating Multi-Agent Systems: Benchmarks, Metrics, and Open Problems (2024-2026)

## 1. Why MAS evaluation is its own problem

Multi-agent systems (MAS) built on LLMs promise capability beyond what a single model can deliver — division of labor, parallel exploration, specialized roles, error checking by peers. Yet empirical work through 2024-2026 keeps producing a sharper finding: the benefits often fail to materialize, and when they do, single-number task-completion metrics hide the reasons. The Berkeley MAST study (Cemri et al., NeurIPS 2025, 1,600+ annotated traces across 7 frameworks) showed ChatDev achieving only 33.33% correctness on ProgramDev, with failures spread roughly evenly across three orthogonal categories: specification (41.8%), inter-agent misalignment (36.9%), and verification (21.3%). Evaluation that ranks systems by a single accuracy number cannot distinguish a MAS that fails because the orchestrator under-specifies the task from one that fails because two agents talk past each other. The field has responded by fanning out along four roughly distinct evaluation axes: task completion, coordination quality, attribution accuracy, and cost-per-task.

## 2. Task completion benchmarks

**GAIA** (Mialon et al., ICLR 2024) is the dominant general-assistant benchmark and the de-facto MAS proving ground. Its 466 real-world, tool-use-requiring questions have unambiguous string-match answers and a private 300-question test split. The benchmark exposed a stark gap — humans 92% vs. GPT-4-with-plugins 15% at launch — and has since become the leaderboard MAS designs target. Magentic-One (Microsoft, Nov 2024) reached 38% task completion using a multi-agent orchestrator + specialists; AWorld's Profile-Aware MAS (Aug 2025) hit ~70% pass@1 / 84% pass@3 on a 109-question subset using a "system identification" controller agent that fingerprints execution-agent failure modes offline and routes around them online. GAIA's importance for MAS evaluation is methodological: it forced groups to ship `AutoGenBench`-style harnesses that control variance across stochastic LLM calls — repetition, isolation, controlled initial conditions.

**Gaia2** (ICLR 2026 Oral, Meta/HF) extends this into asynchronous, dynamic environments. Built on the open-source Agents Research Environments platform, it adds *action-level write-verifiers* (usable directly for RLVR) and explicitly tests multi-agent collaboration via an `--a2a_app_prop 1` flag. Capabilities scored with equal weight: execution, search, adaptability, time, ambiguity, agent2agent, and noise robustness. GPT-5 (high) tops the open leaderboard at 42% pass@1; Kimi-K2 leads open-source at 21%. The framing matters: no model dominates across capabilities, and time-sensitive tasks are where reasoning-heavy models break.

**AgentBench** (Liu et al., ICLR 2024, THUDM) covers 8 distinct environments — OS, DB, Knowledge Graph, Digital Card Game, Lateral Thinking, House-Holding (ALFWorld), Web Shopping, Web Browsing. The 2025 update (AgentBench-FC) is function-calling native and containerized. Notably AgentBench merged AvalonBench, which is itself a multi-agent (social deduction) framework, so the "single-agent" benchmark has a MAS surface.

**ALFWorld** (Shridhar et al., ICLR 2021) — text-based interactive household tasks aligned with embodied ALFRED — has become a substrate other harnesses wrap. AgentQuest's ALFWorld adapter exposes two diagnostic process-metrics absent from raw success rate: **Progress Rate** (fraction of Oracle solution steps completed in order) and **Repetition Rate** (Levenshtein-distance-thresholded action-loop detection). These matter for MAS specifically because step-repetition (MAST failure mode FM-1.3, e.g., in OpenManus) is invisible to outcome metrics. "ALFWorld-MAS" as a named benchmark does not exist as a standalone artifact in the 2024-2026 literature; ALFWorld is used as one environment inside larger MAS suites (AgentBench, AgentQuest, MAST-Data).

## 3. Coordination-quality benchmarks

**MAgIC** (Xu et al., EMNLP 2024) was the first benchmark designed to score *capabilities of multi-agent interaction* rather than task outcomes. Using two social deduction games (Chameleon, Undercover) and three game-theory scenarios (Cost Sharing, multi-player Prisoner's Dilemma, Public Good), MAgIC defines seven metrics across cognition / adaptability / rationality / collaboration:

- **Judgment** — fraction of final correct decisions
- **Reasoning** — correctness of logical analysis of other agents' roles
- **Deception** — manipulation success in competitive settings
- **Self-awareness** — behavioral consistency with assigned role
- **Cooperation** — communication and agreeability
- **Coordination** — S_coord = n_pcs / n_wcs (successful collaborations proposed / total in winning condition scenarios)
- **Rationality** — optimization of agent payoff given other-agent expectations

MAgIC's most cited result is the >3× capability gap between GPT-o1 and Llama-2-70B and a 37%-average lift from their probabilistic graphical modeling (PGM) prompt augmentation — most concentrated on Coordination (+12.2%) and Rationality.

**MultiAgentBench** (Zhang et al., ACL 2025) extends this with MARBLE, a framework supporting star / chain / tree / graph communication topologies across six interactive scenarios (collaborative coding, gaming, etc.). Its main contribution is the *milestone-based KPI*: instead of pass/fail at the end, milestones are pre-registered checkpoints with attributed individual contributions. It separately reports a Communication Score (C_score, 0-5 LLM-judge rubric) and a Planning Score (P_score, same scale), averaged into an overall Coordination Score. The benchmark observes "aha-moments" where cognitive-planning prompts lift milestone achievement by 3% — small in absolute terms but the kind of process gain outcome metrics suppress.

**Silo-Bench** (2026) is the most pointed coordination critique of the year: 30 algorithmic tasks across three communication-complexity levels, 1,620 experiments across 54 configurations. It documents a *Communication-Reasoning Gap*: agents form sensible topologies and exchange messages actively but fail to *integrate* distributed state. The Partial Correctness Score (PCS) vs. Success Rate (SR) gap quantifies it — at N≥50 on Level-III tasks, SR is 0% while PCS stays at 8-16%. On Level-I tasks averaged across scale, DeepSeek-V3.1 hits PCS 88% but SR 62% — a 26-point gap proving agents collectively *hold* the information but cannot synthesize it.

**GEMMAS** (EMNLP-Industry 2025) models inter-agent interactions as a directed acyclic graph and contributes two process-level metrics: **Information Diversity Score (IDS)** (semantic variation in messages) and **Unnecessary Path Ratio (UPR)** (redundant reasoning paths). On GSM8K with Qwen2.5-7B, Vanilla-AD and G-Designer differ by only 2.1% accuracy but 12.8% IDS and 80% UPR — a 5× redundancy gap with identical outputs. **CalBench** (multi-agent calendar scheduling against CP-SAT oracle solutions) makes the same point empirically: raw message count is a weak proxy for coordination quality — Claude Sonnet 4.6 sends the most messages without achieving the lowest excess cost; what matters is whether messages carry useful private state. **alem** (2026, JAX/Craftax-based) zero-shot tests 13 LLMs in open-ended long-horizon coordination, finding LLMs average ~6% normalized return and that ablating *communication* causes the largest drop in coordination performance — confirming communication, not memory or reasoning, is the dominant coordination lever.

## 4. Attribution accuracy

Attribution — *which agent at which step caused the failure* — is the youngest of the four axes and the hardest. **Who&When** (Zhang et al., ICML 2025) introduced the formal task with 127 MAS failure logs annotated with responsible-agent and decisive-step labels. The headline result: best automated method 53.5% agent-level accuracy, 14.2% step-level. Even o1 and DeepSeek-R1 are below practical-use thresholds.

**MAST-Data** (1,642 annotated traces, 7 frameworks, 8 benchmarks, 3 model families) categorizes failures into 14 modes across three buckets: specification issues, inter-agent misalignment, verification. The LLM-as-Judge pipeline achieves human-level inter-annotator agreement (κ=0.88). Followup work has been rapid:

- **ECHO** (2025) — hierarchical contextual analysis + confidence-weighted consensus voting, +16.1% agent-level accuracy over Who&When baselines.
- **TraceElephant** (Apr 2026) — argues full execution traces (inputs + context, not just outputs) lift step-level accuracy 76% relative; benchmark uses reproducible environments.
- **MP-Bench** (Adobe Research, 2026) — *multi-perspective* attribution: rejects single-ground-truth labels, scores nDCG@K against multiple expert-annotator perspectives. 289 logs × 3 expert annotators each. Finding: under high-temp sampling (τ=1, N=3), Claude-Sonnet-4.5 reliably surfaces multiple plausible failure points.
- **IBC framework** (ScienceDirect, Jun 2026) — Theory-of-Mind-based intention-vs-behavior consistency checking; reframes attribution from "what happened" pattern recognition to "why it happened" causal verification.

Practical takeaway: agent-level attribution is approaching reliable, step-level is not, and architecture-aware attribution methods are needed because step-level sensitivity to missing context varies dramatically by MAS topology.

## 5. Cost-per-task

Cost-per-task is undergoing rapid conceptual sharpening. The Stanford Digital Economy Lab study (Bai et al., 2026) found agentic coding tasks consume 1000× more tokens than chat, input tokens dominate, runs on the same task vary 30× in total tokens, and *higher token usage does not translate to higher accuracy* — accuracy often peaks at intermediate cost and saturates higher. On the same SWE-bench Verified tasks Kimi-K2 and Claude-Sonnet-4.5 consume 1.5M+ more tokens than GPT-5.

**SWE-Effi** introduces a family of AUC-based efficiency metrics that subsume cost-per-task:

- **EuTB** (Effectiveness under Token Budget) — AUC of resolve-rate vs tokens, capped at 2M tokens
- **EuCB** (Effectiveness under Cost Budget) — capped at $1/issue
- **EuCTB** / **EuITB** — CPU-time / inference-time variants

It documents the *expensive failure* phenomenon: SWE-Agent + Qwen3-32B hits EuTB 21.8%, but paired with GPT-4o-mini collapses to 5.1% because unresolved attempts consume 4× more resources than successful ones. The "token snowball" — cost-per-failure exceeds cost-per-success — is invisible to resolve-rate metrics but dominates real-world economics. **Cost-of-Pass** (Erol et al., 2025) is the cleanest economic framing: expected monetary cost to *generate one correct solution*, with a frontier-cost-of-pass benchmarked against expert human cost. Their finding: lightweight models are cost-frontier for basic quantitative tasks, large models for knowledge-intensive, reasoning models for complex quantitative; frontier cost has halved every few months on complex quant. The **CPCT** formulation — `CPCT = (C_compute + C_tools) / P_success + (P_fail × C_human)` — operationalizes this for deployment: an Opus 4 at $0.50/run with 95% success is 3.75× cheaper per outcome than Nano at $0.005/run with 50% success once $6 of human remediation is factored in.

For MAS specifically, **CostBench** (Nov 2025) tests multi-turn cost-optimal *planning and replanning* under tool failures and cost changes — GPT-5 below 75% exact match on hardest static tasks, dropping ~40% under dynamic conditions. **TPS-Bench** measures tool planning *and scheduling*: GLM-4.5 hits 64.72% completion at 217.8s / 14k tokens via sequential execution; GPT-4o trades to 45.08% at 76.84s / 9k tokens via parallel scheduling — a Pareto choice MAS designers now make explicitly.

## 6. Synthesis

The 2024-2026 trajectory is unambiguous: **outcome accuracy alone is not a sufficient evaluation signal for MAS**. The mature evaluation stack now combines (i) task completion on real-world unambiguously-verifiable suites (GAIA / Gaia2 / AgentBench / ALFWorld); (ii) coordination-quality process metrics (MAgIC's seven, MultiAgentBench's milestone KPIs + C/P scores, GEMMAS's IDS/UPR, Silo-Bench's PCS-vs-SR gap, alem's coordination-vs-base reward decomposition); (iii) attribution accuracy on annotated failure traces (Who&When, MAST-Data, MP-Bench, TraceElephant); and (iv) cost-per-task framings that go beyond cost-per-token (CPCT, SWE-Effi's EuTB/EuCB, Cost-of-Pass). For deployable local-agent work in particular, the dominant near-term failure modes — step repetition, conversation reset, premature termination, reasoning-action mismatch — are MAST-class issues that no single accuracy metric will surface, and the Silo-Bench finding that *coordination overhead eventually eliminates parallelization gains entirely* is the most important sobering signal in the literature. Designing a MAS evaluation harness in 2026 means picking from each of these four axes, not just leaderboarding pass@1.
