---
doc_id: docs-research-index
title: 'Research surveys — index'
zone: lab
kind: guide
status: active
owner: m
created: '2026-06-17'
last_updated: '2026-06-17'
last_verified: '2026-06-17'
tags:
- lab
- research
- survey
depends_on:
- kind: doc
  target: lab-docs-index
---

# Research surveys

Domain-survey research artifacts produced by parallel-agent workflows. Each
survey is 14 research targets (one agent per target) + 1 completeness
critic, returning markdown documents with live-search citations.

## 2026-06-17 — eleven-survey set

Three waves dispatched against the 11 most-load-bearing topics. Wave 1
(RAG, FT, prompts, symbolic/BDI/architectures) informed lab
infrastructure; wave 2 (MAS, symbolic reasoning, LLMOps/AgentOps)
covered operational surface; wave 3 (capabilities, eval, safety,
AI-assisted coding) covered the agent core loop and the lab's
deployable-agent objective.

| survey | docs | total |
|---|---:|---|
| [RAG domain survey](rag-survey-2026-06-17/index.md) | 14 + critic | ~190k chars |
| [Fine-tuning survey](finetuning-survey-2026-06-17/index.md) | 14 + critic | ~200k chars |
| [Prompt engineering survey](prompt-engineering-survey-2026-06-17/index.md) | 14 + critic | ~180k chars |
| [Symbolic / BDI / neurosymbolic / LLM agent architectures survey](symbolic-bdi-llm-architectures-survey-2026-06-17/index.md) | 14 + critic | ~200k chars |
| [Multi-Agent Systems survey](mas-survey-2026-06-17/index.md) | 14 + critic | ~180k chars |
| [Symbolic reasoning survey](symbolic-reasoning-survey-2026-06-17/index.md) | 14 + critic | ~180k chars |
| [LLMOps + AgentOps survey](llmops-agentops-survey-2026-06-17/index.md) | 14 + critic | ~180k chars |
| [Core Agent Capabilities survey](core-agent-capabilities-survey-2026-06-17/index.md) | 14 + critic | ~180k chars |
| [Evaluation of Agentic AI Systems survey](agentic-evaluation-survey-2026-06-17/index.md) | 14 + critic | ~200k chars |
| [Agentic AI Ethics, Safety & Alignment survey](agentic-ethics-safety-alignment-survey-2026-06-17/index.md) | 14 + critic | ~200k chars |
| [AI-assisted Coding survey](ai-assisted-coding-survey-2026-06-17/index.md) | 14 + critic | ~180k chars |

Aggregate: 165 research documents + 11 critique reports, ~2.1M chars of
cited 2025-2026 research. Total subagent token spend ~11.8M across
165 parallel-research + 11 critic agents in 11 workflows.

## Conventions

- One markdown file per research target.
- Each doc opens with title, intro/TL;DR, concrete decision rules,
  then sections with inline-linked citations.
- Critique file at `critique-gaps-and-overlaps.md` per survey names
  topics that should be in a v2 dispatch.
- Index file at `<survey>/index.md` lists all docs.

## Recommended reading order

1. Each survey's **index.md** for table of contents.
2. The **when_xxx / when_not_xxx** docs for decision criteria first —
   they frame the rest.
3. The **sota_2026** docs for what's new specifically in the last 12
   months.
4. The **critique-gaps-and-overlaps.md** to know what's missing.

## How surveys feed the lab

Each survey is intended as an input to a finding-paper, runbook, or
EXP pre-reg:

- RAG survey → F-028 (RAG integration posture for lab.rag + kb_query).
- Fine-tuning survey → informs FT-EVAL-HARD-N8 followups + EXP-013
  audit. Helps choose between DPO/SimPO/ORPO for future alignment.
- Prompt engineering survey → drives body prompt design;
  reflective_writer / chain_of_verification body internals already
  use techniques surfaced here.
- Symbolic/BDI/architectures survey → input to ADR-014 amendments
  (composition primitives) + a possible ADR on neurosymbolic
  integration with `lab.platform.composition`.
