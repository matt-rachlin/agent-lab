---
doc_id: adr-031-reflexion-harness
title: 'ADR-031: Reflexion harness — composition stage with persistent self-critique'
zone: lab
kind: adr
status: superseded
superseded_by: adr-045-reflexion-wrapper
owner: m
created: '2026-06-18'
last_updated: '2026-07-08'
last_verified: '2026-06-18'
tags:
- lab
- adr
- reflexion
- composition
- memory
- self-critique
depends_on:
- kind: doc
  target: adr-030-episodic-memory-store
- kind: doc
  target: adr-014-composition-multi-agent
- kind: doc
  target: long-horizon-agents-2026-06-17
- kind: doc
  target: adr-033-typed-message-bus
- kind: doc
  target: adr-034-prompt-registry-version-pin
- kind: doc
  target: exp-029-cloud-model-bakeoff
- kind: doc
  target: exp-042-episodic-reflexion-swe
---

# ADR-031: Reflexion harness

Status: superseded by ADR-045 (2026-07-08) — the reflexion capability shipped as a body decorator (lab.platform.reflexion, ADR-045 shape), not a composition Stage subclass.
Date: 2026-06-18
Deciders: Matt Rachlin

## Context

[[ADR-030]] unlocks persistent memory. Reflexion (Shinn et al.,
NeurIPS 2023 — self-critique on failure stored as retrievable lessons)
is the canonical use of that substrate: on every failed attempt, the
body asks a judge "why did that fail and what should I do next time?",
writes the reflection to episodic memory, and retrieves prior
reflections on the next attempt.

The current `lab.platform.composition` has a stage registry
(ADR-014) but no Reflexion stage. EXP-042 is queued behind this work.

## Decision

We add a `reflexion` stage to
`packages/lab-platform/src/lab/platform/composition.py`'s
`STAGE_REGISTRY`. The stage wraps any Body and converts it into
"attempt; on failure reflect and retry up to N times".

API sketch:

```python
@register_stage("reflexion")
class Reflexion(Stage):
    inner: Body
    judge: Body                     # produces the reflection
    max_reflections: int = 3
    success_predicate: Callable[[Result], bool]

    async def run(self, msg: Message[T]) -> Message[R]:
        for attempt in range(self.max_reflections + 1):
            prior = await memory_store.query(
                agent=msg.recipient,
                query_text=msg.payload_summary(),
                k=5,
            )
            attempt_msg = msg.with_context(prior_reflections=prior)
            result = await self.inner.run(attempt_msg)
            if self.success_predicate(result):
                return result
            reflection = await self.judge.reflect(attempt_msg, result)
            await memory_store.write(
                agent=msg.recipient,
                role="reflection",
                content=reflection.summary,
                reflection=reflection.lesson,
                trace_id=msg.trace_id,
            )
        return result  # final failed attempt with all reflections written
```

Bounds:

- `max_reflections: int = 3` — hard ceiling. EXP-042 will sweep this.
- Each retry counts against the underlying body's `max_tool_calls` /
  `max_turns` budget; no budget-multiplier sleight of hand.
- The judge body is configurable. Default: the same judge used by
  `judge_ensemble` for that task domain.

Composition with other stages:

- Stacks cleanly under `chain_of_verification` and over
  `plan_then_execute`.
- The `success_predicate` is the integration point with verifier
  rubrics — the lab's existing rubric scorers slot in unchanged.
- Per ADR-014, the stage emits a typed `Message` envelope
  ([[ADR-033]]) so attribution-labeler v2 can see which retry produced
  which downstream effect.

## Consequences

- **Easier**: EXP-042 H1 ("≥5 pp absolute lift on SWE long-horizon
  with reflexion vs base loop") becomes a pre-registerable claim.
- **Easier**: the `bdi` body, the `voyager_skills` body (future), and
  any composition that wants "learn from failure" gain a uniform
  wrapper.
- **Harder**: every reflexion retry is at least one extra LLM call
  (the judge) plus a memory_store write. Budget visibility in MLflow
  must distinguish `attempts_per_cell` from `tool_calls_per_attempt`.
- **Risk**: reflection content can become noise if the judge is weak;
  cumulative noise degrades the retrieval surface. Mitigation: the
  judge prompt is registered via [[ADR-034]] and EXP-042 sweeps judge
  choice.
- **Risk**: a flaky `success_predicate` (e.g. one that depends on a
  remote service) blows up reflection count. Mitigation: predicates
  are pure functions over `Result`; side-effects belong in the
  underlying body, not the predicate.

## Considered alternatives

- **No retry loop, just attribution** — leaves the lift on the table.
  Reflexion's published gains are 5–15 pp on the right shapes.
- **Retry without memory** — also leaves the lift on the table; the
  whole point is that the reflection is *retrievable*.
- **Reflexion as a body, not a stage** — bodies are LAR-shaped; a
  retry-with-state controller is composition-shaped. ADR-014 says
  the line is "single agent vs harness around it".
- **Unbounded retries** — runaway cost. The hard ceiling is the
  decision.

## TBD before acceptance

- Default judge body per task domain (likely the existing judge mix
  per EXP-029 winners).
- Whether `prior_reflections` is injected as a system-prefix or as a
  retrieved-context block (EXP-042 sweep).
- The exact `success_predicate` shape — `(Result) -> bool` or
  `(Result) -> Verdict` with a confidence axis.
