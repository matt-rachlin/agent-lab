---
doc_id: llmops-agentops-survey-2026-06-17-llmops-overview
title: 'LLMOps: An Operational Discipline for the Generative AI Era (2024–2026)'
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

# LLMOps: An Operational Discipline for the Generative AI Era (2024–2026)

## Definition and Origin

LLMOps (Large Language Model Operations) is the set of practices, tooling, and organizational disciplines required to develop, deploy, monitor, and continuously improve applications built on top of large language models. The term emerged in late 2022 following the release of ChatGPT, and crystallized through 2023–2024 as enterprises confronted the gap between prototyping with foundation-model APIs and running production systems against them. By 2025, industry analysts—including Gartner, Databricks, AWS, Google Cloud, and Microsoft—treated LLMOps as a distinct subdiscipline of MLOps with its own reference architectures and tooling categories.

A widely cited working definition, drawn from Databricks' 2024 guidance, frames LLMOps as "the operational capabilities and infrastructure required to fine-tune and deploy foundation models as part of an end-to-end production workflow." Microsoft Learn's 2025 Azure architecture documentation defines it more broadly as "the discipline of managing the full lifecycle of LLM-powered applications—including prompt engineering, retrieval pipeline management, evaluation, deployment, and observability—at production quality." The common thread across vendor and practitioner definitions is **lifecycle management of LLM-powered applications**, not merely of the models themselves.

## Scope: What LLMOps Covers

The 2024–2026 consensus scope spans roughly nine activity areas, most articulated in some form by every major cloud provider's reference architecture:

1. **Model selection and sourcing** — choosing between hosted APIs (OpenAI, Anthropic, Google), open-weight models (Llama, Mistral, Qwen, DeepSeek), and fine-tuned variants; tracking model versions, licenses, and provider terms.
2. **Prompt engineering and management** — versioning prompts as first-class artifacts, A/B testing prompt variants, maintaining prompt registries, and treating prompts as code subject to review and CI.
3. **Retrieval-augmented generation (RAG) pipelines** — chunking strategies, embedding model selection, vector store management, reranking, and hybrid retrieval. By 2025, RAG is treated as a core LLMOps subdomain rather than an application pattern.
4. **Fine-tuning and adaptation** — supervised fine-tuning (SFT), LoRA/QLoRA, DPO, RLHF/RLAIF, and continued pretraining workflows. Includes synthetic data generation pipelines and contamination checks.
5. **Evaluation** — offline benchmarks, LLM-as-judge harnesses, human-in-the-loop review, regression suites tied to product KPIs, and adversarial/red-team evaluation. The 2025 emphasis is on **pre-registered, multi-seed, statistically rigorous** evaluation (see Inspect AI, Stanford HELM updates, OpenAI Evals).
6. **Deployment and serving** — inference servers (vLLM, SGLang, TGI, TensorRT-LLM, Triton), quantization (GPTQ, AWQ, GGUF, FP8), batching strategies, KV-cache management, and the cost/latency trade space.
7. **Observability and tracing** — token-level cost tracking, latency percentiles, prompt/response logging, structured trace capture (OpenTelemetry GenAI semantic conventions, ratified in 2024–2025), and quality drift detection.
8. **Safety, guardrails, and governance** — input/output filtering, jailbreak detection, PII redaction, policy enforcement, audit trails, and increasingly EU AI Act compliance (in force from August 2026 for general-purpose AI obligations).
9. **Agentic operations ("AgentOps")** — by 2025 a recognizable sub-discipline, covering tool-use orchestration, multi-agent coordination, sandboxing, and long-horizon trajectory evaluation. Anthropic's 2024–2025 publications on agents, OpenAI's Responses API (2025), and the Model Context Protocol (MCP, open-sourced by Anthropic November 2024) anchored much of this work.

## How LLMOps Differs From MLOps

LLMOps shares the lifecycle-management ambition of MLOps but diverges on several axes that are now widely catalogued (Databricks, AWS, Google Cloud, Microsoft, and Red Hat all publish comparison tables along similar lines):

| Axis | Classical MLOps | LLMOps |
|---|---|---|
| **Primary artifact** | Custom-trained model | Foundation model + prompts + retrieval index + tools |
| **Compute profile** | Training-heavy; inference often cheap | Training rare for most teams; inference is the dominant cost |
| **Iteration unit** | Retraining cycle (days–weeks) | Prompt edit, RAG chunking change, tool addition (minutes–hours) |
| **Evaluation** | Held-out test set; quantitative metrics (AUC, F1) | Open-ended; LLM-judges, rubrics, human review, multi-seed pass^k |
| **Versioning** | Model weights + features | Model + prompts + retrieval corpus + tool schemas + system prompt |
| **Failure modes** | Distribution shift, label drift | Hallucination, prompt injection, jailbreaks, tool misuse, cost blowups |
| **Latency** | Often batch | Streaming token output; user-facing p50/p99 critical |
| **Cost model** | Capex (training GPU) | Opex (per-token API or hosted serving) |
| **Reproducibility** | Seed + data + code | Plus model provider version, sampling temperature, retrieval snapshot |
| **Governance focus** | Bias, fairness, data lineage | Above + safety policy, jailbreak resistance, content provenance, regulatory disclosure |

The practical implication, repeated in vendor guidance from 2024 onward, is that **LLMOps tooling must treat prompts, retrieval corpora, and tool schemas as versioned first-class artifacts on par with model weights**. A change to a chunking parameter, a system prompt, or an MCP tool definition can shift behavior as much as a model swap, and the operational substrate has to capture and replay that.

## Key Components of an LLMOps Stack

A reference stack assembled from 2024–2026 vendor architectures and the LangChain "State of AI Agents" (2024) and "AI Agents in Production" (2025) reports typically includes:

1. **Foundation-model layer** — hosted API gateways (LiteLLM, Portkey, OpenRouter), on-prem inference servers (vLLM, SGLang, TGI), and model registries with provenance and license metadata.
2. **Prompt and template management** — repositories such as LangSmith, Langfuse, Humanloop, PromptLayer, Helicone, or in-house equivalents. Increasingly Git-backed for review workflows.
3. **Retrieval layer** — vector stores (LanceDB, Qdrant, Weaviate, pgvector, Pinecone), embedding services, rerankers (Cohere Rerank, BGE-reranker, Voyage), and chunkers. 2025 saw broad adoption of hybrid (BM25 + dense) and late-interaction (ColBERT-style) retrieval.
4. **Orchestration / agent frameworks** — LangChain/LangGraph, LlamaIndex, Haystack, Pydantic AI, OpenAI Agents SDK, Anthropic's Claude Agent SDK, CrewAI, AutoGen, DSPy. The framework consolidation predicted in 2024 partially materialized through 2025 around LangGraph and the agent SDKs from model providers.
5. **Tool layer / MCP** — the Model Context Protocol, originated by Anthropic in November 2024, was adopted by OpenAI, Google, and Microsoft through 2025 as a de facto standard for tool/data interfaces. By 2026 MCP servers are a unit of inventory and access control in enterprise LLMOps.
6. **Evaluation** — Inspect AI (UK AI Safety Institute), OpenAI Evals, lm-evaluation-harness, HELM, Promptfoo, Ragas (for RAG), DeepEval, and in-house judge harnesses. Multi-seed and contamination-aware evaluation is the 2025 norm in serious shops.
7. **Observability and tracing** — Langfuse, LangSmith, Arize Phoenix, WhyLabs/Datadog LLM Observability, Helicone, OpenLLMetry, and OpenTelemetry's GenAI semantic conventions. Token cost, latency, error class, and quality scoring are the standard signals.
8. **Safety / guardrails** — NVIDIA NeMo Guardrails, Guardrails AI, Llama Guard 2/3, Prompt Shield (Azure), Lakera, and provider-side moderation. Jailbreak and prompt-injection detection moved from research papers in 2023 to default production controls by 2025.
9. **CI/CD and deployment** — eval-gated promotion pipelines, canarying with shadow traffic, structured rollback. The "LLM CI" pattern—run eval suite on every prompt or retrieval change—is now standard guidance from AWS, GCP, and Azure architecture centers.

## Tooling Landscape Snapshot (2024–2026)

The 2024–2026 landscape can be grouped into clusters, with consolidation and category-blurring increasing through 2025:

- **End-to-end platforms** — Databricks Mosaic AI, AWS Bedrock + SageMaker, Google Vertex AI, Azure AI Foundry (rebranded from Azure ML / AI Studio in 2024). All four ship reference LLMOps architectures and integrated evaluation, deployment, and observability.
- **Open-source orchestration** — LangChain/LangGraph (the dominant general-purpose framework by usage per its 2024 and 2025 surveys), LlamaIndex (RAG-focused), Haystack, DSPy (programmatic prompt optimization, increasingly used as a compiler-style layer above other frameworks).
- **Observability specialists** — Langfuse (open source, fastest-growing per its 2025 reports), LangSmith (LangChain-affiliated), Arize Phoenix, Helicone, WhyLabs. Datadog and New Relic added first-class LLM observability through 2024–2025.
- **Evaluation specialists** — Inspect AI emerged as a research-credible standard after UK AISI adoption; Promptfoo and DeepEval are common in product teams; Ragas remains the default for RAG-specific eval.
- **Inference and serving** — vLLM remains the default open-source inference server; SGLang gained ground through 2025 on structured-output and agent workloads; NVIDIA Dynamo (announced GTC 2025) targets disaggregated serving at scale.
- **Guardrails / safety** — NeMo Guardrails, Guardrails AI, Llama Guard family, Lakera Guard, Prompt Shield. Increasingly bundled into platform offerings rather than purchased standalone.
- **Agent infrastructure** — LangGraph, OpenAI Agents SDK, Claude Agent SDK, plus sandboxing (E2B, Modal, gVisor-based in-house) for tool execution. MCP server ecosystems (community + vendor) grew sharply through 2025.

## Industry Guidance and Standards Worth Citing

- **Databricks**, "The Big Book of MLOps" (3rd ed., 2024 update with LLMOps chapter), and the 2025 Mosaic AI architecture documentation.
- **Google Cloud**, "MLOps for Generative AI" Vertex AI architecture guide (current revision 2025).
- **AWS**, Well-Architected Framework Generative AI Lens (published 2024) and the AWS Generative AI Reference Architecture (2025).
- **Microsoft**, Azure Architecture Center "LLMOps with prompt flow" (2024–2025) and the AI Foundry observability docs (2025).
- **Red Hat**, "MLOps vs LLMOps" briefings (2024–2025).
- **OpenTelemetry**, GenAI Semantic Conventions (initial release 2024, evolving through 2025–2026).
- **NIST AI Risk Management Framework**, Generative AI Profile (released July 2024), increasingly the reference for enterprise governance language.
- **EU AI Act** — published 2024, with general-purpose AI obligations entering force August 2026; drives much of the 2025–2026 push for documentation, evaluation logs, and provenance tooling.
- **LangChain**, "State of AI Agents 2024" and "AI Agents in Production 2025" surveys — useful for adoption numbers and framework usage.
- **a16z**, "Emerging Architectures for LLM Applications" (2023, updated 2024) and the 2025 "AI Agent Stack" map — widely cited landscape framings.

## Where the Discipline Is Heading

Three shifts are visible in 2025–2026 guidance and worth flagging in any current overview:

1. **From prompt-ops to agent-ops.** The unit of deployment is moving from a single prompt-response pair to a multi-step agent with tools, memory, and approvals. Observability, evaluation, and safety tooling are being rebuilt around trajectories rather than single calls.
2. **From bespoke integrations to protocol-mediated stacks.** MCP for tools/data and the OpenTelemetry GenAI conventions for traces are creating interop substrates that reduce vendor lock-in and enable cross-framework portability.
3. **From "ship the demo" to evaluation-gated promotion.** Pre-registered, multi-seed evaluation with contamination probes—long advocated by academic groups and bodies like UK AISI—is becoming table stakes for enterprise rollouts, particularly under emerging EU AI Act obligations.

The net picture: LLMOps in 2026 is a recognizable discipline with reference architectures, an emerging interop layer, and converging tooling categories—still less mature than MLOps was at an equivalent point, but moving fast, and now clearly distinct in scope, artifacts, and failure modes from its predecessor.
