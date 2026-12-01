---
doc_id: rag-context-survey-2026-06-20-09-system-prompt-engineering
title: 'System prompt engineering for tool-using agents'
zone: lab
kind: note
status: active
owner: m
created: '2026-06-20'
last_updated: '2026-06-20'
last_verified: '2026-06-20'
tags:
- lab
- research
- rag
- prompt-engineering
- tool-use
- system-prompt
depends_on: []
depends_on:
- kind: doc
  target: rag-context-survey-2026-06-20-index
---

# System prompt engineering for tool-using agents

## What it is

The system prompt for a tool-using agent is the load-bearing piece that
defines: identity/role, the available tools and selection heuristics,
output schema, refusal and escalation rules, scratchpad/memory conventions,
and stop-conditions. The 2024-26 literature has shifted from
"prompt-as-art" toward concrete checklists. The canonical reference is
[Anthropic's "How we built our multi-agent research system" (June 2025)](https://www.anthropic.com/engineering/built-multi-agent-research-system) —
the rare deployment retrospective with measured numbers.
[A Survey of Context Engineering for Large Language Models (arXiv 2507.13334, 2025)](https://arxiv.org/abs/2507.13334)
catalogs the broader pattern space.

## Strongest published numbers

- Anthropic's research system: improving tool descriptions (testing each
  tool dozens of times, rewriting until failures stop) gave a **40%
  decrease in task completion time** for downstream agents using the
  rewritten descriptions.
- They report: lead agent + subagents pattern outperforms single-agent for
  research tasks where parallelizable subqueries exist; key prompt items
  are (a) explicit tool selection heuristics, (b) extended-thinking
  scratchpad, (c) hard tool-budget per subagent.
- [PromptHub's tool-using-agent guide (2025)](https://www.prompthub.us/blog/prompt-engineering-for-ai-agents)
  collects empirical patterns from deployed agents — role-first, tool-list
  before reasoning instructions, examples last.

## Applicable on a 3080 Ti L1/L2 setup?

Yes — and per the lab's CLAUDE.md these decisions are *the* lab's main
deliverable surface. Concrete things to bake into every agent we ship:

- **Role + tools first, examples last** (Anthropic / PromptHub consensus).
- **Per-tool selection heuristic** in the system prompt, not just the tool
  description: "use `shell_exec` when you need to run a unix command;
  prefer `python_eval` for arithmetic; never `fs_write` without first
  confirming the path."
- **Extended-thinking scratchpad** when the model supports it (Claude
  Sonnet 4+, deepseek-r1 with `<think>`). For non-reasoning models, an
  explicit "scratchpad" section in the system prompt + a tool call to
  persist it (Manus-style; see doc 11).
- **Tool budget** as a hard count, surfaced in the system prompt
  ("you have at most 8 tool calls; if you can't answer in 8, return a
  partial-answer summary").
- **MIPRO-compile** the system prompt for any agent that runs > 100×
  (doc 8). For one-shot scripts, hand-write.

## Caveats

- F-036/F-037 hard rule: brief-instruction baselines on reasoning-trained
  models collapse the trained CoT surface. **Always per-model
  decoding-surface calibration before cross-model cohort comparisons.**
  The system prompt that works for kimi-k2.6 will often fail on
  Qwen3-32B-Instruct and vice versa.
- The "best practices" literature has a strong recency bias and contains
  contradictions (some sources say role-first, some say task-first). Treat
  it as hypothesis space; validate with paired orig/perturbed eval per F-035.
- Per ADR-039, any agent in the lab MUST be containerized. The system
  prompt should reference the container spec explicitly (file path) so
  the agent reasoning is bounded by the same envelope as the runtime.

## Sources

- [How we built our multi-agent research system (Anthropic, June 2025)](https://www.anthropic.com/engineering/built-multi-agent-research-system)
- [A Survey of Context Engineering for LLMs (arXiv 2507.13334, 2025)](https://arxiv.org/abs/2507.13334)
- [PromptHub — Prompt Engineering for AI Agents (2025)](https://www.prompthub.us/blog/prompt-engineering-for-ai-agents)
