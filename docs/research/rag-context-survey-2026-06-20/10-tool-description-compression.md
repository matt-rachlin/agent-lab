---
doc_id: rag-context-survey-2026-06-20-10-tool-description-compression
title: 'Tool description compression and selection'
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
- tool-selection
- context-compression
- agents
depends_on: []
depends_on:
- kind: doc
  target: rag-context-survey-2026-06-20-index
---

# Tool description compression and selection

## What it is

As agent tool counts grow past ~10 tools, two failure modes appear:
context bloat (tool descriptions consuming kilo-tokens of every turn) and
selection error (the LLM picks the wrong tool because descriptions are
verbose, redundant, or misleading). 2025 literature converges on three
strategies:

1. **Concise tool descriptions** — rewrite long auto-generated docstrings
   into 1-3 sentence tool cards. See [Enhancing LLM-based Agents with
   Concise Tool Instruction (NAACL 2025)](https://aclanthology.org/2025.naacl-long.44/).
2. **Dynamic tool retrieval** — keep the full tool catalog out of the
   prompt; let the agent retrieve the top-K relevant tools per turn via
   an embedding lookup over tool descriptions. Pattern from
   [MemTool (arXiv 2507.21428, 2025)](https://arxiv.org/abs/2507.21428).
3. **Context compression for the trajectory** — compress the
   running tool-call history, not just the static descriptions. See
   [ACON: Optimizing Context Compression for Long-Horizon LLM Agents
   (arXiv 2510.00615, 2025)](https://arxiv.org/abs/2510.00615).

## Strongest published numbers

- Concise tool instructions (NAACL 2025): comparable task success at
  ~50% fewer instruction tokens; combined with prompt-cache hits this is
  large \$ savings at scale.
- ACON (Oct 2025): claim of maintaining agent task accuracy while reducing
  trajectory context by 2-4× via learned compression — relevant for our
  long-horizon Reflexion-style loops (doc 7).
- Anthropic's research-system retrospective (doc 9): the *act* of rewriting
  tool descriptions for clarity (not even compression) gave a **40%**
  task-completion-time improvement.
- BFCL v3 (doc 13) introduced "missing functions" and "long-context tool
  list" as explicit subtasks — these became standard 2025 evals after
  observed selection-failure modes on production agents.

## Applicable on a 3080 Ti L1/L2 setup?

Directly applicable — the lab already has 19 MCP tools per the spine,
which is in the bloat regime.

- **Audit pass on `lab.agent.tools.*`**: each tool's docstring should be
  rewritten as a 1-3 sentence card; selection heuristics moved up to the
  system prompt (doc 9). Low-cost, high-leverage.
- **Dynamic tool retrieval** with our existing Qwen3-Embedding-0.6B over
  tool descriptions is straightforward to implement. Worth piloting once
  tool count crosses ~20.
- **Trajectory compression** (ACON-style) is more speculative — the
  research is recent (Oct 2025) and we don't yet have a verified
  implementation. Defer until our agent runs cross-50-turn horizons.
- The Manus pattern of "delete file content, keep paths" (doc 11) is a
  cheap form of trajectory compression we can adopt immediately.

## Caveats

- Compression that loses parameter names or types tanks selection
  accuracy more than verbose-but-correct descriptions. Validate before
  shipping.
- Dynamic tool retrieval introduces a new retrieval step that has its own
  failure mode (the right tool isn't in the top-K). For high-stakes
  agents, keep a "core" tool set always visible + retrieved tools
  appended.
- Per ADR-039 containerization: if you compress tool descriptions, the
  container spec at `conf/agents/<spec>.yaml` MUST still list the full
  tool set — the description compression is for the LLM prompt, not for
  the runtime contract.

## Sources

- [Enhancing LLM-based Agents with Concise Tool Instruction (NAACL 2025)](https://aclanthology.org/2025.naacl-long.44/)
- [MemTool: Short-Term Memory Management for Dynamic Tool Calling (arXiv 2507.21428)](https://arxiv.org/abs/2507.21428)
- [ACON: Optimizing Context Compression for Long-Horizon LLM Agents (arXiv 2510.00615)](https://arxiv.org/abs/2510.00615)
- [Awesome-Efficient-Agents reading list (GitHub)](https://github.com/yxf203/Awesome-Efficient-Agents)
