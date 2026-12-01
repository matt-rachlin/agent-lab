---
doc_id: llmops-agentops-survey-2026-06-17-critique-gaps-and-overlaps
title: 'llmops-agentops-survey-2026-06-17: critique-gaps-and-overlaps'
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

## Gaps

### Core LLMOps topics not covered
- **Fine-tuning operationalization** — SFT/LoRA/QLoRA/DPO pipelines as ops concern. Tools missing: Axolotl, Unsloth, LLaMA-Factory, TRL, OpenPipe, Together fine-tuning API, Modal fine-tuning. Papers: QLoRA (Dettmers et al. 2023), DPO (Rafailov et al. 2023), ORPO, SimPO.
- **RAG operations as distinct subdomain** — chunking strategy ops, embedding model lifecycle, reranker management, hybrid retrieval tuning. Tools: LlamaIndex production patterns, Vespa, Weaviate, Pinecone, Qdrant ops, Cohere Rerank, ColBERT/ColPali, RAGAS for eval, TruLens. Mentioned tangentially but not as standalone topic.
- **Synthetic data generation pipelines** — Distilabel, NeMo Curator, Argilla, dataset curation/dedup (MinHash, semantic dedup), constitutional AI data generation. Papers: Self-Instruct, Evol-Instruct, Magpie.
- **Pre-deployment / offline evaluation frameworks** — Inspect AI mentioned only once at the end. Missing: HELM, lm-evaluation-harness (EleutherAI), BigBench, MT-Bench, Chatbot Arena methodology, AlpacaEval, Arena-Hard. LLM-as-judge calibration (Zheng et al. 2023 "Judging LLM-as-a-Judge").
- **Red teaming / adversarial testing as ops** — PyRIT (Microsoft), Garak (NVIDIA), Promptfoo red team mode, HarmBench, JailbreakBench. AI Verify, MLCommons AILuminate benchmark.
- **Model registry / weight management** — HuggingFace Hub as registry, MLflow Model Registry for GenAI, model card automation, weight provenance (SLSA for ML), Sigstore for model signing.
- **CI/CD for prompts and agents** — Promptfoo, prompt regression testing in PRs, GitHub Actions patterns for prompt eval, canary deployments specific to LLM apps.
- **Multi-tenancy and isolation patterns** — per-tenant model routing, data isolation in shared embedding indices, tenant-aware prompt caching.

### AgentOps-specific gaps
- **Tool/function calling infrastructure** — Berkeley Function Calling Leaderboard (BFCL) mentioned in passing, but no coverage of tool schema management, MCP server registry, tool versioning, tool authorization patterns. Tools: MCP servers ecosystem, ToolLLM, Gorilla.
- **Agent sandboxing and execution environments** — E2B, Modal sandboxes, Daytona, gVisor patterns, Firecracker for agents, Docker-in-Docker for code execution. CodeAct paradigm.
- **Long-horizon agent benchmarks** — SWE-bench, SWE-bench Verified, OSWorld, WebArena, VisualWebArena, GAIA, AgentBench mentioned briefly but not as ops concern. Missing: τ-bench depth, OpenAI's MLE-bench, Anthropic's SWE-Lancer.
- **Multi-agent orchestration patterns** — AutoGen mentioned; missing detail on Magentic-One, OpenAI Swarm, A2A protocol (Google), agent communication standards beyond MCP.
- **Agent simulation and replay** — Inngest, Temporal for durable agent execution, LangGraph Studio replay, Braintrust replays.
- **Reasoning model ops** — o1/o3/DeepSeek-R1/Claude extended thinking operational concerns: thinking token budgets, reasoning trace visibility, inference-time compute scaling. Touched on in cost doc only.

### Infrastructure / serving gaps
- **GPU operations and scheduling** — Run:ai, NVIDIA Dynamo touched on. Missing: KubeAI, Kueue, Volcano, KAITO, Karpenter for inference. MIG partitioning, GPU sharing patterns.
- **Inference autoscaling specifics** — KEDA, Knative for LLM, KServe, Ray Serve, BentoML — none mentioned. Cold start mitigation, scale-to-zero patterns.
- **Quantization ops** — GPTQ, AWQ, GGUF, FP8 mentioned in passing. Missing: llama.cpp ops, ExLlamaV2, Marlin kernels, smoothquant, INT4 vs FP4 trade-offs in serving.
- **Distributed inference** — tensor/pipeline/expert parallelism ops, disaggregated serving (DistServe, Mooncake paper), NIXL/UCX for KV transfer.
- **Edge / on-device LLM ops** — MLC mentioned. Missing: llama.cpp, Ollama, LM Studio, MLX (Apple), ONNX Runtime GenAI, mobile deployment patterns.

### Cross-cutting gaps
- **Data versioning for LLM systems** — DVC, LakeFS, Pachyderm for prompt+eval data lineage. Delta Lake for trace storage.
- **Feature stores adapted for LLM** — Feast for retrieval features, embedding feature stores.
- **Privacy-preserving inference** — confidential computing (TEE, Nitro Enclaves, NVIDIA H100 CC), differential privacy in fine-tuning (Opacus), federated LLM patterns.
- **AI Bill of Materials (AIBOM)** — SPDX 3.0 AI profile, CycloneDX ML-BOM. Touched compliance doc but not deeply.
- **Watermarking / provenance** — SynthID, C2PA for AI content, hash-based provenance.
- **Specific high-profile incidents missing from incident_response** — Samsung ChatGPT leak, Bing Sydney, NYC MyCity chatbot, DPD chatbot, NEDA Tessa, Microsoft Tay (historical baseline).
- **Benchmarks for the ops stack itself** — LiteLLM benchmarks, gateway latency overhead studies, observability overhead measurements.
- **Vendor lock-in / portability strategy** — beyond OTel: model abstraction layers (LiteLLM as portability), prompt portability between providers, eval portability.
- **Org/team structure** — who owns LLMOps (ML platform vs SRE vs product eng), on-call rotations for AI, AI center of excellence patterns. Mentioned tangentially.
- **Cost: training/fine-tuning cost** — cost_management doc covers inference only; missing fine-tuning spend tracking, spot/preemptible GPU strategies, reserved capacity (Anthropic priority tier, OpenAI scale tier).
- **Streaming / real-time agent ops** — voice agents (Vapi, Retell, LiveKit Agents, Pipecat), latency budgets for voice, interruption handling ops.
- **Caching beyond prompt cache** — semantic cache implementations (GPTCache, Redis Vector with similarity, MeanCache paper), cache invalidation strategies.

## Overlaps

- **OTel GenAI semantic conventions** — covered substantively in `observability_tracing`, `experiment_tracking`, and `sota_2026_ops`. Three docs make the same "OTel won the schema war" point. Consolidate canonical treatment in `observability_tracing` and have others reference it.
- **LiteLLM as gateway** — detailed in `model_routing_gateway`, repeated in `cost_management` (budgets/virtual keys) and mentioned in `safety_guardrails` (guardrails integration). The budget/virtual-key material in cost_management duplicates the gateway doc.
- **Prompt caching cost economics** — appears in `cost_management` (Anthropic 10x cheaper reads) and implicitly in `deployment_serving` (KV cache). The cache-aware routing point shows up in `model_routing_gateway` too.
- **LLM-as-judge** — appears in `llmops_overview`, `agentops_overview`, `eval_in_production`, and `experiment_tracking`. Each treats it differently (pre-deploy vs online vs scorer vs framework feature) but the conceptual intro is repeated.
- **Agent trajectory evaluation / pass^k** — covered in `agentops_overview` and referenced in `llmops_overview` (item 9) and `sota_2026_ops`. The benchmark list (SWE-bench, τ-bench, WebArena, OSWorld, BFCL, AgentBench) is duplicated verbatim between `agentops_overview` and `sota_2026_ops`.
- **MCP (Model Context Protocol)** — mentioned in `llmops_overview`, `agentops_overview`, `agent_memory_ops`, `model_routing_gateway`, and `sota_2026_ops`. No single doc owns the canonical MCP-ops treatment; all reference it superficially.
- **Tool-call rate as runaway-agent signal** — `incident_response` covers; `cost_management` mentions agent cost unboundedness; `agentops_overview` mentions cascading errors. Same phenomenon viewed from three angles without cross-reference.
- **EU AI Act dates** — `compliance_audit` is canonical. `llmops_overview` mentions Aug 2026 GPAI date in passing (minor overlap, acceptable).
- **Prompt registry primitives** — `prompt_management` is canonical but `experiment_tracking` (MLflow Prompt Registry section) re-covers the same registry semantics from MLflow's angle. Acceptable framing overlap but the "named + version + label + variables + audit log" enumeration repeats.
- **Span model / trace structure for agents** — `observability_tracing` and `experiment_tracking` (Weave session/turn structure) cover overlapping ground; the agent span attributes (`gen_ai.agent.id`, `execute_tool`, `invoke_agent`) appear in both.
- **Frameworks (LangGraph/CrewAI/AutoGen/OpenAI Agents SDK)** — listed in `agentops_overview` (construction step) and again in `sota_2026_ops` (framework race hierarchy). The sota doc supersedes; agentops_overview list is redundant.
- **Inspect AI** — mentioned in `llmops_overview` (item 5) and `sota_2026_ops`. No deep treatment in either; gap as much as overlap.
