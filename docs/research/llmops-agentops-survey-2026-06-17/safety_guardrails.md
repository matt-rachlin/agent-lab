---
doc_id: llmops-agentops-survey-2026-06-17-safety-guardrails
title: 'Safety Guardrails in Production LLM Systems (2024-2026)'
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

# Safety Guardrails in Production LLM Systems (2024-2026)

## Executive Summary

Production LLM deployments in 2024-2026 have converged on a layered defense model: input filtering catches prompt injection and policy violations before tokens reach the model; output filtering catches hallucinations, unsafe completions, and data leaks before responses reach users. The market has split into three camps: (1) open-source orchestration frameworks (NeMo Guardrails, Guardrails AI), (2) classifier models (Llama Guard, Prompt Guard, ShieldGemma), and (3) managed services (AWS Bedrock Guardrails, Azure AI Content Safety, OpenAI Moderation). Regex-based and entity-recognition PII redaction remains the workhorse for compliance. The shipping reality is that no single guardrail is sufficient; production systems chain 3-7 distinct checks per request, accepting 100-400ms of added latency as the cost of safety.

## The Threat Surface

Production guardrails address a relatively stable set of harms:

1. **Prompt injection / jailbreaks** — direct ("ignore previous instructions") and indirect (malicious content in retrieved documents, tool outputs, or user-uploaded files). OWASP LLM Top 10 ranks this #1 since 2023.
2. **Unsafe outputs** — CSAM, self-harm, weapons synthesis, hate speech, defamation. Liability is concrete; enterprise contracts now require content moderation SLAs.
3. **PII / PHI leakage** — model regurgitates training data or echoes sensitive input to logs/third parties. GDPR Art. 17 and HIPAA exposure.
4. **Hallucination on grounded tasks** — RAG system invents citations or contradicts retrieved context. The 2024 "groundedness check" became a standard output guard.
5. **Topic drift / off-policy responses** — customer service bot gives legal advice. Cheaper to prevent than to litigate.
6. **Tool/agent misuse** — agent calls `delete_user` when it should call `read_user`. Authorization checks at the tool boundary, not the model boundary.

## Open-Source Frameworks

### NVIDIA NeMo Guardrails (2023, mature by 2025)

NeMo Guardrails introduced **Colang**, a DSL for defining conversational flows and rails. Five rail types: input, dialog, retrieval, execution, output. A typical config:

```colang
define user ask about competitor
  "what do you think of $competitor"
  "is $competitor better"

define flow
  user ask about competitor
  bot refuse competitor discussion
```

NeMo's architectural bet: dialog flows are first-class, so off-topic detection becomes a flow-matching problem rather than a classifier problem. The 2025 release added native integration with Llama Guard, AlignScore (for groundedness), and Patronus Lynx (hallucination detection). Production reports cite 200-500ms overhead per turn when all rails are active; selective rail activation per route is the standard optimization.

Trade-off: Colang flows are powerful but require maintenance as conversation surface grows. Teams report that after ~50 flows, regression testing becomes the bottleneck.

### Guardrails AI (2023, "Hub" model in 2024)

Guardrails AI took a different shape: a Python library that wraps LLM calls with **validators** drawn from a community hub. Validators are small, single-purpose: `ToxicLanguage`, `DetectPII`, `ProvenanceLLM`, `RegexMatch`, `ValidJson`, `CompetitorCheck`. The framework's `RAIL` spec (Reliable AI markup Language) lets you declare expected output structure and failure actions (`reask`, `fix`, `filter`, `noop`, `exception`).

```python
from guardrails import Guard
from guardrails.hub import ToxicLanguage, DetectPII

guard = Guard().use_many(
    ToxicLanguage(threshold=0.5, on_fail="exception"),
    DetectPII(["EMAIL_ADDRESS", "PHONE_NUMBER"], on_fail="fix"),
)
```

The hub model scaled — over 60 validators by mid-2025 — but inconsistent quality is a known issue. Production teams typically pin specific validator versions and run their own eval sets before deploying.

## Classifier Models

### Llama Guard (Meta, 2023→2025)

Llama Guard is a fine-tuned Llama model that classifies prompts and responses against a configurable taxonomy. Llama Guard 3 (8B and 1B variants, late 2024) covers 14 hazard categories from the MLCommons AILuminate taxonomy: violent crimes, non-violent crimes, sex-related, CSAM, defamation, specialized advice, privacy, IP, indiscriminate weapons, hate, suicide & self-harm, sexual content, elections, code interpreter abuse. The 1B variant runs comfortably on the 3080 Ti at ~100ms per classification; the 8B variant needs ~500ms.

Key strength: the taxonomy is editable via the system prompt, so a deployment can add custom categories (e.g., "off-topic for medical bot") without fine-tuning. Key weakness: false positive rate on benign technical content (security research, fiction) ranges 5-15% out of the box, requiring per-domain calibration.

### Prompt Guard / Prompt Guard 2 (Meta, 2024-2025)

Prompt Guard is a small (86M and 22M) BERT-based classifier specifically for prompt injection and jailbreak detection. Two labels: `INJECTION` (attempts to override system behavior) and `JAILBREAK` (attempts to bypass safety training). Latency is ~10-20ms on CPU, making it the standard "first gate" before more expensive checks. Prompt Guard 2 (2025) improved multilingual coverage and added a "benign" confidence score useful for thresholding.

Caveat: it's a static classifier against known patterns. Novel injection techniques (e.g., 2024's "many-shot jailbreaking", obfuscated unicode, encoded payloads) routinely bypass it. Defense in depth remains necessary.

### ShieldGemma (Google, 2024) / Granite Guardian (IBM, 2024)

Both are direct Llama Guard competitors. ShieldGemma ships at 2B/9B/27B. Granite Guardian (3.0 and 3.1) is part of IBM's Granite stack and adds **hallucination/groundedness** categories alongside harm categories — a useful single-model option for RAG deployments. Independent evals show Llama Guard 3 and Granite Guardian roughly tied on harm detection; Granite Guardian edges ahead on groundedness; ShieldGemma 27B leads on multilingual harm but at significant inference cost.

## Managed Services

### AWS Bedrock Guardrails (GA 2024)

Bedrock Guardrails provides six policy types in a single API: content filters (hate, insults, sexual, violence, misconduct, prompt attack), denied topics (free-text descriptions, embedding-matched), word filters (exact match + managed profanity list), sensitive information filters (PII + custom regex with `BLOCK` or `ANONYMIZE` actions), contextual grounding (groundedness + relevance scores for RAG), and automated reasoning checks (2024 preview — formal verification against a logical policy). The 2025 release added **independent API** mode so Guardrails can wrap non-Bedrock models, including self-hosted ones.

Pricing is per-text-unit and adds up: groundedness checks at scale can exceed the cost of the underlying model call.

### Azure AI Content Safety

Microsoft's offering covers text, image, and multimodal. Distinct features: **Prompt Shields** (jailbreak + indirect injection detection), **Groundedness Detection** (with reasoning mode that explains ungrounded spans), **Protected Material Detection** (copyrighted text/code), and a **Custom Categories** API for tenant-specific policies. Strong tie-in with Azure OpenAI; weaker story for self-hosted models.

### OpenAI Moderation (omni-moderation-latest, 2024)

Free tier, multimodal (text + image), covers harassment, hate, self-harm, sexual, violence, illicit categories. Adequate as a baseline filter; insufficient as the only filter for regulated domains. Most production teams use it as a fast pre-filter and reserve domain-specific checks for what slips through.

## PII Redaction

This is the least glamorous and most heavily deployed layer. Three approaches coexist:

1. **Regex + dictionary** — fastest, brittlest. SSN, credit card (with Luhn check), phone, email, IP. Microsoft Presidio ships a comprehensive default set; most teams extend with org-specific patterns (employee IDs, internal URLs).
2. **Named entity recognition** — Presidio's default uses spaCy; production deployments often substitute a transformer (BERT-base-NER, GLiNER). Catches names, locations, organizations that regex misses. ~30-80ms per request.
3. **LLM-based** — small model (Phi-3-mini, Gemma-2B) prompted to identify and replace PII. Most flexible, most expensive (~200ms+), highest false positive rate. Used as a backstop when regulatory exposure justifies the cost.

The standard production stack is Presidio for input, Presidio for output, and an LLM backstop only on logged/persisted text. Tokenization (replacing values with reversible tokens like `<EMAIL_1>`) is preferred over deletion when the downstream system needs to reconstruct the original.

## Architecture Patterns

### Layered pipeline (most common)

```
user input
  → input regex (PII, profanity, format)        ~5ms
  → Prompt Guard (injection/jailbreak)          ~15ms
  → Llama Guard 1B (harm taxonomy)              ~100ms
  → LLM call                                    ~500-2000ms
  → output regex (PII redaction)                ~10ms
  → Llama Guard 1B (output harms)               ~100ms
  → groundedness check (if RAG)                 ~150ms
  → response
```

Total guardrail overhead: 280-380ms before/after the model call. The standard optimization is parallel execution of independent checks and short-circuiting on any block.

### Async / sampling

For high-throughput chat, expensive checks (groundedness, deep content moderation) run async on a sample (1-10%) for monitoring rather than gating. Cheap checks (regex, Prompt Guard) gate every request.

### Model-side vs gateway-side

The 2025 trend is moving guardrails into the **gateway** (LiteLLM, Portkey, Kong AI Gateway) rather than per-application. Centralizes policy, simplifies audit, reduces per-team implementation drift. Trade-off: gateway becomes a critical path dependency.

## Evaluation and Red-Teaming

Production teams now run continuous adversarial evaluation:

- **Static suites** — HarmBench, JailbreakBench, AdvBench, AILuminate.
- **Generative red-teaming** — PyRIT (Microsoft), Garak (NVIDIA), Promptfoo, Giskard. PyRIT and Garak both ship 2025 releases with multi-turn attack support.
- **Custom corpora** — every regulated deployment maintains its own held-out attack set, refreshed quarterly.

Reporting standard: pass rate per category, false positive rate on benign control set, latency overhead. The OWASP LLM Top 10 and MITRE ATLAS are the common reference taxonomies.

## Open Problems (as of mid-2026)

- **Indirect injection** remains the hardest unsolved problem. Untrusted content in retrieved documents, tool outputs, or images can hijack agents in ways no current classifier reliably catches. Defense-in-depth via privilege separation (Simon Willison's "dual LLM" pattern, agent privilege boundaries) is the current best practice, not classifier improvement.
- **Multilingual coverage** — most guardrails are English-strong, weaker in other languages. Llama Guard 3 covers 8 languages; Prompt Guard 2 covers 6; long-tail languages are largely unprotected.
- **Agent-specific harms** — guardrails for tool-using agents (preventing destructive actions, scope creep, sandbox escape) are still ad-hoc. The gVisor + capability-based-tool-authorization pattern adopted in this lab reflects the broader industry direction.
- **Cost** — running 5+ guardrails per request can equal or exceed the inference cost of the underlying model. Distillation of guardrail models to smaller checkpoints (Prompt Guard 22M, Llama Guard 1B) is the response.

## Bottom Line for Local Agents

For a local-first agent on constrained hardware (the lab's target):

1. **Regex + Presidio** for PII on input and output. Cheap, deterministic, auditable.
2. **Prompt Guard 22M** (CPU) as first gate. ~10ms, catches the obvious.
3. **Llama Guard 1B** (bf16 on 3080 Ti) for harm classification of both input and output. ~100ms each way.
4. **Granite Guardian 2B or AlignScore** for groundedness on RAG output. Only when the response cites retrieved content.
5. **Tool-side authorization** (not model-side) for any destructive action. The model proposes, the tool layer decides.
6. **Red-team continuously** with PyRIT or Garak against your specific deployment. The static evals catch known patterns; your users will find new ones.

Total VRAM footprint for the classifier stack: ~3-4 GB, leaving headroom for the primary model. Total added latency: ~250-400ms — acceptable for interactive use, marginal for streaming.
