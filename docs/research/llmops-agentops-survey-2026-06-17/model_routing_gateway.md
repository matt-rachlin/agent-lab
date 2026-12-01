---
doc_id: llmops-agentops-survey-2026-06-17-model-routing-gateway
title: 'Model Routing and LLM Gateways: State of the Art (2024-2026)'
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

# Model Routing and LLM Gateways: State of the Art (2024-2026)

## Executive Summary

LLM gateways have evolved from simple proxy layers into critical production infrastructure for multi-provider AI deployments. Between 2024 and 2026, the category consolidated around four major players — **LiteLLM**, **OpenRouter**, **Portkey**, and **Helicone** — each occupying distinct niches. The core value proposition shifted from "unified API" (table stakes by 2025) to sophisticated routing: cost-based, latency-based, capability-based, and reliability-based decision-making executed in the hot path of every request.

## The Gateway Pattern

An LLM gateway sits between application code and provider APIs, normalizing request/response formats (usually to the OpenAI schema), centralizing auth, logging, and rate-limiting, and — most importantly — deciding which model from which provider should serve a given request. The pattern matters because production LLM apps in 2025-2026 routinely span 5-15 models across 3-5 providers, and naive per-call routing leaves significant cost and reliability on the table.

The four major architectural choices: **self-hosted proxy** (LiteLLM), **hosted aggregator with single-key billing** (OpenRouter), **enterprise control plane** (Portkey), and **observability-first gateway** (Helicone).

## LiteLLM

LiteLLM, from BerriAI, became the default open-source LLM gateway over 2024-2025. It exposes a Python SDK and a standalone proxy server (`litellm --config config.yaml`) that speaks OpenAI's API while forwarding to 100+ providers including OpenAI, Anthropic, Bedrock, Vertex, Azure, Ollama, vLLM, and SageMaker.

**Routing capabilities (as of 2025-2026):**
- **Load balancing across model deployments** — the Router class accepts a `model_list` where multiple physical deployments back the same logical model name. Strategies: `simple-shuffle` (weighted random), `least-busy` (fewest in-flight requests), `usage-based-routing` (TPM/RPM aware), `latency-based-routing` (rolling p50/p95 per deployment), and `cost-based-routing`.
- **Fallbacks** — declarative `fallbacks=[{"gpt-4": ["claude-3-opus", "gpt-4-turbo"]}]` triggered on context-length exceeded, rate-limit, or provider 5xx.
- **Cooldowns** — failing deployments are quarantined for `cooldown_time` seconds before retry. Critical for handling regional Bedrock throttling.
- **Tag-based routing** — route by request metadata (e.g., `free-tier` users to cheaper models).
- **Budget enforcement** — per-key, per-team, per-model spend caps with hard cutoffs.

LiteLLM Enterprise (introduced 2024, expanded 2025) adds SSO, audit logs, prompt management, and SCIM provisioning. The OSS proxy remains free and is the version most labs and startups self-host. Persistence is Postgres (formerly optional, now de facto required for production deployments with virtual keys, budgets, and team management).

**Notable in 2025:** native MCP gateway support (proxy MCP servers through the same auth/budget layer), Guardrails integration (Lakera, Aporia, PII redaction inline), and a vector store proxy that gives RAG retrieval the same observability surface as completions.

**Best for:** self-hosted deployments, regulated environments, teams that want full control over routing logic and data residency.

## OpenRouter

OpenRouter is the leading **hosted aggregator** — one API key, one bill, ~400 models across every major provider plus a long tail of open-weight models hosted by Together, Fireworks, DeepInfra, Lambda, and others. Architecturally simpler than LiteLLM (no proxy to operate), but the routing intelligence runs on OpenRouter's servers.

**Routing features (2025-2026):**
- **Provider routing** — for any given model, OpenRouter often has multiple upstream providers (e.g., Llama-3.1-70B-Instruct served by Together, Fireworks, DeepInfra, Hyperbolic). The `provider` parameter lets callers specify `order` (preference list), `allow_fallbacks`, `require_parameters` (e.g., tool calling support), `data_collection` ("deny" to exclude providers that log prompts), and `quantizations` (filter to fp16/fp8/int4).
- **Sort modes** — `:nitro` (lowest latency), `:floor` (cheapest), and the default load-balanced selection.
- **Auto-router (`openrouter/auto`)** — uses NotDiamond-style routing to pick a model per-prompt based on complexity. Useful as a one-line drop-in for cost optimization but opaque.
- **Fallback chains** — `models` parameter accepts an ordered list; OpenRouter tries them in sequence on failure.
- **BYOK** — bring-your-own-key for specific providers while keeping OpenRouter's routing/observability layer; OpenRouter charges a 5% markup on BYOK traffic vs. their 5% on managed billing.

OpenRouter's pricing model is markup-on-tokens — they take roughly 5% over provider list prices in exchange for the unified billing, fallback, and observability surface. Throughout 2025 they aggressively added free tiers for open-weight models (especially Llama and Mistral variants) subsidized by inference partners seeking demand.

**Best for:** prototyping across many models, applications where one-key simplicity outweighs the markup, and access to long-tail open-source models without managing inference contracts directly.

## Portkey

Portkey positioned itself as the **enterprise-focused gateway** with a stronger emphasis on governance, guardrails, and prompt management than LiteLLM's OSS proxy. It offers both hosted SaaS and a self-hosted gateway (the open-source `portkey-ai/gateway` repo, MIT-licensed).

**Differentiators:**
- **Config-based routing** — routing logic lives in versioned "configs" with strategies including `loadbalance` (weighted), `fallback`, and `conditional` (route by request metadata or content).
- **Conditional routing** — route by user tier, prompt classification, content language, or arbitrary metadata. More expressive than LiteLLM's tag routing.
- **Prompt library + versioning** — prompts as first-class versioned objects with A/B testing, separate from application code.
- **Guardrails marketplace** — pre/post-call checks (Patronus, Pillar, custom regex, LLM-as-judge) composable into routing configs.
- **AI gateway features** — request/response caching (semantic and exact-match), automatic retries with exponential backoff, circuit breakers per provider.

Portkey leans into the **observability + governance** angle harder than LiteLLM's OSS proxy, which makes it more attractive to enterprise buyers but adds complexity for solo developers. The open-source gateway has gained significant traction in 2025 as a self-hosted alternative for teams that want Portkey's routing model without the SaaS dependency.

**Best for:** mid-size to enterprise teams needing strong governance, prompt versioning, and conditional routing tied to business logic.

## Helicone

Helicone started as an **observability-first** product — drop-in proxy that logged every request to a Postgres/ClickHouse backend for cost analysis, latency tracking, and prompt debugging. Over 2024-2025 it expanded into the gateway category proper with their AI Gateway product, but the observability lens still defines its market position.

**Current routing capabilities:**
- **Custom routes** — define routing rules in their dashboard or via API; supports fallback chains, load balancing, and model mapping.
- **Cache** — bucket-based response caching with TTL and semantic similarity options.
- **Rate limiting and budget management** — per-key and per-user policies.
- **Prompt experiments** — A/B test prompts across models with statistical analysis on outputs.

Helicone's advantage over LiteLLM is the polished observability UI (cost breakdowns, latency heatmaps, prompt drift detection) and their session-based tracing model that handles multi-turn agent traces natively. Its routing layer is less expressive than Portkey's conditional configs or LiteLLM's tag routing but adequate for most cost/latency optimization needs.

**Best for:** teams whose primary pain is "what is my LLM bill and why," with routing as a secondary concern.

## Multi-Provider Failover

Failover is the universal feature — every gateway supports it, but the semantics differ.

**Trigger conditions:**
- Provider 5xx / connection errors (universal)
- Rate-limit errors with `Retry-After` headers (universal)
- Context-length exceeded (LiteLLM, Portkey — automatic fallback to longer-context models)
- Content-policy refusals (Portkey, LiteLLM via guardrails)
- Latency exceeded thresholds (Portkey conditional routing)

**Failover patterns in practice:**
1. **Same-model, different provider** — Bedrock Claude → Anthropic direct → Vertex Claude. Useful for SLA but requires the model identifier to be stable across providers.
2. **Tiered degradation** — GPT-4 → GPT-4-mini → GPT-3.5. Trade quality for availability.
3. **Cross-vendor failover** — Claude Opus → GPT-4 → Gemini Pro. Highest reliability, but output distribution shifts dramatically.

The non-obvious challenge: failover changes the cost and behavior of a request. A finance app routing GPT-4 → Claude on rate limit may produce subtly different numeric outputs. Production deployments increasingly tag responses with the model that actually served them and version downstream evaluators accordingly.

## Cost-Based Routing

Cost-based routing chooses the cheapest model that meets a quality bar. Three approaches dominate:

1. **Static tiering** — classify prompts (by length, by topic, by user tier) and assign each tier a model. Simple, predictable, easy to budget. Loses to dynamic approaches on quality-cost Pareto.

2. **Router models** — small classifier or LLM judges complexity, dispatches to a model of appropriate capability. RouteLLM (LMSys, 2024) demonstrated 85% cost reduction at GPT-4 quality on MT-Bench by routing simple queries to Mixtral. NotDiamond (commercial) and Martian provide hosted versions; OpenRouter's `auto` model is in this category.

3. **Cascade routing** — try the cheap model first, escalate to expensive only if a verifier (self-consistency, second LLM, rule-based) rejects the cheap output. Higher token cost in the worst case but strong quality preservation. Used heavily in production agent systems where the median query is easy.

LiteLLM ships `cost-based-routing` as a strategy that picks the lowest-cost deployment from a logical model list — useful when the same model is available via multiple providers at different prices (e.g., Llama-3.1-405B is materially cheaper on DeepInfra than Bedrock).

## Latency-Based Routing

Latency routing matters most for user-facing applications where TTFT (time-to-first-token) and total latency drive conversion. Three patterns:

- **P95-aware load balancing** — gateway tracks per-provider rolling latency percentiles and weights traffic toward faster providers. LiteLLM's `latency-based-routing` implements this with a configurable window.
- **Latency-tier opt-in** — OpenAI Priority tier, Anthropic Priority Tier, and most open-weight inference vendors offer faster lanes at a premium. Gateways expose these as separate logical models.
- **Speculative routing** — fire requests in parallel to multiple providers, take the first valid response. Halves p95 latency at 2× cost. Not exposed natively by any major gateway in 2026; usually implemented in application code.

The 2025 reality is that latency is often dominated by provider-side queueing, not network or compute. Latency-based routing is most effective during congestion events on specific providers, less so for steady-state performance — and reasoning models (o1-style, extended-thinking Claude) make total latency dominated by reasoning tokens rather than provider choice.

## Selection Heuristic

A practical rule of thumb for 2026:

- **Solo dev / prototype:** OpenRouter. Lowest activation energy.
- **Self-hosted, regulated, full control:** LiteLLM proxy.
- **Enterprise, governance-heavy:** Portkey.
- **Observability is the primary pain:** Helicone.
- **Cost-sensitive at scale with consistent traffic:** LiteLLM + direct provider contracts. The gateway markup compounds.

The convergence trend through 2026: every gateway now ships caching, guardrails, MCP support, and the major routing strategies. Differentiation has shifted to operational polish (UI, multi-tenancy, deployment model) and to the depth of routing expressiveness (Portkey leads on conditional routing; LiteLLM on raw provider coverage).

## Open Questions Going Forward

The category's unsolved problems as of mid-2026: **quality-aware routing without offline benchmarks** (most routing assumes static model quality rankings that go stale as providers update silently), **stateful routing for agents** (preserving KV cache and tool-call context when failing over mid-trajectory remains hard), and **transparent cost attribution across long agent runs** (charging back per-feature in a system where one user request spans 50 LLM calls across 5 models is non-trivial). Expect 2026-2027 entrants to differentiate here rather than on the unified-API axis, which is now commodity.
