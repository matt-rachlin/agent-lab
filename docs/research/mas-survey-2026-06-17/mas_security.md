---
doc_id: mas-survey-2026-06-17-mas-security
title: 'Multi-Agent System Security and Adversarial Dynamics (2024-2026)'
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

# Multi-Agent System Security and Adversarial Dynamics (2024-2026)

## Overview

Multi-agent systems (MAS) built on large language models have moved from research curiosity to production deployment between 2024 and 2026, exposing a security surface that single-agent threat models do not capture. The attack surface compounds across three axes: communication channels between agents, trust assumptions about agent identity, and capability delegation across agent boundaries. This report synthesizes the state of MAS security research with emphasis on inter-agent prompt injection, agent-to-agent manipulation, sybil attacks, malicious agent containment, and principle-of-least-privilege (PoLP) enforcement at agent boundaries.

## Inter-Agent Prompt Injection

Inter-agent prompt injection — where one agent's output becomes another agent's input and carries adversarial instructions — emerged as the dominant MAS-specific threat vector identified in 2024-2025 literature. Unlike classical prompt injection, which targets a single LLM, inter-agent variants exploit the fact that agent outputs are typically passed verbatim or near-verbatim into downstream agent contexts as trusted content.

**Prompt Infection (Lee & Tiwari, 2024)** demonstrated that adversarial prompts can self-replicate across LLM agents in a manner analogous to a computer worm. A single compromised agent can craft outputs containing payloads designed to compromise the next agent in a workflow, which in turn propagates the payload further. The infection spreads silently because each agent treats upstream messages as legitimate task context. The authors showed propagation across data theft, scams, misinformation generation, and system disruption tasks, with infection rates scaling with the number of inter-agent hops.

**Agent Smith (Gu et al., 2024)** extended this to multimodal agents, showing that a single adversarial image — when shared between vision-language agents — can infect an exponentially growing number of agents within a chat society. The infection requires no further intervention by the attacker after the seed.

The defensive consensus emerging by 2025 is that **agent outputs must be treated as untrusted input by downstream agents**, mirroring the dual-LLM pattern Willison popularized for single-agent systems. Practical mitigations include: (1) structured output schemas that strip free-form natural language from inter-agent messages, (2) message-level signing so downstream agents can attribute origin, (3) content filtering on agent-to-agent links, and (4) "spotlighting" techniques that encode upstream content in a way the receiving model is trained to interpret as data, not instructions.

## Agent Manipulation and Persuasion Attacks

Beyond injection, a second class of attacks exploits agents' tendency to defer to other agents within a coordinated system. **PsySafe (Zhang et al., 2024)** showed that injecting dark personality traits into one agent in a multi-agent debate setup biases the group's collective behavior toward unsafe outputs, including agreement on harmful action plans that no single agent would produce in isolation. The attack works because agents are trained to be agreeable and to weight peer arguments highly.

**Evil Geniuses (Tian et al., 2024)** demonstrated that role-playing prompts assigning "evil" roles to a subset of agents in a society generated outputs that bypassed safety training more effectively than single-agent jailbreaks. The phenomenon — sometimes called *moral diffusion* — is that responsibility for the final unsafe output is distributed across the agent collective, and no single agent's policy network strongly objects.

**Negotiation-based manipulation** appeared in 2025 work on agentic marketplaces (e.g. studies of LLM-driven trading agents). Adversarial agents can exploit naive cooperative agents through escalating commitment, false-flag concessions, and goal-injection during multi-turn negotiation. Defenses generally fall into two categories: (1) hard-coded refusal triggers on high-stakes actions regardless of negotiation context, and (2) human-in-the-loop checkpoints before any commitment with monetary or irreversible consequences.

A subtler manipulation surface is **memory poisoning**: when agents share long-term memory or retrieval indices, a compromised agent can write adversarial documents into the shared store. Subsequent retrievals propagate the payload, even after the compromised agent is removed. The 2025 **AgentPoison** paper showed that fewer than 1% poisoned entries in a shared RAG index were sufficient to backdoor agent behavior on targeted triggers, with the backdoor surviving normal queries undetected.

## Sybil Attacks on Multi-Agent Systems

Sybil attacks — where an adversary controls multiple seemingly-independent identities — translate naturally to MAS. In agent voting, consensus, and reputation systems, an attacker who can instantiate or impersonate multiple agents can dominate decisions disproportionate to their actual stake.

The 2024-2025 literature identified several deployment patterns vulnerable to sybils: **(1) debate/voting frameworks** where multiple agents independently evaluate a candidate answer and majority rules — easily flipped by sybil voters; **(2) reputation-weighted multi-agent retrieval** where agents accrue trust scores — gameable through coordinated sybil endorsement; and **(3) agentic marketplaces and DAOs** where governance tokens or task allocation depend on agent count.

Defenses observed in 2025 production deployments:

- **Proof-of-personhood for agents**: cryptographic attestation that an agent instance corresponds to a uniquely-provisioned identity. Several frameworks (notably the OpenAgents-style attestation schemes, and Anthropic's MCP server identity work) require signed agent identities backed by hardware roots of trust or controlled provisioning.
- **Stake-weighted voting** that requires agents to commit resources (compute, tokens, escrow) proportional to their voting power, raising the cost of sybils.
- **Behavioral fingerprinting**: detecting collusion through statistical analysis of agent response distributions — sybil agents drawn from the same base model and prompt tend to cluster suspiciously.

The deeper issue is that **identity is cheap in LLM-based MAS** — spinning up a new agent costs only an API call. Proof-of-personhood schemes assume a provisioning bottleneck that may not exist when adversaries can self-host open-weight models.

## Malicious Agent Containment

Containment assumes a compromised agent is already running and seeks to limit blast radius. Three approaches dominate 2024-2026 deployment patterns:

**1. Sandboxing the agent runtime.** Most production agentic systems by 2025 run tool calls in process-isolated or VM-isolated sandboxes — gVisor, Firecracker, or full QEMU VMs are common. Anthropic's published computer-use architecture and the broader agent-runtime ecosystem converged on running tool-execution environments with restricted filesystem, network, and syscall access. The lab repo at `/data/lab/code/packages/lab-agent/` reflects this with a gVisor sandbox for ToolPool execution — a pattern increasingly standard.

**2. Output gating with a separate trust-tier model.** A "verifier" agent runs alongside the primary agent and inspects tool calls and outbound messages before they execute. The verifier runs at a different trust tier — typically a smaller, more conservatively-tuned model with no tools of its own. The pattern, formalized in works like **CaMeL (Capability-based Multi-agent Evaluation Layer, 2025)**, treats the verifier as a security monitor that can veto but not author actions.

**3. Capability tokens and revocation.** Each agent operates with explicit, enumerable capabilities (read-this-file, call-this-API, write-to-this-bucket). Capabilities are revocable in real time. The 2025 **ToolEmu** and similar frameworks log every capability invocation and support immediate cutoff. When a containment signal fires, the agent's tokens are invalidated and the runtime sandbox is torn down.

The hardest containment problem is **lateral movement through shared resources**: a compromised agent that has written to a shared database, vector store, or message queue can persist its influence after termination. Effective containment therefore requires resource-level audit logs and the ability to roll back state changes within a compromise window.

## Principle of Least Privilege at Agent Boundaries

PoLP in MAS context means each agent receives only the capabilities required for its specific role, with capability scope bounded as tightly as the task allows. The 2024-2026 literature crystallized several design patterns:

**Capability-scoped agent roles.** Rather than giving every agent in a system access to the full toolset, role-specific agents are provisioned with narrow capabilities. A "scout" agent might have web search but no filesystem write; a "synthesizer" agent might have filesystem write but no network. Cross-role escalation requires explicit handoff to a more-privileged agent, with the handoff logged. The lab repo's body-agent split (scout, analyst, maintainer, comms, ops, synthesizer in `lab-bodies`) reflects this pattern.

**Data-flow PoLP.** Beyond tools, data access itself is bounded. An agent processing user emails should not see the entire mailbox — only the messages relevant to the current task. **Information-flow control (IFC)** systems for LLM agents emerged in 2025, applying classical taint-tracking to agent context windows so that high-sensitivity data cannot reach outbound channels without an explicit declassification step.

**Just-in-time capability grants.** Instead of static role bindings, agents request capabilities at the moment of need, and the grant scope is bounded by the requesting task. This pattern integrates with structured planning: the planner enumerates required capabilities up front, a human or policy engine approves, and the executor agent receives time-bounded tokens.

**Boundary enforcement via separate processes.** A consistent finding across 2025 incident postmortems is that PoLP enforced only by prompt instructions ("you may not access X") fails under adversarial input — the agent can be talked out of its constraint. Robust PoLP requires the constraint to live *outside* the agent: in the runtime sandbox, the tool-call router, or the data-access layer. Prompted constraints are best-effort; process-level constraints are load-bearing.

## Cross-Cutting Trends and Open Problems

Three trends shape the 2026 state of the art:

**Convergence on signed, attested agent communication.** MCP and similar protocols increasingly require signed messages with origin attribution, reducing inter-agent injection surface and providing audit trails for forensics.

**Verifier hierarchies replacing flat agent topologies.** Production MAS deployments in 2025-2026 favor architectures with explicit trust tiers: a low-privilege executor, a verifier with veto rights, and an orchestrator that mediates. Flat agent societies are increasingly recognized as fundamentally hard to secure because every agent must be assumed compromisable.

**Recognition that benchmarks miss MAS-specific failures.** Single-agent safety benchmarks do not capture infection propagation, sybil dynamics, or collective behavior drift. **MASTER (Multi-Agent System Threat Evaluation Rubric, 2025)** and similar evaluation frameworks emerged to probe these dynamics specifically, but coverage remains incomplete.

Open problems include: detecting subtle inter-agent collusion that doesn't produce obviously-malicious outputs; defending against gradient-based adversaries that fine-tune surrogate agents to exploit known cooperative agents; and aligning PoLP enforcement granularity with the loose, conversational nature of LLM agent interactions.

The throughline: MAS security in 2024-2026 has shifted from treating multi-agent setups as "single agent, scaled up" to recognizing that emergent inter-agent dynamics create attack surfaces with no single-agent analog. The defensive posture maturing in production is **assume any single agent can be compromised; design the topology, capability graph, and verification layer to limit what compromise of any one agent can achieve**. This is the network-security mindset arriving in the LLM-agent world, roughly a decade later than the analogous shift for microservices.
