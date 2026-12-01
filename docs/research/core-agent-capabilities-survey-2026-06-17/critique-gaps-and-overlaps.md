---
doc_id: core-agent-capabilities-survey-2026-06-17-critique-gaps-and-overlaps
title: 'core-agent-capabilities-survey-2026-06-17: critique-gaps-and-overlaps'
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

### Perception
- **3D/spatial perception**: Point clouds, depth estimation, NeRF/Gaussian Splatting for embodied agents. No coverage of MiDaS, DepthAnything v2, DUSt3R, or spatial reasoning models like SpatialLM (2025).
- **Video perception**: Temporal reasoning, video QA. Missing VideoLLaMA, Video-LLaVA, LongVU, Apollo, NVILA video models, and benchmarks like Video-MME, MVBench, LongVideoBench.
- **Sensor fusion**: Multi-modal alignment beyond vision+text+audio (LiDAR, IMU, tactile, proprioception). Touch sensing (Digit, GelSight, AnySkin) for embodied agents is absent.
- **Active perception**: Where to look next, visual attention policies, foveated rendering for agents. EgoLifter, ego-centric perception (Ego4D, EgoExo4D).
- **Streaming/continual perception**: Online perception for live video streams, streaming ASR-LLM integration beyond Whisper derivatives.
- **Perception under adversarial conditions**: Robustness to typographic attacks on VLMs, OCR adversarial examples, screen-injection attacks.
- **Chart/diagram reasoning**: ChartQA, PlotQA, ChartGemma, ChartLlama — promised in perception_multimodal intro but not actually covered.
- **Scientific figure/formula understanding**: Beyond Nougat — Pix2Text, LaTeX-OCR, MathPix-class systems, ScienceQA.

### Planning
- **Monte Carlo Tree Search for LLMs**: LATS (Language Agent Tree Search), RAP (Reasoning via Planning), MCTSr, AlphaMath, rStar-Math, ReST-MCTS*. Major gap given how influential these have become.
- **Process reward models (PRMs)**: Math-Shepherd, OmegaPRM, Skywork-PRM, Qwen2.5-Math-PRM — central to planning verification in 2024-2026.
- **Inference-time scaling laws**: OpenAI o1/o3-style RL-trained reasoning, DeepSeek-R1, QwQ, test-time compute trade-offs.
- **Search algorithms over LLM outputs**: Beam search variants, best-of-N with verifiers, weighted majority voting, self-consistency at scale.
- **Constraint satisfaction & SAT/SMT integration**: LLM + Z3, neuro-symbolic constraint solving (LINC, SatLM).
- **Plan verification & validation**: VAL, plan validators, LLM-as-verifier failure modes (Valmeekam et al. critique).
- **World models for planning**: Dreamer, model-based RL connections, learned simulators (Genie 2, GameNGen).
- **Multi-agent planning/coordination**: Mostly absent — no MetaGPT, ChatDev, AutoGen orchestration patterns at planning level, agent communication protocols.

### Action
- **Sandboxing & security**: E2B, Modal, Daytona sandboxes; container escape risks for code-as-action; capability-based security for tool use.
- **Tool retrieval at scale**: AnyTool, ToolGen (generative tool retrieval), Toolshed — only briefly touched.
- **Action-space learning**: Voyager (skill library), agent skill bootstrapping, learned action abstractions.
- **API authentication/OAuth flows in agents**: Critical for production but absent.
- **Speech-to-action**: Voice-first agents bypassing text — mentioned in perception_audio but not in action docs.
- **GUI agents on mobile**: AppAgent, MobileAgent, Ferret-UI 2, Mobile-Agent-v3 specifically as action systems (perception_multimodal covers grounding but not action).

### Memory
- **Hybrid memory architectures**: HippoRAG (neurobiologically-inspired graph memory), RAPTOR (hierarchical summarization), Self-RAG, GraphRAG (Microsoft).
- **Forgetting/memory consolidation**: When/how to evict, memory decay policies, EM-LLM (Episodic Memory LLM).
- **Personalization memory**: User-model memory, preference learning beyond simple key-value (PERSONA, LaMP benchmark).
- **Memory benchmarks**: LongMemEval, LoCoMo, MemoryBank — evaluation is undercovered.

### Reasoning Loops
- **Debate & adversarial collaboration**: Multi-agent debate (Du et al.), society of minds, AutoGen GroupChat patterns.
- **Self-consistency variants**: Universal Self-Consistency, weighted sampling.
- **Reasoning-trained models impact**: How o1/R1-style models change loop design (loops become internal to the model).

### Embodied
- **Sim-to-real transfer**: Domain randomization, real-to-sim-to-real pipelines.
- **Imitation learning datasets at scale**: Beyond Open X-Embodiment — AgiBot World mentioned but no DROID details, RH20T, BridgeData V2.
- **Humanoid-specific work**: Figure 02/03, Unitree, NEO, GR00T (NVIDIA) — only briefly noted.
- **Whole-body control**: Locomotion + manipulation integration.

### Attention/Focus
- **Long-context architectures**: Mamba/SSMs, Jamba, Titans (Google), RWKV — alternatives to attention undercovered.
- **KV-cache management**: H2O, Scissorhands, SnapKV, PyramidKV — production-critical and absent.
- **Prefix caching strategies**: Beyond static caching — adaptive cache invalidation.

### Cross-cutting Gaps
- **Safety/alignment in agents**: Prompt injection (mentioned briefly), agent jailbreaks, indirect injection (Greshake et al.), AgentDojo benchmark, InjecAgent.
- **Cost/latency engineering**: Speculative decoding, model routing (RouteLLM), draft-and-verify for agents.
- **Evaluation methodology**: LLM-as-judge calibration, TauBench, AgentBench, GAIA — scattered mentions, no unified treatment.
- **Reliability engineering**: Retry policies, idempotency, partial failure recovery in long-horizon execution.
- **Continual/online learning**: How agents update from deployment experience without catastrophic forgetting.

## Overlaps

### Major
- **Tool use formats appear in three places**: `action_tool_use` (JSON/XML/MCP/code), `action_code_execution` (code-as-action vs JSON), and `action_computer_use` (action APIs). The code-vs-JSON debate is re-litigated independently in each. Consolidate into action_tool_use as the primary, code_execution as deep-dive on one variant.
- **MCP coverage** appears in `action_tool_use` (detailed) and `sota_2026` (MCP-Atlas benchmarks) — these complement but should cross-reference.
- **ReAct** is the central pattern in `reasoning_loops` but also discussed in `planning_llm` (ReAct vs plan-and-execute) and `action_tool_use` (as action emission strategy). Three different framings of the same pattern.
- **Plan-and-execute / LLMCompiler / ReWOO** covered in both `planning_llm` and implicitly in `reasoning_loops` (loop-vs-pipeline trade) — same systems, different framings.
- **Hierarchical decomposition** appears in `planning_hierarchical` (LLM-driven) and `planning_classical` (HTN) — the ChatHTN-style hybrids straddle both; explicit pointer needed.

### Moderate
- **Reflection/Reflexion** in `reasoning_loops` overlaps with memory consolidation in `memory_systems` (episodic lessons) and with planning refinement in `planning_hierarchical` (verifier-driven loops).
- **VLM grounding** for GUI in `perception_multimodal` (UGround, OS-Atlas, SeeClick) overlaps with `action_computer_use` (Operator, Claude Computer Use which depend on the same grounding tech). Currently treated as separate problems; they're one system.
- **VLA models** in `embodied_action` (RT-2, OpenVLA, π0) conceptually parallel computer-use VLAs in `action_computer_use` — both are perception-to-action models with discretized/continuous action heads. No cross-pollination noted.
- **Context distillation** in `attention_focus` overlaps with working memory management in `memory_systems` (MemGPT-style paging is functionally context pruning). Treated as separate fields when they're solving the same problem.
- **SOTA benchmarks** in `sota_2026` (OSWorld, SWE-bench, WebVoyager) are referenced piecemeal across `action_computer_use`, `perception_multimodal`, `action_tool_use`. SOTA doc should be the canonical benchmark reference.

### Minor
- Whisper/audio LLMs in `perception_audio` only tangentially connect to other docs; speech-to-action is unmentioned elsewhere despite being a real agent modality.
- Both `planning_classical` (PDDL+LLM) and `planning_llm` (LLMCompiler DAGs) discuss structured plan representations without unifying the discussion.
- Document parsing in `perception_text` (Docling, Marker) overlaps with `perception_multimodal` end-to-end VLM document understanding (olmOCR, Qwen2.5-VL) — the parser-vs-VLM convergence is noted in perception_text but the multimodal doc doesn't reciprocate.
