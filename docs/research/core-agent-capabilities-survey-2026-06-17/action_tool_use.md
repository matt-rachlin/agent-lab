---
doc_id: core-agent-capabilities-survey-2026-06-17-action-tool-use
title: 'Tool Use as Agent Action: A Research Survey (2024-2026)'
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

# Tool Use as Agent Action: A Research Survey (2024-2026)

## 1. Framing: Tool Use as the Action Layer

In the canonical reinforcement-learning view of an agent, an action is anything the policy emits that mutates state in the environment. For LLM agents, "tool use" is the operational realization of that action layer: the model's text generation includes a structured token sequence that the orchestrator parses as a function call, dispatches to an external executor (Python interpreter, retrieval index, browser, database, another model), and returns observation tokens back into the context. Everything else — chain-of-thought, planning, reflection — is internal cognition; tool calls are the only mechanism by which the agent actually *acts*.

The 2024-2026 literature has converged on three load-bearing questions: (i) how to **format** the call so the model emits it reliably and the runtime can parse it safely; (ii) how to **discover** which tools exist when the catalog is large or dynamic; and (iii) how to **select** the right tool, with right arguments, at the right step. Benchmarks like BFCL have made (iii) measurable, which has in turn driven a wave of post-training recipes specifically targeting tool-call accuracy.

## 2. Function-Calling Formats: JSON, XML, and the MCP Convergence

### JSON tool calls
OpenAI's June 2023 function-calling API normalized a pattern: the developer supplies a JSON Schema describing each tool, and the model emits a JSON object with `name` and `arguments`. By 2024 this had become the de facto interchange format across OpenAI, Mistral, and most open-weight tool-tuned models (Hermes, NexusRaven, xLAM). The advantage is that JSON Schema is machine-checkable — the runtime can reject malformed calls before dispatch, and constrained decoding libraries (Outlines, XGrammar, lm-format-enforcer) can guarantee the model only emits parseable JSON.

The cost is token-density and brittleness: nested JSON with deep schemas wastes tokens on punctuation and key repetition, and models trained on natural prose sometimes confabulate keys not in the schema, miss required fields, or escape strings incorrectly. Constrained decoding fixes syntactic validity but not semantic appropriateness — a model can emit a syntactically valid call to the wrong tool with hallucinated arguments.

### XML tool calls
Anthropic's Claude models have historically been trained to emit XML-shaped tool calls (`<function_calls><invoke name="..."><parameter name="...">value</parameter></invoke></function_calls>`). XML is more token-efficient for nested structures because closing tags are explicit and the model can stream partial arguments without committing to a complete JSON object. XML also degrades more gracefully under truncation — a partially emitted XML block is easier to recover than a partially emitted JSON object with unbalanced braces. Empirically, Claude's tool-use accuracy on BFCL leaderboards has been consistently top-tier through 2024-2026, which the format choice contributes to (alongside training data).

### Code as tool calls
A parallel line of work — "code agents" — has the model emit executable Python directly instead of a tool-call schema. The runtime executes the code in a sandbox; tools are exposed as Python functions in the execution namespace. This started with PAL/PoT (2022) for math, was generalized by CodeAct (Wang et al., ICML 2024), and is now the default mode for HuggingFace's `smolagents` and several open-source frameworks. The argument is that code is a richer action space than a single function call — the model can compose, branch, and loop in one action — and that LLMs are already heavily trained on code so emission accuracy is high. The cost is that sandboxing is harder than JSON parsing, and the action space is now Turing-complete which complicates safety analysis.

### MCP (Model Context Protocol)
Anthropic released MCP in late 2024 as a standardization layer that sits *above* the format question. MCP defines how a client (the LLM host) discovers, lists, and invokes tools exposed by servers — over stdio or HTTP — using a JSON-RPC 2.0 envelope. The actual model-facing format (JSON vs XML) is still per-model, but MCP normalizes the *runtime contract*: tool schemas are advertised via a `tools/list` RPC, called via `tools/call`, and resources/prompts have their own endpoints. By 2026 MCP has been adopted by Anthropic, OpenAI (via the Agents SDK), Google (Gemini), and the major IDE-integrated coding agents. The strategic effect is to decouple tool ecosystems from model vendors — a community-maintained MCP server for, say, Postgres works with any MCP-aware client. (The harness this session runs in exposes ~50 MCP tools via this protocol.)

## 3. Tool Discovery: Scaling Past the Context Window

When the catalog is small (≤20 tools), every tool's schema fits in the system prompt and discovery is trivial. Real deployments break this assumption fast — enterprise agents may need access to hundreds of internal APIs; open-ecosystem MCP clients may see thousands of tools across registered servers.

### Retrieval-based discovery
ToolLLM (Qin et al., ICLR 2024) curated ToolBench with 16,464 real REST APIs and introduced DFSDT (depth-first search decision tree) for multi-step tool planning. Its discovery mechanism is a retrieval step: an embedding model indexes tool descriptions and surfaces the top-k candidates at each planning step, which are then injected into the context for the LLM to choose among. Gorilla (Patil et al., NeurIPS 2024) took a similar retrieval-augmented approach for ML model APIs across HuggingFace, TorchHub, and TensorHub, with a fine-tuned retriever-aware LLM that learned to handle imperfect retrieval gracefully.

### Hierarchical / lazy expansion
A 2025 line of work treats tool catalogs as hierarchical: surface a small set of *categories* or *toolkit summaries* at the top level, then expand into specific tool schemas only when the agent commits to a category. This trades extra round-trips for context savings and is the basis of how Anthropic's Skills, OpenAI's GPTs Actions, and several MCP clients handle large server inventories.

### Embedded tool naming
Toolformer (Schick et al., NeurIPS 2023, but its influence lands in the 2024-2026 window) bypassed external discovery entirely by inserting tool call tokens into the training distribution via self-supervised bootstrapping: the model proposed tool calls, executed them, and kept the calls that lowered perplexity on the continuation. The result was a single model that "knows" about a small fixed toolkit (calculator, QA system, translator, calendar) without runtime discovery. The approach doesn't scale to open catalogs but provided the proof-of-concept that tool use can be baked into pretraining-adjacent objectives.

## 4. Tool Selection: The Decision Problem

Selection is the hardest step. Given a retrieved candidate set and a user request, the agent must pick the right tool, fill in the right arguments (often by chaining previous tool outputs), and stop calling tools when the answer is in hand. The 2024-2026 literature has identified several failure modes:

- **Hallucinated tools**: the model invokes a tool not in the catalog (less common with constrained decoding).
- **Wrong-tool selection**: the model picks a plausible-but-incorrect tool (e.g., `search_users` when `get_user_by_id` is available).
- **Argument hallucination**: the model fills in arguments not present in context (e.g., inventing a user ID).
- **Over-calling / under-calling**: the model continues calling tools when it has the answer, or stops too early.
- **Parallel-call misuse**: when the model can emit multiple tool calls in one turn, it either fails to parallelize independent calls or wrongly parallelizes dependent ones.

### Training recipes
ToolLLM, Gorilla, NexusRaven, Hermes-Function-Calling, xLAM, ToolACE, and Granite-3-Function-Calling are the main public function-calling SFT/DPO recipes from 2024-2025. The common pattern: generate large synthetic datasets of (query, available tools, ground-truth call sequence) tuples — often from a stronger teacher model — then SFT a smaller open-weight model on tool-call emission, optionally followed by DPO/RLHF on preference data that penalizes hallucinated arguments and wrong tools.

xLAM (Salesforce, 2024) is notable for being the first open-weight family explicitly Pareto-competitive with GPT-4 on BFCL while running at 7B-70B scales. ToolACE (2024) emphasized synthetic data *diversity* — 26,507 tool APIs across 390 domains — and used a multi-agent self-evolution pipeline to generate trajectories.

## 5. BFCL: The Benchmark That Disciplined the Field

The Berkeley Function-Calling Leaderboard (Yan et al., Gorilla group, UC Berkeley) launched in early 2024 and became the standard evaluation. BFCL v1 covered single-turn function calls; v2 (mid-2024) added live data drawn from real user-tool interactions to combat dataset contamination; v3 (late 2024) added multi-turn and multi-step tool use, including state tracking across turns; BFCL v4 (2025) layered in agentic categories — web search, memory, format sensitivity — and emphasized realistic API distributions.

The categorical breakdown is what made BFCL useful: it separates simple/multiple/parallel/parallel-multiple function calling, executable vs AST-checked correctness, irrelevance detection (the model should refuse when no tool fits), and relevance (the model should call the right tool when one fits). A model can be strong at single-call accuracy but weak at irrelevance detection — without the breakdown the failure would be invisible.

The headline numbers as of mid-2026: frontier closed models (Claude 3.5/4, GPT-4o, Gemini 1.5/2 Pro) and the best open tool-tuned models (xLAM-2, Qwen2.5-Coder-tuned variants, Hermes-3-Llama-405B) cluster in the high 80s to low 90s overall accuracy. The leaderboard is also where the SGLang Stage B result referenced in lab memory comes from — c16 parallel decoding at BFCL 0.838 is the operating point for this box's tool-use serving stack.

BFCL has also driven a critique: it heavily weights JSON-format single-turn calls, which under-rewards XML-native and code-native agents and over-rewards models trained directly on its distribution. ToolBench, MetaTool, API-Bank, NexusRaven-Eval, and τ-bench (multi-turn, customer-service-flavored) are the most-cited complements that probe different slices.

## 6. State of Practice, 2026

The operational picture: MCP has won as the runtime contract; JSON is the dominant on-the-wire format but XML persists on Anthropic stacks and code-emission persists in autonomous-coding frameworks. Discovery is retrieval-augmented for large catalogs, schema-injected for small ones. Selection accuracy on BFCL-style benchmarks is high enough that tool use is no longer the bottleneck for short-horizon tasks — the open problems have moved to long-horizon multi-tool planning, robust failure recovery when a tool returns an error or empty result, and safety/authorization at the action layer (the agent should not be able to call destructive tools without checks, even if the model decides to). The lab's own ADR-014 composition work and the gVisor-sandboxed ToolPool in `lab-agent` are local instances of that frontier.
