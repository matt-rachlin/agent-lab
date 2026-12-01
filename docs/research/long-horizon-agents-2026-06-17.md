---
doc_id: long-horizon-agents-2026-06-17
title: 'Long-horizon agents — framing for the lab''s first ≥30-turn suite'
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
- long-horizon
- agents
- memory
- benchmarks
depends_on:
- kind: doc
  target: lab-charter
- kind: doc
  target: agentic-evaluation-survey-2026-06-17-index
- kind: doc
  target: core-agent-capabilities-survey-2026-06-17-index
---

# Long-horizon agents — framing for the lab's first ≥30-turn suite

## Why long-horizon matters for "deployable"

The lab's deployable-agent thesis (see [charter](../charter.md)) is that
a local agent should be able to *drive real software workflows*. Real
workflows are not single-turn. Filing a GitHub issue, debugging across
files, reproducing a finding from a pre-reg slug, executing a multi-step
recipe — every one of these requires **plan → act → observe → re-plan**
over many turns, with state that the LLM context window cannot hold by
itself.

The existing lab evidence base is largely short-horizon:

- `pbs-comp-research-v0.1` (EXP-018): 16 tasks, **max_turns=8**, tool_budget=10.
- `pbs-agent-brutal-v0.1`: single-turn / few-turn agent tasks.
- `swe-bench-mini-v0.1`: max_turns=12, tool_budget=16, propose-only (no apply loop yet).
- BFCL v3: format-level tool emission, no horizon at all.
- AgentBench (cited as the lab's frame for "general tool harness") averages
  <10 effective steps per episode (Liu et al., ICLR 2024).

For "deployable" the lab needs evidence above ~30 turns with persistent
working memory across them. This doc frames that suite.

## Existing long-horizon benchmarks worth reading

The relevant external prior art, with what each contributes and where it
falls short for the lab's frame:

| Benchmark | Shape | What it tests well | Why it's not enough for us |
|---|---|---|---|
| **SWE-bench Verified** ([github.com/swe-bench](https://github.com/SWE-bench/SWE-bench), [Verified writeup](https://openai.com/index/introducing-swe-bench-verified/)) | Patch a real OSS repo to pass hidden tests | Multi-file edits, real codebases, execution-graded | Single-shot patch submission — no interactive replanning; not local-runnable at meaningful volume |
| **GAIA** ([arXiv:2311.12983](https://arxiv.org/abs/2311.12983)) | 466 multi-tool knowledge-work questions, L1–L3 | Tool chaining under uncertainty, verifiable answers | Single-shot answer string; no state across questions; web-drift fragile |
| **WebArena** ([arXiv:2307.13854](https://arxiv.org/abs/2307.13854)) / **VisualWebArena** | Long browser sessions across self-hosted sites | True multi-turn navigation, execution-verified | Browser-only; heavy infra; not aligned with our codepath workflows |
| **MLE-Bench** ([arXiv:2410.07095](https://arxiv.org/abs/2410.07095)) | 75 Kaggle competitions, agent runs ML workflows | Long-horizon ML research loop; scoring on real metrics | Expensive (hours per cell), hardware-hungry, not our v0.1 starting shape |
| **AgentBench** ([arXiv:2308.03688](https://arxiv.org/abs/2308.03688)) | 8 environments (OS, DB, KG, games, web) | Breadth across modalities | Episodes still short (<10 effective steps); largely toy environments |
| **TheAgentCompany** ([arXiv:2412.14161](https://arxiv.org/abs/2412.14161)) | Simulated enterprise stack, multi-app, multi-hour | Closest published proxy for "deployable agent at work" | Heavy Docker stack; simulated colleagues don't capture the messy parts |
| **BrowseComp** ([OpenAI, April 2025](https://openai.com/index/browsecomp/)) | Persistent multi-hop browsing for short-answer facts | Search persistence + reformulation | Retrieval only; no action; saturation curve steep |
| **τ²-bench / Tool Decathlon** ([arXiv:2510.25726](https://arxiv.org/pdf/2510.25726)) | Tool-use breadth, conversational customer-service | Tool selection + parameterization | Conversation-shaped; not codepath-shaped |

The mapping we adopt for the lab's first suite: **lean toward GAIA-style
verifiability (a checkable answer or artifact), SWE-bench-style realism
(this repo's actual state), and TheAgentCompany-style multi-step shape
(no one-shot patches; the agent must plan and re-plan).** We are
explicitly NOT building a browser-grounded suite first — `pbs-comp-research`
already exercises the search axis with eight turns, and the v1
long-horizon suite's job is to stress *persistence across many turns*,
not browser depth.

## The lab's current cap — and why it isn't long-horizon

`packages/lab-platform/src/lab/platform/agent_runtime.py` exposes
`max_turns` and `max_tool_calls`. The defaults in the runtime are
`max_turns=24` / `max_tool_calls=64`, but **every shipped lab task pins
them lower**: `pbs-comp-research-v0.1` at `max_turns=8` / `tool_budget=10`,
`swe-bench-mini-v0.1` at `12 / 16`. Episodes have therefore stayed at
~10 effective steps.

Two structural gaps make naïvely raising those numbers a non-fix:

1. **No persistent scratchpad.** The runtime's only working memory is the
   raw `messages` list it carries across turns. Anything the agent
   "notices" early gets buried in context, then is at the mercy of the
   model's recency bias. There is no surface the agent can write to and
   reliably read back from.
2. **No cross-task memory.** Each cell starts cold. A multi-task workflow
   (e.g. "use what you learned in task 3 in task 4") is impossible. This
   is the gap the CoALA taxonomy ([arXiv:2309.02427](https://arxiv.org/abs/2309.02427))
   calls **episodic memory**.

Real long-horizon requires ≥30 turns *and* a place to keep state. The
suite stub in [`../exp/_data/pbs-long-horizon-v0.1.yaml`](../exp/_data/pbs-long-horizon-v0.1.yaml)
pins `max_turns: 30` and `tool_budget: 40` precisely so we have headroom
to observe whether models exploit the longer horizon — or whether they
melt down with nowhere to keep state.

## Memory model recommendation

Adopt the CoALA taxonomy as the working frame:

- **Working memory** — the LLM's own context window. Already present.
- **Scratchpad** — *new*: a single `scratchpad: str` field on
  `AgentRuntime`. The agent edits it via two new tools, `scratchpad.read`
  and `scratchpad.append`. Persistent across turns within a single
  episode. This is the smallest possible thing that unblocks long-horizon
  state and follows the lineage from Nye et al.'s "show your work" through
  ReAct's interleaved Thought/Action/Observation
  ([arXiv:2210.03629](https://arxiv.org/abs/2210.03629)).
- **Episodic store (Tier 3)** — *new*: a Valkey-backed key-value store
  keyed by `(agent_id, task_id, key)` with TTL. Two tools, `memory.write`
  and `memory.read`. Lives across episodes; the runtime hydrates relevant
  entries into the prompt on episode start. Modeled on the MemGPT /
  Letta tiering ([arXiv:2310.08560](https://arxiv.org/pdf/2310.08560),
  [letta.com/blog/agent-memory](https://www.letta.com/blog/agent-memory/))
  but trimmed to the minimum we need for v1: no automatic extraction
  (Mem0-style passive memory is out of scope for v1), no graph (A-MEM's
  link evolution is out of scope), no sleeptime agent.
- **Semantic + procedural** — explicitly deferred. The lab can revisit
  after the v1 suite tells us whether the scratchpad + episodic combo
  is enough.

This split lands in ADR-030 (proposed) so the contract is one place; the
slot is reserved in [`../adr/index.md`](../adr/index.md) under this PR.

### Why Valkey, not Postgres, for episodic

- Already running on the box (port 6379, see global CLAUDE.md).
- Sub-millisecond reads beat any agent tool budget.
- TTL is native — the lab's bias is to age memory aggressively until we
  measure whether stale state helps.
- Postgres remains the canonical store for *findings, runs, MLflow
  metrics* — durable analytical state. Episodic memory is operational
  scratch state; the failure modes match Valkey's strengths.

### What this is NOT

- Not RAG. No embeddings, no vector store, no semantic similarity in v1.
  Episodic memory is exact-key retrieval. RAG was surveyed separately in
  `rag-survey-2026-06-17`; the lab's RAG bodies will plug into Tier 3 the
  same way other tools do.
- Not parametric memory. Fine-tuning to bake skills into weights is the
  procedural-memory axis from CoALA; it's covered by EXP-013 and the
  FT-TOOLCALL line.

## Three task archetypes for v1

Each archetype's job is to **demand state across turns** and **demand
re-planning when an intermediate step contradicts the initial plan**.

### Archetype A — codebase forensics

> *"Open a GitHub issue against this repo, find 3 related closed
> issues, summarize a fix design."*

State demands: track issue numbers seen, accumulate links into a draft,
notice contradictions across the closed issues. Re-planning demand: if
issue #N is too narrow, broaden the search; if a closed issue refutes
the design, scrap and restart.

Tools required: `gh.issues.list`, `gh.issues.show`, `repo_map_query`,
`fs_grep`, `scratchpad.append`, `scratchpad.read`.

### Archetype B — bug forensics (stack trace → root cause)

> *"Trace a bug from a stack trace to root cause across N files."*

State demands: maintain a "frames investigated" list, keep candidate
hypotheses with evidence, refine as new files are read. Re-planning:
when a hypothesis fails (file X doesn't actually call function Y), back
up to the prior decision point.

This is the classic SWE-debug shape and has direct prior art in
SWE-bench Verified and in the Princeton SWE-agent loop
([arXiv:2405.15793](https://arxiv.org/abs/2405.15793)). The lab variant
is grading on the *cause statement* + the *fix sketch*, not a passing
patch (patching belongs to `swe-bench-mini`'s downstream).

### Archetype C — finding reproduction

> *"Reproduce a finding's result end-to-end from a pre-reg's slug."*

State demands: parse the pre-reg, locate the matching sweep config,
hydrate the MLflow run, extract the metric, restate the headline. The
hard part is following the chain through 5+ artifacts without losing
the goal.

This is uniquely lab-shaped: it exercises *our own pre-reg → sweep →
MLflow → finding pipeline* (the discipline from ADR-004 and ADR-021).
Failures here directly inform the lab's own usability work.

## Where this is heading

The v1 suite (`pbs-long-horizon-v0.1`) is **exploratory** under ADR-004.
EXP-LONG-HORIZON-01 pre-registers it as a dispatch-gated 4-task / single-
seed first batch. The kill criterion is 0/4 in the first batch — if no
model can even attempt these tasks at 30 turns, we go back to the
scratchpad contract before adding more tasks.

If the first batch shows life (≥1/4), the next steps in order are:

1. Land ADR-030 (the episodic contract) and wire `scratchpad.*` +
   `memory.*` into `lab.platform.agent_runtime`.
2. Re-dispatch at N=8 seeds (ADR-004) once the kill criterion is
   cleared.
3. Add archetypes D–F (multi-day workflow, GUI-aware, multi-agent
   coordination) once the harness is proven.
4. Cross-reference with TheAgentCompany — if our local agents pass our
   v1 long-horizon suite at >0.5, dispatch a subset of TheAgentCompany
   tasks for an external anchor (the same way EXP-005 anchored on BFCL
   v3).

## Open questions

- **Should the scratchpad be the message log itself, or a separate
  string?** Separate — the message log is fragile to context-window
  pressure; a named scratchpad survives summarization.
- **Should episodic writes be agent-initiated or runtime-injected?**
  Agent-initiated in v1 (consistent with the Letta/MemGPT lineage).
  Mem0-style passive extraction is a v2 question.
- **Eviction policy on the Valkey store?** TTL only in v1; LRU/score-
  based eviction belongs to ADR-030 §consequences.
- **Cross-task memory leakage between cells?** Keyed by `(agent_id,
  task_id)` so a fresh task can't read prior task's memory by default;
  cross-task reads must be explicit. This guards the eval signal.
