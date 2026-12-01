---
doc_id: adr-071-heddle-absorbs-loom
title: 'ADR-071: Heddle absorbs Loom — the unified GUI is the lab''s operator surface'
zone: lab
kind: adr
status: accepted
owner: m
created: '2026-07-14'
last_updated: '2026-07-14'
tags: [lab, adr, heddle, loom, gui, platform, control-plane, consolidation, nygard]
depends_on:
- kind: doc
  target: spec-unified-lab-gui-2026-07-14
- kind: doc
  target: design-heddle-2026-07-14
- kind: doc
  target: adr-062-loom-event-sourced-backbone
- kind: doc
  target: adr-063-loom-callable-agent-contract
- kind: doc
  target: adr-064-loom-control-plane-protocol
- kind: doc
  target: adr-065-loom-pipeline-container-mode
---

# ADR-071: Heddle absorbs Loom — the unified GUI is the lab's operator surface

Status: accepted (2026-07-14). Executes the 2026-07-14 decision recorded in
`spec-unified-lab-gui-2026-07-14` §2.1; engineering design in `design-heddle-2026-07-14`.

## Context

The lab decided to build one unified web GUI ("Heddle") giving complete control,
visibility, and management of all lab work — agents, containers, experiments, steering,
building, research instruments (the spec). Loom, the experimental event-sourced agent
platform at `~/code/experimental/loom` (ADRs 062-065, ~19.8k LOC, 733 tests), already
provides the exact substrate the GUI's interaction surfaces need: the append-only event
log, the CQRS command channel, spawn, policy/signing, pipelines. Keeping Loom as a separate
experimental repo would leave the GUI depending across a repo boundary on unpromoted code,
and would leave two operator surfaces (Loom's five + the GUI) violating the ADR-059
operator-surface cap. The user directed: archive Loom; Heddle replaces it.

## Decision

1. **The Loom substrate moves into the lab repo** as `lab.heddle.runs.*` inside the 14th
   workspace member `packages/lab-heddle` (GUI backend to follow at `lab.heddle.server`;
   frontend at `apps/heddle`). The code passes the full lab gate like any member.
2. **The Loom codename is retired.** DB `loom` → `heddle`; Valkey `loom:events:*` /
   `loom:commands:*` → `heddle:*`; env `LOOM_*` → `HEDDLE_*`; config
   `~/.config/loom` → `~/.config/heddle`; artifacts `~/outputs/loom` → `~/outputs/heddle`;
   image tags `loom-runtime` / `loom-pipeline-*` → `heddle-*`; bundle format
   `loom-bundle/1` → `heddle-bundle/1` (legacy accepted on import). Renames are atomic —
   after absorption every producer/consumer is in-tree.
3. **Surfaces replaced**: the stdlib `loom web` page is dropped (its JSON/SSE API contract
   carries into `lab.heddle.server`); `loom watch`/`dashboard` TUIs survive as `heddle
   watch`/`top` fallbacks until Run-Cockpit parity; the MCP control server re-registers as
   `heddle-control` (seam unbroken); the CLI ships as the `heddle` entry point.
4. **ADRs 062-065 remain accepted** — the architecture survives; each gets a one-paragraph
   home/name amendment pointing here. This ADR is also the ADR-059 consolidation record:
   Heddle is THE operator-surface consolidation target (spec §7 retirement map).
5. **The `lab_bridge` seam is unchanged in substance**: bodies emit through
   `lab.platform.control.set_action_sink` (post-audit-commit), now as an in-tree consumer.
   The audit chain and the event log continue to agree by construction.
6. **Archive**: `~/code/experimental/loom` → `~/code/_archive/loom-2026-07-14/` with a
   tombstone README, after gates green + MCP re-registration + a live steer smoke.

## Consequences

- One repo, one gate, one operator surface direction; the GUI backend imports the
  substrate's projections/diff/audit/fork directly instead of re-implementing readers.
- Run history is preserved (DB rename, replay unchanged); exported legacy bundles remain
  importable.
- Loom's mypy `--strict` discipline is carried by the lab gate (mypy strict globally +
  pyright standard); 749 ported tests keep the substrate pinned.
- Anything that referenced `loom` by name (MCP registration, systemd/user launch
  invocations, memory notes, the `uv run loom web` habit) must repoint; the tombstone and
  the amendments are the forwarding pointers.
- The orchestrator remains unbuilt and EXP-072-gated; absorption changes its home
  (`lab.heddle.runs`), not its gate.
