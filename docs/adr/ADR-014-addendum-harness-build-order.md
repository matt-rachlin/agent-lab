---
doc_id: adr-014-addendum-harness-build-order
title: 'ADR-014 addendum: composition harness — empirical build order'
zone: lab
kind: adr
status: active
owner: m
created: '2026-06-15'
last_updated: '2026-06-15'
last_verified: '2026-06-15'
tags:
- lab
- adr
- adr-014-addendum
- multi-agent
- composition
- harness
- roadmap
depends_on:
- kind: doc
  target: adr-014-composition-multi-agent
- kind: doc
  target: exp-018-comp-scout-synth-research
- kind: doc
  target: adr-009-scoreboard-objective
- kind: doc
  target: adr-021-pre-reg-vs-scoreboard-verdicts
- kind: doc
  target: adr-023-lab-bodies-vs-lab-systems
- kind: doc
  target: exp-013-r3-hard-n8
- kind: doc
  target: exp-016b-constraint-gate-n16
- kind: doc
  target: exp-016c-constraint-gate-zero-tolerance
---

# ADR-014 addendum: composition harness — empirical build order

Status: accepted (amends ADR-014 with explicit build-order policy)
Date: 2026-06-15

## Context

ADR-014 §5 lists nine harness items compositions need beyond single agents: attribution, edge fidelity, compounding pass^k, hierarchical cost, multiplied safety, determinism, termination, emergent-failure evaluators, process eval. As of 2026-06-15 the primitives (`agent_as_tool`, `pipeline`, `PipelineResult`) ship but the harness items do NOT. Building all nine before any composition has run risks designing for use cases that don't exist — the opposite of the lab's empirical discipline.

## Decision

Build the harness items in **empirical order**: each item is gated on a real experiment surfacing its absence as a problem. The order below is the lab's current best guess at how the gating will play out, with EXP-018 as the first forcing function.

| Build order | Item | Gating signal | Notes |
|---|---|---|---|
| 1 | **Attribution** (counterfactual + per-node trace) | EXP-018 H4 reveals attribution gap (either fails or surfaces a missing capability) | Highest-value: without attribution, a composition score is uninterpretable. ADR-014 §5 explicitly. |
| 2 | **Edge fidelity** (schema gates, error-propagation distinction) | EXP-018 produces ≥10 fidelity-class failures that can't currently be classified | Cheap primitives (schema validation, error-propagation flag); EXP-018 implements a v0 already. |
| 3 | **Compounding pass^k for compositions** | EXP-018 H3 holds or fails; either result motivates the formal harness | If holds: codify; if fails: investigate why the arithmetic breaks. |
| 4 | **Process eval** (grade intermediate stages) | EXP-018 PARTIAL via H1 fail — diagnosing requires per-stage scoring | `PipelineResult.stage_outputs` is the data; the rubric mechanism is the gap. |
| 5 | **Hierarchical cost / latency budgets** | A future composition experiment ships a cost overrun and current "reported, not gated" cost can't catch it | Cost gets promoted to a GATED scoreboard axis. ADR-009 amendment required. |
| 6 | **Composition-aware authorization** | A real safety violation occurs from inter-node side-effect union vs declared | Half-built in `agent_as_tool` (UNION side-effect on Tool wrapper). Full version waits for a real incident. |
| 7 | **Emergent-failure evaluators** | First peer / cyclic topology experiment lands (collusion, sycophancy cascade, debate mode-collapse all require cyclic shapes) | Linear pipelines (EXP-018) don't surface these. |
| 8 | **Termination / loop control** | First cyclic topology experiment lands | Same gating as #7. |
| 9 | **Determinism & replay** | First request to reproduce a known-good composition run for audit/finding-citation | Lower priority until a finding cites a specific composition trace. |

## Consequences

- **Honesty**: the ADR-014 list is no longer "all things we'll build" — it's "all things compositions need, in build order driven by what experiments find." Future readers know what's coming and why.
- **Single-source-of-truth**: each row's gating signal points at a specific experiment. When that experiment runs, the next item is unblocked or the gating reveals an unexpected gap.
- **EXP-018 is THE forcing function for items 1-4**. Its result drives the next 3-4 weeks of harness work.
- **Items 5-9 wait for concrete experiments** that need them. No speculative building.

## Considered alternatives

- **Build all nine harness items first, then run compositions**. Rejected: ADR-014 + composition.py already did the cheap version; further speculative building risks wasting design budget on the wrong abstractions. The lab's pattern (EXP-013, EXP-016b, EXP-016c) is *measure → identify gap → intervene narrowly*; this addendum applies the same pattern to harness work.
- **Build attribution + edge fidelity first, then run compositions**. Tempting but slower. EXP-018 with the cheap primitives already in place will tell us whether attribution-from-`stage_outputs` is good enough or insufficient. If sufficient, we save the build cost; if not, EXP-018 tells us exactly what shape attribution needs.

## Related work

- ADR-014 (parent) — composition decision.
- EXP-018 (the first forcing function).
- ADR-021 — pre-reg-confirmed vs scoreboard-deployable two-verdict framing applies cleanly to compositions; no amendment needed.
- ADR-023 (sibling commit) — lab-bodies vs lab-systems package boundary, gated on EXP-018 result.
