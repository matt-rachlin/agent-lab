---
doc_id: symbolic-bdi-llm-architectures-survey-2026-06-17-cognitive-architectures
title: 'Cognitive Architectures with LLM Integration: A Research Survey (2024–2026)'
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

# Cognitive Architectures with LLM Integration: A Research Survey (2024–2026)

## Executive Summary

Between 2024 and 2026, the cognitive architecture community has undergone a fundamental reorientation. Where classical architectures (SOAR, ACT-R, Sigma, CLARION, LIDA) historically struggled with knowledge bottlenecks—requiring hand-authored production rules and declarative chunks—the rise of capable LLMs has provided a "drop-in" mechanism for the semantic, procedural, and inferential components that were previously the limiting factor. The result is not LLM-replaces-architecture but rather a hybridization: LLMs supply broad world knowledge and flexible language understanding while symbolic architectures provide the structured working memory, goal stacks, conflict resolution, and metacognitive control that pure transformer stacks lack. This survey covers the major integration patterns, named systems, and theoretical reframings appearing in the 2024–2026 literature.

## 1. SOAR + LLM Integration

SOAR (State, Operator, And Result) has seen the most explicit LLM-grafting work, partly because John Laird's group at Michigan and the Center for Integrated Cognition has been openly receptive to LLM augmentation since 2023. The core SOAR loop—elaborate working memory, propose operators, select via preferences, apply, and learn via chunking—maps cleanly onto LLM call sites.

**Operator proposal via LLM.** The dominant pattern places the LLM at the operator-proposal phase: given the current working-memory state serialized to text, the LLM proposes candidate operators, which SOAR then arbitrates using its preference mechanism. This preserves SOAR's commitment to deliberate, decomposable action selection while removing the requirement that every operator be hand-coded. The 2024 work by Kirk, Wray, and Laird formalized this as "knowledge-soup grounding," where the LLM serves as a probabilistic retrieval mechanism over a vast implicit knowledge base, with SOAR's symbolic layer responsible for committing to one interpretation.

**Chunking and impasse resolution.** SOAR's classic learning mechanism—chunking compiles subgoal results into new production rules—has been re-examined under LLM augmentation. When an impasse arises (no operator applicable, or tie among operators), the LLM is queried to break the tie or generate a novel operator. The resulting chunk crystallizes this LLM-derived knowledge into a fast symbolic rule, addressing both latency and reliability concerns. This pattern is sometimes called "LLM-as-impasse-resolver" and reframes the LLM not as the cognitive engine but as a fallback oracle.

**Instructable agents.** Laird's longstanding interest in instructable agents has been reinvigorated. Natural-language instructions are parsed by an LLM into SOAR working-memory elements, allowing a human to teach the agent in plain English; the symbolic substrate then operationalizes the instruction into rules. This work appeared in proceedings of the Advances in Cognitive Systems conference and the 2025 ACS workshop on language-grounded cognitive systems.

## 2. ACT-R + LLM Integration

ACT-R (Adaptive Control of Thought-Rational) is more constrained than SOAR—its commitment to modeling psychological data (reaction times, error patterns) makes it a stricter substrate—but LLM integration has nonetheless taken root in several directions.

**LLM as declarative memory.** ACT-R's declarative memory consists of chunks retrieved by activation. Several 2024–2025 papers treat the LLM as an unbounded declarative memory: when a retrieval request fires, instead of querying ACT-R's chunk database, the system queries an LLM constrained to return chunk-shaped output. The activation calculations (base-level decay, spreading activation) are then computed over the LLM's returned chunk, preserving ACT-R's predictive timing model. This is most cleanly developed in work by Stocco and collaborators at the University of Washington.

**LLM as the production system.** A more radical move: replace ACT-R's production rules with LLM-generated procedural responses. Niels Taatgen and others have argued this loses ACT-R's value (the production system is what gives rise to chunking and skill compilation). The consensus has settled on LLMs providing candidate productions during learning phases, with the production system itself remaining symbolic.

**Cognitive model fitting.** Some 2025 work uses LLMs to assist in fitting ACT-R models to behavioral data—generating candidate model variants, suggesting parameter ranges, or producing English explanations of fit diagnostics. This is meta-modeling rather than integration proper, but it has accelerated the rate at which ACT-R models can be developed.

## 3. Sigma

Sigma (Paul Rosenbloom's "graphical architecture") was designed to unify symbolic, probabilistic, and neural processing through factor graphs. It is in some sense the cognitive architecture *most* prepared for LLM integration because its substrate already accommodates continuous distributions.

In the 2024–2026 window, Rosenbloom and collaborators have explored treating LLM token distributions as inputs to Sigma's graph, with the architecture providing the integration mechanism (combining multiple LLM calls, prior beliefs, and sensory streams in a Bayesian fashion). The published throughput here is smaller than SOAR or ACT-R, but Sigma is increasingly cited as the conceptually cleanest substrate for hybrid neuro-symbolic cognition because the integration is principled rather than glue-code.

## 4. CLARION

CLARION (Connectionist Learning with Adaptive Rule Induction ON-line, Sun) was already a dual-process architecture distinguishing implicit (subsymbolic, neural-net) and explicit (symbolic, rule-based) cognition. The match to "LLM-as-implicit + symbolic-as-explicit" is natural.

Ron Sun's group has framed LLMs as a candidate implementation of the "bottom level" (implicit, associative, fast) while preserving rule extraction and metacognitive subsystems at the top level. Of particular interest in 2025 papers is CLARION's metacognitive subsystem—its role gets *more* important when the bottom level is an LLM, because LLM hallucinations require explicit monitoring and correction. CLARION's framework of distinguishing motivational, metacognitive, action-centered, and non-action-centered subsystems offers a vocabulary for thinking about LLM agents that has been picked up by some agent-architecture researchers without explicit attribution.

## 5. LIDA

LIDA (Learning Intelligent Distribution Agent, Stan Franklin's group at Memphis) is built around Bernard Baars's Global Workspace Theory: many parallel codelets compete for access to a global workspace that broadcasts to all subsystems. This maps naturally to multi-agent LLM architectures.

The 2024–2026 work in this direction is sometimes called "Global Workspace LLMs" or GW-LLM. Multiple LLM agents (or multiple personas of the same model) operate in parallel, each "bidding" for workspace access; an attention codelet selects the winner; the selected content is broadcast and conditions the next cognitive cycle. This is the architectural pattern behind several research-grade multi-agent systems, even when LIDA itself isn't cited. Madl, Franklin, and successors have published on direct LIDA-LLM hybridization, and Yoshua Bengio's separate Global Workspace work (more from a deep learning angle) has converged on similar architectural patterns.

## 6. LLM as Cognitive Engine — Reframing

A separate strand of 2024–2026 work approaches the question from the LLM side: rather than slotting an LLM into an existing architecture, treat the LLM itself as a partial cognitive engine and identify what scaffolding it needs to constitute a full cognitive system.

**The Cognitive Architectures for Language Agents (CoALA) framework** (Sumers, Yao, Narasimhan, Griffiths, 2024) is the most-cited synthesis. CoALA decomposes a language agent into:

- **Memory**: working, episodic, semantic, procedural (mirroring cognitive psychology's taxonomy).
- **Action space**: internal (reasoning, retrieval) and external (tools, dialog).
- **Decision procedure**: planning + selection loop.

CoALA has become a de facto vocabulary for the LLM-agent literature, and its explicit grounding in cognitive architecture history has pulled many agent researchers into reading SOAR, ACT-R, and LIDA papers.

**Voyager, Generative Agents, and successor agentic systems** are sometimes retroactively classified as cognitive architectures under CoALA's framing. The 2025 literature has clarified what these systems lack: persistent procedural memory, robust metacognition, and genuine learning beyond in-context updates. The cognitive architecture tradition's answers to these gaps are now being borrowed back.

## 7. Working Memory + LLM

A focused subarea concerns explicit working-memory mechanisms for LLM agents. Context windows have grown enormously (1M+ tokens by 2026), but context length is not working memory in the cognitive sense—it lacks selective rehearsal, decay, chunking, and goal-directed manipulation.

Notable directions:

- **MemGPT (Packer et al.)** and successors implement OS-style virtual memory for LLMs, paging items between context and external store. While not framed as cognitive architecture, the abstraction is functionally analogous to a working-memory/long-term-memory split.
- **Cognitive Workspace** proposals (2025) treat the LLM context as the global workspace and external retrieval as long-term memory, with explicit attention mechanisms (LLM-driven) deciding what enters and leaves the workspace.
- **Cowan's embedded-process model** (a focus of attention of ~4 items within activated long-term memory) has been adapted as a design constraint: rather than letting the LLM dump everything into context, the agent maintains a small active set with explicit promotion/demotion rules. Empirically this improves coherence on long-horizon tasks.

## 8. Cross-Cutting Themes (2024–2026)

**Metacognition is the unsolved problem.** All the architectures listed include metacognitive components (CLARION's MCS, LIDA's codelets monitoring codelets, ACT-R's strategy selection). LLM agents struggle to know what they don't know. Hybridization is partly motivated by importing the architectures' explicit metacognitive vocabulary—the classical architectures had decades to think about this, and that thinking is now applicable.

**Trust and verification.** Cognitive architectures have an advantage over pure LLM stacks: their symbolic state is inspectable. SOAR working memory can be dumped and audited; an LLM's hidden state cannot. The 2025–2026 literature on verifiable agents (relevant to safety and deployment, including in the lab's `result_trust` discipline) frequently cites cognitive-architecture state representations as a model for what auditable agent state should look like.

**Convergence on dual-process architectures.** Across SOAR-LLM, ACT-R-LLM, CLARION, and CoALA-style language agents, the field has converged on a System 1 / System 2 split: LLM-as-fast-intuitive (System 1) and symbolic deliberation (System 2). Daniel Kahneman's framing, originally a psychology import, has become the dominant architectural metaphor. Critics (notably from the ACT-R camp) argue this is sloppy because real cognition isn't cleanly dual-process, but the pragmatic value for engineering has overridden the theoretical objection.

**The reliability/capability tradeoff.** Pure LLM agents are capable but unreliable. Pure symbolic systems are reliable but brittle. Hybridized cognitive architectures aim for both, and the 2026 literature increasingly reports concrete deployment cases (industrial process control, tutoring systems, multi-agent simulation) where the hybrid systems outperform either pure approach on long-horizon, reliability-sensitive tasks.

## 9. Open Questions and Active Debates

- **Does LLM integration preserve the empirical-fit virtues of ACT-R?** ACT-R's value historically was matching human reaction-time data. LLM-augmented ACT-R may lose this if LLM call latencies dominate the timing model. Unresolved.
- **Is chunking still meaningful?** When the LLM can answer most queries, the value of compiling rules diminishes—but the latency and reliability arguments for chunking strengthen. The community has not converged.
- **Are these architectures or just patterns?** Some argue CoALA isn't an architecture but a vocabulary. The classical architectures have implementations; CoALA describes a design space. The line between architecture and design pattern is increasingly fuzzy.
- **What is the role of embodiment?** SOAR and ACT-R have long lineages of robotic deployment. LLM agents are predominantly disembodied. Hybridization for embodied cognition is an under-explored direction with strong potential for 2026–2027.

## Implications for Lab Deployment

For the lab's stated mission—deployable local agents on RTX 3080 Ti hardware—the cognitive-architecture literature offers immediately practical patterns. The CoALA framework provides a vocabulary for decomposing an agent into memory/action/decision components. The SOAR pattern of "LLM proposes, symbolic preferences arbitrate" is well-suited to local deployment because it minimizes LLM calls (the expensive component) while preserving deliberation. The LIDA global-workspace pattern offers a multi-agent decomposition that scales naturally to small local models cooperating rather than depending on a single large remote one. And CLARION's metacognitive vocabulary maps cleanly onto the lab's `result_trust` discipline: implicit-level outputs (LLM generations) must be checked by an explicit metacognitive subsystem (verifiers, judges, contamination probes) before being trusted as evidence.

The strongest takeaway from the 2024–2026 literature is that classical cognitive architectures are not obsolete—they are a half-century repository of solutions to problems that LLM agent builders are now rediscovering. Reading SOAR, ACT-R, and LIDA papers is a high-leverage way to avoid reinventing flawed wheels.
