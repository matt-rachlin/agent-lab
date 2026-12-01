---
doc_id: rag-context-survey-2026-06-20-11-scratchpad-memory
title: 'Scratchpad + memory architectures (Manus, Devin)'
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
- scratchpad
- memory
- manus
- devin
depends_on: []
depends_on:
- kind: doc
  target: rag-context-survey-2026-06-20-index
---

# Scratchpad + memory architectures (Manus, Devin)

## What it is

Production agent systems (Manus, Devin, Anthropic's Computer Use, Claude
Code) all share a pattern: the working memory is **external to the LLM
context window**, mediated by tool calls. Three concrete primitives recur:

1. **Event stream** as primary memory: typed events ("user said X",
   "action Y executed", "observation: Y returned Z") ordered chronologically.
   The model sees a *windowed slice* each turn, not the full stream.
2. **File-backed scratchpad**: a `todo.md` (Manus) or `scratchpad/`
   directory (Claude Code) that the agent writes to and re-reads. Manus
   famously "recites" the todo at the end of context to fight
   lost-in-the-middle (doc 6).
3. **Externalize then drop**: keep URLs/file paths in context; drop the
   fetched content. If you need it again, re-fetch via a tool call. This
   is the Manus "delete content but keep references" rule.

[Devin 2.0](https://medium.com/@takafumi.endo/agent-native-development-a-deep-dive-into-devin-2-0s-technical-design-3451587d23c0)
adds *session snapshots* — checkpoints of the workspace + memory state
that the agent (and user) can branch from. This is moving toward
git-for-agent-state.

## Strongest published numbers

- Manus's reverse-engineered architecture
  ([Renschni gist](https://gist.github.com/renschni/4fbc70b31bad8dd57f3370239dccd58f),
  [Unwind AI breakdown](https://www.theunwindai.com/p/architecture-behind-manus-ai-agent)):
  reports ~50-turn coherence on real workflows by combining typed event
  stream + todo.md recitation + file-system scratchpad.
- [From Mind to Machine: Manus AI deep dive (arXiv 2505.02024, 2025)](https://arxiv.org/abs/2505.02024)
  catalogs Manus's design choices but doesn't run controlled experiments;
  treat as architectural description, not benchmark.
- No clean "X% lift from scratchpad" number exists for production agents.
  The closest controlled study is Reflexion (doc 7) which uses an
  episodic memory buffer and shows the +22 / +20 / +11-point lifts there.

## Applicable on a 3080 Ti L1/L2 setup?

Yes — the lab's containerized-agent invariant (ADR-039) plays well with
file-backed scratchpads: the container has a `/workspace` mount, the agent
writes there, the file persists across LLM calls without re-feeding into
context. Concrete adoption checklist:

- **Event stream**: any agent we build should structure its turn input as
  typed events, not flat conversation. Cheap, big readability win, makes
  Reflexion (doc 7) trivially composable.
- **todo.md recitation**: at the end of each turn, the agent re-appends
  remaining goals. Fights NoLiMa / lost-in-middle (doc 6) at zero compute
  cost.
- **URL/path retention rule**: hardcode in the system prompt that the
  agent should drop fetched content after extracting what it needs but
  keep the source identifier.
- **Workspace snapshots** (Devin-style): nice-to-have, requires a
  container-state-snapshot tool. Defer to Phase 2.

## Caveats

- File-backed scratchpads are state that can poison subsequent runs if
  not reset between tasks. Container ephemerality (ADR-039) handles this
  for free if we don't mount persistent volumes across tasks.
- Event-stream typing is a discipline cost; the gain is only visible when
  the agent runs >10 turns. For one-shot tools, flat history is fine.
- F-036/F-037: scratchpad designs that work for reasoning-trained models
  (which produce a long `<think>` block) differ from those for
  non-reasoning models (which need explicit scratchpad sections). Don't
  copy the Manus prompt verbatim to a Qwen3 base model.

## Sources

- [From Mind to Machine: The Rise of Manus AI as a Fully Autonomous Digital Agent (arXiv 2505.02024)](https://arxiv.org/abs/2505.02024)
- [Manus architecture investigation (Renschni / GitHub gist)](https://gist.github.com/renschni/4fbc70b31bad8dd57f3370239dccd58f)
- [Agent-Native Development: A Deep Dive into Devin 2.0 (Endo, Medium 2025)](https://medium.com/@takafumi.endo/agent-native-development-a-deep-dive-into-devin-2-0s-technical-design-3451587d23c0)
- [Context Engineering Strategies for AI Agents (Zilliz blog, 2025)](https://zilliz.com/blog/context-engineering-for-ai-agents)
