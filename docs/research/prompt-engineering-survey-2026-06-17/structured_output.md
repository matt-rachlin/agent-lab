---
doc_id: prompt-engineering-survey-2026-06-17-structured-output
title: 'Structured & Constrained Output for LLMs (2024–2026)'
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

# Structured & Constrained Output for LLMs (2024–2026)

## 1. The Three Layers of Structured Output

By 2026, the field has settled into three distinct mechanisms for forcing LLMs to emit valid structured data, often layered together:

1. **Prompting + post-hoc validation** — instruct the model to emit JSON/XML, parse and retry. Provider-agnostic; brittle at scale.
2. **JSON mode** — a server-side flag (OpenAI's `response_format={"type":"json_object"}`, Anthropic's tool-use coercion) that constrains output to syntactically valid JSON without schema awareness.
3. **Schema-constrained decoding** — token-level masking of the logit distribution at each decoding step so that only tokens consistent with a formal grammar (JSON Schema, BNF, regex) can be sampled. This is the SOTA path and what almost every serious agent stack uses.

The shift from layer (1) to layer (3) between 2023 and 2026 is the single biggest reliability improvement in production LLM systems — it converts "valid JSON ~95% of the time" into a hard guarantee.

## 2. JSON Mode and Structured Outputs (Provider-Native)

**OpenAI Structured Outputs** (Aug 2024, GA throughout 2025) was the watershed. The `response_format={"type":"json_schema", "json_schema": {...}, "strict": true}` parameter accepts a (subset of) JSON Schema and guarantees 100% schema-conformant outputs by compiling the schema to a context-free grammar and masking logits at decode time. The "subset" caveat matters: only a restricted JSON Schema dialect is supported — `additionalProperties: false` is required on every object, all properties must be in `required`, no `oneOf` at the root, no `pattern`/`format` enforcement for strings (only enum and basic types). The strict mode also incurs a one-time grammar compilation cost per unique schema (cached afterward).

**Anthropic Claude tool use** (matured in 2024–2025) reaches the same goal through a different door. Rather than a dedicated JSON mode, the canonical pattern is to define a tool whose `input_schema` is the JSON Schema you want, then either let the model call it naturally or force it with `tool_choice={"type": "tool", "name": "..."}`. As of Claude 4.x and the 2026 SDK, this gives strong schema adherence though not the hard token-level guarantee of OpenAI's strict mode — Anthropic relies more heavily on the model's training. Claude 4.5 Sonnet and Opus 4.7 are notably strong at deeply-nested schemas without explicit constrained decoding.

**Google Gemini** offers `response_mime_type="application/json"` plus `response_schema` (a Pydantic model or OpenAPI subset). Gemini 2.x enforces this through constrained decoding similar to OpenAI's approach.

**Local/open-source servers** (vLLM, SGLang, llama.cpp, TGI) all expose `response_format` / `guided_json` / `guided_grammar` / `guided_regex` parameters that route to one of the backend engines below.

## 3. Constrained Decoding — The Engines

Three libraries dominate the constrained-decoding layer in 2026, and each has a distinct algorithmic story.

### Outlines (dottxt-ai)

Outlines pioneered the FSM-based approach to constrained generation. The core insight: a regular expression (or a JSON Schema reduced to a regex) compiles to a deterministic finite automaton; at each decoding step, the current FSM state determines which tokens are valid; mask the rest. Outlines precomputes an index mapping (FSM state, vocabulary) → allowed token set, so per-token overhead is a hash lookup.

Strengths: zero per-step grammar parsing, works with regex / JSON Schema / Pydantic / context-free grammars (via Lark). The Pydantic integration is the most ergonomic in the ecosystem — `outlines.generate.json(model, MyPydanticModel)` returns instances directly.

Weaknesses (mid-2024): the FSM index can be expensive to compile for large schemas; full CFG support via Lark was slower than regex paths. Most of this was addressed by the 2025 rewrite that uses regex-derivative-based incremental compilation.

### XGrammar (MLC / CMU, late 2024)

XGrammar is the current speed leader. It targets pushdown-automaton execution of context-free grammars directly, using two techniques: (1) a context-independent token classification preprocess that partitions vocabulary into "always-valid / always-invalid / context-dependent" buckets so most tokens are checked in O(1), and (2) an adaptive token mask cache that overlaps grammar checking with GPU computation, hiding latency. Reported overhead is sub-microsecond per token for typical JSON workloads — effectively free.

XGrammar is the default engine in vLLM 0.6+, SGLang, MLC-LLM, and is being adopted by TensorRT-LLM. It supports the GBNF (llama.cpp BNF dialect), full JSON Schema, regex, and arbitrary CFGs. By 2026 it is the de facto SOTA for production-scale serving.

### lm-format-enforcer (LMFE)

LMFE (Noam Gat) takes a different angle: a "character-level parser" that operates on the partial output string and queries which tokens would keep it valid. Integrates with HuggingFace Transformers, vLLM, llama-cpp-python, ExLlama. Its key value-add is graceful handling of "almost valid" cases — when a schema would be impossible to continue, it can relax constraints rather than crash. Used heavily in 2023–2024 before XGrammar; still common where XGrammar isn't wired in.

### Honourable mentions

- **GBNF in llama.cpp** — built-in BNF-grammar decoder, the original local-LLM constrained-decoding implementation. Still used everywhere llama.cpp is.
- **Guidance (Microsoft)** — programmatic templating with interleaved generation and constraints; pre-2024 popular, now overlapping with newer tools.
- **Instructor (jxnl)** — not a decoding-time constrainer but a retry-and-validate wrapper around Pydantic; ubiquitous because of its DX.
- **TypeChat (Microsoft)** — TypeScript schemas; smaller footprint now that native structured outputs cover the space.

## 4. JSON Schema vs. Pydantic vs. BNF — Picking a Representation

**Pydantic** has won the developer-ergonomics layer. `model.model_json_schema()` produces the schema, every major framework (OpenAI SDK, Anthropic SDK, Outlines, Instructor, LangChain, LlamaIndex, DSPy) accepts a Pydantic class. The downside is that Pydantic v2's JSON Schema output uses features (`$ref`, `anyOf` for Optionals, discriminated unions) that some constrained-decoding engines handle imperfectly — flattening with `model_json_schema(mode="serialization")` or `inline=True` helpers is sometimes necessary.

**JSON Schema** is the lingua franca. The constrained-decoding engines mostly support Draft 2020-12, but with restrictions: most don't enforce `format` (date-time, email), `pattern` for strings is hit-or-miss outside Outlines and XGrammar, and recursive schemas (`$ref` to self) only work in engines with full pushdown-automaton support (XGrammar, Outlines via Lark, llama.cpp GBNF).

**BNF / GBNF grammars** are the escape hatch for things JSON Schema can't express: SQL, regex with backreferences, domain-specific languages, structured-output formats that aren't JSON at all. GBNF in particular is the lowest-common-denominator format — a small grammar dialect that compiles cheaply and is supported by llama.cpp, XGrammar, and (via conversion) Outlines. The 2025 trend has been to write a small GBNF grammar for novel output formats (e.g., tool-call traces, agent action languages) rather than shoehorning them into JSON.

## 5. Function / Tool Calling — Formats and Convergence

Tool-calling formats have largely converged on a shared structure: a list of tool definitions (name, description, JSON Schema for arguments), and a turn-based protocol where the model emits a tool-call object with `name` + `arguments` and the runtime replies with a tool result.

- **OpenAI**: `tools=[{"type":"function","function":{...}}]` + assistant message with `tool_calls`. Parallel tool calls supported. `strict: true` on the function spec applies Structured Outputs guarantees to arguments.
- **Anthropic**: `tools=[{"name":..., "input_schema": {...}}]`; assistant emits `tool_use` content blocks; results come back as `tool_result` blocks. Parallel calls are supported (and recommended in 2026 prompts).
- **Gemini**: `tools` with `function_declarations`; uses OpenAPI-flavored schemas.
- **Mistral / Cohere / open models**: Largely OpenAI-compatible via vLLM's `tool_choice` parameter.

Under the hood, all of these are constrained decoding plus an output-format convention. Llama-3.1/3.3, Qwen-2.5/3, DeepSeek, and Mistral-Nemo all have native tool-calling templates exposed through their chat templates; vLLM's `--enable-auto-tool-choice` plus `--tool-call-parser` handles the per-model output parsing.

**MCP (Model Context Protocol)** — announced by Anthropic late 2024, now broadly supported — standardizes tool-server contracts at the layer above tool-calling. Tools still use JSON Schema; MCP just standardizes how tools are discovered, named, and invoked across processes.

## 6. Operational Wisdom (What Bites You)

A few patterns that recur in production agent stacks by 2026:

- **Constrained decoding can hurt model quality.** Forcing the model into a narrow grammar can suppress chain-of-thought it would otherwise emit. Mitigations: leave room for a `reasoning` or `scratchpad` string field at the top of the schema, or do a free-form generation followed by an extraction call.
- **Schema compilation is not free.** XGrammar amortizes well, but Outlines/LMFE compilation on a 50-property nested schema can take 100 ms–1 s. Cache by schema hash.
- **Subset support is the long tail.** Every engine claims "JSON Schema support" — the truth is each supports a different subset. Maintain a smoke-test schema covering: `anyOf`, recursive `$ref`, integer constraints (`minimum`/`maximum`), enums, `additionalProperties`. Run it against your engine on upgrades.
- **Prompt the schema too.** Even with hard constraints, including a paraphrase of the schema or a one-shot example in the prompt improves *semantic* quality dramatically. Constrained decoding guarantees validity, not correctness.
- **Tool-call arguments under strict mode.** OpenAI's strict mode on function args is now considered table stakes; without it, argument hallucination (extra keys, wrong types) was the #1 source of agent loop failures in 2023–2024 logs.
- **Local models need help.** Llama-3.1 8B and similar small models benefit enormously from constrained decoding — empirically, schema-conformance jumps from ~70% (prompt only) to 100% (XGrammar). Larger models (Llama-3.3 70B, Qwen 3 72B) close most of that gap on their own but still benefit on deeply nested schemas.

## 7. Recommended 2026 Stack

For a new project today:

- **Schema authoring**: Pydantic v2 models, exported with `model_json_schema(mode="serialization")`.
- **Hosted models**: OpenAI Structured Outputs (`strict: true`), Anthropic tool-use with forced `tool_choice`, or Gemini `response_schema`.
- **Local models**: vLLM or SGLang with XGrammar backend, `guided_json=<schema>` parameter.
- **Wrapper for retries + validation**: Instructor if you want decorator ergonomics; otherwise hand-rolled try/parse/retry with a max-attempt cap (constrained decoding makes retries rare but useful for *semantic* re-asks).
- **Non-JSON formats**: GBNF grammar fed to XGrammar or llama.cpp.
- **Tool calling**: native provider APIs; MCP for cross-process tool standardization.

The frontier in 2026 is mostly about reducing the *quality cost* of constraints — adaptive sampling that relaxes constraints when the model is confident, speculative decoding that pre-fetches likely-grammatical continuations, and grammar-aware fine-tuning so the model's distribution already matches the schema before masking kicks in. Production users don't have to track those frontiers; XGrammar + Pydantic + provider-native JSON mode is a robust baseline that will hold through this year.
