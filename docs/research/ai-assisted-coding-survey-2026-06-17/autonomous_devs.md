---
doc_id: ai-assisted-coding-survey-2026-06-17-autonomous-devs
title: 'autonomous_devs'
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

# autonomous_devs

I have enough material to write the report.

# Autonomous Software Development Agents: Architecture and Performance (2024-2026)

## Overview

The period 2024-2026 saw autonomous software development agents move from a research curiosity to a measurable engineering category. SWE-bench - and especially its human-vetted subset SWE-bench Verified - became the de facto benchmark, with reported pass-rates climbing from roughly 2% in late 2023 to over 80% by mid-2026. This report surveys six representative systems (SWE-Agent, AutoCodeRover, OpenHands, Devin, OpenAI Codex Cloud, Magentic-One), their architectural choices, and where they land on the benchmark.

## SWE-bench as the Forcing Function

SWE-bench tasks an agent with resolving a real GitHub issue from a popular Python project; success is measured by whether the agent's patch passes the project's hidden test suite. SWE-bench Verified is a 500-task subset hand-cleaned by OpenAI annotators to remove ambiguous or under-specified instances. Most modern agent papers report numbers on Verified rather than the full 2,294-task suite because Verified isolates agentic capability from test-flakiness noise.

## SWE-Agent (Princeton/Stanford, NeurIPS 2024)

SWE-Agent's contribution is the **Agent-Computer Interface (ACI)**: a thin, LM-centric command layer between the LLM and the shell. Rather than dumping a generic bash terminal at the model, the ACI exposes a small set of commands tuned for legibility - `find_file`, `search_dir`, a windowed `open` file viewer that paginates by 100 lines, an `edit` command that re-displays the modified window and runs flake8 to surface syntax errors before the next turn, and a constrained `submit`. The hypothesis - validated by ablations in the paper - is that interface design matters as much as model capability: GPT-4 with a raw shell solved a fraction of what GPT-4 with the ACI solved.

SWE-Agent's initial result was **12.5% pass@1 on full SWE-bench** with GPT-4, the first sub-15% number from a generalist agent. It established the open-source baseline that everything since has been compared against, and the ACI design now appears, with variations, in most successor systems.

## AutoCodeRover (NUS, FSE 2024)

AutoCodeRover argued that **program structure should be a first-class agent primitive**. Rather than treat the repo as a text corpus to grep, it provides the LLM with AST-aware search APIs - `search_class`, `search_method_in_class`, `search_code_in_file` - that traverse a parsed Python AST. The agent loop is split into two phases: (1) **context retrieval**, where the model issues structured queries until it believes it has located the buggy method(s); (2) **patch generation**, where the model proposes a diff against the retrieved context, optionally verified against reproducing tests.

The first public release (v20240408) hit 19% on SWE-bench Lite. The November 2024 v2 release jumped to **37.3% on SWE-bench Lite and 46.2% on SWE-bench Verified** at under $0.70 per task, demonstrating that careful retrieval can compete with much more expensive long-horizon agent loops. AutoCodeRover's lineage continues in SpecRover, which adds intent-extraction from issue descriptions.

## OpenHands (formerly OpenDevin)

OpenHands - the open-source response to the closed Devin demo - is now the dominant open framework. Its architecture has three layers:

1. **AgentController** - a supervisor that enforces budget, iteration caps, and pause/resume lifecycle.
2. **CodeActAgent** - the policy that consumes LLM output and converts it into actions. The **CodeAct** design choice is that *executable code is the action space*: instead of JSON tool-call schemas, the agent emits Python or bash that runs in the sandbox, which the paper argues is closer to the distribution LLMs were pretrained on.
3. **Runtime** - a sandboxed container (Docker or gVisor) providing terminal, browser, and file tools.

OpenHands is model-agnostic - Claude, GPT, Gemini, or Ollama-hosted local models all plug in. On SWE-bench Verified, **OpenHands + Claude Sonnet 4.5 with extended thinking reaches ~72%**. The November 2025 OpenHands SDK paper repackaged the runtime as a composable library for building production agents on top, signaling maturity from research scaffold to platform.

## Devin (Cognition Labs)

Devin was announced in March 2024 with a video demo and the headline claim of **13.86% on SWE-bench end-to-end** - roughly 7x the prior state of the art at announcement, though SWE-Agent surpassed it within weeks. Architecturally, Devin runs in a hosted sandboxed dev environment with browser, shell, and editor surfaces; the differentiator is long-horizon planning over many hours, with a persistent scratchpad and ability to pause for human input.

Devin's real-world reception has been mixed. Independent users report ~14-15% complex task completion - in line with the original benchmark number but well below what closed-loop competitors now achieve. Devin 2.0 (early 2025) repositioned the product around supervised, IDE-style collaboration rather than pure autonomy, and Cognition shifted focus to its in-house **SWE-1.5** model (October 2025), trained on a GB200 NVL72 cluster and positioned as the underlying engine. Devin's contribution to the field was less technical than cultural: it forced the question of whether an agent could replace, not augment, an engineer - and the honest answer over 2024-2026 has been "not yet, except on narrow tasks."

## OpenAI Codex Cloud

Codex Cloud (May 2025) is OpenAI's cloud-hosted coding agent: each task spawns an isolated sandbox container preloaded with the user's repo, and the agent works asynchronously on writing features, fixing bugs, or proposing PRs. The underlying model **codex-1** is a version of o3 fine-tuned with RL on real coding tasks - including PR-style targets so output matches human style and review patterns. The successor **GPT-5-Codex** adapts inference-time thinking budget to task complexity.

OpenAI initially reported on 477 of 500 SWE-bench Verified tasks (23 were not runnable in their infrastructure) and later moved to full 500-task reporting. Codex Cloud's architectural bet is that **parallel cloud sandboxes** plus RL-on-PRs is the right factoring: many tasks at once, each isolated, each ending in a reviewable diff rather than a streamed terminal session.

## Magentic-One (Microsoft Research, November 2024)

Magentic-One generalizes beyond software engineering to any computer-use task, and is built on Microsoft's AutoGen framework. Its architecture is **explicitly multi-agent**: a lead **Orchestrator** plans, tracks progress in a structured ledger, and re-plans on failure. It directs four specialists - **WebSurfer** (browser), **FileSurfer** (local filesystem), **Coder** (writes Python), and **ComputerTerminal** (executes code). The orchestrator-plus-specialists pattern lets the system add or remove agents without retraining, and it ships with **AutoGenBench** for evaluation.

Magentic-One is benchmarked on **GAIA, AssistantBench, and WebArena** rather than SWE-bench - its target is general computer-use, not patch-writing - and it reaches statistically competitive performance with the prior state of the art on all three. It is the strongest published example of "orchestrator + tool-specialist agents" as an architectural pattern for code-adjacent work.

## SWE-bench Verified: The 2024-2026 Trajectory

Approximate pass@1 milestones on SWE-bench Verified:

| Date | System | Score |
|---|---|---|
| Mar 2024 | Devin (full SWE-bench) | 13.86% |
| Apr 2024 | SWE-Agent + GPT-4 (full) | 12.5% |
| Apr 2024 | AutoCodeRover v1 (Lite) | 19% |
| Nov 2024 | AutoCodeRover v2 | 46.2% |
| Jun 2025 | TRAE (multi-model ensemble) | 75.2% |
| Late 2025 | OpenHands + Claude Sonnet 4.5 | ~72% |
| Late 2025 | Claude Sonnet 4.5 (agentic) | 77.2% |
| Nov 2025 | Gemini 3 Pro + Live-SWE-agent | 77.4% |
| 2026 | Claude Opus 4.8 | 88.6% |
| Jun 2026 | Claude Fable 5 | 95.0% |

Three observations:

1. **The scaffold gap narrowed.** Early systems (SWE-Agent, AutoCodeRover) showed that bespoke ACIs and structured retrieval beat naive shell access by 10x+. By 2025, frontier model + a good open scaffold (OpenHands) closed most of the gap to proprietary systems.
2. **Model capability dominated late.** Once base models crossed ~70% on Verified, scaffold differences shrank to a few percentage points. Architecture matters most when the model is weak; capability matters most when the scaffold is mature.
3. **Saturation is near, and so is the benchmark's lifespan.** SWE-bench Pro and SWE-bench Live (continually refreshed) emerged in 2025-2026 to push past Verified's ceiling and resist contamination from training data.

## Architectural Themes

Across all six systems, four design choices recur:

- **Interface over raw shell** (SWE-Agent's ACI, OpenHands' CodeAct, AutoCodeRover's AST APIs). Curated tool surfaces beat a bare terminal.
- **Sandboxed execution as ground truth.** Every system runs candidate patches against a real test suite or interpreter before submitting; no agent in this generation succeeds by code-review-only reasoning.
- **Orchestrator + specialists vs. single-loop agent.** Magentic-One commits hardest to the multi-agent factoring; OpenHands and SWE-Agent stay single-agent with rich tools. The empirical evidence for which wins on SWE-bench is ambiguous - the highest scores so far come from single-agent loops with strong models.
- **Cloud-parallel task execution.** Codex Cloud and Devin both bet on many isolated sandboxes running concurrently as the productization story, with PRs as the unit of delivery.

## Open Problems

Three remain unresolved at the time of writing:

1. **Real-world vs. benchmark gap.** Independent reports on Devin (~14-15% complex task completion) suggest SWE-bench Verified scores overstate field performance on messy, multi-repo, under-specified tasks. SWE-bench Pro is the current attempt to measure this honestly.
2. **Cost-per-task discipline.** AutoCodeRover at <$0.70/task vs. Claude-Opus-driven agents at multi-dollar trajectories is a 10x+ economic spread that benchmarks rarely surface.
3. **Trust and verification.** None of these systems ship with strong guarantees that a passing patch is *correct* rather than test-coverage-shaped. The next benchmark generation (SWE-bench Pro, SWE-rebench) treats this as the central problem.

## Sources

- [SWE-agent: Agent-Computer Interfaces Enable Automated Software Engineering (arXiv 2405.15793)](https://arxiv.org/abs/2405.15793)
- [SWE-agent GitHub - Princeton/Stanford](https://github.com/SWE-agent/SWE-agent)
- [AutoCodeRover GitHub](https://github.com/AutoCodeRoverSG/auto-code-rover)
- [SpecRover: Code Intent Extraction via LLMs (arXiv 2408.02232)](https://arxiv.org/pdf/2408.02232)
- [The OpenHands Software Agent SDK (arXiv 2511.03690)](https://arxiv.org/html/2511.03690v1)
- [OpenHands: An Open Platform for AI Software Developers (OpenReview)](https://openreview.net/forum?id=OJd3ayDDoF)
- [Magentic-One: A Generalist Multi-Agent System (arXiv 2411.04468)](https://arxiv.org/html/2411.04468v1)
- [Magentic-One - Microsoft Research](https://www.microsoft.com/en-us/research/articles/magentic-one-a-generalist-multi-agent-system-for-solving-complex-tasks/)
- [Introducing Codex - OpenAI](https://openai.com/index/introducing-codex/)
- [Introducing upgrades to Codex - OpenAI](https://openai.com/index/introducing-upgrades-to-codex/)
- [Introducing SWE-bench Verified - OpenAI](https://openai.com/index/introducing-swe-bench-verified/)
- [Devin AI Review - OpenAIToolsHub](https://www.openaitoolshub.org/en/blog/devin-ai-review)
- [Agent-Native Development: Devin 2.0 Technical Design](https://medium.com/@takafumi.endo/agent-native-development-a-deep-dive-into-devin-2-0s-technical-design-3451587d23c0)
- [Dissecting the SWE-Bench Leaderboards (arXiv 2506.17208)](https://arxiv.org/abs/2506.17208)
- [SWE-bench Verified Official Leaderboard](https://www.swebench.com/verified.html)
- [Live-SWE-agent Leaderboard](https://live-swe-agent.github.io/)
- [SWE-Bench Pro Leaderboard](https://www.morphllm.com/swe-bench-pro)
