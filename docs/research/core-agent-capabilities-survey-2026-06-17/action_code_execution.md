---
doc_id: core-agent-capabilities-survey-2026-06-17-action-code-execution
title: 'action_code_execution'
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

# action_code_execution

I have enough material. Let me synthesize.

# Code-as-Action: A Research Survey (2024–2026)

## 1. The core idea and why it matters

"Code-as-action" is the architectural decision to make the LLM agent's atomic action a **block of executable code**, rather than a JSON tool-call dictionary. The model writes a Python (or JavaScript) snippet against a pre-imported set of tool functions; a sandboxed interpreter runs it; results — printed output, errors, return values — feed back into the next turn. The agent's action space is no longer the cross-product of `{tool} × {arg-shape}` but the full expressive surface of a programming language: loops, conditionals, local variables, library calls, exception handling, and composition.

The intellectual lineage is three-stranded and converged around 2023–2024:

- **PAL (Program-Aided Language Models)**, Gao et al., ICML 2023 (arXiv:2211.10435). LLM generates a Python program as its reasoning chain and offloads execution to an interpreter — solving the "decomposition correct, arithmetic wrong" failure of chain-of-thought. PAL with Codex beat PaLM-540B chain-of-thought on GSM8K by +15 points absolute.
- **Code as Policies**, Liang et al., ICRA 2023 (arXiv:2209.07753). Same shape, embodied target. LLMs synthesize robot policy code that calls perception/control primitives, uses NumPy/Shapely for geometry, and can recursively define helper functions ("hierarchical code-gen"). Demonstrated reactive controllers and waypoint-based pick-and-place on real robots.
- **ViperGPT**, Surís, Menon & Vondrick, ICCV 2023 (arXiv:2303.08128). Visual QA via generated Python that composes vision-language modules (`find`, `compute_depth`, etc.) plus interpreter logic. Zero-shot SOTA on several VQA benchmarks with no task-specific training.

These three established the empirical pattern: **when a problem benefits from composition (control flow, arithmetic, intermediate variables, library reuse), generating code is more accurate, more interpretable, and more sample-efficient than JSON tool-calling or pure natural-language reasoning.**

## 2. CodeAct: the canonical formalization

Wang et al., *Executable Code Actions Elicit Better LLM Agents* (ICML 2024, arXiv:2402.01030, github.com/xingyaoww/code-act) generalized the pattern from reasoning/robotics/vision into a unified **agent action space**. Three findings drive everything downstream:

1. Across 17 LLMs on API-Bank and the authors' M³ToolEval, CodeAct beats text and JSON action formats by **up to ~20 percentage points in task success**.
2. It needs **~30% fewer turns** for equivalent tasks. Since LLM calls usually dominate agent cost, that maps near-linearly to a 30% cost reduction.
3. The advantage compounds with multi-turn interaction: the model can `import` libraries it wasn't told about, observe a stack trace, and self-debug.

Wang et al. also released **CodeActInstruct** (7k multi-turn trajectories) and **CodeActAgent** (Llama2/Mistral fine-tunes), establishing that the format is trainable, not just promptable.

## 3. Why code beats JSON tool-calls — mechanistic reasons

Four mechanisms recur across the 2024–2026 literature:

- **Composition collapse.** A "fetch N items, filter, call subroutine on each" task is one snippet in code (one model turn) and N+2 turns in JSON. With JSON, the whole intermediate list also re-enters the context window on every turn. This is the single largest driver of both the step-count and accuracy delta.
- **Pre-training alignment.** Modern LLMs see vastly more Python than they see any one tool-calling JSON schema. Code is, in effect, the format LLMs *want* to emit. Hugging Face's `structured-codeagent` post (May 2025) reports that even forcing the *thought + code* output into a JSON wrapper preserves the code-action win while improving parse reliability.
- **State stays out of context.** Intermediate values live as Python variables in the sandbox. Only the printed summary lands in the model's context, keeping turn-over-turn context spend roughly flat.
- **Self-correction loop is native.** A failed step is a traceback the model has seen in its pre-training corpus. Repair is in-distribution behavior, not a custom retry protocol.

## 4. Empirical evidence beyond CodeAct

- **smolagents / Transformers Agents** (HF, 2024–2025). Their `CodeAgent` scored **44.2% on GAIA validation, 33.3% on the hidden test set** (#1 val, #2 test) using GPT-4o without fine-tuning, beating the Autogen multi-agent system. The library directly reports the **30% step reduction** claim on their internal `agents_medium_benchmark_2`. Crucially, open-source models running as CodeAgents become competitive with closed-source models running as ToolCallingAgents — format choice is a meaningful capability multiplier.
- **CodeAgents + structured outputs** (HF blog, May 2025). On GAIA, MATH, SimpleQA, and Frames, JSON-wrapped code agents (`{thoughts, code}`) consistently outperformed both pure-JSON tool agents and unstructured code agents for capable models.
- **CodeTool** (ACL 2025, aclanthology.org/2025.acl-long.895). Adds process-reward supervision over stepwise code generation, explicitly arguing that single-pass code generation lacks intermediate-step supervision; their PRM-trained variant outperforms one-shot code and JSON baselines on ToolBench-style tasks.
- **ToolCoder** (ACL 2025, aclanthology.org/2025.acl-long.874). Reformulates tool learning as code generation with software-engineering-style iterative refinement; reports gains over ReAct, Chameleon, and RestGPT on multi-step tasks.

The benchmark direction is consistent: as task length, branching factor, and tool composition grow, code-action's lead widens.

## 5. 2026: code-as-action goes into production

Three near-simultaneous productizations cemented the pattern:

- **Anthropic — Programmatic Tool Calling.** Beta API where the model emits Python that runs in a managed container; tool calls inside the script include a `caller` field so the application routes results back into the container, not the model context. The `allowed_callers` opt-in is per-tool, with ~4.5-minute container expiry. This is CodeAct with a managed sandbox and explicit caller provenance.
- **Cloudflare — Code Mode for MCP** (blog.cloudflare.com/code-mode-mcp, Feb 2026; github.com/cloudflare/mcp). The Cloudflare MCP server exposes their *entire ~2,500-endpoint API* through just two tools, `search()` and `execute()`, that take JavaScript snippets run in Dynamic Worker sandboxes. Their published token comparison (the most extreme datapoint in the field):
  - Native MCP, full schemas: 2,594 tools, **~1,170,000 input tokens**
  - Native MCP, required-params-only: 2,594 tools, ~244,000 tokens
  - Code Mode: 2 tools, **~1,069 tokens** — a **99.9% reduction**.

  In March 2026 Cloudflare turned Code Mode *on by default* for MCP server portals, packaging the upstream tool list as typed `codemode.*` methods rather than tool definitions.
- **smolagents and freeact** as open-source instantiations. `freeact` (gradion-ai/freeact, Dec 2024) explicitly markets "MCP code mode": it generates typed Python APIs from MCP server schemas at session start, lets the agent compose them in code, and persists successful snippets as reusable tools — agent experience becoming executable knowledge.
- **Google ADK** has an open issue (google/adk-python #4198, Jan 2026) to add a first-class `CodingAgent` that emits `tool_code` blocks and executes in a Docker sandbox, with the framing that adding a code-execution tool to a JSON agent is *not* the same as making code the primary action channel.

## 6. When code-as-action wins, and when it doesn't

Three years of papers + production reports converge on a sharp characterization:

**Code-as-action wins when:**
- The workflow needs **loops, conditionals, or aggregation** over tool results before the next decision.
- Tools are numerous and would otherwise blow the context budget on schemas (Cloudflare-style tool sprawl).
- Intermediate results are **large or numerous** and shouldn't pollute the model's context (data analysis, log scraping, file processing).
- The task naturally **composes** library calls (NumPy, Shapely, pandas, vision modules — Code as Policies, ViperGPT, CodeActAgent).
- The reasoning is **arithmetic/symbolic** and the LLM is a known bad calculator (PAL's original argument).

**Code-as-action does not earn its complexity when:**
- The agent orchestrates a small, fixed number of well-defined API calls in a known order — pure JSON tool calls are simpler, safer, and roughly as accurate.
- Each step's output is small and the next step's argument shape is constrained — schema-driven JSON gives you free validation.
- The execution environment can't host a meaningful sandbox.

Both Skyflo's PTC writeup (Nov 2025) and the agent-patterns catalog frame it the same way: **PTC complements rather than replaces direct tool calls.** The standing recommendation is *direct JSON for atomic operations, code for orchestration.*

## 7. Safety surface — the real cost

Arbitrary code execution is a meaningfully larger attack surface than typed JSON tool calls. The 2024–2026 production designs converge on a common envelope:

- **Sandboxed interpreter** (Docker, gVisor, Cloudflare Workers, E2B, Modal, ipybox, IPython kernel-per-session).
- **Import allowlist** plus AST-walking interpreters (smolagents executes the AST directly rather than `exec()`'ing).
- **Tool-only IO**: generated code cannot make arbitrary network or filesystem calls; only the pre-injected tool functions reach outside.
- **Resource caps**: per-script timeout, max tool invocations, memory/CPU bounds.
- **Read-only by default**; write tools require explicit opt-in (Anthropic's `allowed_callers`, Cloudflare's outbound restrictions, freeact's per-action approval).
- **Credentials never enter the user code isolate** (Cloudflare passes API tokens via Worker props, not into the generated script's environment).

## 8. Open questions in 2026

- **Process supervision for code actions.** CodeTool and ToolCoder both argue that single-pass code generation is brittle; PRM-supervised stepwise code is the active frontier.
- **DSL vs. full Python.** Code as Policies used full Python with library access; many production deployments restrict to a curated DSL for safety. The tradeoff between expressiveness and attack surface is unresolved.
- **Server-side vs. client-side code mode.** Cloudflare's server-side approach (March 2026) keeps execution off the agent host but constrains composition across servers; Anthropic's client-side container preserves composition but pushes sandbox responsibility onto the application.
- **Long-context "code-as-environment-query"** scaffolds — treating a large input (repo tree, log corpus) as an external environment the agent queries via code rather than ingesting — is the bridge between code-as-action and long-context agentic workloads, and is the explicit framing in the ADK proposal.

## Key references

- Wang et al., *Executable Code Actions Elicit Better LLM Agents*, ICML 2024 — arXiv:2402.01030
- Gao et al., *PAL: Program-aided Language Models*, ICML 2023 — arXiv:2211.10435
- Liang et al., *Code as Policies*, ICRA 2023 — arXiv:2209.07753
- Surís et al., *ViperGPT*, ICCV 2023 — arXiv:2303.08128
- HF, *Beating GAIA with Transformers Code Agents*, July 2024 — huggingface.co/blog/beating-gaia
- HF, *CodeAgents + Structure*, May 2025 — huggingface.co/blog/structured-codeagent
- Cloudflare, *Code Mode: give agents an entire API in 1,000 tokens*, Feb 2026 — blog.cloudflare.com/code-mode-mcp
- CodeTool — ACL 2025 (aclanthology.org/2025.acl-long.895); ToolCoder — ACL 2025 (aclanthology.org/2025.acl-long.874)
- smolagents — github.com/huggingface/smolagents; freeact — github.com/gradion-ai/freeact
