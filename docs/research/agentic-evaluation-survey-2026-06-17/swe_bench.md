---
doc_id: agentic-evaluation-survey-2026-06-17-swe-bench
title: 'The SWE-bench Family: Benchmarks, Leaderboards, and Contamination (2024-2026)'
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

# The SWE-bench Family: Benchmarks, Leaderboards, and Contamination (2024-2026)

## Overview

SWE-bench, introduced by Jimenez et al. (Princeton, 2023), evaluates language models' ability to resolve real-world GitHub issues by generating patches that pass hidden test suites. The original benchmark drew 2,294 issue-PR pairs from 12 popular Python repositories. By 2024-2026, SWE-bench had become the de facto standard for measuring "agentic" coding capability, spawning a family of derivative benchmarks designed to address its limitations: noisy ground truth, contamination risk, Python-only scope, and a static, increasingly-memorized dataset.

## SWE-bench Verified

**Origin and motivation.** Released August 13, 2024 by OpenAI in collaboration with the original SWE-bench authors, SWE-bench Verified is a human-validated subset of 500 problems drawn from the SWE-bench test split. The motivation was a finding from OpenAI's Preparedness team that the original benchmark had systematic issues: underspecified problem statements, hidden tests that were brittle or relied on environment-specific behavior, and FAIL_TO_PASS tests whose specifications were not derivable from the issue text alone. These problems caused models to be under-credited for correct solutions.

**Methodology.** 93 professional software developers annotated a random sample of SWE-bench instances along axes including problem-statement specificity, test-coverage appropriateness, and difficulty. Instances flagged as having underspecified problems or unfair tests were filtered out, yielding the 500-problem Verified subset. OpenAI released annotation data publicly.

**Leaderboard dynamics (2024-2026).** SWE-bench Verified became the headline number for frontier model launches. Approximate trajectory of top-line scores:

- August 2024 (launch): Anthropic's Claude 3.5 Sonnet led at roughly 33% with the SWE-agent scaffold; GPT-4o was around 23%.
- Late 2024: Claude 3.5 Sonnet (new) with custom scaffolds hit ~49%. Cognition's Devin was reported around 13-14% on a different evaluation slice.
- Q1 2025: Anthropic's Claude 3.7 Sonnet reached 62.3% (single attempt), 70.3% with custom scaffolding. OpenAI's o1 and o3-mini lagged on this benchmark relative to Claude.
- Mid-2025: Claude 4 (Opus / Sonnet) family pushed past 70% on standard scaffolds; reported numbers from agent frameworks (Augment, Cosine Genie, OpenHands) entered the high 70s.
- Late 2025 - early 2026: Top scaffold-plus-model combinations were reported above 80%. The benchmark was widely viewed as saturating.

**Notable scaffolds.** SWE-agent (Princeton), Agentless (UIUC), Moatless Tools, OpenHands (formerly OpenDevin), Aider, Cline. Scaffold choice typically swings scores by 10-20 points for the same underlying model, making "model" vs "model+scaffold" comparisons fraught.

## SWE-bench Live

**Origin.** SWE-bench Live (arXiv 2505.23419, "SWE-bench-Live: A Live Benchmark for Issue Resolving in Large Language Models") was introduced in May 2025 by researchers at Microsoft Research Asia and collaborators, explicitly to address contamination and staleness. The original SWE-bench draws from repositories whose source code, issue text, and PRs were almost certainly in the pretraining corpora of any frontier model trained after 2023.

**Methodology.** SWE-bench Live continuously collects newly-resolved GitHub issues from a curated set of active Python repositories, with a sliding cutoff so instances are recent enough that they postdate plausible model training cutoffs. The initial release contained around 1,319 instances across roughly 90+ repositories spanning 2024 issues, with monthly updates ("Lite" variants for tractability also exist). Containerized environments are auto-generated via a tool the authors call REPOLAUNCH.

**Why it matters.** On SWE-bench Verified, the gap between frontier and mid-tier models had narrowed by 2025; SWE-bench Live consistently showed larger gaps and lower absolute scores for the same models, suggesting that part of Verified performance was memorization or train-test overlap. Reported numbers in 2025: top models that scored 60-70% on Verified often dropped to 30-45% on Live.

**Limitations.** Continuous updates make leaderboards hard to compare across time. Repository selection bias persists (still Python, still GitHub).

## SWE-bench Pro

**Origin.** SWE-bench Pro was released by Scale AI in September 2025 as a "harder, contamination-resistant" successor. The motivation was that Verified had effectively been solved (~75-80% top scores) and that proprietary or commercial-grade software engineering tasks demand longer-horizon reasoning, multi-file edits, and unfamiliar codebases.

**Methodology.** Roughly 1,865 problems sourced from 41 actively maintained repositories spanning consumer apps, B2B services, and developer tools. Crucially, the benchmark uses a public set of around 731 problems (from 11 repos under copyleft licenses) and a held-out private set of around 858 problems (under commercial use agreements that prevent inclusion in training data). A held-out commercial subset of ~276 problems is also tracked separately. Problems average more lines changed and touch more files than Verified instances; each comes with a human-vetted requirements file augmenting the original issue text.

**Leaderboard (late 2025 - early 2026).** Top frontier models clustered in the 25-35% range on SWE-bench Pro at launch, dropping from 70%+ on Verified. GPT-5 was reported around 23-30%, Claude Opus 4 / 4.1 around 23-30%, depending on scaffold. The gap between public and held-out subsets was small (~1-3 points) for most models, providing weak evidence that contamination was not the dominant driver of Verified saturation — though Scale's authors note this is an upper bound on the contamination effect, not a refutation.

## RepoCoder

**Origin.** RepoCoder (Zhang et al., EMNLP 2023; arXiv 2303.12570) predates the SWE-bench wave but was repeatedly cited in 2024-2026 as a methodological ancestor. It's not strictly a "SWE-bench family" member — it evaluates repository-level **code completion** rather than issue resolution — but the RepoEval dataset it introduced is often grouped with SWE-bench-style work.

**Methodology.** RepoCoder is an iterative retrieval-generation framework: retrieve relevant snippets from the repository, generate a completion, then use the generation itself as a query for the next retrieval round. RepoEval consists of three sub-tasks (line, API invocation, function completion) drawn from real GitHub repositories with executable unit tests for the function-completion subtask.

**Influence.** The retrieve-then-generate pattern was absorbed into nearly every SWE-bench agent scaffold (Agentless's localization step, SWE-agent's repo exploration). By 2026, RepoCoder is more commonly cited as a reference for repo-level retrieval methodology than as a current leaderboard target.

## BCB-Issues (BigCodeBench-Issues / BCB)

**Origin and naming.** This is the entry where naming is most ambiguous. "BCB" most commonly refers to **BigCodeBench** (Zhuo et al., ICLR 2025; arXiv 2406.15877), which is a function-level benchmark of 1,140 Python tasks requiring compositional use of 139 libraries — not issue-resolution. BigCodeBench has Complete and Instruct variants and is significantly harder than HumanEval/MBPP.

"BCB-Issues" appears in 2025-2026 literature as an extension that reframes BigCodeBench tasks as GitHub-issue-style prompts, evaluating models on whether they can resolve an underspecified natural-language request that maps to a BigCodeBench task. Reported scores on BCB-Issues are substantially lower than on standard BigCodeBench-Instruct, illustrating the cost of issue-style ambiguity. (A separate "BCB" — Berkeley Code Benchmark — exists but is unrelated.)

**Leaderboard.** BigCodeBench-Hard (a 148-problem subset) had top scores around 35-40% in 2025; the full BCB-Instruct around 50-55% for frontier models. BCB-Issues numbers are lower again, typically 5-10 points below BCB-Instruct.

## Contamination concerns

Contamination is the dominant methodological debate in this family. Key threads:

**Direct text memorization.** SWE-bench draws from public GitHub repos whose issue text, PR descriptions, and merged diffs are in Common Crawl and GitHub-derived training mixes. Multiple groups (Carlini et al.; the SWE-bench Live authors; Scale's SWE-bench Pro team) have shown that frontier models can sometimes verbatim reproduce snippets of the ground-truth PR diff when prompted with the issue text, even in zero-shot conditions.

**Indirect contamination via post-cutoff PRs.** Repositories like Django, sympy, scikit-learn, and matplotlib (heavily represented in SWE-bench) are continuously crawled. A model with a "training cutoff" of January 2025 may still have post-2024 commits in its training data through later fine-tuning passes, retrieval-augmented training, or RLHF data that touched these repos.

**Mitigation approaches.** SWE-bench Live's continuous-update model, SWE-bench Pro's private held-out split, and PaCoST-style paired original/perturbed evaluation (EMNLP 2024) — which is what the lab's 2026-06-17 amendment requires for FT experiments with overlap risk — are the three main strategies. None is fully satisfactory: Live can't compare across time, Pro's gap analysis only bounds contamination weakly, PaCoST requires effortful perturbation design.

**Empirical consensus (early 2026).** Contamination probably accounts for some but not all of the Verified saturation. The 30-50 point drop from Verified to Live and Pro reflects a combination of contamination, harder problem distributions, and noisier ground truth — disentangling these requires per-instance analysis that few papers have done rigorously.

## Practical takeaways for the lab

For a deployable-local-agent program: SWE-bench Verified is too saturated and too contaminated to be a primary north-star metric in 2026. SWE-bench Live offers better signal but moves underneath you. SWE-bench Pro's held-out private split is the strongest single benchmark for "real-world issue resolution" today, though absolute scores remain low enough that a 12 GB local model is unlikely to register. For a local-first stack, a more defensible approach is to evaluate on a fixed snapshot of SWE-bench Pro's public subset plus a paired contamination probe per ADR-004's 2026-06-17 amendment, and to report scores alongside scaffold details rather than as a single number.
