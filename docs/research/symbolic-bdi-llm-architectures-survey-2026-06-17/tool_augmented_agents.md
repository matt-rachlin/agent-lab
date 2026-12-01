---
doc_id: symbolic-bdi-llm-architectures-survey-2026-06-17-tool-augmented-agents
title: 'Tool-Augmented LLM Architectures: A Research Synthesis (2022-2026)'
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

# Tool-Augmented LLM Architectures: A Research Synthesis (2022-2026)

## 1. Introduction and Framing

Tool augmentation transforms large language models from closed text generators into agents that can read external state, perform calculations, query APIs, and execute code. The field has progressed in roughly three waves: (a) early **prompting-based** approaches that taught models to interleave reasoning with tool calls via in-context demonstrations, (b) **self-supervised tool learning** approaches that distilled tool use into model weights, and (c) **standardized protocol** approaches (function calling, MCP) that turned tool use from a research artifact into production infrastructure. This synthesis traces the architectural patterns, surveys empirical results from 2024-2026, and identifies open problems relevant to deployable local agents.

## 2. Foundational Architectures (2022-2023)

### MRKL (Modular Reasoning, Knowledge and Language)

MRKL (Karpas et al., AI21 Labs, 2022) introduced the **router-expert** pattern: a neural LM at the center dispatches sub-queries to a collection of discrete "experts" (calculator, knowledge base, search). The router learns *when* to delegate; the experts handle exact computation deterministically. MRKL's contribution was conceptual — it framed tool use as an extensibility mechanism for LLMs, not as a single capability — and seeded the language of "tools" still used today.

### ReAct (Reason + Act)

ReAct (Yao et al., Princeton/Google, ICLR 2023) is the most influential single pattern in the field. It interleaves three token streams: `Thought`, `Action`, `Observation`. The model reasons in natural language about what to do, emits an action (a tool call), and receives an observation that conditions the next thought. ReAct's key empirical finding was that **reasoning and acting are mutually reinforcing**: pure chain-of-thought hallucinated facts; pure act-only loops floundered on multi-step planning; the interleaved trace beat both on HotpotQA and ALFWorld. ReAct remains the default skeleton for prompting-based agents in 2026 — almost every production agent loop is a variant of `(think → act → observe)*`.

### Toolformer

Toolformer (Schick et al., Meta, NeurIPS 2023) took a different path: rather than teach tools through prompts, **teach them through weights**. Toolformer self-supervises tool calls by sampling potential API insertions, executing them, and keeping only insertions whose downstream perplexity improved. A 6.7B Toolformer matched or beat GPT-3 (175B) on math, QA, and translation tasks. The architectural contribution was the **filter-by-utility** training signal — tool calls are kept iff they reduce LM loss on the continuation — which became a template for synthetic tool-use data generation through 2024-2025.

### HuggingGPT (JARVIS)

HuggingGPT (Shen et al., Microsoft/Zhejiang, NeurIPS 2023) generalized tools to **other models**. An LLM controller parses the request, plans a DAG of model invocations across the Hugging Face hub (image captioning, depth estimation, TTS), executes them, and synthesizes results. The architectural lesson: tool calls can be coarse (whole models) as well as fine (single API endpoints), and orchestration over heterogeneous capability is itself a learnable skill. The cost — large LLM controller, expensive routing decisions, brittle JSON DAG generation — limited deployment, but the four-stage pattern (task planning → model selection → execution → response generation) is now standard in agentic frameworks.

## 3. Scaling Tool Repertoires (2023-2024)

### Gorilla

Gorilla (Patil et al., Berkeley, 2023) attacked a specific bottleneck: as the tool catalog grows beyond what fits in context, models hallucinate API signatures. Gorilla fine-tuned LLaMA-7B on a corpus of 1,645 ML APIs (TorchHub, TFHub, HuggingFace) and introduced **retrieval-aware training** — at training time the model sees retrieved docs interleaved with the call, so at inference it can ground calls in retrieved (potentially updated) signatures rather than memorized ones. Gorilla beat GPT-4 on API hallucination rate on its benchmark, demonstrating that small specialized models can dominate frontier general models on narrow tool-use distributions when training data and retrieval are aligned.

### ToolLLM and ToolBench

ToolLLM (Qin et al., Tsinghua, ICLR 2024) scaled the tool catalog by an order of magnitude: 16,464 real-world REST APIs across 49 categories, sourced from RapidAPI. Two architectural contributions matter:

1. **DFSDT (Depth-First Search-based Decision Tree)** replaces ReAct's linear trace with explicit search — when an action fails or returns poor signal, the model backtracks rather than blundering forward. This is meaningful because pure ReAct loops are myopic; they commit to a tool call before seeing whether it works.
2. **ToolEval** introduced GPT-4-judged pass rate and win rate against ChatGPT as evaluation primitives. Subsequent benchmarks (BFCL, API-Bank, MetaTool) refined this, but the LLM-judge-as-eval paradigm anchored here.

ToolLLaMA (a LLaMA-2 fine-tuned on ToolBench traces) matched GPT-4's tool-use pass rate on unseen APIs — another datapoint for specialization beating scale in tool domains.

## 4. The Function Calling Era (2023-Present)

OpenAI's function calling release (June 2023, refined into the "tools" API in late 2023) collapsed much of the prompt-engineering scaffolding into a **structured-output** primitive. Architecturally the model is trained (via fine-tuning) to emit a typed call (name + JSON arguments matching a provided schema) in a dedicated channel rather than freeform text. The runtime parses, executes, and feeds results back in a `tool` role.

Why this mattered architecturally:

- **Type-checked surface area.** JSON schema in, JSON out. Eliminates the regex-the-action-out-of-the-thought brittleness ReAct prompts suffered from.
- **Parallel tool calls.** Late-2023 versions emit multiple calls per turn, exploiting independence (e.g., look up weather and stock price simultaneously).
- **Tool-choice control.** Callers can force a specific tool, force *some* tool, or leave it to the model — a small API but it enables reliable orchestrator patterns.

Anthropic's tool use API (released in beta May 2024, GA August 2024) followed the same shape with one consequential difference: tool definitions can be **cached** via prompt caching, lowering the per-call cost of large catalogs by 80-90% — a critical economic enabler for agents with hundreds of tools.

**Berkeley Function-Calling Leaderboard (BFCL)** has become the de facto eval. V3 (2024) and V4 (2025) added multi-turn, multi-step, and long-horizon evaluation. As of late 2025/early 2026, frontier closed models (Claude Opus/Sonnet, GPT-4.x/5, Gemini 2.x) score in the high 80s to low 90s on overall accuracy, while open models (Qwen2.5/3, Llama 3.x/4, Hermes, xLAM) close the gap to within 3-5 points on single-turn calls but lag 8-15 points on multi-turn dialogues and irrelevance detection (knowing when *not* to call a tool).

## 5. Model Context Protocol (MCP)

MCP, introduced by Anthropic in November 2024, is the architectural inflection of the current period. It is not a model capability — it is a **transport and discovery protocol** that decouples tool implementations from agent runtimes. The architecture:

- **MCP servers** expose `resources` (read-only data, URI-addressed), `tools` (callable functions with JSON schema), and `prompts` (parameterized templates) over a stdio or HTTP+SSE transport.
- **MCP clients** (the agent runtime) discover servers, list capabilities, and dispatch calls. Discovery is dynamic — a client can list tools at startup and re-list on change notifications.
- **Schemas are JSON Schema** — same surface area as function calling, so any function-calling-trained model can drive MCP without retraining.

Adoption through 2025-2026 has been broad: OpenAI added MCP client support to Agents SDK and ChatGPT desktop (early 2025); Google added MCP to Gemini SDK; cursor, Zed, Windsurf, and Claude Code integrated as clients; the registry of community servers crossed several thousand by mid-2025. The architectural significance is that **tool catalogs are now distributable artifacts** — a team can ship an MCP server for its internal API and any agent can consume it without bespoke integration. For local-first deployment this matters because stdio-transport MCP servers run as ordinary subprocesses with no network surface.

Open issues with MCP as of 2026: authorization (the spec added OAuth 2.1 support in 2025 but ecosystem coverage is uneven), tool-call cost when a single agent connects 20+ servers exposing 200+ tools (context bloat, tool-choice degradation), and supply-chain trust (community MCP servers are arbitrary code).

## 6. Empirical Themes 2024-2026

**Capability vs. selection.** The dominant failure mode at scale is no longer the model getting the JSON wrong — it's choosing the wrong tool or invoking a tool when none was needed. BFCL's "irrelevance" subscore and Tau-bench's tool-confusion analyses (2024-2025) show that even frontier models fire spurious calls 5-15% of the time, and the rate scales with catalog size. Architectures that pre-filter the catalog via retrieval (RAG-over-tools, sometimes called Tool-RAG or ToolkenGPT-style approaches) consistently outperform raw all-tools-in-context for catalogs above ~50 tools.

**Multi-turn degradation.** Long-horizon agent tasks (Tau-bench, SWE-bench Agent, GAIA, MLE-Bench) reveal a steep dropoff: a model that scores 90% on single-call accuracy may score 30-50% on a 20-step task. Compounding error is the proximate cause; pre-2025 mitigations were better prompting and replanning, 2025-2026 mitigations are RL-from-execution-feedback (DeepSeek-R1-style) and verifier models that intercept bad calls before execution.

**Specialization still wins narrowly.** Gorilla's 2023 result has replicated in 2024-2025: Hermes-2-Pro, xLAM-8x7B, ToolACE-8B, and similar small specialized models match or beat frontier closed models on their training distributions while being 10-100x cheaper. Generalization to held-out APIs is where the gap remains. For local-agent deployment on consumer hardware (the lab's frame: one 12 GB GPU), this is the most actionable finding — a fine-tuned 7-14B model with retrieval-augmented tool docs can plausibly match GPT-4-class behavior on a fixed enterprise API set.

**Process supervision and verifier models.** The 2025 wave introduced explicit verifier models (e.g., constitutional verifiers, tool-output critics, process reward models trained on step-level human or LLM labels) sitting between the agent and tool execution. Architecturally this re-introduces a control plane: the agent proposes, the verifier accepts/rejects, and tool execution is gated. This composes with ReAct (verifier between Thought and Action) and with function calling (verifier between emission and dispatch).

**Computer use / GUI agents.** Anthropic's computer-use beta (October 2024), OpenAI's Operator (January 2025), and Google's Project Mariner pushed tool use into the screen-pixel domain. Architecturally these are still ReAct-shaped loops, but the action space is `screenshot → reasoning → mouse/keyboard event`, and the observation space is a screen pixel buffer plus an accessibility tree. The empirical bottleneck is grounding (correctly identifying UI element coordinates), addressed by either visual-grounding-specialized vision encoders or accessibility-tree fallbacks.

## 7. Architectural Patterns Cheatsheet

| Pattern | Where it fits | Strengths | Weaknesses |
|---|---|---|---|
| ReAct loop | Default single-agent skeleton | Simple, debuggable, model-agnostic | Myopic, no backtracking |
| Function calling / typed tool use | Production primitive layered under any pattern | Type safety, parallel calls, ecosystem support | Requires trained model; schema bloat |
| MCP (transport) | Cross-process / cross-vendor tool distribution | Decoupled deployment, dynamic discovery | Auth maturity, catalog bloat |
| Router (MRKL/HuggingGPT) | Heterogeneous expert orchestration | Cleanly separates skills | Routing errors propagate |
| Search-based (DFSDT/Tree-of-Thought) | Long-horizon tasks with reversible actions | Recovers from bad calls | Token-expensive |
| Retrieval-augmented tool selection | Catalogs >50 tools | Bounds context, improves selection | Retriever quality dominates |
| Verifier-gated execution | Safety-critical or expensive tool calls | Reduces blast radius of bad calls | Latency, verifier as new failure point |
| Specialized fine-tune (Gorilla/Toolformer) | Fixed catalog, cost-sensitive deploy | Matches frontier on distribution | Hard to generalize/update |

## 8. Implications for Deployable Local Agents

Synthesizing for the lab's hardware envelope (12 GB VRAM, bf16, no FP8) and goal (deployable local agents):

1. **MCP as the integration substrate.** Tool surfaces should be MCP servers, not bespoke Python imports. This decouples the model from the catalog and matches where the ecosystem is headed.
2. **Function-calling-trained 7-14B base, fine-tuned per deployment.** Qwen2.5/3-Coder, Hermes-3, or xLAM-class models are the realistic local ceiling. A retrieval-over-tool-docs layer is required once the catalog exceeds ~30 tools.
3. **Verifier in the loop for any tool with side effects.** A small (1-3B) classifier or a constitutional rule check is sufficient and runs on CPU.
4. **Pre-registration discipline (ADR-004) applies doubly to agent evals.** Single-seed BFCL scores are noise; pass^k with N≥8 across a stratified task mix is the only credible signal at this scale.
5. **Avoid the multi-turn cliff.** If a task requires more than ~10 tool calls, build in checkpointing / replanning rather than relying on the base model's long-horizon coherence.

The field is converging on **typed tool use + retrieval + verifier + MCP transport** as the standard stack. The interesting research frontier in 2026 is not "can we make models call tools" — that is solved — but the long-horizon, multi-turn, multi-agent regime where compounding error and tool catalog scale interact, and the specialization-versus-generalization tradeoff for narrow deployments.

Sources: Karpas et al. 2022 (MRKL); Yao et al. 2023 (ReAct); Schick et al. 2023 (Toolformer); Shen et al. 2023 (HuggingGPT); Patil et al. 2023 (Gorilla); Qin et al. 2024 (ToolLLM); BFCL v3/v4 reports; Anthropic MCP spec (modelcontextprotocol.io); Tau-bench (Sierra, 2024); GAIA (Meta, 2023); SWE-bench Verified (2024).
