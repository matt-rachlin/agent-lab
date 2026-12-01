---
doc_id: adr-index
title: Architecture Decision Records
zone: lab
kind: adr
status: active
owner: m
created: '2026-05-25'
last_updated: '2026-07-10'
last_verified: '2026-07-10'
tags:
- lab
- adr
depends_on:
- kind: doc
  target: adr-009-scoreboard-objective
- kind: doc
  target: adr-014-composition-multi-agent
- kind: doc
  target: adr-027-guardrail-layer-llama-guard
- kind: doc
  target: adr-029-lean-4-integration
- kind: doc
  target: adr-030-episodic-memory-store
- kind: doc
  target: adr-031-reflexion-harness
- kind: doc
  target: adr-032-rsp-capability-gating
- kind: doc
  target: adr-033-typed-message-bus
- kind: doc
  target: adr-034-prompt-registry-version-pin
- kind: doc
  target: exp-043-dspy-mipro-verifier-v4
---
# Architecture Decision Records

Michael Nygard's template. Each ADR captures one architectural decision
in this lab — what was decided, why, what alternatives were considered,
and what the consequences are. ADRs are append-only: a decision that no
longer holds is `superseded` by a later ADR rather than rewritten.

The directory is a flat list of `ADR-NNN-<slug>.md` files plus this
index, the SOP (`../sops/adr-triage.md`), and any short-lived
`_triage-YYYY-MM-DD.md` triage tables. The auto-listing from
`mkdocs-awesome-pages-plugin` renders the ADR files newest-first.

## Current state (snapshot 2026-07-10)

**60 ADR docs**, numbered ADR-001 … ADR-060 with one gap: **ADR-028 was
never authored** (vacated slot — see the tombstone row below; the
mech-interp scope it was reserved for landed as ADR-054). By frontmatter
status: 31 accepted, 15 active (older accepted-and-in-force ADRs),
7 proposed (incl. ADR-059 operator-surface consolidation and ADR-060
record-claim convention extension, both drafted 2026-07-10 and awaiting
operator acceptance), 4 parked, 3 superseded.

ADR body `Status:` lines must agree with frontmatter — `m docs lint
--path <file>` enforces this (2026-07-10).

Counts are a dated snapshot; the generated source of truth is the
README counters block (`scripts/readme-counters.py`, CI-checked).
*Follow-up:* extend `readme-counters.py` to regenerate these index
snapshots the same way, so they can't drift again.

## Reserved / proposed slots

| Slot | Status | Topic | Framing |
|---|---|---|---|
| **ADR-027** | `parked` | guardrail layer — Llama-Guard-3 via LiteLLM | [`ADR-027`](ADR-027-guardrail-layer-llama-guard.md), [safety survey](../research/agentic-ethics-safety-alignment-survey-2026-06-17/index.md) |
| **ADR-028** | `vacated` | mech-interp scope — never authored; superseded by [`ADR-054`](ADR-054-interpretability-track-mechanistic-method.md) (accepted 2026-07-04, took the next chronological number per ADR-053 §5) | [`../runbooks/mech-interp-hooks.md`](../runbooks/mech-interp-hooks.md), `packages/lab-interp/` |
| **ADR-029** | `accepted` | Lean 4 as a proof-verification tool — scope, side_effect classification, deployment posture | [`ADR-029`](ADR-029-lean-4-integration.md), [`../research/lean-4-integration-2026-06-17.md`](../research/lean-4-integration-2026-06-17.md), [`../runbooks/lean-4-integration.md`](../runbooks/lean-4-integration.md) |
| **ADR-030** | `accepted` | episodic memory store — pgvector-backed trajectory memory | [`ADR-030`](ADR-030-episodic-memory-store.md), [`../research/long-horizon-agents-2026-06-17.md`](../research/long-horizon-agents-2026-06-17.md) |
| **ADR-031** | `superseded` | Reflexion harness — composition stage with persistent self-critique | [`ADR-031`](ADR-031-reflexion-harness.md), depends on [[ADR-030]] |
| **ADR-032** | `parked` | RSP-style capability gating — auto-pause on scoreboard threshold cross | [`ADR-032`](ADR-032-rsp-capability-gating.md), extends [`ADR-009`](ADR-009-scoreboard-objective.md) |
| **ADR-033** | `accepted` | typed message-bus for composition payloads (Pydantic `Message[T]`) | [`ADR-033`](ADR-033-typed-message-bus.md), extends [`ADR-014`](ADR-014-composition-multi-agent.md) |
| **ADR-034** | `accepted` | prompt registry + version pin (Postgres-backed, MLflow `prompt_sha` tag) | [`ADR-034`](ADR-034-prompt-registry-version-pin.md), unblocks EXP-043 DSPy/MIPRO |

## Status lifecycle

| Status | Meaning |
|---|---|
| `proposed` | drafted, awaiting decision — has a kill_date or upcoming triage |
| `accepted` | decision in effect; code/docs may depend on it |
| `parked` | decision is sound but implementation not on critical path; still our intended direction |
| `rejected` | considered and decided against; kept for the historical trail |
| `superseded` | replaced by a later ADR; `superseded_by` frontmatter field points at it |
| `deprecated` | still in the tree for compatibility but not the current pattern |

The cadence that moves ADRs out of `proposed` is documented in
[`../sops/adr-triage.md`](../sops/adr-triage.md): every Friday, the
queue is drained and each lingering ADR is given an explicit
disposition. `draft` is treated as equivalent to `proposed`.

## Conventions

| Field | Shape | Notes |
|---|---|---|
| `doc_id` | `adr-NNN-<slug>` | matches filename |
| `kind` | `adr` | enforced by frontmatter linter |
| `status` | one of the lifecycle values above | required |
| `superseded_by` | `adr-NNN-<slug>` | only on superseded ADRs |
| `kill_date` | YYYY-MM-DD | optional; auto-rejects on this date if still proposed |
| `created` / `last_updated` / `last_verified` | YYYY-MM-DD | re-verify when an ADR's premises shift |

## How to add an ADR

```bash
just adr NNN 'short title'
```

The scaffold copies `_templates/adr.md` to the right filename and pre-
fills frontmatter. Edit the body to fill Context / Decision /
Consequences / Considered alternatives — the Nygard four-section shape.

## Cross-links

- Triage SOP: [`../sops/adr-triage.md`](../sops/adr-triage.md)
- Most recent triage table: [`_triage-2026-06-15.md`](_triage-2026-06-15.md)
- Charter: [`../charter.md`](../charter.md)
- Roadmap: [`../roadmap-2026-07.md`](../roadmap-2026-07.md)
- Operating manual: [`../../CLAUDE.md`](../../CLAUDE.md) §"Current research state"
