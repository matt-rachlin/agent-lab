---
doc_id: adr-033-typed-message-bus
title: 'ADR-033: Typed message-bus for composition payloads'
zone: lab
kind: adr
status: accepted
owner: m
created: '2026-06-18'
last_updated: '2026-07-08'
last_verified: '2026-06-18'
tags:
- lab
- adr
- composition
- typing
- pydantic
- multi-agent
depends_on:
- kind: doc
  target: adr-014-composition-multi-agent
- kind: doc
  target: adr-022-lab-bodies-package
- kind: doc
  target: adr-023-lab-bodies-vs-lab-systems
- kind: doc
  target: adr-030-episodic-memory-store
- kind: doc
  target: exp-036-prm-vs-outcome-only
references:
- kind: doc
  target: adr-027-guardrail-layer-llama-guard
- kind: doc
  target: adr-031-reflexion-harness
---

# ADR-033: Typed message-bus for composition payloads

Status: accepted (2026-07-08) — de facto: messaging.py (Message envelope + persist_message) + migration 013_message_trace.sql landed; body migration proceeds opt-in as designed.
Date: 2026-06-18
Deciders: Matt Rachlin

## Context

Composition bodies under `packages/lab-platform/src/lab/platform/composition.py`
and `packages/lab-bodies/src/lab/bodies/*` pass ad-hoc `dict`s
between stages. The attribution labeler v2 work had to subdivide
failure buckets partly because payload **provenance is fuzzy** — by
the time a failure surfaces at the verifier, we cannot reliably
recover which stage emitted which field, which body received it, or
whether a guardrail or reflexion retry sat between them.

The Phase 1 strategic build for multi-agent systems (EXP-036) needs
**structured handoffs** to attribute success or failure to a node, an
edge, or the composition shape itself. Untyped dicts will not carry
that.

## Decision

We introduce Pydantic-modeled message envelopes:

```python
# packages/lab-core/src/lab/core/messages.py
from pydantic import BaseModel
from typing import Generic, TypeVar
from uuid import UUID

T = TypeVar("T", bound=BaseModel)

class Message(BaseModel, Generic[T]):
    sender: str            # body name or stage name
    recipient: str         # body name or stage name
    stage: str             # composition stage id
    payload: T             # typed payload
    trace_id: UUID         # composition trace
    parent_id: UUID | None # parent message in the trace
```

Bodies declare their input + output payload models. Stages compose by
generic `Message[InputT] -> Message[OutputT]`. The envelope is
serializable to JSON for the MLflow run artifact + Postgres composition
trace table.

The integration plan is **feature-flagged** and **staged**, not a big-
bang refactor:

1. Land `lab.core.messages` with `Message`, `Envelope`, and a
   `dict_to_envelope(...)` adapter for the legacy call sites.
2. Add a `composition.envelopes: bool` Hydra knob, default `false`.
3. Migrate one composition stage at a time (`reflexion` per
   [[ADR-031]] is born typed; existing stages graduate).
4. Once all stages report `envelopes_native: true`, default-flip and
   delete the adapter.

## Consequences

- **Easier**: typed replay — a recorded trace can be re-run from any
  envelope because the schema is known.
- **Easier**: the attribution labeler v2 can read structured causes
  (sender / stage / parent_id) instead of regex-mining strings.
- **Easier**: [[ADR-027]] guardrail interception is well-defined —
  intercept on the envelope at stage boundaries, not by patching every
  call site.
- **Easier**: [[ADR-031]] Reflexion's `parent_id` chain becomes the
  natural retry lineage.
- **Harder**: every body author now has to define payload models. The
  adapter softens the migration, but new bodies pay this cost from
  day one.
- **Risk**: pydantic-v2 validation cost. Composition graphs with
  many stages will validate the same payload multiple times.
  Mitigation: `model_config = ConfigDict(frozen=True)` and validate
  at construction only.

## Considered alternatives

- **Dataclasses + manual `to_dict`** — lighter, but no validation and
  no JSON schema export for the composition trace table.
- **Protocol Buffers / Avro** — overkill at the lab's scale, adds a
  build step (`protoc`), and doesn't compose nicely with the rest of
  the Pydantic-heavy lab.
- **Stay on dicts, add a runtime schema check at stage boundaries** —
  buys part of the win (validation) but not the typed handoff or the
  generic stage signature. Half-measure.
- **TypedDict** — better than raw dicts, but no runtime validation
  and no JSON schema export.

## TBD before acceptance

- Envelope schema versioning — `Message.schema_version` field, or
  versioning per payload model.
- Whether the composition trace table lives in Postgres next to
  `lab.episodic` ([[ADR-030]]) or in MLflow artifacts only.
- Migration order across the 38 bodies (rough plan: composition
  stages first, then the bodies invoked by `pbs-comp-research`).
