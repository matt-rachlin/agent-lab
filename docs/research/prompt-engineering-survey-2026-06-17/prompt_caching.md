---
doc_id: prompt-engineering-survey-2026-06-17-prompt-caching
title: 'Prompt Caching for Cost and Latency: A 2024-2026 Survey'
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

# Prompt Caching for Cost and Latency: A 2024-2026 Survey

## Executive summary

Prompt caching has moved from a niche inference optimization to a first-class API feature across all three frontier LLM providers (Anthropic, OpenAI, Google) between mid-2024 and 2026. The mechanism is conceptually simple — reuse the transformer's key/value (KV) tensors for token prefixes that recur across requests — but the engineering implications are large: 50-90% cost reductions and 40-85% TTFT (time-to-first-token) improvements on cache-hit paths, with API-specific quirks that materially affect prompt architecture.

This survey covers (1) the underlying KV-cache mechanism and prefix caching, (2) the three provider APIs as of 2026, (3) prompt design patterns that maximize hit rate, and (4) operational considerations for production agents.

## 1. KV-cache reuse: the mechanism

Transformer decoders compute attention over a key/value cache built up from every prior token. For an N-token prompt, the prefill stage computes N × L × H key and value vectors (L layers, H heads), then generation proceeds one token at a time appending to the KV cache. Prefill is compute-bound (quadratic in prompt length on the matmul side) and dominates TTFT for long prompts; generation is memory-bandwidth-bound.

**Prefix caching** observes that if two requests share an identical token prefix, the KV vectors for that prefix are bitwise reproducible (given fixed weights, fixed dtype, fixed sampling-independent prefill kernels). Storing those KV blocks keyed by a hash of the prefix tokens lets the server skip prefill entirely on the cached portion.

Open-source serving stacks productionized this in 2024:

- **vLLM** shipped automatic prefix caching (APC) in v0.4 (May 2024), using a block-level radix tree keyed on token-id hashes. Default block size 16 tokens; cache lives in the same paged-attention pool as active sessions and is LRU-evicted.
- **SGLang** (Zheng et al., NeurIPS 2024) introduced RadixAttention, which generalizes APC to support tree-structured speculative branches and explicit `system`/`user` segmentation. SGLang's radix tree dedupes across concurrent requests, not just sequential ones.
- **TensorRT-LLM** and **TGI** added block-reuse APIs in late 2024.

The cache key is typically `hash(token_ids[:N])` rather than text — tokenizer differences and BPE merges mean equivalent strings can hash differently if assembled differently (e.g., trailing whitespace, message-boundary tokens).

**Latency math.** Prefill at ~10K tok/s on a 3080 Ti for a 7B model means a 32K-token prompt costs ~3.2 s before the first generated token. A cache hit drops that to <100 ms (KV blocks copied from CPU/GPU cache). For agents that re-send a 30K-token system prompt + tool spec on every turn, this is the dominant latency.

## 2. Provider APIs (2026)

### 2.1 Anthropic

**Released** August 2024 as public beta; GA early 2025. Documented at docs.anthropic.com/en/docs/build-with-claude/prompt-caching.

- **Mechanism**: explicit cache breakpoints. The developer sets `"cache_control": {"type": "ephemeral"}` on a content block (system prompt segment, tool definition, or user message). The API caches the prefix *up to and including* that block.
- **Breakpoints**: up to 4 per request (raised from 1 in 2024). Order matters — caching is strictly prefix-based, so a breakpoint at block 3 caches blocks 1-3, and changing block 2 invalidates the cache for block 3.
- **TTL**: default 5 minutes from last hit (refreshed on read). A 1-hour TTL tier launched in late 2024 (`"type": "ephemeral", "ttl": "1h"`) at higher write cost.
- **Pricing** (Claude Sonnet 4.7, 2026):
  - Cache write: 1.25× base input price (5 min) or 2× (1 hour).
  - Cache read: 0.1× base input price (90% discount).
  - Output tokens: unchanged.
- **Minimum cacheable prefix**: 1024 tokens for Sonnet/Opus, 2048 for Haiku. Below threshold, breakpoints are silent no-ops — a common cause of "I added cache_control but see no savings" reports.
- **Reporting**: response includes `usage.cache_creation_input_tokens` and `usage.cache_read_input_tokens`. Anthropic's SDK exposes these on every response.

Anthropic's design is the most explicit of the three: the developer chooses what to cache, which makes optimization deterministic but requires understanding the prefix invariant.

### 2.2 OpenAI

**Released** October 2024 as automatic prompt caching; no API surface changes required.

- **Mechanism**: implicit. Any prompt ≥1024 tokens is automatically considered for caching; the API hashes the prefix in 128-token blocks and reuses on match. No `cache_control` field.
- **TTL**: 5-10 minutes typical, up to 1 hour during off-peak. Not configurable.
- **Pricing** (GPT-5, 2026): cache reads at 0.5× base input (50% discount — smaller than Anthropic's 90%). No write surcharge. Output unchanged.
- **Reporting**: `usage.prompt_tokens_details.cached_tokens` on each completion.
- **Scope**: caching is scoped to the organization, so requests from different API keys in the same org can share cache. Different orgs cannot.

OpenAI's automatic approach is simpler to adopt but offers less control. There's no way to force-cache a specific segment or extend TTL, and the discount is half Anthropic's. The 128-token block size is finer-grained than Anthropic's breakpoint model.

### 2.3 Google (Gemini)

Google ships **two** distinct caching products:

**Implicit caching** (default on Gemini 2.0/2.5, May 2025): same model as OpenAI — automatic prefix detection, 75% discount on cache reads, no API changes. Minimum 1024 tokens for Flash, 2048 for Pro.

**Explicit Context Caching API** (`cachedContents` resource, GA 2024): the developer uploads content as a named cache object with a configurable TTL (5 minutes to multiple days), then references it by ID in subsequent `generateContent` calls.

- **Pricing**: storage fee per million tokens per hour (~$1/M/hr for Pro) + cache-read discount (typically 75%). Storage cost can dominate if TTL is long and content is large.
- **Use case**: large documents queried many times over hours (a 1M-token book + 200 user queries amortizes the storage cost easily).
- **Minimum size**: 4096 tokens (higher than implicit).

Gemini is the only provider where explicit caching has a *storage* cost separate from per-request reads — appropriate given Gemini's long-context positioning (2M context on Pro).

### 2.4 Comparison

| | Anthropic | OpenAI | Gemini implicit | Gemini explicit |
|---|---|---|---|---|
| API surface | `cache_control` | none | none | `cachedContents` resource |
| Read discount | 90% | 50% | 75% | 75% + storage fee |
| Write surcharge | 25% (5m) / 100% (1h) | none | none | storage/hr |
| TTL | 5m or 1h | ~5-10m auto | ~5m auto | 5m to days |
| Min prefix | 1024-2048 tok | 1024 tok | 1024-2048 tok | 4096 tok |
| Control | explicit breakpoints | automatic | automatic | named cache objects |

## 3. Cache-friendly prompt design

The shared invariant across all three providers: **caching only helps the longest stable prefix.** A single changed token early in the prompt invalidates everything after it. Production prompt architecture flows from this.

### 3.1 Layered prompt structure

Order content from most-stable to least-stable:

1. **System prompt** (identity, policy, persona) — changes on deploy
2. **Tool definitions / function schemas** — change when tools are added
3. **Long static context** (codebase, doc corpus, knowledge graph) — changes per session
4. **Conversation history** — grows per turn
5. **Current user message** — changes every request

With Anthropic, place breakpoints at the boundaries between layers 2/3 and 3/4. With OpenAI/Gemini, the same order maximizes automatic hit rate.

### 3.2 Pitfalls that silently break caching

- **Timestamps in the system prompt.** `"Current date: 2026-06-16T14:23:11Z"` invalidates the cache every second. Move dynamic context after the cached prefix, or round to the hour/day.
- **User-specific tokens early.** `"You are helping user mattrachlin..."` — user identity should sit after the cached system prompt unless the agent is single-user.
- **Tool ordering instability.** If tool definitions come from a dict iteration, ensure deterministic ordering. Python dict order is insertion-stable since 3.7, but a code change that re-imports tools in a different order silently halves your cache hit rate.
- **Whitespace and trailing newlines.** Anthropic tokenizes `"text"` and `"text\n"` differently; if your template sometimes adds a trailing newline based on content length, the prefix hash flips.
- **Streaming vs non-streaming.** No effect on cache key, but worth confirming under load testing — cache writes happen on first complete response.
- **Model upgrades.** Switching from `claude-sonnet-4-5` to `claude-sonnet-4-7` invalidates all caches (different weights, different KV vectors). Plan migrations during low-traffic windows.

### 3.3 Conversation-history caching

The standard pattern for chat agents: cache the *prior* assistant turn's end-of-message as the breakpoint. Each new user turn re-uses the cached history up through the last assistant response.

```python
messages = [
    *history[:-1],
    {**history[-1], "content": [
        {"type": "text", "text": history[-1]["text"],
         "cache_control": {"type": "ephemeral"}}
    ]},
    {"role": "user", "content": new_user_message},
]
```

This caches everything through the last assistant turn. Cost per turn is then dominated by the new user message + new assistant response only.

### 3.4 Large-input caching (RAG, code agents)

For RAG over a large static corpus or coding agents loading a repo into context:

- **Anthropic**: load the corpus as a single system-prompt block with a cache breakpoint at the end. 90% read discount + 5-min TTL fits "user asks 5 follow-up questions about the same docs" workflows. For session-long work, use the 1-hour TTL despite the 2× write cost — payback at ~3 reads.
- **Gemini explicit**: best fit for large stable corpora queried over hours/days. The storage fee makes economic sense when read-volume × discount > storage-hours × fee.
- **OpenAI**: automatic caching works but the 50% discount makes large-corpus economics weaker; consider whether retrieval (returning only top-k chunks per query) beats full-context caching.

### 3.5 Agent loops

Coding/tool-use agents send the same tool spec + system prompt on every iteration. With Anthropic's explicit breakpoints, place one after the tool definitions and one after the most recent observation in the loop. Hit rates of 95%+ on the tool-spec prefix are typical, dropping per-turn cost by an order of magnitude for long agent trajectories.

The 5-minute default TTL aligns well with sub-second-per-turn agent loops; the 1-hour tier matters when an agent pauses for human review.

## 4. Operational considerations

### 4.1 Measurement

Log `cache_read_input_tokens` / `cached_tokens` per request. Hit rate = cached / (cached + uncached_input). Target 80%+ for chat agents, 95%+ for tool-loop agents on the system+tools prefix.

A common failure mode: the developer adds a breakpoint, sees no cache reads, and concludes caching is broken. Three usual causes: (1) prefix below minimum-token threshold, (2) a dynamic value earlier in the prefix, (3) cache eviction under load (Anthropic and OpenAI don't guarantee cache persistence, only best-effort within TTL).

### 4.2 Cost modeling

Anthropic's economics: a 30K-token cached prefix costs `30000 * 1.25 = 37500` token-equivalents on first write, then `30000 * 0.1 = 3000` per subsequent read. Break-even at 1.25 reads — essentially the first reuse pays for it. Over 100 reads in a 5-minute window: `37500 + 99 * 3000 = 334500` vs `100 * 30000 = 3000000` uncached. ~89% savings.

OpenAI: same scenario, `30000 + 99 * 15000 = 1515000` vs `3000000`. ~50% savings.

### 4.3 Local serving

For self-hosted (vLLM/SGLang), prefix caching is on by default in 2026 builds. Knobs:

- `--enable-prefix-caching` (vLLM, default true since 0.6)
- Block size: larger blocks = fewer hash lookups, smaller blocks = better partial-prefix hits. Default 16 is reasonable.
- KV cache memory: trade off active-session capacity vs cached-prefix capacity. SGLang's RadixAttention shares the same pool.
- For the 3080 Ti's 12 GB, KV cache for a 7B model at 16K context costs ~3-4 GB per session; cached prefixes eat into that budget.

### 4.4 Privacy

Caches are per-org (OpenAI), per-API-key project (Anthropic), per-project (Gemini). No cross-tenant leakage by design, but prefix caching does mean response times can leak prefix-match information to a co-tenant — a known side-channel concern surfaced in 2024 research. Mitigation: providers add jitter, and for security-sensitive prompts you can opt out (OpenAI: `cache_control: {"type": "none"}` on Anthropic; OpenAI has no opt-out, which has drawn audit-compliance pushback).

## 5. Bottom line

By 2026 the playbook is settled:

1. **Structure prompts as stable-prefix + variable-suffix.** This is the single highest-leverage change; it benefits all three providers and all open-source serving stacks.
2. **Choose provider caching mode by control needs.** Anthropic for explicit control and best discount; OpenAI for zero-effort with moderate savings; Gemini explicit for very-large or very-long-lived caches.
3. **Measure hit rate, not just cost.** Cache misses on what should be cached usually trace to a dynamic value sneaking into the prefix.
4. **For agents, cache the tool spec + system prompt aggressively.** This is where 90%+ savings live.
5. **For RAG, weigh full-context caching against retrieval.** Gemini's storage-based pricing and Anthropic's 1-hour TTL make full-context viable for session-bounded workloads.

The TTFT and cost reductions are real and large; the discipline cost is small (prompt-architecture hygiene). Production agents that don't cache are paying 5-10× more than they need to for the same behavior.
