---
doc_id: adr-057-council-event-bus
title: ADR-057 — council event bus — dedicated `council:*` channels, not `labjobs:*`
zone: lab
kind: adr
status: accepted
owner: m
created: '2026-07-07'
last_updated: '2026-07-10'
last_verified: '2026-07-07'
tags: [adr, council, valkey, pubsub, observability]
depends_on:
  - kind: doc
    target: council-spec
  - kind: doc
    target: council-design
---

# ADR-057 — council event bus — dedicated `council:*` channels, not `labjobs:*`

## Status

Accepted (2026-07-07). Resolves `council-spec` OPEN-7.

## Context

The council system (spec `council-spec`, design `council-design`) needs a live
event bus for consult / agent / executor events feeding the council TUI:
`consult.start/.end`, `agent.spawn/.stop` (Claude Code hooks),
`lab.agent.*` (SDK shim), `executor.*` (external-executor adapters).

labjobs already runs a Valkey pub/sub bus (`labjobs:*`, with a legacy
`jobs-status:*` migration window) for job progress. The obvious fork: publish
council events onto the existing labjobs channels, or open a dedicated
namespace. Both ride the same Valkey 8 instance on :6379; durability is out of
scope for either (council's durable store is Postgres, schema `council` in db
`m` — Valkey is live-view only, spec R20).

## Decision

Dedicated **`council:*` channels** (`council:events` firehose,
`council:consult:<id>` detail, TTL'd live-state keys), with a **versioned
council event schema** (`schema_version` field, `lab.council.schema`).

The implementation **replicates labjobs' `_Redis` silent-no-op client
pattern** (`_safe` decorator, disable-on-first-failure, no-op when nothing is
listening) as copied code in `lab.council.bus` — it does **not** import
labjobs' private client, and it does not reuse labjobs' channels or payload
schema.

## Consequences

- Each TUI's subscription stays clean: the labjobs TUI keeps consuming
  job/bar/box progress events; the council TUI (Phase 2) subscribes only to
  `council:*`. No cross-talk, no filtering logic in either consumer.
- The two schemas evolve independently. labjobs' schema is job/bar-centric
  (progress bars); council's is consult/agent/executor-centric with a
  correlation spine (`session_id`/`parent_id`). Coupling them would have made
  every schema change a two-TUI negotiation.
- Accepted duplication: ~50 lines of silent-no-op Redis wrapper exist twice
  (labjobs `_client.py`, council `bus.py`). If a third bus client appears,
  extract the pattern into `lab-core`/`lab-platform` as a shared utility.
- Consults that run under a labjobs `Job` (R14) still publish progress on
  `labjobs:*` — the two buses coexist per event kind, not per process.
- Valkey remains fire-and-forget: a dead subscriber or dead Valkey never
  fails a consult; Postgres writes are unconditional (design §1 invariant).

## Alternatives considered

### Alternative 1: extend `labjobs:*` with council event types

Publish council events as new `kind`s on the existing channels. Rejected:
labjobs' schema and its TUI assume job/bar/box semantics; council events would
be noise to it (or worse, misrendered), and the schemas would be version-locked
together. The labjobs TUI is also mid-migration (`jobs-status:*` → `labjobs:*`)
— adding a third schema family to that window compounds the risk.

### Alternative 2: shared generic envelope bus (`lab:events`) with per-domain payloads

One firehose, every consumer filters. Rejected for now: every subscriber pays
the full fan-in, filtering logic multiplies across TUIs, and nothing today
needs cross-domain ordering. Revisit only if a consumer genuinely needs a
merged stream (the council TUI's orchestration tree does not — it correlates
via the spine, not via channel).

## References

- `council-spec` (`~/docs/specs/2026-07-07-council-spec.md`) — R20–R23, OPEN-7
- `council-design` (`~/docs/specs/2026-07-07-council-design.md`) — §4, §12
- labjobs client pattern: `packages/lab-platform/src/lab/platform/labjobs/_client.py`
- council bus: `packages/lab-council/src/lab/council/bus.py`
