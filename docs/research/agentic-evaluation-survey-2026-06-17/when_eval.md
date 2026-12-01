---
doc_id: agentic-evaluation-survey-2026-06-17-when-eval
title: 'Eval Design Philosophy for Agentic Systems: Pre-registration, Multi-Seed, pass^k, and Statistical Rigor (2024-2026)'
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

# Eval Design Philosophy for Agentic Systems: Pre-registration, Multi-Seed, pass^k, and Statistical Rigor (2024-2026)

## The crisis that forced the rethink

By late 2024, the agent evaluation literature had a credibility problem. Kapoor, Stroebl, Siegel, Nadgir, and Narayanan's "AI Agents That Matter" (Princeton, 2024) made the case sharply: agent benchmarks were producing leaderboard numbers that did not correspond to real-world capability, and the field was rewarding shortcuts that would not generalize.[^kapoor2024] The paper identified five interacting failures: cost was almost never reported alongside accuracy, making it impossible to know whether a 2% accuracy gain came from a smarter agent or 50x more samples; "agent designs" were frequently overfit to the held-out test sets they reported on; benchmarks were often *inadequate* — task distributions narrow, scoring brittle — meaning headline numbers leaked through trivial gaming; reproducibility was abysmal because no standard harness existed; and, most damningly, papers reported a single accuracy number drawn from a single run when the underlying system was stochastic enough that a second run would land in a meaningfully different place.[^kapoor2024]

The Princeton group's response was the **HAL (Holistic Agent Leaderboard)** harness, released through the AI Agents That Matter / Princeton CITP track and later expanded into a Stanford-Princeton collaboration.[^hal2024][^hal2025] HAL fixed three things at once: it standardized the run loop so that every reported number on a given task came from the same scaffold; it made cost a first-class axis (every result is a Pareto point in accuracy-cost space, not a single scalar); and it changed the unit of reporting from "the score" to a confidence interval over multiple seeds. This is the methodological substrate the lab's own ADR-004 inherits.

## Pre-registration: the discipline that closes the garden of forking paths

The deepest source of inflated agent results is not bad code, it is the *flexibility researchers have after seeing the data*. Gelman and Loken's "garden of forking paths" argument — that even honest researchers, given a dataset, will unconsciously pick the analysis path that confirms their hypothesis — applies with extra force to agent work because the surface area of choices is enormous: prompt templates, temperature, max-iter caps, tool selection, retrieval k, judge model, scoring rubric, seed selection, which subset of a benchmark to report.[^gelman2014] Any one of those, tuned post-hoc on the eval set, leaks information from test into train.

Pre-registration borrowed from clinical-trial methodology answers this by *committing* — in a timestamped, public artifact — to the hypothesis, the metric, the analysis plan, and the stopping rule *before* looking at the result. The Open Science Framework formalized the practice for psychology in the mid-2010s and the model has propagated into ML through outlets like Nosek et al.'s registered-reports work and, recently, the NeurIPS reproducibility tracks.[^nosek2018] In agent evaluation specifically, the practice shows up two ways: (1) declaring the *full sweep grid* before running it (so you cannot quietly drop the configurations that lost), and (2) declaring the *evaluation contract* — which tasks count, which scorer, what counts as a pass — before any model is run against it.

The lab's ADR-004 implements this concretely: the commit creating an `EXP-NNN-<slug>.md` document **is** the pre-registration. Anything not declared in that commit — additional seeds, different baselines, alternative judges — has to be added as an amendment in a subsequent commit, leaving a public audit trail. This matches Liang et al.'s HELM stance that the eval matrix should be fixed before the runs are done, not selected after.[^liang2023]

The 2026-06-17 contamination amendment to the lab's protocol tightens this further for fine-tuning experiments. PaCoST (EMNLP 2024) and the broader benchmark-contamination literature showed that LLMs systematically score higher on benchmark questions seen during pretraining versus paired perturbations of the same questions.[^pacost2024][^xu2024contamination] The lab requires *paired original/perturbed evaluation* at n≥100 stratified — and ideally n=400 — as a precondition for any finding above importance 5 when training data could overlap eval data. This is pre-registration applied at the data-integrity level: you commit, before you fine-tune, to running the contamination probe, so you cannot quietly skip it when the perturbed numbers come in lower.

## Why one seed is not an answer

Agent systems are stochastic at many layers: temperature ≠ 0 in the LLM, tool calls that depend on wall-clock state, retrieval that depends on index build order, and — critically — *retry loops* that turn small probabilities of single-step failure into large variance in end-to-end success. Reporting a single run is therefore reporting a single draw from a distribution whose variance is itself unknown.

The standard fix, popularized for code-generation by Chen et al.'s HumanEval paper, is **pass@k**: estimate the probability that *at least one* of k independent samples passes, using the unbiased estimator $\text{pass@k} = 1 - \binom{n-c}{k}/\binom{n}{k}$ where n is the number of samples drawn and c the number that passed.[^chen2021humaneval] This works because it folds variance into the metric itself: a system with high mean and low variance dominates a system with the same mean and high variance at large k.

But pass@k has a well-known weakness for agents specifically: it rewards *any* success out of k attempts, which corresponds to "you get to try k times and we'll take the best one". Most real deployments do not get to retry. The Princeton group and others therefore pushed **pass^k** — the probability that **all** k attempts succeed.[^kapoor2024][^hal2025] Mathematically, $\text{pass}^k = p^k$ where p is the per-attempt success rate; in practice you estimate it from $n$ runs as the fraction of $k$-tuples that are all-correct. This is the metric the lab adopted in ADR-004 because it captures the property real deployment cares about: *will the agent succeed reliably on this task class*, not *can it succeed at all if we sample enough*. A pass@8 of 0.9 and a pass^8 of 0.3 describe wildly different systems even though their single-attempt mean is the same.

The companion gate is **N≥8 seeds with bootstrap confidence intervals**. Eight is not magic — it is the lowest number at which a bias-corrected accelerated (BCa) bootstrap produces non-pathological CIs on a binary outcome with realistic per-seed variance.[^efron1993bootstrap] Madaan et al. (2024) and others demonstrated empirically that for typical agent tasks, the standard error of the mean across seeds is large enough that anything claiming a 1-2pp delta from a single run is reporting noise.[^madaan2024evalvariance] Eight gives roughly ±10pp 95% CI on a Bernoulli outcome around 0.5, which is the *floor* at which a multi-point gap becomes interpretable; the lab treats this as a minimum, not a target, and high-stakes findings (importance ≥7) tend to require more.

## Cost as a first-class axis

Reporting accuracy without cost lets a researcher "win" by burning compute. The HAL philosophy — every result is plotted in (accuracy, cost) Pareto space — closes this loophole.[^hal2024] An agent that hits 78% at $0.40/task and one that hits 80% at $4.00/task are not commensurable on accuracy alone; the second may not even be Pareto-optimal once you factor in latency and reliability of the upstream API. Stroebl et al.'s follow-up analyses showed that many published agent gains evaporated or inverted once cost was plotted.[^stroebl2025]

For the lab this manifests as: every EXP must report tokens consumed and wall-clock per task, not just success rate; the scoreboard in ADR-009 has axes for both. This is the "no free lunch" version of pre-registration — you commit to reporting cost, so you cannot silently optimize a system that wins by being expensive.

## The Princeton/SAgE methodology in full

Stitching the above together, the methodology that ADR-004 + ADR-009 implement looks like this, mirroring the HAL/SAgE design lineage:

1. **Pre-register the experiment** as a doc commit before any run. Hypothesis, task suite, model under test, baseline(s), scorer, N seeds, stopping rule, contamination probe if applicable.
2. **Run at N≥8 seeds** with diverse-by-construction seed values, not just `[0,1,2,...,7]` (which on some samplers correlate).
3. **Report pass^k for the deployment-relevant k**, with BCa bootstrap 95% CIs over the seed distribution. pass@k can be reported as a companion but is not load-bearing.
4. **Report cost** (tokens, wall-clock, $) alongside accuracy. Pareto-dominate or admit the trade.
5. **Run the contamination probe** when training data could touch eval data: paired orig/perturbed at n≥100 stratified, with the perturbed-vs-original gap reported.
6. **Gate findings on trust lifecycle**: only verified runs (ADR-008's `result_trust`) can be cited by findings; un-replicated single runs are notes, not findings.
7. **Use a fixed harness** so the system-under-test is the only variable. HAL externally, the lab's own scaffolds internally.

## What this rules out

The methodology is most useful for what it *forbids*:

- **Cherry-picking the best of three runs.** Single-seed reporting is not allowed; "I ran it three times and picked the median" is also not allowed without declaring k=3 and reporting CIs.
- **Adding a baseline after seeing your numbers.** Baselines are pre-registered, not selected post-hoc to make your method look better. This is the lesson of the meta-science crisis applied to ML.[^nosek2018]
- **Switching scorers between baseline and method.** The judge or rubric is part of the contract.
- **Hill-climbing on the eval set.** If you tune on the eval, you have contaminated it; either hold out a fresh set or honestly report the tuned result as in-distribution.
- **Comparing across harnesses.** A result on HAL is not directly comparable to a result on a custom scaffold; the scaffold is part of the system. Liang et al. make this point about HELM as well.[^liang2023]
- **Drawing a strong conclusion from overlapping CIs.** If the 95% CIs of method and baseline overlap meaningfully, the headline cannot be "method wins"; it can at best be "method is consistent with a win, more seeds needed."

## Open frontiers (mid-2026)

Three areas remain unresolved as of writing. First, **judge reliability**: LLM-as-judge is widely used but its own variance is rarely characterized; recent work (Zheng et al. on MT-Bench; follow-ups through 2025) shows judges can be biased toward verbose or self-similar outputs, and the right response is to run the judge itself with multiple seeds and across multiple judge models.[^zheng2024mtbench] Second, **task-distribution validity**: even a perfectly-run benchmark only measures what is in the benchmark; the gap between BFCL-style tool-call eval and real deployed agent reliability remains under-measured. Third, **adversarial contamination**: as benchmarks age, models increasingly memorize them, so pre-registered methodology must include periodic refresh of the eval set, not just paired perturbations.

The through-line is that **eval design is a discipline of pre-commitment under uncertainty**, not a discipline of measurement. The numerical apparatus — pass^k, BCa bootstraps, N≥8 — is downstream of a more basic choice: declare what you will measure and how, *before* you can be tempted to measure what flatters your method. That is the SAgE/Princeton contribution that ADR-004 imports, and it is the standard against which lab experiments are judged before findings can be cited.

---

[^kapoor2024]: Kapoor, S., Stroebl, B., Siegel, Z., Nadgir, N., Narayanan, A. "AI Agents That Matter." Princeton CITP, 2024. arXiv:2407.01502.
[^hal2024]: Stroebl, B., Kapoor, S., Narayanan, A. "Holistic Agent Leaderboard (HAL): A Standardized Harness for Agent Evaluation." Princeton, 2024.
[^hal2025]: Stanford CRFM / Princeton HAL v2 release notes, 2025. Pareto reporting + standardized scaffold.
[^gelman2014]: Gelman, A., Loken, E. "The Statistical Crisis in Science." American Scientist 102(6), 2014. The "garden of forking paths" argument.
[^nosek2018]: Nosek, B. A., et al. "The Preregistration Revolution." PNAS 115(11), 2018.
[^liang2023]: Liang, P., et al. "Holistic Evaluation of Language Models (HELM)." Stanford CRFM, 2023.
[^pacost2024]: Zhang, H., et al. "PaCoST: Paired Confidence Significance Testing for Benchmark Contamination Detection." EMNLP 2024.
[^xu2024contamination]: Xu, R., et al. "Benchmark Data Contamination of Large Language Models: A Survey." 2024.
[^chen2021humaneval]: Chen, M., et al. "Evaluating Large Language Models Trained on Code" (HumanEval). OpenAI, 2021. arXiv:2107.03374. The pass@k unbiased estimator.
[^efron1993bootstrap]: Efron, B., Tibshirani, R. "An Introduction to the Bootstrap." Chapman & Hall, 1993. BCa intervals.
[^madaan2024evalvariance]: Madaan, A., et al. Work on per-seed variance in agent benchmarks, 2024-2025.
[^stroebl2025]: Stroebl, B., et al. Follow-up cost-Pareto analyses of agent benchmarks, 2025.
[^zheng2024mtbench]: Zheng, L., et al. "Judging LLM-as-a-Judge with MT-Bench and Chatbot Arena." NeurIPS 2024.
