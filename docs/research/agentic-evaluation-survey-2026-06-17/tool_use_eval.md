---
doc_id: agentic-evaluation-survey-2026-06-17-tool-use-eval
title: 'tool_use_eval'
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

# tool_use_eval

I have sufficient material. Let me synthesize the report.

## Phase 5: Synthesis

---

# Tool-Use / Function-Calling Evaluation: State of Play, 2024–2026

Building local agents means picking a benchmark that actually correlates with what the agent has to do. The benchmark landscape has fragmented across at least three axes — *what counts as a tool call*, *how the call is scored*, and *whether the agent gets to take more than one turn*. None of the popular leaderboards measure all three well, and the saturation pattern on the easy categories has pushed serious work toward agentic, multi-turn, and MCP-flavored evals over the last 18 months.

## BFCL: the default, evolving fast

The **Berkeley Function Calling Leaderboard** is the de-facto reference. Its evolution tracks how the field's conception of "function calling" widened from a one-shot decoding problem into an agent problem.

**v1 → v3** built out the static taxonomy: simple, multiple, parallel, parallel-multiple, irrelevance detection, and language coverage (Python, Java, JavaScript). Scoring split into AST checking — does the parsed call match function name, arg names, and types — and execution checking, where calls are actually invoked against REST endpoints and the response compared to ground truth.

**v3 (Sept 2024)** added the multi-turn block: 800 tasks across four challenge types — *Base, Miss Func, Miss Param, Long Context* — totaling 4,441 scenarios. Miss-Func tests whether the model picks the right tool when only some of the relevant ones are visible. Miss-Param tests whether the agent asks for missing arguments instead of hallucinating defaults. Scoring shifted to **state-based**: instead of matching the execution path exactly, the framework compares the final state of a mock environment (private `_`-prefixed attributes excluded) against the gold state, allowing multiple valid trajectories. Response-based scoring checks whether a generated call contains a minimal viable subset of the gold call.

**v4** is the current revision and explicitly reframes BFCL as a *holistic agent eval*. The composite score weights Agentic at 40%, Multi-Turn at 30%, Live at 10%, and the legacy non-live AST/exec subsets fill the remainder. The "Live" category uses real user-contributed function signatures harvested after model-training cutoffs, partly to push back on contamination.

**What BFCL gets right.** It's the only public eval that systematically tests *irrelevance detection* — whether the model abstains from calling a function when none apply — alongside positive cases. Multi-turn state-based scoring is a real methodological advance over response matching. The Live and Agentic shifts attack the saturation criticism head-on.

**Where it bleeds.** Databricks' detailed audit found that several legacy categories are saturated, several models on the public leaderboard ran with **bespoke parsing and Temperature 0.7** while standardized runs at T=0 score up to **10 points lower** — a substantial chunk of the score gap between competitive models is parsing, not capability. The irrelevance category, as originally designed, only includes negative cases; a degenerate model that refuses to call anything scores 100% on it. Models are highly sensitive to schema indentation. Treat BFCL deltas under ~3 points as noise.

## ToolBench / StableToolBench: the real-API problem

**ToolBench** (Tsinghua/OpenBMB ToolLLM, 2023, refreshed through 2025) tried the opposite design: 16,000+ real REST APIs from RapidAPI, multi-step trajectories collected by DFS-style tool-use search with GPT-4, evaluated with `Pass Rate` and `Win Rate` against a GPT-4 judge.

The benchmark hit two structural failures that anyone designing in this space should internalize:

1. **API rot.** A 2024 audit found only **44.4% of API calls succeeded** — endpoints expired, auth broke, response schemas drifted. Reproducibility collapsed; models tested six months apart faced different worlds.
2. **Judge variance.** Pass/Win rates relied on GPT-4 as a judge under ambiguous "unsolvable" labels. Re-running the same model produced score swings across CoT and DFS-DT prompting that exceeded real capability gaps. As much as **50% of original queries and 75% of trajectories** were flagged as incomplete or hallucinated in later audits.

**StableToolBench** (2024) fixed both. It interposes a virtual API server: cache → real call → GPT-4-Turbo simulation as fallback. It pre-filters tasks with a three-judge consensus (GPT-4 + Gemini Pro + Claude 2) for solvability, and replaces Pass/Win with SoPR/SoWR (Solvable Pass/Win Rate). Ablations show the virtual server holds metrics stable when 50% of upstream APIs are killed — the original benchmark does not. **If you want a long-horizon real-API style eval, use StableToolBench, not raw ToolBench.**

## Nexus (NFCL): narrow but reproducible

Nexusflow's **Nexus Function Calling Leaderboard** ships with NexusRaven and covers single function, parallel (multiple disjoint), and nested function calls across nine human-curated task families based on real APIs (CVECPE, NVDLibrary, VirusTotal, OTX, PlacesAPI, ClimateAPI, plus internal). One task is held out to limit overfit. Scoring is **string-match against a target call**.

Strengths: human-written queries, executable verification, parallel + nested call coverage, model weights released alongside the benchmark.

Weaknesses spelled out by the Databricks audit:

- **Exact string matching** generates false negatives whenever a semantically correct call differs in argument order or formatting.
- **No irrelevance detection.** Every example expects a call, so models that always emit something pay no penalty for hallucination.
- **Nested calls are unusual.** Most production patterns handle nesting as a multi-turn dialogue instead. High nested-call performance on NFCL does not predict practical utility.
- **Benchmark disagreement is large.** NFCL's top model scores only ~68% on BFCL. Use NFCL as a secondary signal, not a primary one.

## MCP-Bench and the MCP eval cluster

The **Model Context Protocol** ecosystem produced its own benchmark family in late 2025. **MCP-Bench** (Accenture, August 2025) connects an LLM to **28 live MCP servers exposing 250 tools** across finance, travel, scientific computing, and academic search. The defining design choice: each server bundles complementary tools, so tasks naturally require cross-tool input/output coupling.

Evaluation has three layers: tool-level schema understanding, trajectory-level planning, and end-to-end task completion. Critically, tasks use **fuzzy instructions without explicit tool names** — the agent must retrieve the right tool from a large pool given only natural-language intent. This directly tests the failure mode that emission/accuracy splits miss: a model that calls *some* tool perfectly still fails if it called the *wrong* tool.

Complementary benchmarks fill out the design space:

- **MCP-Universe** — live MCP servers, agent loops.
- **MCP-RADAR** — multi-dimensional metrics (correctness, efficiency, robustness).
- **MCPWorld** — hybrid API + GUI tasks.
- **MCPToolBench++** — scaled to thousands of MCP servers with a fine-grained error taxonomy.
- **MCPAgentBench** — real-world MCP definitions, 2026.
- **MCPSecBench** — adversarial/security testing of MCP tool surfaces.

MCP-Bench is the right pick if your deployment target is itself an MCP agent. The live-server design means scores will drift exactly as ToolBench did — budget for re-runs.

## Cross-cutting methodology

### Emission vs accuracy

The single most useful framing for picking a benchmark. Tool-use performance decomposes into three near-independent skills:

1. **Emission** — does the model emit a tool call at all when it should?
2. **Selection** — does it pick the right tool?
3. **Argument accuracy** — is the structured payload correct (names, types, values)?

Pure AST/string-match scoring conflates all three into one binary pass. BFCL v1–v2 mostly do this. BFCL v3+ partly separates (1) via the irrelevance category and (3) via Miss-Param. MCP-Bench's fuzzy-task design isolates (2). None of them cleanly reports the three numbers separately, so you typically have to compute the breakdown yourself from per-example results. If you only have time for one diagnostic on a candidate model, run BFCL irrelevance + a fuzzy-tool-selection slice.

### AST vs execution

AST matching is fast, deterministic, and offline, but punishes semantically equivalent calls (alternate arg order, default values written vs implied, equivalent enum strings). Execution scoring catches semantic equivalence and surfaces real API failure modes, but couples scores to API uptime — the ToolBench rot story. State-based scoring (BFCL v3 multi-turn) is the cleanest compromise for offline evals: it runs a simulated environment that doesn't rot and credits any path that reaches the right state.

### Single-turn vs multi-turn

Single-turn AST tests answer "can your model fill in a JSON schema." That skill is largely solved at the frontier and well-approximated by small fine-tuned models. Multi-turn (BFCL v3, MCP-Bench) tests something different: state tracking, clarification-asking, and recovery. Performance gaps between top models on multi-turn are larger and more correlated with downstream agent utility than single-turn deltas.

A documented multi-turn failure mode: context degradation past 5–6 turns even on frontier models, with error propagation compounding across dialogue turns. If your agent has long sessions, eval at length distributions matching deployment, not at the benchmark median.

### Hallucination / irrelevance

Only BFCL tests this in the headline number. If you care about a deployed agent's "doesn't make stuff up" rate, you must either use BFCL's irrelevance slice or add an explicit no-tool subset to whatever eval you pick. CONFETTI and CRITICTOOL (2025) extend this into self-critique and error-recovery scenarios.

### Parallel and multiple

BFCL distinguishes *Multiple* (one of N) from *Parallel* (N simultaneous calls) from *Parallel-Multiple*. NFCL covers parallel and nested. Models that handle Simple and Multiple well frequently collapse on Parallel because they generate one call, get a response, and forget the rest of the intent. If your deployment involves agent loops with branching tool fan-out, eval on Parallel-Multiple specifically.

### Contamination, format sensitivity, gaming

The contamination problem is real and being formalized: **FuncBenchGen** (2025) generates synthetic contamination-free tasks with controllable difficulty as a counter-measure. BFCL v2 onward filters via enterprise-contributed signatures and the Live category uses post-cutoff data. None of this fully resolves the issue — when a leaderboard determines market position, training data selection drifts toward it.

Three practical gotchas:

- **Indentation and JSON schema formatting** swing scores by single-digit percentages — fix one format across all candidates before comparing.
- **Temperature 0.7 vs 0 swings scores up to 10%** on BFCL. Always cite temperature.
- **Bespoke per-model parsing** in BFCL's reference code makes raw leaderboard numbers non-comparable across families. Re-run yourself under a single parser.

## Picking an eval for a local agent

Concrete recommendations for the local-agent-on-12GB use case:

- **Smoke test for any new local model:** BFCL v3 single-turn AST + irrelevance. Five minutes, catches the basics.
- **Pre-FT baseline / post-FT regression:** BFCL v3 multi-turn (Base + Miss-Param + Long Context). State-based scoring tolerates equivalent paths and won't rot.
- **Agentic deployment target:** BFCL v4 Agentic + MCP-Bench if your stack is MCP. Budget weekly re-runs because both rely on live infrastructure.
- **Stress test for hallucinated tool calls:** BFCL irrelevance + a held-out fuzzy-instruction set you build yourself, n≥100 stratified by category to clear the contamination-probe bar in ADR-004's amendment.
- **Avoid as primary signal:** Raw ToolBench (rotted), NFCL (string-match brittleness, no irrelevance), any single eval whose top score depends on bespoke parsing.

Skip the leaderboards as a ship gate. For deployable agents, build a held-out eval against your actual tool surface, pre-register it before model selection, and report emission, selection, and argument accuracy as three numbers. Treat public benchmarks as triangulation, not verdict.

---

## Sources

- [BFCL v4 leaderboard (Gorilla, UC Berkeley)](https://gorilla.cs.berkeley.edu/leaderboard.html)
- [BFCL paper — OpenReview](https://openreview.net/forum?id=2GmDdhBdDk)
- [BFCL paper — PMLR Proceedings 2025](https://proceedings.mlr.press/v267/patil25a.html)
- [BFCL V3 Multi-turn Benchmark explainer](https://www.emergentmind.com/topics/bfcl-v3-multi-turn-benchmark)
- [BFCL V4 explainer](https://www.emergentmind.com/topics/berkeley-function-calling-leaderboard-v4-bfclv4)
- [BFCL in-depth analysis](https://huggingface.co/datasets/tuandunghcmut/BFCL_v4_information/blob/main/From%20Tool%20Use%20to%20Holistic%20Agent%20Evaluation_%20An%20In-Depth%20Analysis%20of%20the%20Berkeley%20Function%20Calling%20Leaderboard%20(BFCL).md)
- [Databricks — Beyond the Leaderboard: Unpacking Function Calling Evaluation](https://www.databricks.com/blog/unpacking-function-calling-eval)
- [StableToolBench project page](https://zhichengg.github.io/stb.github.io/)
- [StableToolBench paper (arXiv 2403.07714)](https://arxiv.org/html/2403.07714v3)
- [ToolBench evaluation overview](https://www.emergentmind.com/topics/toolbench-evaluation)
- [ToolBench 2.0 — Long-Horizon Tool Use](https://www.researchgate.net/publication/397170082_ToolBench_20_Evaluating_Long-Horizon_and_Multi-Step_Tool_Use_in_LLMs)
- [Nexus Function Calling Leaderboard (HF Space)](https://huggingface.co/spaces/Nexusflow/Nexus_Function_Calling_Leaderboard)
- [NexusRaven-V2 repository](https://github.com/nexusflowai/NexusRaven-V2)
- [MCP-Bench (Accenture) repository](https://github.com/Accenture/mcp-bench)
- [MCP-Bench paper (arXiv 2508.20453)](https://arxiv.org/abs/2508.20453)
- [MCPToolBench++ (arXiv 2508.07575)](https://arxiv.org/pdf/2508.07575)
- [MCPAgentBench (arXiv 2512.24565)](https://arxiv.org/abs/2512.24565)
- [MCPSecBench (arXiv 2508.13220)](https://arxiv.org/pdf/2508.13220)
- [CRITICTOOL — self-critique in tool-calling errors](https://arxiv.org/pdf/2506.13977)
- [CONFETTI — Conversational Function-Calling Evaluation](https://arxiv.org/pdf/2506.01859)
- [Towards Reliable Benchmarking — contamination](https://arxiv.org/pdf/2509.26553)
- [Evaluating Tool Calling Capabilities — literature review (Quotient AI)](https://blog.quotientai.co/evaluating-tool-calling-capabilities-in-large-language-models-a-literature-review/)
- [LLM Agent eval survey (arXiv 2507.21504)](https://arxiv.org/html/2507.21504v1)
- [Berkeley FCL launch blog post](https://gorilla.cs.berkeley.edu/blogs/8_berkeley_function_calling_leaderboard.html)
