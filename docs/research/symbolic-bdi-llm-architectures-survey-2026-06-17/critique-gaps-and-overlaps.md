---
doc_id: symbolic-bdi-llm-architectures-survey-2026-06-17-critique-gaps-and-overlaps
title: 'symbolic-bdi-llm-architectures-survey-2026-06-17: critique-gaps-and-overlaps'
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

### Symbolic / Classical Foundations
- **Description Logics deep dive**: tableau algorithms, ALC/SHIQ/SROIQ complexity hierarchy, modular ontology design
- **Truth Maintenance Systems** (Doyle JTMS, de Kleer ATMS) — load-bearing for belief revision in BDI/agent loops
- **Belief revision theory**: AGM postulates, Katsuno-Mendelzon, iterated revision — directly relevant to LLM belief updates
- **Nonmonotonic reasoning schools**: default logic (Reiter), circumscription (McCarthy), autoepistemic logic
- **Qualitative reasoning**: Kuipers QSIM, de Kleer/Brown, naive physics — relevant to world-model lineage
- **Situation Calculus / Event Calculus / Fluent Calculus** and the GOLOG family (IndiGolog, ConGolog) — major omission given planning coverage
- **Theorem provers as research vehicles**: Lean/Coq/Isabelle/HOL beyond AlphaProof — Lean Copilot, LeanDojo, Draft-Sketch-Prove, miniF2F
- **STRIPS/ADL/PDDL+ history** and HTN planning (SHOP2, SIPE) — only PDDL-classical is touched
- **Inductive Logic Programming**: Progol, Aleph, ILASP, Popper, FOIL — bridge to neurosymbolic learning
- **Statistical Relational Learning**: Markov Logic Networks, PSL, ProbLog lineage beyond DeepProbLog
- **Description-graph KR**: conceptual graphs (Sowa), KIF, Cyc/OpenCyc/ResearchCyc detail

### BDI / Agent Architectures
- **AgentSpeak(L) formal semantics**, Jason internals, 2APL/3APL, GOAL agent programming language
- **Jadex** BDI platform (significant Java BDI lineage missing alongside JACK)
- **Cohen-Levesque** theory of intention (the rationalist alternative to Bratman)
- **Rao-Georgeff BDI logic** (CTL-based formalization), KARO framework, BDICTL
- **Joint intentions / SharedPlans** (Cohen-Levesque, Grosz-Kraus-Sidner) — multi-agent BDI
- **Speech act theory in MAS**: KQML, FIPA-ACL semantics — only mentioned in passing
- **Norms, obligations, deontic logic**: BOID architecture, normative MAS
- **Emotion/affect in agents**: EMA, OCC model, affective BDI extensions
- **Commitment-based MAS**: Singh's commitment protocols, Yolum-Singh

### Neurosymbolic
- **Knowledge graph reasoning with LLMs**: KG-BERT, KEPLER, Think-on-Graph, RoG, KG-RAG, GraphRAG; KGC and link prediction
- **Differentiable theorem proving**: NTP, NLProlog, GNTP
- **Neural module networks** (Andreas) — original neurosymbolic architecture
- **Abductive learning** (ABL/ABL-Sym, Zhi-Hua Zhou)
- **Lifted inference** and probabilistic programming (Pyro, Edward, Church, Anglican)
- **Categorical / semiring frameworks** for NeSy
- **Garcez/d'Avila Garcez** neural-symbolic cycle, CILP++
- **Explicit Kautz taxonomy** (Type 1-6) deserves a dedicated table

### LLM Reasoning / Planning
- **Tree-of-Thoughts, Graph-of-Thoughts, Algorithm-of-Thoughts, Skeleton-of-Thought** — barely referenced
- **Self-consistency, self-refine, reflexion, self-debug**
- **Process reward models (PRMs)** vs outcome RMs; Let's Verify Step by Step; Math-Shepherd
- **Inference-time scaling laws**: o1/o3-style, best-of-N, beam search, MCTS over reasoning
- **Faithfulness of CoT**: Anthropic CoT faithfulness work, Lanham et al.
- **Multi-hop QA** benchmarks and architectures (HotpotQA, MuSiQue, 2WikiMultiHop)
- **LLM-Modulo** detailed: Kambhampati's architecture diagram, critic taxonomy
- **HTN + LLM**, **temporal/numeric/contingent planning** with LLMs
- **Embodied planning**: SayCan, Inner Monologue, Code as Policies, ProgPrompt, VoxPoser

### Tool-Augmented / Agents
- **MCP (Model Context Protocol)** — promised in framing but not developed
- **Function calling** evolution: OpenAI/Anthropic schemas, parallel tool calls, structured outputs / constrained decoding (Outlines, Guidance, JSON Schema mode, xgrammar)
- **API-Bank, ToolBench, ToolAlpaca, ToolLLM, RestGPT, RestBench, NexusRaven, Granite-tool**
- **WebGPT, WebShop, Mind2Web, WebArena, VisualWebArena, BrowserGym, Operator/Computer Use**
- **OS-level / computer-use agents**: OSWorld, AgentBench, OSAgent, Claude Computer Use, Project Mariner
- **Code agents**: SWE-agent, OpenHands, Aider, Devin, AutoCodeRover, Agentless
- **Self-evolving / self-improving agents**: ADAS, Promptbreeder, EvoPrompt, GPTSwarm

### Multi-Agent LLM
- **MetaGPT, ChatDev, AgentVerse, MAD (Multi-Agent Debate), Society of Mind LLM**
- **Debate / discussion frameworks**: Du et al. debate, Multi-Persona, Solo Performance Prompting
- **Magentic-One** mentioned but undeveloped; **Swarm (OpenAI), LangGraph patterns, Letta MAS**
- **Generative agents** (Park et al. Smallville) — only memory paper touches this
- **Emergent communication / language games**, deceptive agents, social simulation (CAMEL beyond intro)
- **Hierarchical/recursive agents**, planner-executor-critic triads
- **Game-theoretic coordination**: mechanism design, auctions beyond CNP, voting, argumentation frameworks (Dung, ABA, ASPIC+)

### Memory
- **Generative Agents memory stream + reflection + importance scoring**
- **MemoryBank, Self-RAG, RAPTOR, HippoRAG, Memary, Cognee, A-MEM, Mem0**
- **Long-context vs RAG vs memory** trade-off literature; needle-in-a-haystack, RULER, LongBench
- **Episodic-to-semantic consolidation** mechanisms beyond Letta sleep-time compute
- **Forgetting / decay mechanisms**, memory editing (ROME, MEMIT, MEND)
- **Neuro-symbolic memory**: typed knowledge bases as agent memory

### World Models / Model-Based
- **Dreamer V1-V3, MuZero, EfficientZero** detail
- **Genie (1, 2, 3), Sora-as-world-model, GameNGen, DIAMOND**
- **JEPA / V-JEPA / I-JEPA** (LeCun) — major omission for "world models"
- **Procedural world models**: text-game world models, TextWorld, ALFWorld
- **Counterfactual reasoning, causal LLM** work (Pearl-style)
- **Physics-informed LLMs**, simulation-augmented reasoning

### Constraint / CSP / Optimization
- **SAT solver integration**: PySAT, CaDiCaL with LLMs
- **MaxSAT, weighted CSP, soft constraints**
- **Local search + LLM**: LLM-guided neighborhoods, large neighborhood search
- **Decision diagrams** (BDD, MDD) as LLM targets

### Cognitive Architectures
- **CLARION** (Sun) — mentioned only by name
- **LIDA** (Franklin) — mentioned only by name, IDA antecedent
- **EPIC, ICARUS, Polyscheme, NARS** (non-axiomatic reasoning system — Pei Wang)
- **Companion architecture** (Forbus), CogAff (Sloman)
- **Common Model of Cognition** (Laird-Lebiere-Rosenbloom) — natural framing doc
- **Global Workspace Theory** implementations, attention schema

### Cross-cutting / Missing Schools of Thought
- **Active inference / Free Energy Principle** (Friston) and LLM connections
- **Predictive processing** as architecture frame
- **Embodied / 4E cognition**, enactivism critiques
- **Hybrid connectionist-symbolic history**: SHRUTI, CHREST, NETtalk-era debates
- **Dreyfus / Searle / Brooks** critiques re-examined in LLM era
- **Compositional generalization**: SCAN, COGS, gSCAN — symbolic-leaning eval
- **Interpretability as symbolic recovery**: SAEs, circuits, mechanistic interpretability and its relation to NeSy
- **AI safety / alignment architecture**: constitutional AI, debate, IDA, RLHF/RLAIF as architectural choices
- **Evaluation methodology**: contamination beyond PaCoST, dynamic benchmarks (LiveBench, LiveCodeBench), agent-eval frameworks (τ-bench, AgentBench, GAIA, SWE-bench)
- **Open-vs-closed agent ecosystems**: licensing, reproducibility, eval contamination

## Overlaps

- **BDI coverage triplicated**: `bdi_classical` (PRS/JACK/Jason history) + `bdi_llm_hybrid` (LLM integration) + `sota_2026` (Goal-Conditioned Belief Stores, symbolic intention layer). Merge `sota_2026`'s BDI section into `bdi_llm_hybrid` and keep only the dated inflection in SOTA.
- **AlphaGeometry/AlphaProof/DeepSeek-Prover**: appear in `neurosymbolic` opener and implicitly in `llm_planning` solver-verifier framing. Consolidate proof-search content in `neurosymbolic`.
- **LLM-as-formalizer pattern**: same architecture described in `symbolic_reasoning_llm` (Logic-LM), `constraint_csp` (LLM-as-formalizer), and `llm_planning` (Pattern A LLM+P). Pick one canonical treatment and cross-reference.
- **Kambhampati LLM-Modulo critique**: heavy in `llm_planning`, echoed in `neurosymbolic` and `sota_2026`. Centralize in `llm_planning`.
- **ReAct + tool use**: introduced in `tool_augmented_agents`, restated in `multi_agent_llm`, alluded to in `cognitive_architectures` and `sota_2026`. Keep canonical in `tool_augmented_agents`.
- **Contract Net / orchestrator-worker**: discussed in `multi_agent_classical` and `multi_agent_llm` (AutoGen GroupChat). Cross-link rather than restate.
- **Blackboard architecture**: in `multi_agent_classical` (Hearsay-II) and implicitly in `memory_systems` (shared scratchpad) — merge the "shared workspace" thread.
- **Frame-based KR vs cognitive architectures**: `classical_symbolic` (Minsky frames, Society of Mind) and `cognitive_architectures` (SOAR/ACT-R chunks) overlap on declarative-chunk story.
- **MemGPT/Letta**: deeply in `memory_systems`, briefly cited in `sota_2026`. Keep in memory doc.
- **World-model-as-LLM**: `world_models` (RAP, PAL) and `llm_planning` (model-based planning) overlap on tree-search-over-imagined-trajectories. Decide which owns RAP.
- **Pre-registration / contamination methodology**: appears in framing of `neurosymbolic` and `constraint_csp` evaluation sections; belongs in a single methodology appendix.
- **"LLM-as-semantic-compiler"** thesis: stated in `sota_2026`, `symbolic_reasoning_llm`, and `constraint_csp`. Promote to a shared framing chapter; remove restatements.
