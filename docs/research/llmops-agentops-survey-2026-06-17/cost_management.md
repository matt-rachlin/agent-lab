---
doc_id: llmops-agentops-survey-2026-06-17-cost-management
title: 'Cost Management for LLM Systems (2024-2026)'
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

# Cost Management for LLM Systems (2024-2026)

## Executive summary

LLM cost management matured from ad-hoc spend tracking in 2023 into a discipline now widely called "LLM FinOps" or "GenAI FinOps." The cost surface has three structural properties that distinguish it from classic cloud FinOps: per-token unit pricing that varies by direction (input vs output) and cache state, multi-tenant request patterns where a small fraction of users drive a large fraction of cost, and rapidly changing price/performance frontiers that make today's optimal model wrong in three months. The dominant control levers are (1) prompt and context caching, (2) semantic caching of responses, (3) model routing / cascades, (4) per-tenant budgets and rate limits at a gateway, and (5) token-level accounting tied to product metrics like cost-per-task, cost-per-resolved-ticket, or cost-per-successful-agent-trajectory. By 2026 these are table-stakes in production stacks; the open problems are agent cost (long trajectories with tool calls), reasoning-model cost (hidden thinking tokens), and attributing cost to multi-step workflows.

## The token economics primer

All commercial LLM APIs price by token, but the 2024-2026 era introduced asymmetries that change architectural decisions:

- **Input vs output asymmetry**: output tokens cost 3-5x input tokens at most providers. Anthropic Claude Sonnet 4.5 charges roughly $3/Mtok input vs $15/Mtok output; GPT-4o is $2.50/$10; Gemini 2.5 Pro is $1.25/$10. This means brevity in completions is a direct cost lever, while stuffing context (RAG, examples, system prompts) is comparatively cheap.
- **Cache reads are 10x cheaper than fresh input**: Anthropic's prompt caching reads at $0.30/Mtok vs $3.00 fresh; OpenAI's automatic prompt cache reads at half price; Gemini's context caching at a quarter. For agents that re-send a large system prompt and tool schema on every step, this is the single highest-leverage optimization.
- **Reasoning tokens are billed but invisible**: o1, o3, Claude extended thinking, and Gemini thinking modes consume output tokens for chain-of-thought that the application never sees. A "300-token answer" can hide 8,000 reasoning tokens. Cost accounting must read the `reasoning_tokens` / `thinking_tokens` fields from the API response, not just count visible output.
- **Batch APIs at 50% discount**: OpenAI, Anthropic, and Google all offer async batch endpoints at half price with 24-hour SLAs. For offline workloads (eval generation, data labeling, summarization backfills) this is free money left on the table by most teams.

## Budgets and rate limits

The 2024-2026 pattern is **gateway-enforced budgets**, not application-enforced. The application asks a gateway (LiteLLM, Portkey, Helicone, Kong AI Gateway, AWS Bedrock guardrails, or a homegrown proxy) which holds policy and rejects or queues requests that exceed limits. Why a gateway: budgets need to span requests, processes, and providers; they need to be changed without redeploying; and they need an audit trail.

Typical budget dimensions:

- **Per-tenant / per-customer**: hard ceiling that maps to billing or plan tier
- **Per-feature**: an experimental chat feature gets a smaller bucket than the production summarizer
- **Per-model**: cap GPT-4-class spend independently from cheap-model spend
- **Per-time-window**: daily soft, monthly hard; or rolling 24h
- **Per-user within tenant**: prevent one power user from exhausting a team budget

Rate limits stack on top: RPM (requests per minute), TPM (tokens per minute), and ITPM (input tokens per minute) are the three knobs providers expose. The gateway pattern is to maintain a token bucket per (tenant, model) pair and to back-pressure with HTTP 429 plus a `Retry-After` header. Production gateways add fallback chains: when GPT-4o rate-limits, route to Claude Sonnet 4.5, then Gemini 2.5 Pro, then a local Llama 3.3 70B as the final fallback. This is both reliability and cost: the fallback target can be cheaper.

LiteLLM has become the de facto open-source gateway in this period, with virtual keys, per-key budgets, fallback routing, and provider-agnostic cost tracking persisted to Postgres. Its `max_budget` and `budget_duration` on a virtual key is the canonical pattern for handing a budgeted credential to a downstream agent.

## Token accounting and cost-per-task

Raw token counts are necessary but not sufficient. The discipline that emerged is to instrument every LLM call with structured metadata and then aggregate to a product-meaningful denominator:

- `cost / resolved_support_ticket`
- `cost / merged_PR` (for code agents)
- `cost / qualified_lead` (sales agents)
- `cost / passed_eval_trajectory` (research)
- `cost / DAU` (consumer chat)

The mechanics: each call records `(request_id, parent_trace_id, tenant_id, user_id, feature, model, input_tokens, output_tokens, cached_input_tokens, reasoning_tokens, latency_ms, computed_cost_usd)`. Trace IDs propagate via OpenTelemetry GenAI semantic conventions (stabilized in 2025), allowing roll-up from one LLM call to a multi-step agent trajectory to a user-visible task. Langfuse, Helicone, Arize Phoenix, and Datadog LLM Observability all implement this pattern; the OTel GenAI spec means data is portable.

The trap to avoid: amortizing infrastructure cost (gateway, vector DB, embedding compute, GPU lease for local models) only into "headline" token cost. A complete cost-per-task includes:

1. Provider token cost (the obvious line item)
2. Embedding cost for retrieval (often forgotten — re-embedding a corpus on every schema change is a real bill)
3. Vector DB cost (read units, storage)
4. Re-ranker cost (Cohere Rerank, voyage-rerank, or a hosted cross-encoder)
5. Tool execution cost (browser-use sessions, code interpreter sandboxes, search API quotas)
6. Gateway / observability overhead

Agents amplify everything in this list. A single "research this topic" task can fan out to 30+ LLM calls, 50 web fetches, 200 embedding queries, and 10 re-ranks. The cost-per-trajectory metric forces this to be visible.

## Caching for cost

Two distinct cache layers, often confused:

**Prompt / context caching** is provider-side. The system prompt, tool schemas, few-shot examples, and pinned RAG context are marked as cache-eligible; the provider hashes the prefix and serves subsequent matching requests from a warm KV cache. Anthropic exposes `cache_control: {type: "ephemeral"}` breakpoints (5-minute and 1-hour TTLs as of late 2025); OpenAI does it automatically for prompts >1024 tokens; Gemini exposes explicit `CachedContent` objects with billable storage by minute. Savings of 50-90% on input cost are routine for agent loops. The architectural implication: design system prompts and tool schemas to be **stable prefixes** — put volatile content (user message, retrieved snippets) at the end.

**Semantic response caching** is client-side. Hash incoming requests, embed them, and check a vector store for a near-duplicate prior request; if cosine similarity exceeds a threshold (typically 0.95+ for high-stakes, 0.85 for chat), return the cached response. GPTCache (Zilliz), Redis with vector indexes, and Helicone's cache mode implement this. Hit rates of 20-40% are realistic for customer-support and FAQ workloads, near-zero for code generation or open-ended agents. The risks are staleness (cached answers to "what's our latest price?" go wrong) and the embedding-collision failure mode where semantically distinct queries hash close.

A 2024-2026 refinement: **conditional caching** based on query classification — only cache classified-as-FAQ queries, never cache classified-as-personalized or classified-as-real-time queries.

## Model routing for cost

The principle: not every request needs the most capable model. The 2024-2026 patterns:

- **Classifier router**: a tiny model (often a fine-tuned BERT or a fast LLM call like Haiku) classifies the request into difficulty buckets and routes accordingly. RouteLLM (LMSys, 2024) and Martian's router are open-source reference implementations.
- **Model cascade**: try the cheap model first; if its self-reported confidence or a verifier judges the output unsatisfactory, escalate to a stronger model. Used heavily in code generation (cheap model drafts, strong model only if tests fail). 40-70% cost reduction at near-parity quality is the commonly reported range.
- **Embedding-based routing**: embed the request, look up nearest historical requests, route to the model that succeeded on those. Works for narrow domains with stable query distributions.
- **Speculative decoding offload**: for self-hosted models, a small draft model proposes tokens that the large model verifies in parallel — same output, 2-3x throughput, lower $/token amortized.

The boundary case to watch: routing introduces a new latency budget (the routing decision itself) and a new failure mode (routed-wrong, which a bad classifier will do silently). Production routers log every routing decision with the downstream outcome and retrain periodically — otherwise drift makes the router worse than a static "always use the medium-cost model" baseline.

For agent systems specifically, **tool-level routing** matters more than message-level: use a cheap model for "decide which tool to call next" and a strong model only for the synthesis step. This is what makes long agent trajectories economically viable.

## FinOps for LLMs — the organizational layer

The FinOps Foundation published "FinOps for AI" framework updates through 2024 and 2025, codifying the practices above into a maturity model. The structural points:

1. **Showback and chargeback by feature/team**: tag every LLM call with cost-center metadata at the gateway; produce a per-team dashboard that ops review monthly. Tagging discipline upstream is the bottleneck — untagged spend grows to dominate without enforcement.
2. **Unit economics, not raw spend**: a 30% MoM growth in LLM bill is fine if cost-per-task is dropping faster than usage is growing. The metric pair to watch is `total_spend` and `spend / unit_of_value`; the second is the leading indicator.
3. **Commitment management**: provider-side commits (OpenAI Scale Tier, Anthropic capacity reservations, AWS Bedrock Provisioned Throughput, Azure PTUs) trade 20-40% discount for utilization risk. Default to on-demand until a stable 70%+ utilization floor exists.
4. **Self-hosted breakeven**: a 12 GB GPU running quantized Llama 3.3 70B or Qwen3-32B can serve roughly 50-200 RPS of low-context chat at a marginal cost approaching zero after capex amortization. Breakeven against frontier APIs is typically 1-3M tokens/day for the same model class; below that, hosted APIs win on TCO once on-call and patching are priced in.
5. **Model migration playbook**: when a provider releases a new model at the same or lower price with better quality (the common pattern through 2024-2026), have a process to A/B and switch. The team that runs an eval, re-prices, and migrates within 4 weeks captures a step-change in cost-per-task; the team that doesn't pays the old price indefinitely.

## What's still hard in 2026

- **Agent cost forecasting**: a deterministic API call has a predictable cost; an agent trajectory has a distribution. Forecasting next-month spend for an agentic product requires Monte Carlo over trajectory length distributions, not extrapolation.
- **Reasoning-token budgets**: o-series and Claude extended-thinking models can spend 50k+ tokens on hard problems. Per-request reasoning caps (`max_reasoning_tokens`) exist but are blunt; quality-vs-cost tuning here is an open problem.
- **Attribution across multi-agent systems**: when a planner agent invokes a researcher agent that invokes a coder agent, attributing the resulting cost to the original user-facing task requires disciplined trace propagation that most stacks don't yet do well.
- **Provider price volatility**: the per-token price for a given quality tier dropped roughly 10x from 2023 to 2026. Architectures that assumed fixed prices for capacity planning had to be redone; the lesson is to parameterize cost models, not hardcode them.

## Stack as of 2026 (representative)

A defensible production stack: LiteLLM or Portkey as the gateway with per-tenant virtual keys, Langfuse or Helicone for trace-level cost attribution under OTel GenAI conventions, Anthropic prompt caching plus a Redis-backed semantic cache for high-volume read paths, a classifier router that picks among Haiku / Sonnet / Opus tiers, batch API for offline workloads, and a self-hosted Qwen3 or Llama 3.3 fallback for spikes and PII-sensitive paths. Monthly FinOps review on cost-per-task by feature, with a standing 4-week SLA on model migrations when a new price/performance frontier ships.
