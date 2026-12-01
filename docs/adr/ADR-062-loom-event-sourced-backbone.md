---
doc_id: adr-062-loom-event-sourced-backbone
title: 'ADR-062: Loom event-sourced backbone — append-only log as single source of truth'
zone: lab
kind: adr
status: accepted
owner: m
created: '2026-07-10'
last_updated: '2026-07-14'
tags: [lab, adr, loom, platform, event-sourcing, nygard]
depends_on:
- kind: doc
  target: loom-platform-design
- kind: doc
  target: platform-context-package-2026-07-10
- kind: doc
  target: adr-057-council-event-bus
---

# ADR-062: Loom event-sourced backbone

Status: accepted. Ratified 2026-07-14 — Loom Slice 0 built 2026-07-10 (95 tests green).

## Context

Loom (charter § Direction amendment 2026-07-10) needs one substrate that four
actors — the orchestrator, worker agents, the human TUI, and the Claude Code
control socket — can all read and (in a controlled way) write, giving **total
observability, deterministic replay, and external steering** without tight
coupling. A 5-strand research fanout (2026-07-10) found the convergent answer
across OpenHands V1, ActiveGraph, and AG-UI: an event-sourced runtime.

## Decision

**An agent run is an append-only event log that is the single source of truth;
all live state is a deterministic projection of that log; the runtime emits
events and everyone else subscribes.**

1. **Event schema.** `Event { id (ULID), run_id, seq (gap-free per run), type,
   source (orchestrator|worker:<id>|human|controller), caused_by (lineage),
   timestamp, payload (pydantic) }`. Immutable. ~8 core types to start:
   `RunStarted/Finished/Paused/Resumed/Errored`, `MessageEmitted`, the
   `ActionProposed→ActionExecuted→ObservationReceived` triad,
   `LLMRequested/Responded` + `ToolRequested/Responded` **content-addressed by a
   request-hash field** (so replay serves cached responses — no token re-spend),
   `ConfirmationRequested/Resolved`.
2. **Facts vs commands (CQRS).** Events are immutable *facts*. Commands are
   *requests* from humans/controllers. **Only the runtime/workers append fact
   events.** A command hits a command handler that validates + applies policy and
   *then* appends the resulting fact event(s) (ADR-064). External actors never
   write the log directly — this keeps the log trustworthy while four parties steer.
3. **Persistence split.** Postgres `events` table `(run_id, seq)` PK, `payload
   jsonb`, append-only = **truth**. Valkey = **live fan-out only** (never
   authoritative — publish only AFTER the Postgres commit; a dropped bus message
   must not lose a committed event). Filesystem = blobs + the content-addressed
   replay cache. This inherits ADR-057's "Valkey live-view, Postgres durable" rule.
4. **Projection + replay.** `replay(run_id) → list[Event]` and `project(run_id) →
   RunState` rebuild state deterministically from the log. Strict replay (live vs
   recorded, event-by-event) is a reproducibility proof; permissive replay serves
   the cache for cheap forking/"what-if".

## Consequences

- Total observability and deterministic replay come for free — the TUI renders the
  log; nothing happens off-log.
- Cheap forking (branch at any event, replay the shared prefix from cache) — a
  genuinely new capability for the lab.
- The seq-gap-free guarantee requires a per-run advisory lock / `FOR UPDATE` on
  append (a small serialization cost, acceptable at single-box scale).
- Storage grows with run length; Slice 6 adds snapshot+compaction (ActiveGraph
  leaves this unsolved — we schedule it, not skip it).
- Every downstream Loom component (registry, TUI, control socket, orchestrator)
  is defined as a producer or consumer of this log — the backbone must land first
  (Slice 0), before any agent.

## Amendment 2026-07-14 — home + name (ADR-071)

Loom was absorbed into the lab repo: the substrate now lives at `lab.heddle.runs.*`
(`packages/lab-heddle`), the codename is retired (DB/channels/env/config renamed
`loom→heddle`), and the operator surfaces are Heddle's (spec-unified-lab-gui-2026-07-14).
This ADR's architecture is unchanged and remains accepted; see ADR-071 for the absorption
decision and rename map.
