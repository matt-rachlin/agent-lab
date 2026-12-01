---
doc_id: agentic-evaluation-survey-2026-06-17-sota-2026-eval
title: 'sota_2026_eval'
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

# sota_2026_eval

I have enough material to synthesize a comprehensive research report.

---

# SOTA in Agent Evaluation Methodology — Mid-2026

The 18 months between late 2024 and mid-2026 reshaped agent evaluation more than the previous five years combined. Three forces drove it: (1) the saturation of nearly every pre-2024 benchmark, (2) METR's documentation of a 4.3-month capability doubling time, and (3) recognition that single-number leaderboards systematically mislead deployment decisions. The result is a methodology stack organized around four axes — task design, statistical rigor, cost/compute accounting, and contamination defense — anchored by a handful of benchmarks that the field treats as load-bearing.

## The benchmarks that matter

**ARC-AGI-2** (Chollet et al., released late 2024; matured through 2025-2026) became the canonical test that the 2024-era "reasoning model" gains were partially an artifact of brute-force search. Systems scoring 93%+ on ARC-AGI-1 dropped to single digits on ARC-AGI-2 at launch. The construction methodology is the influential part: 400 public training, 80-100 public eval, 120 semi-private, 120 private tasks; each task is retained only if multiple naive human participants solve it in ≤2 trials, with subset means calibrated to differ by ≤0.01. Human baseline ≈75%. The frontier has moved fast — Claude Opus 4 (May 2025) sat at 8.6%, Claude Opus 4.6 (Feb 2026) at 68.8%, GPT-5.2 Pro (Dec 2025) at 54.2% at $15.72/task. The Kaggle 2025 winner (NVARC) hit 24% with a fine-tuned 4B parameter model at $0.20/task — establishing the cost-efficiency frontier as a separate axis from raw accuracy. **ARC-AGI-3** (March 2026) pushed further into agentic territory: interactive, turn-based environments where agents must explore, infer goals, build internal world models, and plan — no explicit instructions. Humans solve 100%; the best frontier system (Gemini 3.1 Pro) sits at 0.37%. Scoring is efficiency-based, comparing agent action counts to human baselines, which makes ARC-AGI-3 the cleanest current measure of sample-efficient exploration.

**FrontierMath** (Epoch AI, announced Nov 2024) became the math reasoning load-bearer. 338 original expert-written problems (after the June 2026 v2 cleanup, which corrected errors in 42% of problems — a methodology lesson in itself). Four tiers; Tiers 1-3 contain 300 problems, Tier 4 contains 50 exceptionally hard ones. As of June 2026, frontier publicly-available models (GPT-5.2, Claude Opus 4.6) sit above 40% on Tiers 1-3 and above 30% on Tier 4. Claude Fable 5 (the current frontier-of-frontiers model) hits 87% / 88%. The methodology innovation: hold-out enforcement via Epoch's private evaluation infrastructure, plus the v2 correction event — which set a precedent that benchmark maintainers must publish error rates and re-grade affected results, not silently patch.

**SciCode** (Tian et al., HuggingFace Datasets Feb 2025) — 65 main problems decomposed into 338 subproblems across 16 subfields in 6 natural science domains. Crucially, even with tool-calling scaffolds (Python REPL, Wikipedia search), best performance in 2025 was ~9.2% (o4-mini and o3 Medium); Claude Opus 4.1 hit 7.7%. SciCode established that agent scaffold choice can swap top-1 rankings between models — a finding that fed directly into HAL's design.

**HCAST** (METR, March 2025) — 189 tasks across ML engineering, cybersecurity, software engineering, and general reasoning, with 563 human baselines (>1500 hours of expert labor) under identical conditions to AI agents. Tasks span 1 minute to 8+ hours of human time. Current agents succeed 70-80% on <1-hour tasks, <20% on >4-hour tasks. HCAST is methodologically pivotal because it grounds the "task-completion time horizon" metric — the human-time duration at which an agent succeeds with given reliability. METR's Time Horizon 1.1 report (Jan 2026) used HCAST plus seven other benchmarks to establish a post-2023 doubling time of 130.8 days (4.3 months) — 20% faster than the 7-month doubling time observed 2019-2024.

**HCAST is what people mean when they say "ARC-Bench" colloquially in 2026** — there is no separate benchmark by that name; the term is sometimes loosely applied to either HCAST or to METR's broader autonomy task suite, and sometimes to the agent reasoning benchmarks compiled in survey work (MarkTechPost's "Top 7 Benchmarks That Actually Matter for Agentic Reasoning"). When the lab's pre-registration template asks about ARC-Bench, it's almost certainly HCAST.

## The infrastructure layer: HAL and AstaBench

The two papers that reframed how evaluations *run* in 2026:

**Holistic Agent Leaderboard (HAL)** (Princeton PLI, arXiv 2510.11977) provides the standardized evaluation harness orchestrating parallel evaluation across hundreds of Azure VMs — reducing eval time from weeks to hours, with automated VM provisioning/teardown. The published HAL run executed 21,730 rollouts across 9 LLMs × 9 agent scaffolds × 9 benchmarks (SWE-bench Verified, CoreBench Hard, USACO, SciCode, ScienceAgentBench, Online Mind2Web, GAIA, AssistantBench, TAU-bench Airline). The headline contribution is three-dimensional analysis (model × scaffold × benchmark) showing that scaffold choice routinely reorders model rankings — meaning any single-axis leaderboard is misleading. HAL also defaults to Pareto frontiers of accuracy vs cost rather than 1-D leaderboards.

**AstaBench** (Allen AI, ICLR 2026, arXiv 2510.21652) is the science-research-specific counterpart: 2,400+ problems spanning the scientific discovery process across multiple domains, with production-grade search tools provided as part of the harness so tool quality is no longer a confounder. Evaluation of 57 agents across 22 agent classes. AstaBench's `agent-eval` Python package introduced **time-invariant cost reporting** (so that price-per-token drops don't retroactively re-rank old runs), traceable logs and source code, and explicit accounting for submissions with less controlled measurement. The "rigorous benchmarking" framing — cost as a first-class axis, environment reproducibility as a precondition for comparison — is now widely echoed.

## Statistical methodology: pass^k, bootstrap CIs, trajectory grading

By mid-2026, four practices are table stakes for any serious agent eval:

1. **pass^k over pass@k for trust-critical settings.** pass@k (at least one of k attempts succeeds) systematically overstates consistency; pass^k (all k attempts succeed) is what matters for customer-facing agents. The widely-cited illustration: a 70%-per-trial agent reads as ~97% on pass@3 but ~34% on pass^3. This split is now reported by default in HAL and AstaBench. The lab's ADR-004 (N≥8 seeds + pass^k with bootstrap CIs) is in line with current SOTA.

2. **Bootstrap CIs over point estimates.** Unbiased estimators for pass@k and pass^k are preferred over naive plug-in formulas. METR's time-horizon work and HAL both publish bootstrapped CIs as defaults.

3. **Trajectory-level scoring, not just final-answer.** The shift from "did it get the right answer" to "what path did it take" — tool-call validity, recovery from failed calls, wasted-step count — is universal in 2026 production eval pipelines. AstaBench and HAL both grade trajectories; ICLR 2026's "Hitchhiker's Guide to Agent Evaluation" blogpost canonized this as a survey expectation.

4. **Cost-controlled comparison.** A model that scores 5 points higher at 10× the cost is not strictly better. Pareto frontiers (accuracy × dollars-per-task, or accuracy × wall-clock) replace single-number rankings on both HAL and AstaBench. This is the most consequential cultural shift since 2024 — and matches the lab's "deployable on one 3080 Ti" framing directly.

## Contamination defense

PaCoST (Paired Confidence Significance Testing, EMNLP 2024) remains the most-cited contamination probe for open-weight models: rephrase each item into a same-meaning/same-difficulty counterpart, compare model confidence (via Yes-token probability) on original vs rephrased with a paired t-test, flag at p<0.05. The methodology limitation that drove follow-up work: PaCoST detects benchmark-level contamination only, requires probability access (so it doesn't work on black-box APIs), and is sensitive to n. The original paper used n≥50 per category; the lab's 2026-06-17 CLAUDE.md amendment correctly raises this to n≥100 stratified by category as a finding-grounding threshold, with n=400 as ideal — matching the consensus in the 2025 contamination survey (arXiv 2502.14425).

The defense stack widened in 2026: STAMP (watermarked rephrasings as membership proofs, ICLR 2026), LastingBench (defending benchmarks against knowledge leakage), and Data Contamination Quiz are now joining PaCoST as standard checks. The shift is from one-shot probes toward continuously-refreshed benchmark cohorts plus held-out shards — the FrontierMath/ARC-AGI semi-private+private split is the model.

## What this means for lab discipline

The lab's stated conventions — ADR-004 pre-registration (N≥8 seeds, pass^k, bootstrap CIs), ADR-008 result_trust gating, ADR-009 scoreboard for "deployable," and the new contamination-probe amendment — are well-aligned with mid-2026 SOTA. The two gaps worth noting: (1) cost-Pareto reporting alongside accuracy is not yet first-class in the lab's finding format, and the field has moved decisively there via HAL and AstaBench; (2) trajectory-level grading is conspicuously absent from the lab's eval defaults, while ICLR 2026 / HAL / AstaBench treat it as table stakes for any benchmark touching tool use. Both are worth ADRs.

## Sources

- [ARC Prize 2025 Results and Analysis](https://arcprize.org/blog/arc-prize-2025-results-analysis)
- [ARC-AGI-2 Leaderboard 2026 — AgentMarketCap](https://agentmarketcap.ai/blog/2026/04/06/arc-agi-2-leaderboard-2026-gemini-gpt5-claude-reasoning-benchmark)
- [ARC-AGI-3: A New Challenge for Frontier Agentic Intelligence (arXiv 2603.24621)](https://arxiv.org/abs/2603.24621)
- [FrontierMath — Epoch AI](https://epoch.ai/frontiermath/the-benchmark)
- [FrontierMath Tier 4 v2 — Epoch AI](https://epoch.ai/benchmarks/frontiermath-tier-4-v2)
- [SciCode benchmark (GitHub)](https://github.com/scicode-bench/SciCode)
- [HCAST: Human-Calibrated Autonomy Software Tasks (arXiv 2503.17354)](https://arxiv.org/abs/2503.17354)
- [METR Time Horizon 1.1](https://metr.org/blog/2026-1-29-time-horizon-1-1/)
- [METR Time Horizons — Epoch AI](https://epoch.ai/benchmarks/metr-time-horizons)
- [Holistic Agent Leaderboard (arXiv 2510.11977)](https://arxiv.org/abs/2510.11977)
- [HAL harness — Princeton PLI (GitHub)](https://github.com/princeton-pli/hal-harness)
- [AstaBench (arXiv 2510.21652)](https://arxiv.org/abs/2510.21652)
- [AstaBench — Allen AI](https://allenai.org/asta/bench)
- [A Hitchhiker's Guide to Agent Evaluation — ICLR Blogposts 2026](https://iclr-blogposts.github.io/2026/blog/2026/agent-evaluation/)
- [PaCoST (arXiv 2406.18326)](https://arxiv.org/abs/2406.18326)
- [A Survey on Data Contamination for LLMs (arXiv 2502.14425)](https://arxiv.org/pdf/2502.14425)
- [Top 7 Benchmarks That Actually Matter for Agentic Reasoning — MarkTechPost](https://www.marktechpost.com/2026/04/26/top-7-benchmarks-that-actually-matter-for-agentic-reasoning-in-large-language-models/)
- [Building an AI Agent Evaluation Pipeline: 2026 Methodology — Digital Applied](https://www.digitalapplied.com/blog/ai-agent-evaluation-pipeline-2026-testing-methodology)
