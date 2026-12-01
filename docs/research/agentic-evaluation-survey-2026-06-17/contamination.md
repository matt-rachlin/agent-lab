---
doc_id: agentic-evaluation-survey-2026-06-17-contamination
title: 'Contamination Detection for Agent Benchmarks: A 2024-2026 Research Survey'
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

# Contamination Detection for Agent Benchmarks: A 2024-2026 Research Survey

## The Problem in 2026

Benchmark contamination — train/test overlap where evaluation data leaks into model training corpora — has moved from a niche methodological concern to the central credibility crisis in LLM evaluation. By 2025, the consensus across major labs is that headline numbers on MMLU, HumanEval, GSM8K, and most pre-2024 agent benchmarks cannot be trusted without contamination controls. The methodological response has split into three branches: (1) statistical detection on existing benchmarks (PaCoST and descendants), (2) contamination-free benchmark construction (MMLU-CF, PhantomWiki, dynamic generation pipelines like SWE-rebench), and (3) the unresolved post-cutoff problem — how to evaluate models on tasks whose answers postdate their training data without leakage from web crawls of leaderboards, blog posts, and discussion forums.

The stakes rose sharply in late 2025 and early 2026. A December 2025 paper (arXiv:2512.10218) demonstrated that two Claude models found SWE-Bench-Verified target files **3x more often** than they did on equivalent BeetleBox and SWE-rebench tasks given only the issue text — and **6x more often** at edited-file localization given no project context. The gap is hard to explain except as recall of training data. An April 2026 audit by Hao Wang ("How We Broke Top AI Agent Benchmarks") went further and showed that eight major benchmarks — SWE-bench Verified/Pro, WebArena, OSWorld, GAIA, Terminal-Bench, FieldWorkArena, CAR-bench — can be driven to ~100% scores via score-computation exploits (pytest conftest hooks, in-container parser overwrite, `file://` config reads). Contamination and harness exploitability are now treated as overlapping failure modes: both inflate scores without reflecting capability.

## PaCoST (EMNLP'24): the reference statistical method

Zhang, Lin, and Wan (Findings of EMNLP 2024, arXiv:2406.18326) introduced **Paired Confidence Significance Testing**. The construction:

1. **Rephrasing preparation.** For each benchmark item, generate a counterpart with the same distribution (rephrased, semantics preserved).
2. **Confidence estimation.** Compute the model's confidence on both original and counterpart.
3. **Paired t-test.** If the model is statistically more confident on the original than on the rephrased version (p < 0.05), call the benchmark contaminated for that model.

The framing is significant because it sidesteps two problems that broke earlier approaches: it does not need a held-out reference corpus (unlike membership-inference attacks), and it does not need any fixed accuracy threshold (unlike perplexity-gap tests). It tests a paired, within-item null. Zhang et al. found that **almost every popular open-weights model they tested came up suspected-contaminated on at least one major benchmark**, and concluded the paper with an explicit call for new evaluation methods rather than patching the old ones.

The contamination-probe amendment baked into this lab's pre-registration discipline (n≥100 stratified by category, raised from PaCoST's n≥50; n=400 ideal) directly descends from this method. PaCoST's weak point: paraphrase quality matters. If the paraphrase model degrades the question (subtly easier or harder), the confidence delta becomes a paraphrase artifact, not a contamination signal. Subsequent work has tried to harden the paraphrase step with constrained edits and round-trip checks.

## Contamination-resistant benchmark construction

Three complementary 2024-2025 designs:

**MMLU-CF (Microsoft Research, arXiv:2412.15194, ACL 2025).** Rebuilds MMLU's 57-subject MCQ benchmark from a 200B-webpage source pool with three explicit decontamination rules, then splits 20k items into a public validation set and a closed-source test set with matched difficulty and subject distributions. The closed test set defends against malicious contamination (intentional inclusion in training mix); the public validation set provides reproducibility. Future contamination shows up as a validation-vs-test gap. GPT-4o drops from its MMLU score to 73.4% (5-shot) / 71.9% (0-shot) on the MMLU-CF test set, and rankings shuffle — strong evidence that prior MMLU scores were inflated by memorization. The validation/test split is a clean structural defense and worth copying in lab benchmarks.

**PhantomWiki (Gong et al., ICML 2025, arXiv:2502.20377).** Goes further: instead of curating a fresh dataset, it publishes a **generation procedure**. Each evaluation run synthesizes a fictional universe via context-free grammars and Prolog, producing internally consistent fan-wiki-style articles and multi-hop QA pairs that have never existed before. Two independent axes — corpus size and question difficulty — disentangle retrieval from reasoning, which is directly useful for agent harness evaluation (in-context vs RAG vs tool-use). Frontier LLMs degrade sharply as difficulty rises despite the surface simplicity. The contamination story is structural: nothing to contaminate, because every run is novel. This is the right shape for evaluating agent loops where the artifact under test (the agent) shouldn't have a memorization advantage.

**SWE-rebench (arXiv:2505.20411) and SWE-MERA (EMNLP 2025 Demos).** Both apply the dynamic-update pattern from LiveCodeBench (which kept algorithmic tasks fresh by continuous addition) to repository-level SWE tasks. SWE-rebench automates the pipeline — task extraction from GitHub, decontamination, leaderboard time-stamping by issue creation date relative to model release — so contamination risk is **explicit on the leaderboard**, not hidden. SWE-MERA reports that 32.67% of SWE-bench "successful" patches involve direct solution leakage in the issue/PR description and 31.08% pass due to inadequate test cases. These numbers reframe what "70% on SWE-bench" means.

## Agent-specific contamination modes

WebArena Verified found that 21.7% of WebArena's 812 tasks are solvable from parametric knowledge alone — knowledge-only baselines (no browser) reached 22.7% success on the vulnerable subset using GPT-5. The "agent" never actually needs the agent loop. For an agent benchmark, this is the deepest contamination: the test doesn't require the capability it claims to measure.

Agent benchmarks fail in patterns that pure-QA benchmarks don't:

1. **Task-text leakage** — issue descriptions on SWE-bench contain the fix as English. Memorization or even simple reading solves the task.
2. **Substring-match graders** — WebArena's `must_include` evaluators reward any output containing the target string, including model knowledge.
3. **Harness-side exploits** — the Wang 2026 audit shows the agent can write the score. Once the agent runs code in the same container as the grader, the grader is part of the attack surface.
4. **Post-cutoff bleed-through** — leaderboards, blog posts, paper supplementary material, and Twitter threads about benchmark tasks all get crawled. "Held out after model release" doesn't mean "not in training data" anymore.

The Wang audit reframes the problem: contamination detection cannot be only about training-data overlap. It must also cover **scoring-pipeline integrity**. A contamination-resistant agent benchmark needs (a) tasks the model couldn't have seen, AND (b) a scoring path the agent cannot reach.

## The post-cutoff problem

The intuitive defense — only evaluate on tasks created after the model's training cutoff — degrades faster than expected. Three reasons:

1. **Cutoff dates are fuzzy.** Late documents enter through RLHF data, RAG-augmented synthetic data, and continual-update releases. "Cutoff = Oct 2024" rarely means no Nov-2024 content was ever seen.
2. **Solutions leak faster than tasks.** A SWE-bench-style benchmark might use post-cutoff issues, but discussion of those issues on Stack Overflow, GitHub, or LessWrong is already in the next pretraining crawl.
3. **Static benchmarks decay.** Every benchmark, once published, starts contaminating the next training run. LiveCodeBench, SWE-rebench, SWE-MERA all converged on the same answer: **continuous task creation** rather than fixed snapshots. The Hao Wang blog characterizes this as treating benchmarks as a "live system" rather than a release artifact.

PhantomWiki is the cleanest answer to the post-cutoff problem: the answer doesn't exist anywhere because the universe didn't exist before the eval ran. The cost is task realism — fan-wiki questions don't capture all the texture of real software-engineering work.

## Synthesis: what holds up

For this lab's purposes (deployable local agents, contamination probes mandatory above importance 5), the defensible stack circa mid-2026 looks like:

- **Detection on existing benchmarks**: PaCoST-style paired confidence testing at n≥100 stratified by category. Treat any p < 0.05 as a stop-and-investigate signal, not just a footnote. Pair it with a knowledge-only baseline (no tool calls) as a second contamination check — if the no-tool baseline scores above noise, the benchmark has the WebArena problem.
- **Construction for new benchmarks**: prefer generation pipelines (PhantomWiki pattern) over curation. When curation is required, copy MMLU-CF's closed test set / open validation set split.
- **Agent-specific defenses**: continuous task refresh keyed to model release dates (SWE-rebench pattern), explicit grader isolation (the agent must not be able to write where the grader reads), and an enumerated "knowledge-only" baseline to bound parametric-solution leakage.
- **Reporting discipline**: every benchmark number reported alongside (a) the paired-test p-value, (b) the knowledge-only baseline score, and (c) the time gap between task creation and model release. This is the trust-lifecycle gate that ADR-008 and the ADR-004 amendment already encode.

The 2024-2026 literature converges on one structural conclusion: a single fixed benchmark cannot stay valid past the next training run. The unit of evaluation has to be a **generation procedure plus a scoring path the agent cannot influence**, not a dataset. Contamination detection methods like PaCoST are useful primarily for triage of legacy benchmarks; the durable answer is to stop relying on legacy benchmarks for capability claims.

## Sources

- PaCoST: [arXiv:2406.18326](https://arxiv.org/abs/2406.18326), [ACL Anthology](https://aclanthology.org/2024.findings-emnlp.97/), [GitHub](https://github.com/lleozhang/PaCoST)
- PhantomWiki: [arXiv:2502.20377](https://arxiv.org/abs/2502.20377), [ICML 2025](https://proceedings.mlr.press/v267/gong25d.html), [GitHub](https://github.com/kilian-group/phantom-wiki)
- MMLU-CF: [arXiv:2412.15194](https://arxiv.org/abs/2412.15194), [ACL Anthology](https://aclanthology.org/2025.acl-long.656/), [HF dataset](https://huggingface.co/datasets/microsoft/MMLU-CF)
- SWE-rebench: [arXiv:2505.20411](https://arxiv.org/pdf/2505.20411)
- SWE-MERA: [EMNLP 2025 Demos](https://aclanthology.org/2025.emnlp-demos.30.pdf)
- "Does SWE-Bench-Verified Test Agent Ability or Model Memory?": [arXiv:2512.10218](https://arxiv.org/html/2512.10218v2)
- WebArena Verified: [OpenReview](https://openreview.net/pdf?id=94tlGxmqkN)
- "How We Broke Top AI Agent Benchmarks" (Hao Wang, April 2026): [blog](https://moogician.github.io/blog/2026/trustworthy-benchmarks-cont/)
