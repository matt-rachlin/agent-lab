---
doc_id: ai-assisted-coding-survey-2026-06-17-swe-bench-climb
title: 'swe_bench_climb'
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

# swe_bench_climb

I have enough. Let me synthesize.

# SWE-bench Leaderboard Trajectory: 2024–2026

## 1. The Benchmark Family

SWE-bench started as a single dataset (Princeton/Jimenez et al., late 2023) of 2,294 GitHub issues drawn from 12 popular Python repos. Tasks: take an issue + a snapshot of the repo, produce a patch that makes the hidden test suite pass. By mid-2026 the original SWE-bench is no longer where the action is. Four variants matter:

- **SWE-bench Verified** (OpenAI + Princeton, Aug 13 2024) — 500 issues human-verified to have unambiguous problem statements and well-scoped tests. This became the de facto leaderboard for ~18 months.
- **SWE-bench Lite** — 300-issue subset, cheaper to run; still cited but mostly superseded.
- **SWE-bench Live / SWE-bench-Live** (Microsoft, NeurIPS 2025 D&B, [paper](https://arxiv.org/html/2505.23419v2)) — automated curation pipeline that adds ~50 freshly-verified issues per month from post-2024 GitHub activity. Contamination resistance is the design goal.
- **SWE-bench Pro** (Scale AI, Sept 2025, [paper](https://arxiv.org/html/2509.16941)) — 1,865 tasks across 41 repos in Python, Go, TypeScript, JavaScript. Three splits: 731 public, 858 held-out, 276 commercial (private codebases that legally cannot be in any training mix).

## 2. Trajectory on SWE-bench Verified (Aug 2024 → mid-2026)

The Verified curve is the cleanest record we have, because both scaffold and model evolved against the same target.

| Quarter | Frontier system | Verified % |
|---|---|---|
| 2024 Q3 (launch) | GPT-4o + Agentless | ~33% |
| 2024 Q4 | o1-preview + Agentless; Claude 3.5 Sonnet + OpenHands | 41.3% / 53.0% |
| 2025 Q1 | DeepSeek-V3 + Agentless; Claude 3.5 Sonnet (new) + tool-use scaffolds | ~42% / ~62% |
| 2025 Q2 | Claude 3.7 Sonnet + various scaffolds | ~70% |
| 2025 Q3 | Claude 4 Opus / GPT-5 family | ~75–80% |
| 2025 Q4 | DeepSeek-V4-Pro-Max, MiniMax M3, Qwen3.7 Max all clustered | 80.4–80.6% |
| 2026 Q1 | Claude Opus 4.5; GPT-5.3 Codex | 80.9% / 85% |
| 2026 Q2 | Claude Mythos Preview; Claude Fable 5 (vendor-reported) | 93.9% / 95.0% |

Rough quarterly gain: roughly +8 to +12 percentage points/quarter through 2024–early 2025, tapering to +3 to +5 by late 2025, then a surge in 2026 Q1–Q2 driven by Claude's coding-focused training runs and OpenAI's Codex line. Source aggregations: [Steel.dev leaderboard](https://leaderboard.steel.dev/leaderboards/swe-bench-verified/), [LLM Stats](https://llm-stats.com/benchmarks/swe-bench-verified), [codeant.ai 2026 roundup](https://www.codeant.ai/blogs/swe-bench-scores).

OpenAI [formally deprecated Verified in February 2026](https://openai.com/index/why-we-no-longer-evaluate-swe-bench-verified/), citing contamination + test-suite quality. They now point to SWE-bench Pro.

## 3. Scaffolds and Agent Loops — What Changed

The scaffold story is its own arc, mostly orthogonal to model gains and now visibly saturating.

- **Pre-scaffold (early 2024)** — Plain RAG over the repo + LLM patch generation. SWE-Llama-7B/13B + RAG topped out at ~1.2–1.4% Verified. Pure file-retrieval ceiling was very low.
- **Agentless (mid-2024)** — Three-phase pipeline (localize → repair → validate) with no agent loop. Doubled the previous SWE-bench score (from ~16% to ~33% with GPT-4o on the full benchmark). Demonstrated that most of what "agents" were buying you was just better file localization.
- **SWE-agent (Princeton, 2024)** — The canonical agent scaffold: file viewer, line editor, bash, search. Introduced the agent-computer-interface (ACI) idea — that tool ergonomics matter as much as tool power.
- **OpenHands (UIUC + collab, July 2024, [paper](https://arxiv.org/pdf/2407.16741))** — Open generalist agent platform. Claude 3.5 Sonnet + OpenHands hit 53.0% Verified in Q4 2024, a step change.
- **Devin / Devin 2.0 (Cognition)** — Closed agent. Initially 13.86% on original SWE-bench, Devin 2.0 reached 45.8% Verified in standard unassisted evaluation. Devin's "session-native" UX did more for the product than its leaderboard number.
- **2025–2026 scaffolds** — Aider, Cline, Codex CLI, Claude Code itself. By 2026 the scaffold-vs-model decomposition shows scaffold improvements largely saturated; performance is now bottlenecked on the underlying model (multiple sources, including [digitalapplied's June 2026 analysis](https://www.digitalapplied.com/blog/swe-bench-verified-june-2026-benchmark-vs-scaffolding-analysis)).

The decomposition study by [Antoniades et al. ("Dissecting the SWE-Bench Leaderboards")](https://arxiv.org/html/2506.17208v2) profiles submitter architectures and confirms: the late-2025/2026 frontier is overwhelmingly "frontier closed model + thin scaffold" rather than "weaker model + clever scaffold". This matters for the lab: scaffold engineering against a local 7B–13B model is not a path to a Verified score that looks like the frontier.

## 4. Contamination — Why Verified Stopped Being Trusted

Two independent failure modes hit Verified by late 2025.

**Solution leakage.** [UTBoost (arxiv 2506.09289)](https://arxiv.org/pdf/2506.09289) and OpenAI's own audit found that frontier models can reproduce verbatim gold patches or problem-specific details for a non-trivial fraction of Verified tasks. One audit cited in the codeant.ai summary found **32.67% of successful Verified patches involved solution leakage**, with models recalling correct file paths up to **76%** of the time. This is consistent with the PaCoST-style finding (EMNLP'24) that paired-original/perturbed evals at n≥100 stratified are required to detect contamination — the source of our ADR-004 amendment about contamination probes for any FT EXP whose eval mix may overlap training.

**Test-suite quality.** Of 138 "hard" Verified problems audited, **59.4% had flawed test cases** that rejected functionally correct solutions. The benchmark wasn't just leaking — it was scoring correct answers as wrong on a majority of its hardest items.

OpenAI's [deprecation note](https://openai.com/index/why-we-no-longer-evaluate-swe-bench-verified/) (Feb 2026) makes this explicit: every frontier model in their audit — GPT-5.2, Claude Opus 4.5, Gemini 3 Flash — could reproduce gold patches verbatim on some fraction of Verified.

The implication is uncomfortable: the 2024 Q4 → 2025 Q4 portion of the Verified curve mixes real capability gain with growing memorization. Disambiguating those two requires a contamination-resistant target, which is why Live and Pro exist.

## 5. SWE-bench Pro — The Current Trust Anchor

Pro's structural defense is the **commercial set** (276 tasks): private codebases under NDA that no model trainer can legally access. The held-out set (858) is published as a dataset stub but graded results stay private to Scale. Only the 731-task public split is fully open.

Scores on Pro are dramatically lower than Verified — exactly what you'd expect once you remove contamination + improve test quality + expand language coverage.

- **Public split**: Claude Fable 5 leads at 80.3% (vendor-reported, June 2026). Scale's standardized SEAL leaderboard, which runs every model through the same scaffold and infra, has the top at **59.1%** (GPT-5.4 xHigh as of June 9 2026) — a 21-point gap to vendor-reported numbers, all of which is scaffolding + harness variance. [Morph LLM's tracker](https://www.morphllm.com/swe-bench-pro), [Scale SEAL leaderboard](https://labs.scale.com/leaderboard/swe_bench_pro_public).
- **Commercial split**: **No model exceeds 47.1%** as of mid-2026. This is the closest thing to a clean read on frontier capability on real software engineering work.
- **Held-out**: not published.

The 80% / 59% / 47% spread on the same model family across the three Pro splits is the headline data point. It bounds how much of any "Verified ≥ 80%" claim was capability vs leakage.

## 6. SWE-bench Live — Continuous Refresh as a Hedge

[Microsoft's SWE-bench-Live](https://github.com/microsoft/SWE-bench-Live) attacks the same problem from a different angle: add ~50 freshly verified post-2024 issues every month, fully automated curation, executable harness. Contamination is mitigated by **time**, not by NDA. The trade-off vs Pro: lower per-task quality (no human verification of test soundness) but a moving target that's hard to overfit. Best as an early-warning signal that a model has either started memorizing the static benchmarks or has genuinely improved over a real time window.

## 7. Takeaways for Lab Work

1. **Don't cite Verified above 80% without disclosing the contamination footnote.** A 2024 Verified score and a 2026 Verified score are not measuring the same thing.
2. **Pro commercial < 50%** is the honest ceiling for "deployable agent on unfamiliar code." That's the target altitude for the lab's local-agent thesis.
3. **Scaffold gains are saturated**; bigger wins come from the model. Local 7B–13B + clever scaffold will not match a frontier-model + thin-scaffold pipeline on the leaderboard. The lab's deployable-local-agent goal needs a different success metric than raw Verified % — task-scoped evals on the specific software workflows we care about.
4. **The ADR-004 contamination probe (n≥100 stratified, paired orig/perturbed) is exactly the discipline the field is converging on.** PaCoST in 2024, UTBoost in 2025, OpenAI's audit in 2026 — all the same shape. Hold the line.
5. **For any lab-internal SWE-style eval**, prefer Live's continuous-refresh model or a private repo cut over Verified. Verified is fine as a directional smoke signal but should not gate findings ≥7.

Sources:
- [SWE-bench Verified leaderboard (Steel.dev)](https://leaderboard.steel.dev/leaderboards/swe-bench-verified/)
- [SWE-bench Verified leaderboard (LLM Stats)](https://llm-stats.com/benchmarks/swe-bench-verified)
- [SWE-bench scores roundup 2026 (codeant.ai)](https://www.codeant.ai/blogs/swe-bench-scores)
- [SWE-bench Pro paper (arxiv 2509.16941)](https://arxiv.org/html/2509.16941)
- [SWE-bench Pro leaderboard tracker (Morph LLM)](https://www.morphllm.com/swe-bench-pro)
- [Scale SEAL SWE-bench Pro public leaderboard](https://labs.scale.com/leaderboard/swe_bench_pro_public)
- [Scale SEAL SWE-bench Pro private leaderboard](https://labs.scale.com/leaderboard/swe_bench_pro_private)
- [SWE-bench-Live paper (arxiv 2505.23419)](https://arxiv.org/html/2505.23419v2)
- [SWE-bench-Live GitHub](https://github.com/microsoft/SWE-bench-Live)
- [OpenAI Verified deprecation note](https://openai.com/index/why-we-no-longer-evaluate-swe-bench-verified/)
- [OpenAI Introducing SWE-bench Verified](https://openai.com/index/introducing-swe-bench-verified/)
- [OpenHands paper (arxiv 2407.16741)](https://arxiv.org/pdf/2407.16741)
- [UTBoost contamination paper (arxiv 2506.09289)](https://arxiv.org/pdf/2506.09289)
- [Dissecting the SWE-Bench Leaderboards (arxiv 2506.17208)](https://arxiv.org/html/2506.17208v2)
- [Benchmarks vs Scaffolding Reality (June 2026)](https://www.digitalapplied.com/blog/swe-bench-verified-june-2026-benchmark-vs-scaffolding-analysis)
