---
doc_id: agentic-evaluation-survey-2026-06-17-cost-pareto
title: 'Cost-Aware Agent Evaluation: From Accuracy Theater to Pareto Discipline (2024-2026)'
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

# Cost-Aware Agent Evaluation: From Accuracy Theater to Pareto Discipline (2024-2026)

## The problem in one sentence

Through 2023, agent leaderboards rewarded any system that nudged accuracy up by a percentage point, regardless of whether that point cost a penny or a hundred dollars in inference; the 2024-2026 period is the field's correction, anchored by Princeton's HAL/SAgE work and a growing consensus that cost belongs on the same axis as capability.

## The 100×-cost-for-1%-accuracy pathology

The empirical observation that triggered the methodological shift comes from Kapoor, Stroebl, Siegel, Nadgir, and Narayanan's "AI Agents That Matter" (NeurIPS 2024). Looking at HumanEval and other agent benchmarks, the authors showed Pareto frontiers in which the most accurate agents — typically multi-stage scaffolds running GPT-4 with elaborate retry/critic/verify loops — paid roughly **two orders of magnitude more in inference cost than simpler baselines for a single-digit accuracy gain**. The frontier was extraordinarily flat at the top: a well-prompted single-call GPT-4 agent was within ~1 point of the SOTA scaffold while costing ~1/50th to ~1/100th as much. The paper coined the framing that the community now uses: **accuracy-only leaderboards systematically privilege complexity that does not survive contact with deployment economics**.

A second contribution of that paper was diagnosing *why* the field had drifted. Three failure modes recurred:
1. **Held-out cost.** Most agent papers reported accuracy but not dollar or token cost; readers had no way to see the 100× gap.
2. **Overfitting to small eval sets.** HumanEval has 164 problems; sub-1% differences are within noise, but were reported as wins.
3. **Conflated research vs. deployment metrics.** A research benchmark optimizes capability ceilings; a deployment benchmark must trade capability against budget.

The remediation proposed — and now adopted — is that every agent benchmark should report a **cost-accuracy Pareto frontier**, not a single accuracy number.

## HAL: the Holistic Agent Leaderboard

HAL (Holistic Agent Leaderboard), launched by the Princeton team in late 2024 and substantially expanded through 2025-2026, is the operational answer. HAL's design choices encode the Pareto discipline:

- **Every submission reports (accuracy, cost) tuples**, with cost computed from logged token counts × current provider pricing, plus tool-call and sandbox costs where measurable.
- **The leaderboard surface is a Pareto frontier plot**, not a single ranked column. Agents dominated on both axes are shown as such; agents on the frontier are highlighted regardless of where they sit on it. A cheap agent at 40% accuracy is a legitimate frontier point if no cheaper agent reaches 40%.
- **Multiple benchmarks are aggregated** (SWE-bench Verified, GAIA, AppWorld, USACO, CORE-Bench, others) so that frontier shape can be compared across task families. The empirical finding that travels with HAL is that frontier *shapes differ by task*: SWE-bench has a steep frontier (more cost genuinely buys more capability up to a point); GAIA and AppWorld have flatter ones (the 100× pathology is most acute there).
- **Reproducibility infrastructure** — Docker images, fixed model versions, logged traces — is treated as a publication requirement, not a nice-to-have. This is partly to stop "we couldn't reproduce" hand-waves and partly so that cost figures remain auditable when provider prices change.

By mid-2026, HAL has effectively replaced the per-benchmark leaderboards as the place serious agent work gets compared.

## SAgE: scoring agents on the efficient frontier

SAgE (Scoring Agents on the Efficient frontier) is the scalar-but-honest companion to HAL's frontier visualization. The motivating problem: people still want a single number to rank agents, and refusing to provide one means the community invents worse ones. SAgE constructs a Pareto-aware score by measuring how far each agent sits from the empirical efficient frontier, with an explicit cost-aversion parameter the user sets to reflect their deployment budget.

Operationally:
- The empirical frontier is fit across all submitted agents on a benchmark.
- For each agent, SAgE computes a distance-to-frontier under a chosen iso-utility curve (the cost-aversion knob picks the slope).
- Agents *on* the frontier all get top scores at the cost levels where they're optimal; agents off the frontier are penalized proportionally to how dominated they are.

The crucial property: **SAgE makes "I'm willing to spend $X per task" a first-class input to ranking**. A team building a coding assistant with a $0.10/task budget and a team building a one-shot research agent with a $50/task budget get different rankings from the same data, which is the correct behavior. This is the methodological move that finally separates research-frontier evaluation ("what is achievable at any cost?") from deployment-relevant evaluation ("what is achievable at my cost?").

## Cost-per-pass and pass^k under cost constraints

Below the leaderboard layer, the per-task metric debate also shifted. Three formulations now coexist:

- **Cost-per-pass.** Total inference cost across all attempts divided by number of passes. Cleanly comparable across agents, but rewards agents that pass cheaply on easy items and silently fail on hard ones.
- **Pass@k at fixed cost budget.** Hold the per-task cost cap constant; vary k implicitly. Strong for deployment realism but harder to standardize.
- **pass^k (consistency over k attempts).** Stroebl et al.'s "Trading Inference-Time Compute for Adversarial Robustness" (2025) and adjacent work argued that for agents deployed in real workflows, *consistency* — the probability that all k attempts on the same task pass — matters more than pass@k. A 60% pass@1 agent that flakes randomly is a worse production system than a 55% pass@1 agent that is consistent on its 55%. pass^k under a cost budget is increasingly reported alongside cost-per-pass; the lab's own ADR-004 (N≥8 seeds, pass^k with bootstrap CIs) tracks this.

The combination — **cost-per-pass on the x-axis, pass^k on the y-axis, bootstrap CIs on both** — is now what a Pareto frontier plot for a serious agent benchmark looks like.

## Inference-time scaling and the cost-accuracy frontier

A parallel literature on inference-time compute (Snell et al. 2024 on test-time compute scaling laws; OpenAI's o1/o3 reasoning models; DeepSeek-R1) sharpened the cost question further. These models *intentionally* trade more inference cost for better accuracy via long chain-of-thought, search, and verification. They are, in effect, agents whose internal cost-accuracy frontier is the product. This made the cost-aware evaluation question existential rather than nice-to-have: without a cost axis, you cannot meaningfully compare a reasoning model running at $20/task against a base model with external scaffolding running at $0.50/task. By 2025-2026, papers introducing reasoning agents are expected to report frontier plots; reviewers reject submissions that don't.

A specific finding from this literature that matters for benchmark design: **the cost-accuracy curve for a single model family under varying inference compute is usually monotonic but steeply diminishing**, with knees that differ per task. SWE-bench Verified's curve has its knee much higher (in dollars) than GAIA's. This means a one-size-fits-all "deployment budget" assumption is wrong; budgets must be set per task family.

## What changed in benchmark construction

The Pareto turn also reshaped benchmark design itself in this period:

- **SWE-bench Verified** (2024) re-curated SWE-bench to remove ambiguous/contaminated tasks, partly so cost-accuracy frontiers fit on the cleaned subset would be trustworthy. The original SWE-bench's noise made small accuracy differences meaningless and small cost differences invisible.
- **GAIA** (Mialon et al.) was designed from the start to make capability the bottleneck, with the implicit assumption that any working agent would be expensive; in practice it became the canonical "flat frontier at the top" benchmark and is reported with cost in HAL.
- **AppWorld** (Trivedi et al., 2024) and **CORE-Bench** (Siegel et al., 2024) were both built with cost reporting as a first-class output: their evaluation harnesses log token counts and tool calls per task by construction.
- **τ-bench** (Sierra, 2024) for customer-service agents reports per-conversation cost alongside task success, and has become a small but influential template for deployment-grade benchmarks where cost variance per session is large.

The common pattern: new benchmarks in 2024-2026 ship with a cost-logging harness, and existing benchmarks were retrofitted with one through HAL.

## Cost-Pareto-aware agent design

The evaluation shift has begun to feed back into agent architecture. Three design patterns visibly correlate with frontier-pushing agents in HAL:

1. **Routing / cascades.** Cheap model first, expensive model only when cheap fails or is uncertain (FrugalGPT-style cascades, generalized to agents). Pushes the frontier left at most accuracy levels.
2. **Verifier-gated retries with cost budgets.** Retry only when a cheap verifier flags a problem, with a hard cost cap per task. Replaces the older "retry N times unconditionally" scaffolds that drove the 100× pathology.
3. **Tool-use minimization.** Each tool call has marginal cost (latency + tokens for results); agents that decompose tasks into fewer, higher-information tool calls dominate ones that flail.

None of these is novel as a technique; what's new is that the evaluation regime *rewards* them rather than treating them as engineering trivia. That's the substantive contribution of the Pareto turn — it aligns the incentive gradient of leaderboard-chasing with the gradient of deployment value.

## Open problems and what to watch in 2026

- **Provider price volatility.** Cost numbers age fast. HAL's mitigation is to log token counts and recompute on demand, but cross-paper comparisons remain fragile when papers report dollar figures from different months. Token-cost reporting is the emerging standard; dollar figures are presentation only.
- **Hidden costs.** Sandbox CPU time, tool-side API charges, human-in-the-loop time for ambiguous tasks — none of these are token costs, all of them matter in deployment, few benchmarks log them.
- **Cost-of-failure vs. cost-of-success.** A failed agent run can be cheaper *or* more expensive than a successful one depending on whether failure was early refusal or deep loop. Per-outcome cost reporting is starting to appear (HAL 2026 schema additions) and will likely become standard.
- **Multi-turn deployment cost.** Single-task cost is what benchmarks measure; deployment cost is conversation-level or session-level. τ-bench is one of the few benchmarks where this distinction is visible; generalizing it is open work.
- **Pareto-aware judges.** LLM-judges themselves cost money; their use inflates total eval cost in ways often not reported. Cheap-judge / strong-judge cascades for evaluation (analogous to the agent cascades above) are an active 2026 thread.

## Bottom line for lab work

For deployable-agent work the 2024-2026 consensus is:

1. **Report (accuracy, cost) pairs always.** Single-number accuracy is no longer a complete result.
2. **Plot a Pareto frontier whenever there are >1 agent configurations to compare.** SAgE-style scalar scores are acceptable for ranking only when the cost-aversion parameter is stated.
3. **Use pass^k with bootstrap CIs** for any claim about reliability; cost-per-pass for any claim about economics.
4. **Treat HAL as the comparison surface** for any agent benchmark it covers; if a benchmark isn't in HAL, log token counts in a HAL-compatible schema so it can be added.
5. **Design agents to push the frontier, not the ceiling.** Cascades, verifier-gated retries, and tool-call minimization are the patterns that dominate.

The Princeton group's framing — "agents that matter are agents on the Pareto frontier at deployment-relevant cost" — is the right north star for any lab whose unit of success is a deployable local agent rather than a benchmark peak.
