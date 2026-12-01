---
doc_id: ai-assisted-coding-survey-2026-06-17-critique-gaps-and-overlaps
title: 'ai-assisted-coding-survey-2026-06-17: critique-gaps-and-overlaps'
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

### Inference & serving infrastructure
- **Speculative decoding / draft models for code**: Medusa, EAGLE-2/3, lookahead decoding, REST. Critical for Cursor Tab and Copilot Edits latency budgets — mentioned in `ide_assistants` only as "speculative-decoding endpoint."
- **vLLM, SGLang, TensorRT-LLM, llama.cpp** as serving backends for self-hosted code models. The lab's own ADR-015 SGLang work is directly relevant.
- **KV cache management / prefix caching** (Anthropic prompt caching, OpenAI's automatic prompt caching, vLLM's PagedAttention) — referenced economically in `cli_agents` but not architecturally.
- **Quantization for code models** (AWQ, GPTQ, FP8/INT8, GGUF Q4/Q5) and the accuracy/throughput tradeoffs specifically measured on coding benchmarks.

### Fine-tuning and post-training for code
- **RL from execution feedback / RLEF**: Meta's RLEF paper, DeepSeek-Coder-V2's RL pipeline, SWE-RL, AgentR, RLVR for code. This is the dominant 2025-2026 training paradigm and appears nowhere.
- **Instruction-tuning for code**: Magicoder/OSS-Instruct, WizardCoder, OctoCoder, self-instruct over code.
- **Long-context training for repo-scale**: position interpolation, YaRN, RoPE scaling as applied to code completion.
- **Mid-training / continued pretraining on repos** (DeepSeek-Coder-V2, Qwen2.5-Coder, StarCoder2 methodology).

### Specific open-weight code models
- **Qwen2.5-Coder / Qwen3-Coder family**, **DeepSeek-Coder / DeepSeek-Coder-V2**, **StarCoder2**, **Codestral / Codestral Mamba**, **CodeLlama**, **Granite Code**, **OpenCoder**, **Yi-Coder**. `sota_2026_coding` names DeepSeek V4 but the specialized code-model lineage is largely missing.
- **Fill-in-the-middle (FIM) training objective** — foundational for autocomplete; absent.

### Embedding & retrieval models for code
- **Code-specific embedding models**: Voyage-code-2/3, jina-code-embeddings, CodeSage, CodeRankEmbed, Nomic Embed Code. `repo_understanding` describes retrieval architecturally but never names the embedding stack.
- **ColBERT / late-interaction** for code retrieval.
- **Reranker models** (Cohere Rerank, jina-reranker, Voyage rerank) in the agent loop.

### Tool/protocol layer
- **MCP (Model Context Protocol)** ecosystem depth — `cli_agents` mentions it but no coverage of the spec, the server marketplace, security model, or competitor protocols (OpenAI's tool-use, Anthropic computer-use, A2A).
- **LSP integration with agents** (e.g., serena, language-server-mcp). Repo_understanding touches LSIF/SCIP for Cody but not the broader pattern.
- **Tree-sitter, ast-grep, Comby, Semgrep** as agent primitives — partially in `code_workflows`/`code_review_ai` but not as a coherent tooling layer.

### Notebook / data-science coding
- **Jupyter AI, Hex Magic, Deepnote AI, Mode AI, Julius**, Claude's Artifacts in notebooks. The entire data-science notebook surface is absent.
- **DS-1000, ARCADE, DSEval** benchmarks. Notebook-specific evals missing from `ai_coding_eval`.

### Frontend / UI generation
- **v0 (Vercel), bolt.new, Lovable, Replit Agent, Tempo, Magic Patterns, 21st.dev, GPT Engineer**. "Vibe coding" gets one line in `coding_safety` but the design-to-code category is otherwise missing.
- **Screenshot-to-code, Figma-to-code** (Builder.io, Locofy, Anima, Codia).
- **WebArena, VisualWebBench, Design2Code benchmark, WebDev Arena**.

### Domain-specific agents
- **ML/data engineering agents**: MLE-bench (OpenAI), DSBench, AIDE, MLAgentBench.
- **DevOps/infrastructure agents**: K8sGPT, Wave, Resolve.ai for SRE; Terraform/Pulumi agents.
- **Database / SQL agents**: Vanna, SQLCoder, Spider 2.0, BIRD-SQL benchmark.
- **Mobile coding**: Xcode AI, Android Studio Gemini, mobile-specific evals.

### Code translation / migration
- **TransCoder, CodeTF, GitHub COBOL migration, IBM watsonx Code Assistant for COBOL**, Amazon Q Code Transformation (Java upgrades). Migration is a major enterprise use case absent from `code_workflows`.

### Documentation, search, and explanation
- **Mintlify, Docusaurus AI, Ask Astro patterns** for doc generation.
- **Sourcegraph Cody chat / Phind / Perplexity for code / Devv / Codeium Search**: dedicated code Q&A engines.

### Economic/labor evidence beyond METR
- **DORA 2024/2025 reports**, **Stack Overflow Developer Survey 2024/2025**, **GitHub State of the Octoverse**, **Atlassian State of Developer Experience**. `when_ai_coding` covers METR/Copilot studies but the longitudinal industry surveys are missing.
- **Faros AI, LinearB, DX Core 4, SPACE framework** measurement of AI impact.
- **Bain, BCG, McKinsey** productivity studies on AI-assisted dev.

### Pricing & cost
- **Token economics** of agent loops (cost per SWE-bench task, dollars per resolved PR). Cited in passing for AutoCodeRover but no systematic treatment.
- **Subscription vs API-direct vs BYOK** patterns across tools.
- **Inference cost trajectory** for coding workloads 2024-2026.

### Memory and personalization
- **Long-term agent memory**: Cursor's "memories" feature, Claude's project memory, MemGPT/Letta for code, Zep.
- **Per-repo learning**: CodeRabbit's "learnings" mentioned; broader pattern absent.

### Multi-agent / orchestration
- **AutoGen, CrewAI, LangGraph, Magentic-One** beyond Magentic-One's SWE-bench mention. Multi-agent code workflows underrepresented.
- **Verifier-generator splits**, debate, self-consistency for code.

### Specific underweighted benchmarks
- **BigCodeBench, ClassEval, CRUXEval, RepoQA, LongCodeArena, RepoCoder, RepoFusion, RepoAgent, R2E, CommitChronicle, Long Code Arena, BigCodeArena (arena-style)**.
- **HumanEval-X, MultiPL-E** for multilingual.
- **APPS, CodeApex, CodeBLEU**.

### Reasoning models for code
- **o1/o3/o4 series, DeepSeek-R1, QwQ, Claude extended thinking** specifically applied to coding. `sota_2026_coding` names them but no coverage of how reasoning-time-scale changes agent design (test-time compute, best-of-N, MCTS over code).

### Legal / IP
- **GitHub Copilot litigation** (DOE v. GitHub), **NYT v. OpenAI** as applied to code, **Stack Overflow data licensing**, **EU AI Act** Article 50 obligations for code generators, **GPL contamination** concerns. Entirely absent.

### Education / pedagogy
- **AI tutors for coding** (Khanmigo, CS50.ai, Cursor for Students), impact on CS education, **CS1 cheating studies**.

### Evaluation methodology gaps
- **LLM-as-judge for code** reliability (Arena-Hard-Code, CodeJudge benchmarks).
- **Pass^k vs pass@k, bootstrap CIs** — relevant to lab's ADR-004 but missing from `ai_coding_eval`.
- **Contamination detection** methodology (PaCoST, min-k%) — touched in `swe_bench_climb` not generalized.

### Local-first / edge coding
- **Ollama, LM Studio, llamafile** as the runtime for Continue/Aider local mode. `ide_assistants` mentions Ollama once.
- **On-device code completion** (Apple Intelligence code, Tabnine local model, refact.ai).

## Overlaps

### The four-mode taxonomy
`when_ai_coding`, `autocomplete_to_agent`, and `cli_agents` all redefine the autocomplete → chat → agent → autonomous ladder. Consolidate the taxonomy in `autocomplete_to_agent` (most thorough) and have the others reference it.

### SWE-bench / SWE-bench Verified description
Defined from scratch in `autonomous_devs`, `swe_bench_climb`, `ai_coding_eval`, `code_workflows`, and `sota_2026_coding`. `swe_bench_climb` is the canonical treatment; others should cite rather than re-explain.

### SWE-bench Verified leaderboard table
`swe_bench_climb` and `sota_2026_coding` both report the trajectory through mid-2026 with overlapping numbers (Opus 4.5 at 80.9%, GPT-5.3-Codex at 85%, Mythos at 93.9%). Pick one home and cross-reference.

### Cursor / Copilot / Windsurf product descriptions
`ide_assistants`, `autocomplete_to_agent`, `when_ai_coding`, and `code_workflows` all describe Cursor Composer/Agent. Same for Copilot's evolution. Consolidate product histories in `ide_assistants` and `autocomplete_to_agent`.

### Claude Code architecture
Detailed in `cli_agents`; re-described in `code_workflows`, `coding_safety`, and `sota_2026_coding`. Reference cli_agents canonically.

### OpenHands / SWE-Agent
Covered in `autonomous_devs`, `code_workflows`, and `ai_coding_eval`. Pick `autonomous_devs` as canonical for architecture and have `code_workflows` focus on the workflow loop without redescribing the ACI.

### Prompt injection CVE list
`coding_safety` covers it comprehensively; `cli_agents` and `ide_assistants` should reference rather than partially restate sandbox/security claims.

### Aider repo map / tree-sitter chunking
Described in `repo_understanding`, `code_workflows`, and `cli_agents`. Centralize in `repo_understanding`.

### METR 19%-slower study
`when_ai_coding` covers it in depth; if other docs touch productivity claims they should defer to it rather than re-cite.

### Agent-Computer Interface (ACI)
`autonomous_devs` and `code_workflows` both introduce the SWE-Agent ACI concept. One canonical introduction, one reference.

### Codemod / refactoring tools (jscodeshift, Comby, ast-grep, Semgrep, OpenRewrite)
`code_workflows` and `code_review_ai` overlap on Semgrep specifically. Split by purpose: codemods → workflows, security/linting → review.

### Cover-Agent / TestGen-LLM
`test_generation` is the canonical home; if any other doc gestures at AI test gen it should reference.

### MCP mentions
Scattered across `cli_agents`, `ide_assistants`, `coding_safety`, `code_workflows`. Needs a single architectural treatment (currently has none — see Gaps).

### "Vibe coding" framing
`coding_safety` and `sota_2026_coding` both touch it. Needs a dedicated home (see frontend/UI gen Gap) or consolidate in safety.
