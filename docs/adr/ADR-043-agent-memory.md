---
doc_id: adr-043-agent-memory
title: 'ADR-043: Agent memory primitive — event stream + todo recitation + episodic store'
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
- memory
- agent-runtime
- scratchpad
- manus
- reflexion
- bodies
- nygard
depends_on:
- kind: doc
  target: adr-014-composition-multi-agent
- kind: doc
  target: adr-030-episodic-memory-store
- kind: doc
  target: adr-031-reflexion-harness
- kind: doc
  target: adr-039-agent-containerization-invariant
- kind: doc
  target: adr-042-verifier-grounded-emission
- kind: code
  target: packages/lab-platform/src/lab/platform/memory_store.py
- kind: code
  target: packages/lab-bodies/src/lab/bodies/research_assistant/body.py
- kind: doc
  target: exp-038-budget-matched-mas-gauntlet
- kind: doc
  target: exp-053-research-assistant-mvp
---

# ADR-043: Agent memory primitive

Date: 2026-06-20
Status: accepted (2026-07-08) — de facto: lab.platform.agent_memory.AgentMemory landed. The recitation cadence is now **mechanically enforced** via `assemble_turn_context()` and the memory→`ContextPack` adapter (`to_context_pack()`) lands the provenance-preserving conversion (CF-08, 2026-07-16, certified against a real Valkey server). **Body adoption of the enforcing turn API and the EXP-053 memory re-run remain follow-ups, not blockers** — no shipped body yet routes its model turns through `assemble_turn_context()`; the primitive is available and certified, the wiring is the follow-up.
Deciders: Matt Rachlin

## Context

`research_assistant` (ADR-042, EXP-053) is the lab's first production-shaped
body, but it is currently **stateless per call**. Each invocation:

1. Receives a question.
2. Retrieves, drafts, claim-grades, emits.
3. Returns. All in-call state is GC'd.

Two near-term tracks require multi-turn state that survives across model
calls within a single agent session:

- **O3 Reflexion harness** (ADR-031): after a failure, the agent must
  inspect *what it tried*, append a self-critique, and retry. Without a
  scratchpad of attempts the reflection step is reading its own context
  window — which on a 32k or 128k context degrades quickly past ~10
  turns ("lost in the middle", `rag-context-survey-2026-06-20-06`).
- **Long-horizon bodies** (`research_pipeline`, `voyager_skills`,
  `plan_with_memory`, `chain_of_agents`): each runs >10 LLM calls per
  task, and today either re-stuffs the full history every turn (token
  burn) or drops history entirely (capability collapse).

The lab already has two memory primitives but **neither fits**:

- `lab.platform.memory_store` (ADR-030): pgvector episodic store, but it
  is *cross-session* — designed for "agent A wrote a reflection last
  week, agent B retrieves it today". It has no notion of a *current
  session's* event log or active todo list, and the pgvector write is
  ~50ms which is too expensive for per-turn appends.
- Hydra config / Pydantic state passed through `agent_runtime`: ephemeral,
  not durable across container restarts, not queryable.

Production agents (Manus, Devin, Claude Code) converged on a three-layer
pattern documented in
[`rag-context-survey-2026-06-20-11-scratchpad-memory`](../research/rag-context-survey-2026-06-20/11-scratchpad-memory.md):

1. **Event stream** as primary memory: typed `("user_msg", payload)`,
   `("tool_call", payload)`, `("tool_result", payload)`,
   `("reflection", payload)` events, ordered chronologically. Each turn
   sees a windowed slice.
2. **todo.md recitation**: the agent's active goals get re-appended into
   context every N turns to fight lost-in-the-middle. Manus reports
   ~50-turn coherence on real workflows from this single trick.
3. **Externalize then drop**: URLs and file paths kept in context;
   fetched content kept *out* of context, re-fetched on demand via tool
   call.

We need a primitive in `lab.platform` that gives every body the same
three layers, with the right durability story per layer.

## Decision

Introduce `lab.platform.agent_memory.AgentMemory` — a single dataclass
exposing the three Manus/Devin layers, backed by three different storage
tiers chosen to match each layer's read/write profile.

### Three storage layers

| Layer | Lifetime | Backing store | Read/write profile |
|---|---|---|---|
| **Working (event stream)** | In-memory only, per agent process | Python `list[Event]` | Append-only, hot reads on every turn |
| **Session-scoped (todos + transient state)** | Until session ends or TTL expires (default 24h) | Redis at `agent_mem:{body}:{session_id}` | Read-modify-write per turn; survives crash/restart within the session window |
| **Persistent (episode summary on session close)** | Indefinite | Filesystem at `~/db/agent-memory/<body>/<session_id>/{events.jsonl, todos.json, summary.md}` | Written once at session close (or on explicit `.save_persistent()`); read back on session resume or by sibling bodies |

The split avoids three independent failure modes:

- A pure in-memory event stream loses state on container restart — bad
  for any task >5 min.
- A pure Redis-backed event stream costs a round-trip per append — bad
  for high-frequency tool-call agents.
- A pure pgvector store can't represent "the active todo list" without a
  bolt-on query — and bolt-ons drift.

By tiering, the working layer is zero-latency, the session layer is
crash-safe, and the persistent layer is queryable and joins cleanly to
ADR-030's cross-session `memory_store`.

### Recitation cadence rule

The model in context loses focus on items >~50% deep in the window
(NoLiMa, `rag-context-survey-2026-06-20-06`). Manus's mitigation is to
re-recite the active `todo.md` block at the **end** of context every turn.

**Cadence rule for the lab**: `render_context()` always includes the
active todos when called, and a recitation happens at least once every
`N_RECITE = 5` turns (configurable). This is **enforced mechanically, not
by convention**: a caller routes each model turn through
`AgentMemory.assemble_turn_context()`, which advances an internal turn
counter and returns the recitation block on any turn where one is due —
so the 5-turn floor cannot be exceeded by construction. Any manual
`render_context()` call also resets the counter (it *is* a recitation).
`recitation_due()` exposes whether the next enforced turn owes one. For
agents that emit more than one model call per turn (e.g. the claim-grade
loop in `research_assistant`), "turn" is defined as a model call, not a
user message. The 5-turn floor is the cheapest published number that buys
back lost-in-middle resilience without doubling token cost.

Enforcement status (CF-08): the enforcing turn API and the
provenance-preserving `to_context_pack()` conversion (into the canonical
`lab.platform.context_pack.ContextPack`) exist and are certified. What is
**still a follow-up** is body adoption — until a shipped body funnels its
model turns through `assemble_turn_context()`, the cadence is *enforceable*
per session but not yet *enforced fleet-wide*. This ADR no longer claims a
bare "callers MUST" with no mechanism; the mechanism is the API above.

`render_context(budget_tokens)` enforces a hard budget:

1. Always include the active todos (drop completed ones).
2. Always include the most recent event (the one the agent is reacting to).
3. Fill the rest of the budget with reverse-chronological events from the
   working stream until the budget is exhausted.
4. If even the todos + most recent event blow the budget, drop the oldest
   completed todos first, then refuse with an explicit error (don't silently
   truncate the goal list — that is the failure mode `plan_with_memory`
   already hit in EXP-038).

### Persistence contract

- `save_persistent()` writes three files under
  `~/db/agent-memory/<body>/<session_id>/`:
  - `events.jsonl` — the full event stream, one JSON object per line.
  - `todos.json` — final todo state (status per item).
  - `summary.md` — Markdown digest of the session (optional; populated
    by the caller if it wants the persistent layer to be human-readable).
- `load_persistent(body, session_id)` rehydrates the AgentMemory from
  those files. Missing files = empty session (don't error).
- The filesystem layer is **not** the cross-session episodic store
  (ADR-030 — pgvector). When a session closes and the agent decides
  "this trajectory is worth remembering past today", it explicitly calls
  `lab.platform.memory_store.remember(...)` with a summary of the
  session — promoting from the per-session filesystem tier to the
  cross-session pgvector tier. The two stores are deliberately distinct;
  ADR-030 holds *queryable lessons*, ADR-043 holds *raw working state*.

### Soft-degradation

Same discipline as `memory_store.py` and `gpu_lease.py`: if Redis is
unreachable, the session-scoped layer degrades to in-memory dicts with a
WARNING log; the working layer always works. If the filesystem path
isn't writable (sandbox), `save_persistent()` raises a typed error
rather than silently dropping state — the caller decides whether to
proceed.

## Status

Proposed. Promotes to `accepted` when:

1. `lab.platform.agent_memory` module lands with unit tests covering
   all three storage layers + the render_context budget enforcement.
2. `research_assistant` body adopts it (one EXP demonstrating Reflexion
   loop using AgentMemory.events + AgentMemory.todos).
3. EXP-053 re-runs with memory enabled and shows no regression on the
   verifier-grounded accuracy gate (CI overlap with baseline).

## Consequences

**Positive**:
- Bodies that need multi-turn state stop reinventing scratchpads. The
  primitive is one import.
- Reflexion (ADR-031) becomes a one-line addition to the body loop:
  read events, summarize failure, append reflection.
- Cross-session episodic memory (ADR-030) is reachable via an explicit
  promotion step rather than a tacit "write everything" rule that
  drowns the pgvector index in noise.

**Negative**:
- One more module to maintain. Mitigated by keeping the surface tiny
  (one dataclass + 6 methods).
- Filesystem persistence writes are sync; for very high-frequency event
  streams (>10 events/sec) this could block the body loop. Mitigation:
  the `save_persistent()` call is explicit, not auto — the body
  controls when to flush. If a body wants async flushing it can wrap
  the call in `asyncio.to_thread`.
- The split between AgentMemory (ADR-043) and memory_store (ADR-030) is
  intentional but easy to misuse. The promotion step needs to be
  documented in every body that uses both — see
  `research_assistant/body.py` for the canonical pattern.

**Neutral**:
- Per-body session_id discipline. We use a stable UUID per agent
  session, generated at body entry and threaded through. This is the
  same key ADR-014's composition tracer uses.

## Alternatives considered

**Embed memory state in the LLM context window only.**
What every body does today. Breaks past ~10 turns. Rejected.

**Use `memory_store` (ADR-030) for everything.**
The pgvector write cost (~50ms) is acceptable per-session but not per
event. Forces the body to batch events, which means losing the
fine-grained event-stream pattern that makes Reflexion clean.

**Use Redis for everything (no filesystem persistence).**
Redis TTLs mean a session paused overnight loses state. The filesystem
layer is the cheap "agent went to sleep, came back, picked up where it
left off" story.

**Use SQLite per session.**
Considered. SQLite is a fine choice but adds a query layer we don't
need — events are append-only, todos are flat key-value. Filesystem +
JSONL is simpler, grep-able, and the failure modes are well-understood.

**Wait for LangGraph / LangChain's built-in memory abstractions.**
The lab is local-first and avoids LangChain (ADR-022, no transitive
deps). LangGraph's memory is also session-scoped only, no
cross-session promotion story — it would re-create the
ADR-030/ADR-043 split with different names.

## References

- [Scratchpad + memory architectures (Manus, Devin) — research note](../research/rag-context-survey-2026-06-20/11-scratchpad-memory.md)
- [From Mind to Machine: The Rise of Manus AI (arXiv 2505.02024)](https://arxiv.org/abs/2505.02024)
- [Reflexion: Language Agents with Verbal Reinforcement (Shinn et al., 2023)](https://arxiv.org/abs/2303.11366)
- [Lost in the Middle: How Language Models Use Long Contexts (Liu et al., 2023)](https://arxiv.org/abs/2307.03172)
- [[ADR-030: Episodic memory store]](ADR-030-episodic-memory-store.md)
- [[ADR-031: Reflexion harness]](ADR-031-reflexion-harness.md)
