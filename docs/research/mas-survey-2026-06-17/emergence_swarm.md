---
doc_id: mas-survey-2026-06-17-emergence-swarm
title: 'emergence_swarm'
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

# emergence_swarm

I have rich material across all the requested angles. Drafting the report now.

# Emergence and Swarm Behavior in LLM Multi-Agent Systems (2024-2026)

## 1. The Generative-Agents Lineage: From Smallville to AI Town

The modern study of emergent social behavior in LLM multi-agent systems (MAS) traces almost entirely to Park et al.'s **Generative Agents: Interactive Simulacra of Human Behavior** (UIST '23, arXiv:2304.03442). Twenty-five LLM-driven agents inhabited a Sims-like sandbox called Smallville, each backed by an architecture with three load-bearing components: an **observation stream** stored as natural-language memory, a **reflection** loop that synthesized higher-level inferences from those memories, and a **planning** loop that produced day-level then hour-level then action-level decompositions. The paper's signature result was the Valentine's Day party: from a single seeded intention ("Isabella wants to throw a party"), agents autonomously spread invitations, formed dyadic plans (one agent asked another out as a date), and converged at the right place at the right time. Park et al. formalized three measurable emergent outcomes — **information diffusion**, **relationship formation**, and **coordination** — and showed via ablation that removing any of observation/reflection/planning broke believability.

The architecture became the canonical template. **AI Town** (a16z-infra, 2023, MIT-licensed) ported the design to a TypeScript stack on Convex, replacing GPT-3.5/4 with pluggable backends (Ollama-served Llama 3, Together.ai, OpenAI-API-compatible endpoints). Architecturally, AI Town separates a deterministic `tick()`-based game engine (`convex/aiTown`) from an asynchronous agent loop (`convex/agent`) that can call LLMs and write back inputs. This decoupling matters: it is the same pattern that later large-scale frameworks (Project Sid's PIANO, MegaAgent) re-derived — a fast deterministic substrate driving the world, and a slow LLM substrate driving cognition.

What is *not* present in either Smallville or AI Town is decentralization in the swarm-intelligence sense. Agents share a global memory model and can name each other; perception is not strictly local. That gap is precisely what later work attacks.

## 2. Scaling Up: Project Sid and Population-Level Civilization Dynamics

Altera.AL's **Project Sid** (arXiv:2411.00114, Oct 2024) pushes population size by roughly two orders of magnitude — 50–100 agents per society, 500–1000 across multiple interacting societies — inside Minecraft. Its **PIANO** (Parallel Information Aggregation via Neural Orchestration) architecture replaces the serial observe-reflect-plan loop with concurrent streams (perception, social, action, memory) reconciled by a central "cognitive controller," loosely modeled on cortical attention. The qualitative results are the strongest emergence claims in the 2024 literature:

- **Spontaneous role specialization.** Thirty initially identical agents in one village diverged into farmers, builders, foragers, and artists. The critical ablation: when social perception was disabled, specialization collapsed and behavior became uniform-repetitive. Specialization is *socially* emergent, not individually emergent — it requires agents to model what others are doing.
- **Collective rules and law.** Agents adopted, enforced, and *modified* shared rules; some communities ran rudimentary legal/governance procedures.
- **Cultural and religious transmission.** Memes — including a deliberately seeded "Pastafarian" religion — propagated across town boundaries in the 500-agent simulation, with measurable adoption curves that look like classical diffusion-of-innovation.

Sid's importance is methodological: it provides civilizational benchmarks (specialization, rule-adherence, cultural propagation) rather than task-completion benchmarks. The unit of evaluation is the *society*, not the agent.

## 3. SwarmBench and the Strict-Locality Stress Test

Where Sid lets agents communicate freely, **SwarmBench** (Ruan, Huang, Wen, Sun; arXiv:2505.04364, May 2025; RUC-GSAI/YuLan-SwarmIntell) deliberately strips the channel. Agents on a 2-D grid see only a *k×k* local window and communicate only with neighbors. Five canonical swarm tasks — **Pursuit, Synchronization, Foraging, Flocking, Transport** — are evaluated zero-shot across thirteen LLMs (DeepSeek-V3, o4-mini, and others). The headline finding is sobering: frontier LLMs show *rudimentary* coordination but consistently fail at long-range planning and adaptive strategy formation under decentralized uncertainty. Flocking and synchronization scale poorly; pursuit and transport, which admit greedy local heuristics, fare better.

SwarmBench matters because it cleanly separates two questions that the Generative-Agents lineage conflates. (1) Can LLM agents *simulate* a coherent social world when given rich global context? — yes, clearly. (2) Can they *implement* swarm intelligence in the classical Reynolds/boids/Couzin sense, where group order arises from local rules without central control? — barely, and not in a way that scales. The benchmark was withdrawn from ICLR 2026 review but is widely cited; the open dataset on HuggingFace (`6cf/swarmbench`) has v01–v05 splits per task.

## 4. Emergent Communication: Conventions, Norms, and Collective Bias

A parallel line of work examines what *language* and *norms* LLM populations spontaneously produce.

**Emergent social conventions** (Ashery, Baronchelli et al., *Science Advances*, 2025) ran a classic naming-game protocol over decentralized LLM populations and found: (a) universal conventions emerge spontaneously from pairwise local interactions with no central coordinator; (b) **collective biases** appear that are *not* present in any individual agent — a "strong" convention dominates a "weak" one even when single-agent priors are uniform; (c) **committed minorities** can flip an established convention once they cross a critical mass threshold (a direct analog of Centola's tipping-point experiments in humans). This is one of the cleanest demonstrations that LLM populations exhibit genuine population-level statistical regularities not predictable from inspecting a single agent.

**Social-norm emergence** is attacked architecturally by **CRSEC** (Ren et al., IJCAI 2024) — Creation & Representation, Spreading, Evaluation, Compliance — deployed in the Smallville sandbox and shown to reduce inter-agent social conflict. **Evolution of Social Norms in LLM Agents using Natural Language** (arXiv:2409.00993) reproduces Axelrod's metanorms game and shows LLMs can converge on the harder *meta*-norm of "punish those who fail to punish defectors" purely through dialogue. **Social Learning and Collective Norm Formation** (arXiv:2510.14401, Oct 2025) grounds the same dynamics in Ostrom's common-pool-resource framework and finds, via ablation, that *some* coordination channel — either payoff-biased imitation or an explicit propose-and-vote norm broadcast — is *required* to prevent cooperation collapse; remove both and the commons is exhausted across all backends tested.

**Generative Emergent Communication** (arXiv:2501.00226, 2025) supplies the theoretical scaffolding: it interprets LLMs themselves as *collective world models* arising from collective predictive coding (CPC) across many human writers, and frames inter-agent message emergence as Bayesian decentralized inference. The framework deliberately bridges classical EmCom (Lewis-signaling-game) work with the LLM-MAS setting.

## 5. Hierarchical Formation and Spontaneous Organization

Two findings on self-organization stand out. **ITCMA-S** in "Can Agents Spontaneously Form a Society?" (arXiv:2409.06750) drops six identity-less generative agents into a sandbox (IrollanValley) and observes them form a **clique with an internal hierarchy around an elected leader**, while non-clique agents remain isolated even when physically co-present. Resource sharing tracks clique membership; hierarchy is reproducible across seeds.

**MegaAgent** (ACL Findings 2025) takes the opposite engineering route — instead of waiting for hierarchy to emerge, it imposes an OS-process metaphor (Boss Agent spawns subtask groups; intra-group and inter-group message queues; up to ~590 agents on a single task) and demonstrates that hierarchies are needed for scaling beyond a few dozen agents without coordination collapse and hallucination propagation. Together with Sid's spontaneous role differentiation, this maps a spectrum: **emergent hierarchy** when the environment rewards specialization (Sid, ITCMA-S) versus **scaffolded hierarchy** when task structure is well-defined (MegaAgent, MetaGPT, ChatDev).

**SelfOrg** (arXiv:2510.00685, 2025) finds a middle path: agents independently answer, locally estimate peer contribution via a Shapley-value approximation, and build a directed acyclic communication graph on the fly. The result is robust in the "weak backend" regime, where prior fixed-topology methods collapse — a finding that recasts orchestration as *amplifying rare correct responses and suppressing noise* rather than routing around a single competent agent.

## 6. Communication Infrastructure: From Improvised Chat to Protocols

The 2025-2026 communication-architecture survey (arXiv:2502.14321v2, "Beyond Self-Talk") documents a rapid shift from ad-hoc agent chat to standardized **protocols**: Model Context Protocol (MCP), Google's Agent-to-Agent (A2A), IBM's ACP, Agent Network Protocol (ANP), and research systems like Agora. These are the messaging-layer equivalent of TCP/IP for the "agentic web." Crucially, they stop at *transport*; coordination is a separate layer. The **Ripple Effect Protocol** (arXiv:2510.16572, 2025) addresses that gap directly: agents share not only their decisions but lightweight textual **sensitivities** ("how my choice would change if X shifted"), which propagate through local neighborhoods and converge group alignment faster and more stably than decision-only message-passing. It is, in effect, gradient-style coordination expressed in natural language.

**AMAS** (EMNLP 2025 Industry) and **GPTSwarm** (cited within) attack the topology problem by *learning* the communication graph per query rather than fixing it. The pattern across these papers is consistent: static topologies are leaving performance on the table; adaptive, response-conditioned topologies generalize.

## 7. Synthesis and Open Questions

Three tensions structure the field as of mid-2026:

1. **Simulation vs. swarm.** Generative-Agents-style work shows rich, believable social dynamics when agents have generous context and channels. SwarmBench shows the same frontier models fail at canonical swarm tasks under strict locality. Both are "emergent multi-agent behavior" but they probe nearly disjoint capabilities.
2. **Emergent vs. engineered hierarchy.** Sid and ITCMA-S demonstrate spontaneous specialization and leadership when social perception is preserved; MegaAgent and MetaGPT impose hierarchy because emergence at 100+ agents is too costly and unreliable. The honest reading is that emergent organization works at the "village" scale (≤30 agents) and breaks at the "city" scale without scaffolding.
3. **Population-level surprises.** The clearest contribution of 2025 is the *Science Advances* result and its kin: LLM populations exhibit collective biases and tipping-point dynamics absent from any individual agent. This is genuine emergence in the technical sense — properties of the collective irreducible to the parts — and it implies that alignment work on single agents is necessary but not sufficient. Populations need their own alignment treatment.

For a lab targeting **deployable local agents** on constrained hardware, the implications are concrete. (a) Believable social simulation is now commodity (AI Town, CAMEL); the research frontier is decentralized coordination under realistic perceptual/communication limits, which is where local 7-13B models will live. (b) Coordination protocols (REP, SelfOrg, adaptive topologies) appear to add more capability per parameter than scaling the backbone. (c) Any deployment of a multi-agent system should include a **population-level evaluation** — not just per-agent accuracy — because emergent biases will not show up in solo benchmarks.

Sources:
- Park et al., Generative Agents — https://arxiv.org/abs/2304.03442
- AI Town (a16z-infra) — https://github.com/a16z-infra/ai-town
- Project Sid (Altera.AL) — https://arxiv.org/html/2411.00114; https://github.com/altera-al/project-sid
- SwarmBench — https://arxiv.org/abs/2505.04364; https://github.com/RUC-GSAI/YuLan-SwarmIntell; https://huggingface.co/datasets/6cf/swarmbench
- Beyond Self-Talk survey — https://arxiv.org/html/2502.14321v2
- Stochastic Self-Organization (SelfOrg) — https://arxiv.org/html/2510.00685v1
- Generative Emergent Communication — https://www.arxiv.org/pdf/2501.00226v1
- Ripple Effect Protocol — https://arxiv.org/pdf/2510.16572
- MegaAgent — https://aclanthology.org/2025.findings-acl.259.pdf
- CRSEC / Social Norms in Generative Agent Societies — https://www.ijcai.org/proceedings/2024/0874.pdf; https://arxiv.org/html/2403.08251v1
- Emergent social conventions in LLM populations — https://www.science.org/doi/10.1126/sciadv.adu9368
- Evolution of Social Norms via Natural Language — https://arxiv.org/html/2409.00993v1
- Social Learning and Collective Norms — https://arxiv.org/html/2510.14401v1
- Can Agents Spontaneously Form a Society? (ITCMA-S) — https://arxiv.org/html/2409.06750
- AMAS — https://aclanthology.org/2025.emnlp-industry.144.pdf
