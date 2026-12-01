---
doc_id: llmops-agentops-survey-2026-06-17-experiment-tracking
title: 'Experiment Tracking for LLM Systems: A Research Report (2024-2026)'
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

# Experiment Tracking for LLM Systems: A Research Report (2024-2026)

## Executive Summary

The experiment tracking landscape for LLM systems has evolved substantially between 2024 and 2026, driven by the unique challenges of probabilistic outputs, agentic workflows, and the need to evaluate qualitative behavior at scale. The three incumbent ML tracking platforms — MLflow, Weights & Biases, and Comet — have each shipped purpose-built LLM stacks (MLflow GenAI, W&B Weave, Comet Opik), while OpenTelemetry's GenAI Semantic Conventions have emerged as the connective tissue preventing vendor lock-in. Reproducibility, once a matter of seeding NumPy, now requires hashing prompt versions, tool registries, retrieval indices, and judge model snapshots.

## 1. MLflow GenAI: From ML Lifecycle to Agent Platform

MLflow's transition from a model-centric tool to a full GenAI platform is the most aggressive pivot among incumbents. As of MLflow 3.x (2025-2026), the GenAI surface area covers four pillars:

**Tracing.** `mlflow.openai.autolog()`, `mlflow.langchain.autolog()`, `mlflow.llama_index.autolog()`, `mlflow.dspy.autolog()` instrument 15+ frameworks with one line. Traces capture prompts, retrievals, tool calls, token usage, latency, and cost. The production-optimized `mlflow-tracing` package ships at ~5% of the full MLflow install size — a deliberate split for production agents where the full tracking server is overkill. Async logging keeps tracing off the hot path.

**Prompt Registry.** Git-style commit-based versioning with immutable versions, addressable via `prompts:/<name>/<version_or_alias>` URIs. `mlflow.genai.load_prompt()` automatically links the prompt version to the active trace and run, producing end-to-end lineage from prompt edit → model log → production trace. This addresses the "which prompt was deployed when this regression appeared" question directly.

**Prompt Optimization.** Integration with DSPy's MIPROv2 algorithm lets you register a baseline prompt, register optimized variants, and link them to model versions — closing the loop from registry to data-driven optimization without manual A/B scaffolding.

**OpenTelemetry Native.** MLflow Tracing implements GenAI Semantic Conventions, meaning traces are exportable to any OTEL-compatible backend (Tempo, Honeycomb, Datadog). This is a deliberate anti-lock-in posture: you can adopt MLflow for the registry and route traces elsewhere.

For the lab's RTX 3080 Ti setup, MLflow's appeal is the local-first story — the tracking server runs on the box, the artifact store can be MinIO, and nothing leaks to a vendor.

## 2. Weights & Biases Weave: Agent-First Observability

W&B's Weave is the most aggressively agent-shaped of the three. Where MLflow grafted GenAI onto an ML lifecycle tool, Weave was rebuilt around the assumption that the primary unit is a multi-turn agent session, not a training run.

**Session/turn structure.** Traces are organized into sessions and turns from the ground up, which makes multi-agent and multi-tool workflows debuggable in a way generic span-based tracers struggle with. The September 2025 release added step-by-step RL training visibility, and Claude Agents tracing integration landed late 2025.

**Evaluation as a first-class surface.** Weave Evaluations support LLM-as-a-judge scorers, custom Python scorers, and a comparison UI for evaluation-vs-evaluation diffs. The September 2025 release brought no-code evaluation runs directly in the Weave UI — significant for teams where the people running evals aren't the people writing Python.

**Monitors and Guardrails.** Production traces can be scored continuously with the same scorers used in offline eval. Guardrails block prompt-injection attacks and harmful outputs at request time. Monitors can use merged scorers, and Slack/webhook routing turns production signals into iteration triggers.

**W&B MCP Server.** Late 2025 shipped an agent-native MCP interface to experiments and traces, explicitly designed so coding agents (Claude Code is named in the marketing) can read production data, run evals, and execute iteration loops autonomously — Karpathy-style "autoresearch" framing.

**Playground.** Bring-your-own-key prompt and model comparison against production traces. Useful for the "would Sonnet 4.7 have done this better?" question without redeploying.

The Weave SDK release notes through 2025 show steady investment in OpenTelemetry semantic conventions, write-ahead log support for trace ingestion, cache-token cost accounting, and PII redaction (`redact_pii_exclude_fields`) — all production-grade concerns rather than demo features.

## 3. Comet Opik: Open-Source LLM Observability

Comet's bet — Opik — is the most explicitly open-source of the three, with a permissive license and a 40M-traces-per-day claimed scale ceiling. Architecturally, Opik runs on ClickHouse for trace storage, MySQL for metadata, Redis for caching/rate-limiting/streams, all behind an OpenTelemetry-instrumented backend.

**Tracing.** The `@track` decorator and `track_openai()` wrapper are the canonical entry points. Nested calls inherit the parent trace context. Integrations cover LangChain, Google ADK, AutoGen, Flowise, and most LLM providers.

**Evaluation.** A two-axis taxonomy: **heuristic metrics** (`EqualsMetric`, `ContainsMetric`) and **LLM-as-a-judge metrics** (`HallucinationMetric`, `AnswerRelevance`, `ContextPrecision`, moderation scorers). The `evaluate()` function takes a dataset, a task function, and a list of metrics, returns scores, and logs everything to a project-scoped experiment.

**Opik Agent Optimizer.** A dedicated SDK that optimizes prompts and agent configurations against an eval set — Opik's counterpart to MLflow's DSPy integration.

**CI/CD integration.** PyTest plugin turns regression tests into Opik experiments, suitable for gating PRs on LLM behavior changes.

**Online evaluation.** Production traces can be scored in real time by LLM judges, with results feeding the same dashboards as offline eval — closing the offline/online divide that historically forced teams to maintain two separate eval stacks.

## 4. Prompt Experiments and A/B Testing

The discipline that's emerged across all three platforms: **treat prompts as code, version them with content hashes, and link every production trace back to the exact prompt version that produced it.**

The standard A/B telemetry pattern in 2025-2026:

1. Register prompt variants (`v1`, `v2`) with aliases (`production`, `candidate`).
2. Route a fraction of production traffic via the candidate alias.
3. Log per-trace: prompt version hash, model id + version, retrieval index hash, tool registry hash, seed (where supported), and request id.
4. Score both arms with the same scorer suite — both offline (held-out eval set) and online (production traces).
5. Compare with bootstrap confidence intervals; in the lab's regime, the pre-registered standard is N≥8 seeds + pass^k (ADR-004), which translates cleanly to prompt-arm comparison.

The key 2025 shift: **multi-turn agent A/B tests** are now the default, not single-shot. Weave's session/turn model and MLflow's session grouping both reflect that turn-level A/B is insufficient — agents diverge across turns, and only session-level scoring catches drift.

## 5. Reproducibility Hashes

Reproducibility for LLM systems is fundamentally weaker than for classical ML. Even with `temperature=0`, the same prompt to the same model on the same API can return different bytes due to nondeterminism in batched kernel execution on the provider side. The 2025-2026 best practice is to hash everything you control and document everything you don't:

**Hash inputs (you control these):**
- Prompt template content hash (SHA-256 of the rendered template, not the filled-in version).
- Model id + version string (e.g., `claude-opus-4-7-20251115` not `claude-opus`).
- Sampling params (`temperature`, `top_p`, `top_k`, `seed`, `max_tokens`, `stop`).
- Tool registry hash — list of tool names + their JSON schemas, sorted and hashed.
- Retrieval index hash — for RAG, the embedding model id + index snapshot id + reranker id.
- Judge model id + judge prompt hash — separately from the system under test.

**Document outputs (you can't control these):**
- Provider-side build/version where exposed (Anthropic and OpenAI both return version headers).
- Cache hits — Anthropic's prompt caching changes effective sampling; W&B Weave now tracks cache token usage in cost calcs.

**Lab-specific guidance.** Per ADR-004 and the 2026-06-17 contamination probe amendment, any LLM experiment with eval-train overlap risk requires a paired orig/perturbed eval at n≥100 stratified per category (raised from n≥50 based on PaCoST EMNLP'24; n=400 ideal). The hash stack above is necessary but not sufficient — contamination detection is a separate gate before a finding can ground claims above importance 5.

## 6. OpenTelemetry GenAI Semantic Conventions

The under-discussed story of 2025-2026 is the convergence on **OTEL GenAI Semantic Conventions** as the lingua franca. MLflow Tracing, W&B Weave (via their OTEL integration), and Opik all emit and/or ingest the same span attributes — `gen_ai.system`, `gen_ai.request.model`, `gen_ai.usage.input_tokens`, `gen_ai.usage.output_tokens`, etc. This means a single instrumentation can fan out to multiple backends, and platform migration costs are dropping rapidly.

For the lab, this implies: instrument once at the OTEL layer, store traces in DuckDB/Postgres locally, and treat MLflow/Weave/Opik as visualization layers rather than ingestion lock-ins.

## 7. Decision Framework for the Lab

Given the deployable-local-agents charter and single-3080-Ti hardware:

- **MLflow GenAI** if the lab wants tight prompt-registry-to-model-version lineage, DSPy-style optimization loops, and a fully local self-hosted footprint. Strongest reproducibility story via immutable prompt versions.
- **W&B Weave** if multi-turn agent observability and live coding-agent-driven iteration loops via MCP are the priority. Strongest UX for session-level debugging. Cloud-by-default; local stories weaker.
- **Comet Opik** if open-source self-hosting with high-throughput trace ingestion (ClickHouse-backed) and a PyTest CI integration matters most. Strongest scaling headroom of the three open-source-friendly options.

All three are OpenTelemetry-compatible enough that the lab could instrument once with OTEL GenAI conventions and switch backends later. For a research lab specifically (rather than a production team), the MLflow + local DuckDB sweep-analysis stack already in use (`packages/lab-sweep`) composes most naturally with MLflow GenAI's prompt registry and run-linked traces — minimal lift over the current `lab.sweep` + MLflow tracking foundation.

## Sources

Sources:
- [MLflow for Agents and LLMs](https://mlflow.org/docs/latest/genai/)
- [MLflow LLM Tracing and Agent Observability](https://mlflow.org/docs/latest/genai/tracing/)
- [MLflow Prompt Registry](https://mlflow.org/docs/3.5.0/genai/prompt-registry/)
- [MLflow Use Prompts in Apps](https://mlflow.org/docs/latest/genai/prompt-registry/use-prompts-in-apps.md)
- [MLflow Version Tracking Quickstart](https://mlflow.org/docs/latest/genai/version-tracking/quickstart/)
- [W&B Weave Documentation](https://docs.wandb.ai/weave)
- [W&B Weave SDK Release Notes](https://docs.wandb.ai/release-notes/weave-sdk-releases)
- [W&B Weave Product Page](https://wandb.ai/site/weave/)
- [W&B Feature Releases Blog](https://wandb.ai/fully-connected/blog/feature-releases)
- [W&B LLM Observability Guide](https://wandb.ai/site/articles/llm-observability/)
- [Opik Documentation](https://www.comet.com/docs/opik)
- [Opik Evaluation Guide](https://www.comet.com/docs/opik/latest/evaluation/advanced/evaluate_your_llm)
- [Opik GitHub Repository](https://github.com/comet-ml/opik)
- [Building Opik: Architecture and Engineering](https://www.comet.com/site/blog/llm-observability-architecture-engineering/)
