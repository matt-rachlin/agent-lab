---
doc_id: prompt-engineering-survey-2026-06-17-critique-gaps-and-overlaps
title: 'prompt-engineering-survey-2026-06-17: critique-gaps-and-overlaps'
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

### Reasoning models / extended thinking specifics
- **o1/o3/o4 reasoning token control** — `reasoning_effort` parameter (low/medium/high), `max_completion_tokens` vs reasoning tokens accounting, hidden vs visible CoT. Covered only glancingly in sota_2026.
- **Claude extended thinking / thinking budgets** — `budget_tokens`, interleaved thinking with tool use, thinking signature preservation across turns.
- **DeepSeek-R1 / QwQ open reasoning models** — distillation traces, "aha moments," prompting differences vs instruct models.
- **Prompting reasoning models differently** — explicit guidance (OpenAI, Anthropic) that few-shot CoT *hurts* reasoning models; "don't tell them to think step-by-step."

### Retrieval-augmented generation prompting (RAG-side prompt design)
- Query rewriting / HyDE / step-back prompting for retrieval
- Citation/grounding prompts ("cite source IDs", "answer only from context")
- Context positioning (lost-in-the-middle mitigations: reranking, reordering by relevance to end)
- Refusal-on-insufficient-context patterns
- Mentioned only as a comparison alternative in when_prompting/when_not_prompting.

### Tool use / function calling / agent prompting
- ReAct prompting specifics (Thought/Action/Observation loop)
- Tool description/schema design as prompt engineering (naming, descriptions, parameter docs)
- Multi-tool selection and tool-confusion mitigations
- Parallel tool calls vs sequential
- Computer-use / browser-use prompting patterns
- MCP server prompt patterns
- Largely absent — task_decomposition gestures at planner/executor but not tool-prompt design.

### Multimodal prompting
- Vision prompting: image placement, resolution/detail params, multi-image comparison
- Visual CoT, set-of-mark / mark-based pointing
- Audio/video prompting (Gemini long-video, GPT-4o audio)
- Document/PDF prompting patterns
- Completely missing.

### Multilingual / cross-lingual prompting
- Cross-lingual CoT, "translate-then-think"
- Language-mixing failure modes
- Low-resource language prompting
- Missing.

### Calibration, uncertainty, and abstention
- Verbalized confidence ("How confident are you?")
- "I don't know" elicitation / abstention prompting
- Calibration of verbalized probabilities (Tian et al., Kadavath et al.)
- Selective prediction
- Only briefly touched in defensive_prompting (hallucination).

### Prompt injection / instruction hierarchy specifics
- OpenAI instruction hierarchy (system > developer > user > tool)
- Spotlighting, datamarking, delimiters as injection defenses
- StruQ, SecAlign
- defensive_prompting covers attack side well but light on defensive prompt-structural patterns.

### Evaluation of prompts / prompt regression testing
- Promptfoo, LangSmith, braintrust workflows
- A/B testing prompts in production
- Prompt versioning, eval-driven prompt development
- Missing as a discipline (prompt_optimization is about auto-search, not human eval loops).

### Domain-specific prompting
- Code generation: SWE-bench-style prompting, repo-context prompting, aider/Cursor patterns
- Medical, legal, scientific reasoning prompting
- Data analysis / SQL generation prompting
- Math-specific (MathPrompter, PoT — Program-of-Thoughts, beyond CoT)
- Missing.

### Program-aided / tool-augmented reasoning
- **Program-of-Thoughts (PoT)** — Chen et al.
- **PAL (Program-Aided Language)** — Gao et al.
- Code interpreter prompting
- Notably absent from cot_variants despite being a canonical CoT alternative.

### Specific CoT variants undercovered
- **Skeleton-of-Thought** (parallel decoding)
- **Algorithm-of-Thoughts**
- **Graph-of-Thoughts** (mentioned only by acronym GoT+SC)
- **Buffer-of-Thoughts**
- **Chain-of-Verification (CoVe)**
- **Step-Back prompting** (Zheng et al., DeepMind)
- **Analogical prompting** (Yasunaga et al.)
- cot_variants lists ToT/Self-Consistency but stops short.

### Token economics / context window engineering
- Context window packing strategies
- Compression: LLMLingua, prompt compression
- Summarization-as-context-management for long agents
- prompt_caching covers KV reuse but not semantic compression.

### Adversarial robustness of prompts
- Prompt sensitivity / paraphrase robustness (beyond Sclar et al. mentioned in zero_shot)
- Distribution shift in prompts

### Self-consistency / verification variants
- **Universal Self-Consistency** (free-form answers)
- **Self-Verification**, **Chain-of-Verification (CoVe)**
- **Self-Endorsement**
- Light coverage in cot_variants.

### Specific 2025-2026 frontier topics
- **Sleep-time compute** / background reasoning
- **Speculative decoding implications for prompting** (none, but worth noting)
- **Prompt-time RL inference** (process reward models guiding prompt-time search)
- sota_2026 hints but doesn't enumerate.

### Sociotechnical / human factors
- Prompt sharing, prompt marketplaces, prompt IP
- Prompt engineering as a (dis)appearing job role
- Skipped (may be out of scope but worth noting).

### Negative prompting / constraint specification
- "Do not" instructions and their known failure modes
- Negation handling in instructions
- Explicit refusal scaffolds beyond system_prompts coverage.

### Meta-prompting / prompt-the-prompt
- Anthropic prompt generator, OpenAI prompt generator tools
- Prompt-rewriting agents
- prompt_optimization touches OPRO but not the meta-prompting product category.

## Overlaps

### system_prompts ↔ zero_shot
Both cover role/persona priming, output format anchoring, instruction structure (identity/task/context/rules sections, XML tags). **Merge**: move all role/persona discussion to expert_persona; move format anchoring + output contracts to structured_output; let system_prompts focus on layered contracts (precedence, refusal posture, anti-personas) and zero_shot focus on elicitation techniques (decomposition prompting, constraint enumeration, metacognitive framing).

### expert_persona ↔ system_prompts (role specification)
Direct overlap on persona/role assignment. system_prompts §1 ("Role Specification and Personas") duplicates expert_persona's territory but draws opposite conclusions in places (system_prompts cites Anthropic guidance favorably; expert_persona cites Zheng et al. against). **Merge**: consolidate persona evidence in expert_persona; have system_prompts cross-reference and focus on capability-bounding / audience-anchoring as system-prompt mechanics, not persona efficacy.

### cot_variants ↔ task_decomposition
ToT, Self-Consistency, Plan-and-Solve appear in both. task_decomposition discusses Plan-and-Solve as static decomposition; cot_variants treats CoT itself. **Merge**: keep CoT-family (linear, self-consistency, ToT, GoT) in cot_variants; keep decomposition-family (DecomP, LtM, Plan-and-Solve, agentic planner/executor) in task_decomposition; explicitly cross-reference Plan-and-Solve which straddles both.

### when_prompting ↔ when_not_prompting
These are mirror images and currently restate the same escalation ladder (prompt → RAG → FT) from opposite ends. **Merge** into single "Choosing between prompting, RAG, and fine-tuning" doc, or sharpen the split: when_prompting = decision rules + positive case studies; when_not_prompting = capability ceilings + failure mode taxonomy. Current drafts overlap substantially on the IBM/Pfeifer/escalation-ladder framing.

### structured_output ↔ zero_shot (format anchoring)
zero_shot §2 covers XML tags, output contracts, format-as-thought-scaffold. structured_output covers the same JSON-mode/schema territory more deeply. **Merge**: move all format-anchoring and output-contract material to structured_output; zero_shot keeps only the format-sensitivity result (Sclar) as motivation for why instruction-following requires format precision.

### sota_2026 ↔ cot_variants (ToT/MCTS)
sota_2026 §3 ("Prompt-Time Tree Search") overlaps cot_variants on ToT. **Merge**: cot_variants is the canonical home for ToT/GoT/MCTS-prompting; sota_2026 should reference and focus on the 2025-2026 *consolidation* (verifier-guided search, process reward models at inference) rather than re-explaining ToT.

### sota_2026 ↔ task_decomposition (self-refine/critique)
sota_2026 §1 "Constitutional Prompting and Self-Critique" overlaps task_decomposition's dynamic-refinement family (Self-Refine, Reflexion). **Merge**: dynamic refinement / critique loops belong in task_decomposition; sota_2026 should focus on the constitutional/deliberative-alignment angle and the 2025 finding that critique needs different context.

### defensive_prompting ↔ system_prompts
system_prompts touches refusal posture and anti-personas; defensive_prompting covers jailbreak resistance. **Light overlap**: system_prompts should defer all adversarial-robustness content to defensive_prompting and only cover refusal scaffolds as a design pattern.

### prompt_caching ↔ sota_2026 (test-time compute)
Both discuss latency/cost of inference-time compute. **Minor overlap**: prompt_caching is mechanism-focused (KV reuse); sota_2026 is strategy-focused (sequential vs parallel scaling). Cross-reference rather than merge.

### prompt_optimization ↔ few_shot (exemplar selection)
prompt_optimization covers MIPROv2/DSPy which optimize few-shot exemplar selection; few_shot covers manual/retrieval-based exemplar selection. **Merge**: few_shot should cover manual + retrieval-based selection; prompt_optimization should focus on *automated* search over instructions+exemplars; cross-reference at the bootstrapped-few-shot boundary.

### llm_as_judge ↔ prompt_optimization (judge as fitness function)
prompt_optimization implicitly relies on LLM-as-judge for scoring candidate prompts. **No merge needed** but cross-reference: judge bias (position, length, self-preference from llm_as_judge) directly affects prompt-optimization fitness landscapes.
