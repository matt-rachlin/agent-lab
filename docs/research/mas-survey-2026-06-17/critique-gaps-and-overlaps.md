---
doc_id: mas-survey-2026-06-17-critique-gaps-and-overlaps
title: 'mas-survey-2026-06-17: critique-gaps-and-overlaps'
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

### Foundational/Definitional
- **Formal MAS definitions and taxonomies pre-LLM era** — Wooldridge/Jennings agent properties (autonomy, reactivity, pro-activeness, social ability), Russell & Norvig's agent classifications. No anchor to the canonical definition of "agent" vs "multi-agent."
- **BDI (Belief-Desire-Intention) architectures** — Rao & Georgeff, PRS, dMARS. Mentioned only via JADEX-adjacent reference; no substantive coverage.
- **Subsumption architecture / behavior-based MAS** (Brooks) — reactive vs deliberative agent design.

### Coordination & Theory
- **Joint intentions theory and SharedPlans** (Cohen & Levesque; Grosz & Kraus) — the theoretical basis for teamwork.
- **STEAM / TEAMCORE** (Tambe) — practical teamwork models.
- **Coalition formation algorithms** — Shehory & Kraus, characteristic function games, core/Shapley value. Only briefly named in classical_mas.
- **Distributed planning** — partial-order, hierarchical task network (HTN) decomposition across agents, GPGP/TAEMS.
- **Organizational paradigms** — holonic MAS, teams, congregations, federations, matrix organizations.
- **Norms, obligations, deontic logic in MAS** — electronic institutions, norm emergence beyond brief mention.

### Game Theory & Economics (undercovered)
- **Mechanism design** beyond VCG mention — strategy-proofness, revelation principle, algorithmic mechanism design.
- **Cooperative game theory** — Shapley value, nucleolus, bargaining solutions (Nash, Kalai-Smorodinsky).
- **Repeated games, folk theorems, reputation systems** in agent populations.
- **Social choice / voting mechanisms** for agent aggregation beyond debate.
- **Fair division and resource allocation** algorithms.

### Learning in MAS
- **Multi-agent reinforcement learning (MARL)** — only glancing mention in role_specialization. No coverage of CTDE, MADDPG, QMIX, MAPPO, independent vs centralized learning, non-stationarity problem.
- **Self-play and population-based training** — AlphaStar, OpenAI Five lineage.
- **Opponent modeling, theory of mind in agents** — I-POMDPs, recursive reasoning, ToMnet.
- **Emergent communication learning** — referential games, only superficially noted in emergence_swarm.
- **Curriculum and co-evolution** of agents.

### LLM-MAS Specific Gaps
- **Tool use and function-calling protocols** at the MAS level — ReAct, Toolformer lineage, tool-graph reasoning across agents.
- **Memory architectures for MAS** — shared vs per-agent episodic/semantic memory, MemGPT-style, vector memory consistency, memory consolidation across agents.
- **RAG-in-MAS** beyond the brief blackboard mention — multi-agent retrieval, query decomposition, agentic search topologies.
- **Planning agents** — LLM+PDDL, LLM-Modulo, Voyager-style skill libraries, Generative Agents reflection beyond Park et al.
- **Code-execution sandboxing and the agent compute environment** — only security-side; missing engineering treatment.
- **Reflection, self-critique, Reflexion, self-refine** as MAS patterns (one-agent-as-many).
- **Agentic RL / RLHF for agents** — RLAIF, multi-agent fine-tuning, Constitutional AI in MAS.
- **A2A protocol (Google), MCP (Anthropic), ACP** — standards landscape only glanced in communication_patterns; no deep treatment of MCP semantics, transport, security.
- **Schema-based / structured outputs and contracts** between agents.

### Engineering & Production
- **Deployment patterns** — serverless agents, sidecar agents, agent gateways.
- **Streaming, async, and event-driven MAS** — coverage skews synchronous.
- **Caching strategies** for repeated agent calls (prompt cache, KV cache reuse across agents).
- **Latency engineering** — speculative agents, parallel proposal generation.
- **Versioning, agent registries, agent identity/PKI** beyond security mention.
- **Testing methodology for MAS** — unit testing agents, deterministic replay, mocking peer agents, regression testing.
- **Observability tooling specifics** — LangSmith, AgentOps, OpenLLMetry traces for MAS; what spans/attributes matter.
- **Cost-control mechanisms** — budgets per agent, circuit breakers, fallback ladders (beyond economics piece).

### Safety, Alignment, Governance
- **Constitutional/principle-driven MAS** — collective constitutional AI.
- **Scalable oversight via debate** — Irving 2018 only glancing; recursive reward modeling, IDA, market-making.
- **Multi-agent alignment problems** — collusion, deceptive alignment in groups, mesa-optimization in MAS.
- **Liability, accountability, attribution at policy level** — EU AI Act implications for MAS, autonomous agent legal status.
- **Red-teaming methodology for MAS** specifically.
- **Containment / kill-switches / agent quarantine** mechanics.

### Application Domains (none have dedicated treatment)
- **Robotics MAS / multi-robot systems** — only side mentions; no swarm robotics, formation control, multi-UAV.
- **Autonomous driving as MAS** — V2V/V2X coordination.
- **Smart grid, traffic, supply-chain MAS**.
- **Scientific discovery MAS** — ChemCrow, Coscientist, AI Scientist.
- **Healthcare diagnostic MAS**.
- **Financial / trading agents** — only via security adversarial lens.
- **Games beyond debate/Avalon** — Diplomacy (Cicero), Werewolf, MMO economies.
- **Embodied / VLA multi-agent** — RT-2, OpenVLA in team settings.
- **Negotiation / dialogue systems** as MAS.

### Theoretical/Analytical Tools
- **Formal verification of MAS** — model checking (MCMAS), temporal-epistemic logics (ATL, ATL*).
- **Convergence guarantees, stability analysis** for agent dynamics.
- **Information-theoretic measures** of coordination.
- **Complexity classes** of MAS problems (DEC-POMDP complexity).

### Human-Agent
- **Human-agent teaming, mixed-initiative MAS** — only HITL mention in orchestration frameworks.
- **Trust calibration between humans and agent collectives**.
- **UI/UX for supervising MAS** — agent dashboards, intervention surfaces.

### Other notable gaps
- **Scalability beyond ~100 agents** — Project Sid mentioned but no general treatment of large-population simulation engineering (batch inference, agent virtualization).
- **Heterogeneous-model MAS economics** — model routing within MAS beyond ReConcile mention.
- **Open-source vs proprietary model implications** for MAS deployment.
- **Determinism, reproducibility, seeding** in MAS evaluation.
- **Continual learning / lifelong agents**.
- **Agent ecosystems / marketplaces** as economic systems (beyond a mention).
- **Cognitive architectures** — SOAR, ACT-R, CLARION as MAS components.
- **Simulation environments** survey — Mesa, NetLogo, JaCaMo, Repast lineage, modern equivalents.

## Overlaps

### Heavy overlaps
- **Cemri MAST taxonomy** appears substantively in `when_not_mas`, `mas_failures_attribution`, and `mas_evaluation`. Three full discussions of the same 14-mode taxonomy and percentages (41.8% / 36.9% / 21.3% recur verbatim).
- **Anthropic multi-agent research system (90.2% / 15× tokens)** cited in `when_mas`, `when_not_mas`, `coordination_strategies`, and `mas_economics_cost`. The same case study anchors four reports.
- **MetaGPT and ChatDev SOP/role-hierarchy comparison** covered in `llm_orchestration_frameworks`, `communication_patterns`, `coordination_strategies`, and `role_specialization`.
- **Cognition AI "Don't Build Multi-Agents" / context-sharing principle** — in `when_not_mas` and implicitly underlies `coordination_strategies` peer-to-peer critique.
- **Blackboard architectures** — substantively in `classical_mas_protocols`, `communication_patterns`, and `sota_2026_mas` (Salemi et al.). Three independent treatments with limited cross-referencing.

### Medium overlaps
- **Du et al. / Liang et al. multi-agent debate (2023)** founding work — touched in `debate_consensus`, `coordination_strategies`, and `role_specialization`.
- **GroupChat / AutoGen turn-selection** — discussed in `llm_orchestration_frameworks`, `communication_patterns`, and `coordination_strategies`.
- **Cost-per-token MAS economics** — `when_mas`, `when_not_mas`, `coordination_strategies`, and `mas_economics_cost` all rehash the 15×-token figure.
- **Persona/role specialization gains** — `role_specialization` and `coordination_strategies` cover overlapping ground on hierarchical role benefits.
- **MAST inter-agent misalignment failures** — `mas_failures_attribution`, `when_not_mas`, `communication_patterns` (echo chambers), and `debate_consensus` (tyranny of majority, shared misconceptions) all touch the same phenomenon under different labels.
- **Mixture-of-Agents critique** — in `mas_economics_cost` (dominated scaffolds) and `sota_2026_mas` (layer-3 ceiling).

### Light overlaps
- **CAMEL / two-agent dialogue** — `llm_orchestration_frameworks`, `coordination_strategies`, `debate_consensus`.
- **GAIA benchmark** — `mas_evaluation` primary, but invoked in `sota_2026_mas` indirectly.
- **HITL / interrupt patterns** — `llm_orchestration_frameworks` and `mas_security` (human checkpoints) without coordination.
- **Inter-agent prompt injection / propagation** — `mas_security` and conceptually in `emergence_swarm` (meme/cultural transmission of payloads) without cross-link.

### Structural redundancy note
The trio `when_mas`, `when_not_mas`, and `coordination_strategies` cover substantially the same decision-rubric territory from three angles; consider collapsing or sharpening their distinct purposes. Similarly, `mas_failures_attribution` and the failure portions of `mas_evaluation` should explicitly delineate scope (taxonomy/attribution methodology vs. benchmark instruments).
