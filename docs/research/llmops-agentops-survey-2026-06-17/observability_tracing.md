---
doc_id: llmops-agentops-survey-2026-06-17-observability-tracing
title: 'observability_tracing'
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

# observability_tracing

I have enough material. Synthesizing now.

---

# LLM and Agent Observability — Landscape, Standards, Span Model (2024-2026)

## Why this is now a distinct discipline

Classical APM watches a deterministic function with measurable inputs and outputs. An LLM call has a non-deterministic output, a token-priced cost per invocation, a multi-modal payload, and — when wrapped in an agent — a recursive tree of tool calls, planner steps, retrievals, and handoffs that can loop or escalate without any framework-level "this is a bug" signal. The community response between 2024 and 2026 has been: (a) define a span model rich enough to capture prompts, completions, token usage, tool calls, and agent structure; (b) build platforms that store, search, and evaluate those spans; (c) standardize on OpenTelemetry so the platforms are interchangeable.

## The span model

A "well-formed" LLM span as of mid-2026 carries roughly the following:

- **Identity**: `gen_ai.system` (provider — `openai`, `anthropic`, `vllm`), `gen_ai.request.model`, `gen_ai.response.model`, `gen_ai.operation.name` (`chat`, `text_completion`, `embeddings`, `execute_tool`).
- **Token economics**: `gen_ai.usage.input_tokens`, `gen_ai.usage.output_tokens`, increasingly `cache_read_input_tokens` and `cache_creation_input_tokens` for prompt-caching providers.
- **Generation parameters**: `gen_ai.request.temperature`, `top_p`, `max_tokens`, `seed`, `frequency_penalty`, `presence_penalty`.
- **Outcome**: `gen_ai.response.finish_reasons` (array, e.g. `["stop"]`, `["tool_calls"]`, `["length"]`, `["content_filter"]`), `gen_ai.response.id`.
- **Content**: this is the area of most churn. Original OTel GenAI conventions used `gen_ai.prompt` and `gen_ai.completion` (string-ish). Those were **deprecated** in v1.38.0 in favor of structured attributes — `gen_ai.system_instructions`, `gen_ai.input.messages`, `gen_ai.output.messages` — which model OpenAI-style message arrays including roles, tool calls, and tool results as proper JSON, not flattened strings ([OpenTelemetry GenAI spans spec](https://opentelemetry.io/docs/specs/semconv/gen-ai/gen-ai-spans/), [traceloop deprecation bug](https://github.com/traceloop/openllmetry/issues/3515)).

An agent span tree (per the OTel GenAI **agent and framework spans** addendum and OpenInference) extends this with:

- **Agent identity**: `gen_ai.agent.id`, `gen_ai.agent.name`, `gen_ai.agent.description`.
- **Operation kinds beyond `chat`**: `create_agent`, `invoke_agent`, `execute_tool`. An `execute_tool` span has `gen_ai.tool.name`, `gen_ai.tool.call.id`, `gen_ai.tool.type` (`function`, `extension`, `datastore`) and captures the arguments/result as content attributes.
- **Multi-agent structure**: parent/child via the standard OTel span hierarchy, **span links** for handoffs across logical traces (the receiving agent's trace links back to the dispatching agent's span), and convention attributes for `parent_agent`, `handoff_id`, `task_id` so a distributed trajectory can be reassembled even when agents run concurrently or on separate machines ([Greptime: OTel GenAI semantic conventions](https://greptime.com/blogs/2026-05-09-opentelemetry-genai-semantic-conventions), [OTel agent spans](https://opentelemetry.io/docs/specs/semconv/gen-ai/gen-ai-agent-spans/)).

The practical shape of an agent trace, then, is a root `invoke_agent` span with child `chat` spans for LLM turns, `execute_tool` spans for each tool call (which themselves can have child `chat` spans if the tool is another agent), and embedding/retrieval spans for RAG steps. Phoenix, Langfuse, LangSmith, and Datadog all render this as a flame-graph with hierarchical drill-down.

## The two competing conventions

There are **two** semantic conventions live in 2026, and instrumentations choose one:

1. **OTel GenAI semantic conventions** — the upstream OpenTelemetry-community standard, stabilizing through 2025-2026. Endorsed by major APM vendors. Datadog now ingests these natively, mapping `gen_ai.*` attributes onto its LLM Observability product without requiring its proprietary SDK ([Datadog blog](https://www.datadoghq.com/blog/llm-otel-semantic-convention/)).
2. **OpenInference** — Arize's open-source convention, predates the OTel work, broader native coverage of RAG, reranking, and agent constructs. Phoenix is OpenInference-native. There is ongoing convergence but the two are not yet 1:1, so a span emitted under one convention typically renders best in tools that speak it.

This is the single most important integration decision: pick a convention, instrument once, and let the backend be swappable. Both are OTLP-transport compatible, so a single OpenTelemetry Collector can fan traces out to multiple backends.

## Platforms

### Arize Phoenix
Open-source (ELv2), OpenTelemetry-native, OpenInference-native, self-hostable as a single container with SQLite or Postgres backing. Strong on RAG evaluation (RAGAS integration), hallucination/faithfulness scorers, and trajectory analysis — it auto-detects recursive loops and repeated tool-call failures in agent runs. Pairs with Arize AX (the paid SaaS) for production-scale storage, drift monitoring, and PCI-tier compliance. Best fit when you want a free local backend that speaks the same protocol as the hosted product, and when RAG/agent evaluation is the dominant workload ([Phoenix on GitHub](https://github.com/arize-ai/phoenix), [Statsig overview](https://www.statsig.com/perspectives/arize-phoenix-ai-observability)).

### Langfuse
Open-source MIT (core), self-hostable via Helm on Kubernetes for production or Docker Compose for development. Architecture: Postgres for metadata, ClickHouse for trace storage at scale, S3/blob for raw event durability, Redis for queues. The S3-first event ingestion is the resilience story — events survive Postgres downtime and replay later. Feature parity is enforced between cloud and self-hosted (rare in this category). Strong on **prompt management** (versioned, cached server- and client-side so lookups don't add latency), datasets, experiments, and a clean LLM-as-judge pipeline. Native OpenTelemetry ingestion and SDKs for Python/JS/LangChain/LlamaIndex/LiteLLM ([Langfuse docs](https://langfuse.com/docs), [Langfuse on GitHub](https://github.com/langfuse/langfuse)). Best fit when you want one tool covering tracing, prompts, evals, and datasets without buying four products.

### LangSmith
LangChain's first-party platform. Tracing for LangChain and LangGraph is exceptionally tight — agent graph nodes map to spans automatically with full state captured per step. Strong eval framework (LLM-as-judge, pairwise, dataset-driven). Trade-offs: business-facing dashboards are thin, the platform is SaaS-first (limited self-hosting), and the integration depth biases toward LangChain stacks. Highest velocity for LangChain-native teams; highest vendor-coupling risk if you ever leave LangChain ([Kanerika comparison](https://medium.com/@kanerika/llmops-observability-langsmith-vs-arize-vs-langfuse-vs-w-b-f1baeabd1bbf)).

### Helicone
Different posture: a **proxy/gateway** rather than an SDK. You change the OpenAI base URL to Helicone's endpoint and you get request logs, cost tracking, latency monitoring, caching (including semantic caching), rate limiting, retries, and load balancing across providers for free — no code changes inside your app. There's also an async SDK path for users who don't want a proxy in the request path. Strengths: zero-touch integration, gateway features (cache, rate limit, key management) bundled with observability. **Important update**: Helicone was acquired by Mintlify in March 2026 and is now in **maintenance mode** with no new features planned, which materially affects long-horizon adoption ([ChatForest review](https://chatforest.com/reviews/helicone-llm-observability-gateway/), [Helicone changelog](https://www.helicone.ai/changelog)).

### Honorable mentions
- **W&B Weave** — strong for teams already on Weights & Biases; deep eval/experiment lineage.
- **Braintrust** — eval-first, dataset-driven, gaining ground in 2026.
- **Traceloop OpenLLMetry** — vendor-neutral instrumentation library that emits OTel GenAI spans; pairs with any OTel backend.
- **Datadog LLM Observability** — for orgs already on Datadog; now ingests OTel GenAI conventions natively, no SDK required.

## How to instrument in 2026

The defensible architecture is **OpenTelemetry as the wire format**:

```
app  ──(OTLP gRPC, gen_ai.* attrs)──>  OTel Collector  ──fan-out──>  Phoenix / Langfuse / Datadog
```

Concretely: use Traceloop's OpenLLMetry, Phoenix's `openinference-instrumentation-*` packages, or Langfuse's OpenTelemetry SDK to auto-instrument OpenAI/Anthropic/LangChain/LlamaIndex/LiteLLM clients. Point the OTLP exporter at a local OTel Collector. Configure the Collector's exporters to send to whichever backends you want — switching backends is a config-file change, not a code change. This is the same pattern that already won for general-purpose tracing; LLM observability is finally arriving there.

## Open problems

- **Content-attribute size**. Full prompt + completion + tool I/O easily exceeds OTLP's typical attribute-size budgets. The spec allows truncation and pointer-to-blob-store patterns; implementations diverge.
- **Eval as a span dimension**. Scores from LLM-as-judge, RAGAS, or human review attach back to spans/traces — but where they live (sidecar table vs. span attributes vs. logs) is unsettled. Langfuse stores them as `scores` on traces; Phoenix uses dataset experiments; OTel hasn't normalized it.
- **PII and content redaction in transit** — every platform offers it; none of them solves it well by default. Configure carefully.
- **Cost attribution for self-hosted models**. `gen_ai.usage.*_tokens` is well-defined, but converting to dollars requires a per-model price table the platform maintains. Self-hosted models (vLLM, llama.cpp, SGLang) need GPU-hour amortization that no platform does out of the box.

## Recommendation pattern

For a local-first lab: **Phoenix or Langfuse self-hosted**, instrumented via OpenLLMetry or the platform's own SDK, both speaking OTLP. Phoenix if RAG/agent evaluation is dominant; Langfuse if prompt management + datasets + LLM-as-judge in one product matters more. Avoid Helicone for new builds given maintenance-mode status. Keep the instrumentation OTel-native so the backend stays swappable as the category continues to consolidate.

Sources:
- [OpenTelemetry — Semantic conventions for generative client AI spans](https://opentelemetry.io/docs/specs/semconv/gen-ai/gen-ai-spans/)
- [OpenTelemetry — Semantic Conventions for GenAI agent and framework spans](https://opentelemetry.io/docs/specs/semconv/gen-ai/gen-ai-agent-spans/)
- [Greptime — How OpenTelemetry Traces LLM Calls, Agent Reasoning, and MCP Tools](https://greptime.com/blogs/2026-05-09-opentelemetry-genai-semantic-conventions)
- [Datadog — LLM Observability natively supports OTel GenAI Semantic Conventions](https://www.datadoghq.com/blog/llm-otel-semantic-convention/)
- [traceloop — gen_ai.prompt / gen_ai.completion deprecation issue](https://github.com/traceloop/openllmetry/issues/3515)
- [Arize Phoenix on GitHub](https://github.com/arize-ai/phoenix)
- [Phoenix OTEL setup docs](https://arize.com/docs/phoenix/tracing/how-to-tracing/setup-tracing/setup-using-phoenix-otel)
- [Statsig — Arize Phoenix overview](https://www.statsig.com/perspectives/arize-phoenix-ai-observability)
- [Langfuse on GitHub](https://github.com/langfuse/langfuse)
- [Langfuse — Observability docs](https://langfuse.com/docs/observability/overview)
- [Langfuse — Self-hosting guide](https://langfuse.com/self-hosting)
- [Kanerika — LangSmith vs Arize vs Langfuse vs W&B](https://medium.com/@kanerika/llmops-observability-langsmith-vs-arize-vs-langfuse-vs-w-b-f1baeabd1bbf)
- [Maxim — Top 5 LLM Observability Platforms for 2026](https://www.getmaxim.ai/articles/top-5-llm-observability-platforms-for-2026/)
- [Helicone — Complete guide to LLM observability platforms](https://www.helicone.ai/blog/the-complete-guide-to-LLM-observability-platforms)
- [ChatForest — Helicone review (maintenance mode notice)](https://chatforest.com/reviews/helicone-llm-observability-gateway/)
- [Helicone — Proxy vs Async Integration](https://docs.helicone.ai/references/proxy-vs-async)
- [Arize — Agent Observability and Tracing](https://arize.com/ai-agents/agent-observability/)
- [Arthur — Best Practices for Building Agents: Observability and Tracing](https://www.arthur.ai/blog/best-practices-for-building-agents-part-1-observability-and-tracing)
