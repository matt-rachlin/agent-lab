---
doc_id: symbolic-bdi-llm-architectures-survey-2026-06-17-bdi-classical
title: 'Classical BDI Architectures: From Bratman''s Philosophy to Modern Agent Systems'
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

# Classical BDI Architectures: From Bratman's Philosophy to Modern Agent Systems

## Philosophical Foundations: Bratman's Theory of Intention

The Belief-Desire-Intention (BDI) architecture traces its conceptual lineage to Michael Bratman's 1987 *Intention, Plans, and Practical Reason*, which addressed a gap in philosophy of action: prior accounts treated intentions as reducible to combinations of beliefs and desires, but Bratman argued that intentions are a distinct mental attitude with their own functional role. His "planning theory of agency" posits that resource-bounded agents cannot continuously deliberate from scratch — they must commit to partial plans that constrain future deliberation. This commitment is what intentions are.

Three properties make Bratman's intentions architecturally significant. First, intentions are **conduct-controlling** rather than merely influencing: an intended action is not just preferred but is something the agent is settled on doing. Second, intentions exhibit **inertia** — once adopted, they resist reconsideration. The agent does not re-deliberate every cycle; intentions persist until they are either achieved, become impossible, or the reasons for adopting them are explicitly revisited. Third, intentions are **input to further practical reasoning**: having intended to attend a conference, the agent now reasons about flights, hotels, and talks, treating the conference attendance as a fixed point.

This last property generates Bratman's three rationality constraints on intention. Intentions must be **internally consistent** (one cannot rationally intend incompatible outcomes), **consistent with beliefs** (one cannot intend what one believes impossible), and they create pressure toward **means-end coherence** — having intended an end, an agent is rationally committed to forming intentions about means.

Bratman's framework was operationalized by computer scientists as a viable architecture for resource-bounded artificial agents. The leap was that the same arguments justifying intentions for humans — bounded cognition, the cost of continuous deliberation, the need for commitment under uncertainty — applied directly to embedded software agents that needed to act under real-time constraints. Michael Georgeff, Anand Rao, and others at the Australian AI Institute (AAII) and SRI translated Bratman's account into computational form during the late 1980s and early 1990s.

## PRS: The First BDI Architecture

The Procedural Reasoning System, developed by Georgeff and Amy Lansky at SRI International from 1986 onward, was the first operational BDI architecture. PRS was notably deployed in NASA's diagnosis system for the Space Shuttle's reaction control system, validating that BDI could meet real-time constraints in a safety-critical context.

PRS introduced the structural vocabulary that all subsequent BDI systems inherited. **Beliefs** were stored in a database of first-order facts. **Desires** (often called goals) were states the agent wanted to achieve. **Intentions** were structured as a stack of currently executing plans. The novel component was the **plan library** — a set of pre-authored "Knowledge Areas" (KAs) consisting of a triggering event (goal or belief change), a context condition, and a body specifying actions and subgoals.

The execution loop, which became the canonical BDI reasoning cycle, worked as follows: an event (new percept, new goal, or completed action) triggered relevant KAs whose context conditions were satisfied; the meta-level reasoner selected one to instantiate as an intention; intentions were executed by stepping through plan bodies, with subgoals recursively triggering further KA selection. Crucially, PRS did *not* do classical planning from first principles at runtime — it selected from a library of plans authored by domain experts. This is what allowed it to operate at human reaction speeds.

PRS spawned a lineage: dMARS (the Distributed Multi-Agent Reasoning System) was its C++ reimplementation at AAII, and UM-PRS was a University of Michigan variant. These shaped the next generation of agent platforms.

## JACK Intelligent Agents

Agent Oriented Software's **JACK Intelligent Agents**, released in 1998 by Paolo Busetta, Ralph Rönnquist, and colleagues at AOS in Melbourne, was the first commercially significant BDI platform. JACK extended Java with five agent-oriented constructs: `agent`, `capability`, `event`, `plan`, and `belief set`. Source files in JAL (JACK Agent Language) compiled to standard Java, giving the platform interoperability with the broader JVM ecosystem.

JACK's architectural contribution was the **capability** construct — a modular grouping of beliefs, events, plans, and other capabilities that could be encapsulated and reused across agents. This addressed a real engineering pain point in early BDI: large agents with dozens of plans became unmaintainable without modularity beyond individual plans.

JACK introduced **meta-level plans** that reason about which object-level plan to execute when multiple are applicable. This made the intention-selection mechanism itself programmable rather than fixed. JACK deployed in defense and air traffic management contexts and remains in use, though its proprietary nature limited academic adoption relative to Jason.

## Jason and AgentSpeak

Anand Rao's **AgentSpeak(L)**, published in 1996, was a formalization of PRS-like systems as a logic programming language with rigorous operational semantics. AgentSpeak gave the field a clean target for theoretical work — proofs about belief revision, plan selection, and commitment strategies suddenly had a tractable formal substrate.

**Jason**, developed by Rafael Bordini and Jomi Hübner starting in 2003, is the open-source interpreter for an extended AgentSpeak. Jason became the dominant teaching and research BDI platform of the 2000s and 2010s. Its language extends AgentSpeak with strong negation, plan failure handling, internal actions in Java, speech-act-based communication based on FIPA-ACL, and integration with environment frameworks like CArtAgO (for artifacts) and Moise (for organizational structure) — together forming the JaCaMo meta-model.

A Jason agent program consists of initial beliefs and goals, plus a plan library where each plan has the form `+!goal : context <- body`. The triggering event (`+!` for new achievement goal, `+` for new belief, `-` for retracted belief) plus context condition determine applicability; the body is a sequence of actions, subgoals, and internal actions. The reasoning cycle perceives, updates beliefs, processes messages, selects events, finds applicable plans, selects an intention, and executes one step — mirroring PRS structurally but with cleaner semantics.

## Jadex and the BDI v3 Approach

**Jadex**, developed by Alexander Pokahr and Lars Braubach at the University of Hamburg from 2003, took a different path: rather than introduce a new agent language, Jadex provided a BDI engine that ran on top of JADE (the FIPA-compliant Java Agent DEvelopment Framework). Agent specifications were initially XML files referencing Java classes; later iterations (**BDI v3**) moved to pure Java with annotations like `@Belief`, `@Goal`, and `@Plan` to mark fields and methods.

Jadex's most influential conceptual contribution was its **explicit goal lifecycle**. Goals in classical PRS-style systems were ephemeral events that triggered plans; Jadex modeled goals as first-class objects with states (option, active, suspended, achieved, failed) and types (achievement, maintenance, perform, query). Maintenance goals — goals to keep a condition true — were particularly novel and addressed a long-standing gap in BDI expressiveness. The agent monitors the maintenance condition continuously; if violated, a recovery plan is triggered.

## GORITE and Goal-Oriented Variants

**GORITE** (Goal Oriented Team programming environment), developed by Ralph Rönnquist after his JACK work, emphasized teams of agents pursuing shared goals. GORITE represents plans as goal-trees and provides primitive constructs for parallel pursuit, sequential pursuit, and choice — making team coordination patterns first-class rather than requiring custom plumbing.

GORITE is part of a broader family of goal-oriented BDI variants including **CAN** (Conceptual Agent Notation) by Winikoff and colleagues, which provides operational semantics for hierarchical goals with declarative success conditions, and **2APL/3APL** from Utrecht (Mehdi Dastani, John-Jules Meyer), which integrate planning, rules, and BDI execution.

## The Intentions Formalism

Parallel to the implementation lineage, Anand Rao and Michael Georgeff produced the canonical formal semantics of BDI in their 1991 paper "Modeling Rational Agents within a BDI-Architecture" (KR'91) and follow-ups through the mid-1990s. Their **BDI logic** is a multi-modal branching-time logic (built on CTL*) with three modal operators: BEL(φ), DES(φ), and INTEND(φ), each indexed by an agent.

The semantic structure is a set of possible worlds, each itself a time-tree (modeling indeterminism). Belief-accessibility, desire-accessibility, and intention-accessibility relations connect worlds. The interesting work is in the **bridge axioms** relating the three modalities. Strong realism requires that intentions be subsets of desires (you only intend what you want), which be subsets of beliefs (you only desire what you think possible). Weak realism only requires intention-belief consistency. Rao and Georgeff systematically explored seven commitment strategies — blind commitment, single-minded commitment, open-minded commitment — that capture different policies for when to drop intentions.

This formal work made BDI defensible as a research program: it could be reasoned about with the same tools as temporal logic and epistemic logic, and properties of specific implementations could in principle be verified against it. In practice, the gap between BDI logics and BDI implementations remains substantial — the logic is satisfiability-complete (highly intractable), while implementations are procedural — but the logic provides a common conceptual reference.

## Recent Work 2024-2026

The BDI tradition has seen renewed activity recently, driven primarily by integration with LLMs and re-examination under explainability requirements.

**LLM-augmented BDI** has emerged as the dominant thread. Several 2024-2025 papers from groups at Federal University of Rio Grande do Sul (Bordini's group, now in Brazil), Utrecht, and RMIT use LLMs to generate plans on the fly when no library plan applies, treating the LLM as a planner-of-last-resort within an otherwise classical BDI cycle. Sardiña et al. and Cardoso et al. (2024-2025) have published on LLM-as-meta-reasoner architectures, where the LLM selects among applicable plans using natural-language context that would be hard to encode as logical formulae.

**Explainable BDI** has matured under regulatory pressure. The work by Harbers, Bratman et al. (different Bratman — Joost), and Winikoff on explainable agency leverages the fact that BDI agents have an explicit symbolic trace of reasoning — "I did X because my intention was Y, triggered by belief Z" — which neural systems lack. The 2024 *Artificial Intelligence* journal special issue on explainable agent reasoning featured several BDI-centric contributions, including methods for generating contrastive explanations ("I chose plan A over plan B because...").

**Verification of BDI agents** has continued with work by Dennis, Fisher, and colleagues at Manchester/Liverpool on model-checking agent programs against LTL/CTL specifications, particularly for autonomy applications in space and nuclear contexts where regulators require evidence of safe behavior. The Agent Java Pathfinder (AJPF) toolchain remains the reference here.

**Norm-aware BDI** integration with deontic logic (Dastani et al., Utrecht) addresses agents that must reason about obligations, permissions, and prohibitions — relevant to ethics-by-design requirements emerging from the EU AI Act.

A notable trend across 2024-2026 is **rapprochement with reinforcement learning**: hybrid BDI/RL architectures where the plan library is hand-authored but plan-selection meta-reasoning is learned from experience, or where leaf-level actions in a BDI plan body are RL policies. This addresses the long-standing complaint that BDI agents cannot improve from experience.

## Critical Assessment

BDI's enduring contribution is the **plan-library-as-procedural-knowledge** insight: pre-authored procedural plans, selected reactively, are far more tractable than classical planning for real-time agents in known domains. This insight survives in modern agent frameworks even when they do not invoke BDI vocabulary — the "tool use loop" of LLM agents is structurally similar to BDI's perceive-deliberate-act cycle, with the LLM replacing the rule-based plan selection.

The historical weaknesses are well-known. BDI agents do not learn — the plan library is static. Plan authoring is labor-intensive and requires domain experts. BDI lacks a native theory of uncertainty (some variants integrate POMDPs). And the gap between the elegant logical semantics and the messy operational reality of any actual interpreter has never been fully closed.

For modern agent architects, BDI offers a vocabulary and design pattern more than a turnkey implementation: explicit goals with lifecycles, intentions as committed plans, the deliberation/means-end-reasoning split, and the perceive-update-select-execute cycle remain useful design templates whether one is building a Jason agent in 2002 or composing LLM tool-calls in 2026.
