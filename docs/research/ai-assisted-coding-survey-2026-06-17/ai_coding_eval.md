---
doc_id: ai-assisted-coding-survey-2026-06-17-ai-coding-eval
title: 'Evaluating Coding Agents Beyond SWE-bench: A Survey of Modern Benchmarks (2024-2026)'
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

# Evaluating Coding Agents Beyond SWE-bench: A Survey of Modern Benchmarks (2024-2026)

## Why Look Beyond SWE-bench

SWE-bench (Jimenez et al., 2024) became the de-facto standard for evaluating LLM-based coding agents on repository-level bug fixing, drawing from 2,294 real GitHub issues across 12 Python repos. Its appeal is obvious: tasks are grounded in real engineering work, evaluation uses real test suites, and pass rates correlate with engineering intuition. But by mid-2025 the benchmark showed clear strain. Contamination concerns mounted as frontier models trained on post-2023 data scored implausibly well on the original split; SWE-bench Verified (a 500-task human-validated subset) partially addressed this but did not eliminate the problem. More fundamentally, SWE-bench measures one narrow capability: patch generation against a known failing test, in Python, on mature open-source repos. It says little about competitive algorithmic reasoning, multi-language fluency, live novelty, interactive multi-turn behavior, retrieval over large codebases, or the agent's ability to plan across many edit steps. The benchmark ecosystem that emerged in 2024-2026 to cover these gaps is now broad enough that any serious evaluation of a coding agent should reach across at least four or five complementary suites.

## LiveCodeBench: Contamination-Resistant Competitive Coding

LiveCodeBench (Jain et al., NeurIPS 2024; ongoing updates through 2026) is the most influential post-SWE-bench benchmark for one specific reason: it solves the contamination problem structurally rather than through patching. Problems are scraped continuously from LeetCode, AtCoder, and Codeforces with timestamps; evaluators can restrict scoring to problems released after a model's training cutoff. The "live" framing turns each new contest into fresh evaluation data, and the benchmark's leaderboard tracks how performance degrades on post-cutoff problems versus pre-cutoff ones — a direct proxy for memorization.

Beyond contamination resistance, LiveCodeBench evaluates four distinct scenarios: code generation from natural language, self-repair given failing test output, test output prediction (the model predicts what a function returns without executing it), and code execution simulation. The last two are unusual and valuable because they decouple "can the model write code" from "does the model have a mental model of program semantics." Frontier models in 2025-2026 routinely score 70-85% on code generation but 50-65% on execution prediction, which is a more honest measure of reasoning depth.

The main limitation is that LiveCodeBench problems are competitive-programming-flavored: self-contained, algorithmically dense, with crisp correctness criteria. They poorly model the messy reality of agent work in large codebases. Strong LiveCodeBench scores correlate weakly with strong SWE-bench scores; the benchmarks measure largely orthogonal capabilities.

## HumanEval+ and MBPP+ (EvalPlus): Hardened Classics

HumanEval (Chen et al., 2021) and MBPP (Austin et al., 2021) were the original function-completion benchmarks, both saturated by 2024 — GPT-4 class models scored 85%+ and the headroom collapsed. The EvalPlus project (Liu et al., NeurIPS 2023; ongoing) responded by augmenting each problem with 35-80x more test cases generated via differential testing and LLM-assisted fuzzing. The resulting HumanEval+ and MBPP+ exposed that 15-20% of "passing" solutions on the original tests actually contained subtle bugs that better tests catch.

For evaluating coding agents in 2026 these benchmarks are useful primarily as cheap, low-variance sanity checks. They run in minutes, have well-understood failure modes, and remain effective at distinguishing weak from middling models. They do not distinguish strong from frontier models — anything in the Claude Opus, GPT-5, Gemini Ultra class scores 90%+ — and they entirely miss agentic capabilities (multi-step planning, tool use, retrieval). Treat them as smoke tests, not ship gates.

## CodeForces and Competitive Programming Suites

Several benchmarks pull directly from competitive programming archives. USACO (Shi et al., 2024) draws from the USA Computing Olympiad with four difficulty tiers; CodeContests (DeepMind, 2022, but actively used through 2026) covers Codeforces, Description2Code, and CodeNet. The OpenAI o1 and o3 launches in late 2024 and 2025 leaned heavily on Codeforces ratings as a signature metric, with o3 reportedly reaching the 99.8th percentile of human competitors — though independent reproduction of these numbers has been spotty.

These benchmarks are valuable for measuring deep algorithmic reasoning under tight constraints, but three caveats apply. First, contamination is severe: most archives predate model training cutoffs. Second, the skills measured (graph algorithms, DP, number theory) are not the bottleneck in real software engineering, which is dominated by reading existing code, understanding intent, and making minimal correct edits. Third, reported "Codeforces rating" numbers across labs use inconsistent methodologies; treat them as marketing metrics rather than comparable measurements.

## Aider Polyglot Benchmark

The Aider polyglot benchmark (maintained by Paul Gauthier, ongoing since 2024) addresses a real evaluation gap: language diversity. It uses 225 Exercism exercises across C++, Go, Java, JavaScript, Python, Rust, and Swift, with the model required to edit existing files (not generate from scratch) using Aider's diff-based edit protocol. This makes it a better proxy for IDE-assistant work than HumanEval-style completion.

Two things make Aider polyglot particularly useful. First, it stresses the model's ability to follow a structured edit format — a real failure mode in production agents, where models that "know" the answer still fail because they emit malformed diffs. Second, the per-language breakdown reveals that most models are dramatically weaker outside Python and JavaScript; Rust and Swift scores are typically 15-30 percentage points below Python on the same problems. Anyone deploying agents in a multi-language stack should consult these per-language numbers rather than the aggregate.

## RepoBench and Repository-Level Evaluation

RepoBench (Liu et al., ICLR 2024) targets repository-level code completion: given the rest of a real GitHub repo as context, predict the next line or block. The benchmark distinguishes three retrieval regimes (random, BM25, semantic) and three completion granularities, making it a good substrate for measuring how well a model uses long context versus how well it uses retrieved context.

RepoBench-P (the pipeline variant) is the most realistic: the model must first identify which files to read, then complete the target. This couples retrieval and generation in a way that mirrors agent loops. Scores in 2025-2026 are dominated by models with strong long-context handling (Claude 3.5/4, Gemini 1.5/2 Pro), and the gap between "give me the relevant file" and "find the relevant file" remains the most informative axis.

CrossCodeEval (Ding et al., NeurIPS 2023; extended through 2025) covers similar ground with cross-file dependency reasoning across four languages. It is harder than RepoBench in raw difficulty but smaller in scale.

## CodeEval and Function-Level Realism

CodeEval (Yu et al., 2024) — distinct from the older EvalPlus "code eval" harness — pulls 100 Python and 100 Java tasks from real industrial libraries with their original test suites. Compared to HumanEval, problems are 3-4x longer on average and require understanding existing class hierarchies. It is less popular than LiveCodeBench but valuable as a complement because contamination is partially controlled (private library code) and the problems exercise OOP idioms that HumanEval and MBPP largely ignore.

## Multi-Step and Agentic Benchmarks

The most active area of benchmark development in 2025-2026 has been multi-step agentic evaluation, where the agent must plan, use tools, and iterate. Key entries:

**SWE-Lancer** (Anthropic / Microsoft Research, 2025) extends SWE-bench with freelance-style task descriptions and managerial decision tasks (which of these PRs to merge?). It measures both engineering and judgment.

**SWE-bench Multimodal** (Princeton, 2024) adds JavaScript repos with screenshots in issues, testing whether the agent can use visual context. Frontier multimodal models score 20-30 points below their SWE-bench Verified numbers, exposing that vision-language integration in coding contexts is still weak.

**TerminalBench / OSWorld-Code** (2025) drops the agent into a real shell and measures task completion across compilation, debugging, and deployment scenarios. This is the closest current benchmark to what a "deployable local agent" actually needs to do.

**SWE-Gym and R2E** (2024-2025) are training/eval substrates that let researchers construct held-out task suites from arbitrary Python repos by mining test runs. They are less useful as fixed leaderboards but more useful for building bespoke evals.

**MLAgentBench** (Huang et al., 2024) and **MLE-Bench** (OpenAI, 2024) measure the agent's ability to perform full ML research tasks (download data, train a model, beat a baseline). Pass rates are low (5-20% on hard tasks) and the benchmarks are expensive to run, but they probe a capability — sustained autonomous work over many steps — that all other benchmarks miss.

**LiveBench** (Abacus AI, ongoing) includes a coding subset that combines LiveCodeBench problems with periodic refresh, useful when you want a single up-to-date number rather than reasoning across many suites.

## Practical Recommendations for a Lab Eval Stack

For evaluating local deployable coding agents, no single benchmark is sufficient. A defensible stack covers five axes:

1. **Algorithmic reasoning (contamination-controlled):** LiveCodeBench restricted to post-cutoff problems. Run quarterly as new contests release.
2. **Multi-language IDE fluency:** Aider polyglot. Report per-language, not aggregate.
3. **Repository-level retrieval+edit:** SWE-bench Verified plus RepoBench-P. Verified for engineering realism, RepoBench for separating retrieval from generation.
4. **Multi-step autonomy:** A small slice of MLE-Bench or TerminalBench. Expensive but the only honest probe of agent-loop capability.
5. **Cheap regression detection:** HumanEval+ and MBPP+. Run on every model swap; investigate any drop, ignore noise above 90%.

Two additional disciplines matter more than benchmark choice. First, pass^k with bootstrap CIs at N≥8 seeds (the lab's ADR-004 standard) — single-seed numbers on these benchmarks are dominated by variance, especially for agentic suites where temperature and tool-call ordering shift outcomes substantially. Second, the contamination probe: for any fine-tuned model whose training mix could overlap eval problems, run paired original-vs-perturbed evaluation at n≥100 stratified by category, per the 2026-06-17 amendment to lab conventions. PaCoST (EMNLP 2024) provides the methodological template; without it, no benchmark number above 5/10 importance should ground a finding.

The deeper point is that benchmark scores are weak proxies for deployment readiness. A model that scores 50% on SWE-bench Verified and 60% on LiveCodeBench may be more useful in a specific deployment than one scoring 70% on both, if it makes its failures legible, follows edit protocols reliably, and stays within context budgets. Benchmark suites help triangulate, but the unit of success — per this lab's charter — remains a deployable agent driving real workflows, not a leaderboard position.
