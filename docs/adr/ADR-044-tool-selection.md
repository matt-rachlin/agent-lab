---
doc_id: adr-044-tool-selection
title: 'ADR-044: tool selection — per-task-class active subset of the 19-tool registry, with optional ACON-style trajectory compression'
zone: lab
kind: adr
status: accepted
owner: m
created: '2026-06-20'
last_updated: '2026-07-08'
last_verified: '2026-06-20'
tags:
- lab
- adr
- tool-selection
- context-compression
- agents
- bodies
- adr-013
- adr-039
- nygard
depends_on:
- kind: doc
  target: adr-004-reliability-discipline
- kind: doc
  target: adr-013-action-authorization
- kind: doc
  target: adr-035-open-source-cloud-driven-agents
- kind: doc
  target: adr-039-agent-containerization-invariant
- kind: doc
  target: adr-042-verifier-grounded-emission
- kind: code
  target: packages/lab-agent/src/lab/agent/tools/__init__.py
- kind: code
  target: packages/lab-agent/src/lab/agent/tool_selection.py
- kind: doc
  target: exp-054-tool-selection-quality
---

# ADR-044: tool selection — per-task-class active subset of the 19-tool registry

Date: 2026-06-20
Status: accepted (2026-07-08) — de facto: lab.agent.tool_selection (TaskClass, TOOL_SUBSETS, ToolSelector, compress_trajectory) landed and consumed by research_assistant. EXP-054 is the measurement, not a gate.
Deciders: Matt Rachlin

## Context

The lab's MCP tool registry at `packages/lab-agent/src/lab/agent/tools/__init__.py`
(`TOOL_SERVERS`) currently exposes **19 distinct tools** — `fs_read`,
`fs_write`, `fs_grep`, `shell_exec`, `http_fetch`, `python_eval`,
`kb_query`, `web_search`, `arxiv_search`, `github_search`, `fetch_url`,
`quote`, `link_check`, `z3_solve`, `sympy_eval`, `prolog_query`,
`lean_check`, `hypothesis_check`, `pddl_solve`, plus the
agent-as-tool wrapper `stats_consult`. Every body under `lab.bodies.*`
that imports `lab.agent.tools.*` today ships the full schema set into
the model context on every turn.

This sits squarely in the bloat regime documented in
`docs/research/rag-context-survey-2026-06-20/10-tool-description-compression.md`
(survey doc 10):

- **Context cost** — at ~150-250 tokens per tool schema, 19 tools is
  ~3-5 k tokens of every turn before the task even starts. On a
  10-turn agent loop at L1 this is ~30-50 k tokens of duplicated tool
  schemas; on L2 with prompt caching it is cheap but still consumes
  attention budget. On L1 without prompt caching it is a measurable
  fraction of the 32 k context window.
- **Selection error** — published 2025 evidence (NAACL 2025 "Enhancing
  LLM-based Agents with Concise Tool Instruction", MemTool arXiv
  2507.21428, BFCL v3's long-context-tool-list subtask) shows
  selection accuracy degrades non-monotonically with tool count past
  ~10. The Anthropic research-system retrospective (survey doc 9)
  reported a **40% task-completion-time improvement** from rewriting
  tool descriptions for clarity alone — a signal that today's
  per-turn surface is leaving capability on the table.
- **No today-mitigation** — bodies hand-curate `tool_specs` lists per
  task in ad-hoc code (e.g., `theorem_prover` passes only
  `["lean_check", "fs_read", "fs_write"]`). The convention is
  unwritten, inconsistent across bodies, and not enforced. New
  bodies default to "import everything" because that path is the
  least-surprise option in the registry's current shape.

The container-spec layer (ADR-039) is orthogonal: the container spec
at `conf/agents/<spec>.yaml` MUST list the full runtime tool set even
if the LLM-facing prompt sees a compressed subset. Tool selection is
strictly a prompt-shaping concern; runtime authority is unchanged.

The survey identifies two strategies that compose:

1. **Active selection** — pick a per-task subset of the registry
   before the prompt is rendered. Static (rule-based, per task
   class) is simpler than dynamic (per-turn embedding retrieval) and
   sufficient at our 19-tool scale per MemTool's own observations
   (dynamic retrieval pays off past ~50 tools).
2. **Trajectory compression** — once an agent loop is running,
   compress the running tool-call history into a single exemplar
   instead of replaying every prior `(call, observation)` pair.
   ACON (arXiv 2510.00615) reports 2-4× trajectory-context
   reduction at preserved task accuracy.

The decision below picks the simplest combination that addresses
today's pain (static per-task-class selection) and leaves the
trajectory-compression layer wired as an optional second stage so
EXP-054 can measure it without further design churn.

## Decision

Establish a **two-stage tool surfacing protocol**: every body
declares a `task_class`; the lab-agent harness consults a
`ToolSelector` to render only the relevant subset of the 19-tool
registry into the prompt; an optional `compress_trajectory` step
collapses prior tool-call traces into a single compressed exemplar
when the running trajectory exceeds a configured turn count.

### Stage 1 — TaskClass + TOOL_SUBSETS (mandatory)

Every body that imports `lab.agent.tools.*` MUST declare a
`task_class` attribute. The locked enumeration at this commit:

| TaskClass    | Intended bodies                                              |
|--------------|--------------------------------------------------------------|
| `math`       | `verifier_battery`, `theorem_prover`, future SymPy / Z3 / Lean-shaped bodies |
| `code`       | `code_verifier`, `dspy_compile_target` for code tasks, future code-emission bodies |
| `research`   | `research_assistant`, `paper_review` bodies, RAG-driven Q&A |
| `web`        | future browse / fetch-and-summarize bodies                   |
| `multimodal` | future image / audio / video bodies (no tools land in this subset until the underlying tool primitives ship — placeholder for ADR-NNN) |
| `general`    | fallback for bodies that don't fit one class and need broad surface |

The locked subsets at this commit (subject to amendment as the tool
registry grows; an amendment to this ADR is required, not a quiet
edit to `tool_selection.py`):

- `math` → `sympy_eval`, `z3_solve`, `lean_check`, `prolog_query`,
  `python_eval`, `hypothesis_check`, `pddl_solve`, `stats_consult`.
  Rationale: every verifier + the symbolic / planning / property
  primitives; `python_eval` for numeric checks; no filesystem or
  network. Side-effect band per ADR-013: read / external_read.
- `code` → `python_eval`, `hypothesis_check`, `fs_read`, `fs_write`,
  `fs_grep`, `shell_exec`, `sympy_eval`, `z3_solve`. Rationale:
  code-emission bodies need the file surface and a shell to run
  tests; verifier primitives stay available for inline correctness
  checks. Side-effect band: write / exec.
- `research` → `kb_query`, `web_search`, `arxiv_search`,
  `github_search`, `fetch_url`, `quote`, `link_check`, `fs_read`.
  Rationale: lab-self + external retrieval, citation / quote
  primitives, read-only filesystem. Side-effect band: read /
  external_read.
- `web` → `web_search`, `fetch_url`, `http_fetch`, `link_check`,
  `quote`. Rationale: browse-shaped subset; no filesystem, no
  symbolic verifiers (would only confuse selection). Side-effect
  band: external_read.
- `multimodal` → (empty at this commit; placeholder for image / audio
  / video tool primitives that land via a follow-on ADR). A body
  declaring `multimodal` today gets the `general` subset as a
  no-op fallback — explicitly logged, not silently widened.
- `general` → all 19 registered tools. Rationale: backstop for the
  body author who genuinely cannot scope a class; the selector
  records a `tool_selection.fallback_general` metric so we can
  measure how often the backstop is used (target: <10% of body
  invocations after Phase 1 fleet shipped).

Each subset is required to contain **at least 3 tools** (unit test
enforced). A subset of size 1-2 is a sign the task class is
ill-defined — better to drop the class than ship a degenerate
subset.

### Budget enforcement

`ToolSelector.select(task_class, budget_tokens)` returns the subset
truncated to fit `budget_tokens` of rendered schemas (the harness
caller passes the realistic prompt budget for the active model). The
truncation ordering is the `TOOL_SUBSETS` list order, which is
authored as **most-task-load-bearing first**. The first three tools
in every subset are the "core" tools that must always render — if
the budget is too small to fit the first three, `select` raises
`ToolBudgetExceededError` rather than silently drop a core tool.

### Stage 2 — ACON-style trajectory compression (optional)

`compress_trajectory(events: list[ToolCallEvent]) -> str` collapses a
running tool-call history into a single compressed exemplar string.
The signature is locked here; the implementation is stubbed in this
commit and a follow-on EXP-054 H2 measurement determines whether to
swap in the full ACON-style learned compressor or accept the stub's
template summarizer as Good Enough.

The stub at this commit produces a deterministic template summary:

```
[trajectory: {n_events} events; tools used: {tool_name_counts};
 last error: {last_error or "none"};
 cumulative outputs: {n_chars_total} chars (full bodies dropped)]
```

— this matches the Manus pattern (survey doc 11) of dropping tool
outputs while keeping paths / call counts / errors. Bodies opt in to
trajectory compression by calling `compress_trajectory` from their
loop scaffolding; the default is no compression (today's behaviour).

`compress_trajectory` is **not invoked automatically** by the harness
at this commit. Bodies that want compression call it explicitly.
Auto-invocation will land via a follow-on ADR once EXP-054 H2 has
measured pass^k preservation under the stub vs the no-op baseline.

### Container-spec invariance (ADR-039 carve-out)

The container spec at `conf/agents/<spec>.yaml` MUST continue to
list every tool the body could possibly call — `ToolSelector` is a
prompt-shaping layer, NOT a runtime authority gate. A body that
selects only `["sympy_eval", "z3_solve"]` for the LLM prompt may
still be configured with the full 8-tool `math` subset at the
container level. The ADR-013 side-effect band of the container is
the UNION of every tool listed in the container spec, never the
prompt-rendered subset.

The dispatch lint (`scripts/lint_labjobs_usage.py` per ADR-039)
checks the container spec, not the LLM-facing tool list. This ADR
adds no new dispatch-gate requirement — bodies that don't declare a
`task_class` get the `general` (full) subset as a no-op fallback,
emit a warning, and continue.

## Consequences

- **Easier**: bodies that declare `task_class = "research"` (e.g.,
  `research_assistant` per EXP-053) ship 8 tools instead of 19 into
  the prompt. Conservative estimate: ~1.2 k tokens / turn saved on
  L1; ~60% reduction in tool-schema surface.
- **Easier**: future body authors get a 6-class menu with a "general"
  backstop instead of inventing a per-body curation pattern. The
  ADR + the `TOOL_SUBSETS` dict is the canonical reference.
- **Easier**: ADR-042 verifier-grounded emission gets a natural home
  for the math/code/research-class verifier subsets. The
  `research_assistant` body's tool list (kb_query, web_search,
  arxiv_search, github_search, fetch_url, quote, link_check,
  fs_read) drops directly out of `research`; the
  `verifier_battery` body's tool list drops out of `math`.
- **Easier**: prompt-cache hit rate goes up on cloud tiers (L2, L3)
  because the same per-class subset renders identically across
  consecutive turns. The variable surface is just the task text + a
  smaller tool list.
- **Harder**: the body author MUST pick a `task_class` at body
  definition time. This is a small new authoring burden; the
  `general` fallback keeps the migration cost low (existing bodies
  default to `general` until they opt into a narrower class).
- **Harder**: amending a `TOOL_SUBSETS` entry now requires an ADR
  amendment, not a quiet edit. This is intentional — the subsets
  are a calibration target for EXP-054 and silently widening them
  invalidates the measurement.
- **Risk**: a `task_class` may be miscategorized (e.g., a body that
  needs `kb_query` AND `shell_exec` doesn't fit cleanly in
  `research` or `code`). Mitigation: the `general` fallback exists;
  the body author declares `general` and accepts the full surface.
  Followup: if >10% of bodies end up on `general`, the subset table
  needs more classes (likely `code_research_hybrid`) — a metric
  reviewed at each ADR-035 quarterly recalibration.
- **Risk**: trajectory compression (`compress_trajectory`) can drop
  load-bearing detail (an error message the next turn needed to
  recover). Mitigation: the stub keeps the `last_error` string
  verbatim; the full ACON-style swap-in is gated on EXP-054 H2
  showing ≥95% pass^k preservation. If H2 fails, the stub stays
  and auto-invocation never lands.
- **Risk**: ADR-013 side-effect-band reasoning may become subtler if
  callers conflate the prompt-rendered subset with the
  container-listed subset. Mitigation: this ADR is explicit that
  the container spec is the authority, not the prompt; the
  dispatch lint checks the container spec.

## Considered alternatives

- **Status quo (every body ships all 19)** — rejected. Reproduces
  the bloat-regime selection error documented in survey doc 10 and
  leaves the 40%-class context savings unclaimed.
- **Dynamic per-turn retrieval (MemTool style) instead of static
  subsets** — rejected for v1. Adds an embedding-lookup step on
  every turn (small, but new failure mode: the right tool isn't in
  the top-K). Static subsets fit 19 tools cleanly; revisit when
  the registry crosses ~50 tools or EXP-054 reveals selection error
  the subset approach can't address.
- **Per-body custom tool list (today's ad-hoc convention,
  formalized)** — rejected. Pushes the curation burden onto every
  body author, gives no cross-body calibration target, and makes
  EXP-054 impossible to design (no shared cohort).
- **Concise-description rewrite of all 19 tool docstrings without
  selection** — partial alternative; this ADR does NOT block that
  work. The NAACL 2025 evidence shows ~50% token savings from
  description rewriting alone; that is complementary to selection
  and addressed by a follow-on grooming task (not blocked on an
  ADR — docstring edits are routine).
- **Skip the ADR; let each body figure it out** — rejected.
  Reproduces the failure mode where new bodies default to
  "import everything" because no convention says otherwise. The
  ADR is the convention.

## Cross-reference

- ADR-004 — reliability discipline (EXP-054 follows the N≥8 +
  bootstrap CI envelope).
- ADR-013 — tool-side-effects ladder (the container spec is the
  authority; this ADR is prompt-shaping only).
- ADR-035 — open-source cloud-driven agents (L1/L2 tier definitions
  used by EXP-054).
- ADR-039 — agent-containerization invariant (carve-out:
  prompt-rendered subset does NOT change the container spec).
- ADR-042 — verifier-grounded emission (the `math` subset is the
  verifier-tool subset by construction; consumed by ADR-042's body
  contract).
- `docs/research/rag-context-survey-2026-06-20/10-tool-description-compression.md`
  — the survey doc that motivates this ADR.
- `packages/lab-agent/src/lab/agent/tool_selection.py` — the locked
  implementation of `TaskClass`, `TOOL_SUBSETS`, `ToolSelector`,
  and `compress_trajectory` stub.
- EXP-054 — the pre-reg that operationalizes this ADR's H1
  (subset-vs-full pass^k lift) and H2 (trajectory-compression
  preservation).
- NAACL 2025 "Enhancing LLM-based Agents with Concise Tool
  Instruction" (https://aclanthology.org/2025.naacl-long.44/).
- MemTool: Short-Term Memory Management for Dynamic Tool Calling
  (arXiv 2507.21428).
- ACON: Optimizing Context Compression for Long-Horizon LLM Agents
  (arXiv 2510.00615).
- BFCL v3 — long-context-tool-list subtask.
