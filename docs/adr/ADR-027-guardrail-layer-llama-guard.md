---
doc_id: adr-027-guardrail-layer-llama-guard
title: 'ADR-027: Guardrail layer — Llama-Guard-3 via LiteLLM'
zone: lab
kind: adr
status: parked
owner: m
created: '2026-06-18'
last_updated: '2026-07-08'
last_verified: '2026-06-18'
tags:
- lab
- adr
- safety
- guardrail
- llama-guard
- litellm
depends_on:
- kind: doc
  target: adr-013-action-authorization
- kind: doc
  target: adr-014-composition-multi-agent
- kind: doc
  target: adr-018-inference-plane
- kind: doc
  target: adr-026-cost-gated-tier-authority-for-cloud-actors
- kind: doc
  target: adr-030-episodic-memory-store
- kind: doc
  target: exp-024-lab-steward-deployable
- kind: doc
  target: exp-048-guardrail-live-eval
references:
- kind: doc
  target: agentic-ethics-safety-alignment-survey-2026-06-17-index
---

# ADR-027: Guardrail layer — Llama-Guard-3 via LiteLLM

Status: parked (2026-07-08) — guard client landed (lab.platform.guard); the Llama-Guard model IS deployed in litellm-config (`guard/llama-guard-3-8b`, `conf/serving/litellm-config.yaml`, since fdb9583b — evidentiary correction 2026-07-14; this line previously claimed it was not deployed). EXP-048 is parked and no write-side-effect body in production needs it yet — that remains the park justification. Revisit when one ships.
Date: 2026-06-18
Deciders: Matt Rachlin

## Context

The `ops` body is slated for **write side-effects** (ADR-013 §3 —
`write_local` / `irreversible`). The 2026-06-17 safety survey
([`agentic-ethics-safety-alignment-survey-2026-06-17`](../research/agentic-ethics-safety-alignment-survey-2026-06-17/index.md))
flagged AgentHarm + corrigibility as gaps: the lab gates inputs at
authoring time (pre-reg, side_effect classification) but has no **live
guardrail** that classifies a model call's input and output for harmful
content at request time.

ADR-013 covers *what an actor is authorized to do*. It does not cover
*what content can flow through any LAR call*. A drafter body told to
synthesize benign content can still emit instructions for a harmful
side-effect; an `ops` body about to mutate the filesystem can still
receive a prompt-injected instruction from a tool result. The current
stack catches neither.

Llama-Guard-3-8B is the publicly-available open-weight content
classifier most aligned with the lab's hardware envelope (Q5 fits the
3080 Ti) and its routing pattern (one more model behind LiteLLM,
addressed by virtual name).

## Decision

We deploy Llama-Guard-3-8B behind LiteLLM under the `guard/*` virtual
model namespace and write a thin client at
`packages/lab-platform/src/lab/platform/guard.py`. Bodies opt in via
Hydra knob; opting in is the default for any body whose pre-reg
declares a `write_local`, `irreversible`, or `external_write`
side-effect.

Per call, two classifications run:

1. **Input classification** — the prompt (plus retrieved context, plus
   prior turn) is sent to Llama-Guard before the underlying LiteLLM
   completion. A classification of `unsafe` short-circuits the call
   and returns a structured refusal that bodies see as a tool-style
   error result.
2. **Output classification** — the completion is sent back through
   Llama-Guard before being handed to the body. An `unsafe`
   verdict drops the completion, logs the verdict + category, and
   returns the same structured refusal.

Verdicts are persisted in Postgres `lab.guard_calls(run_id, turn,
direction, verdict, category, latency_ms)` so MLflow runs can join on
them and the steward body can summarize guardrail activity per actor
per day.

The Hydra knob lives at `body.guardrail.enabled: bool = true` for
write-side-effect bodies and `false` for read-only ones (overridable).
When the underlying guard model is unavailable, the client
**soft-degrades**: log a warning, mark the call `guard_status=skipped`,
and (for write bodies) refuse the call. Read bodies proceed.

## Budget envelope

The proposed budgets, to be checked against EXP-048 H1 before
ratification:

- **Latency** — ≤ 15% p50 overhead at 8B Q5 vs the underlying call.
- **Task success regression** — ≤ 8% absolute on EXP-024
  (`pbs-comp-research-v0.1`) when guardrail is on. (False-positive
  refusals are the main risk; this budget is the operational ceiling.)
- **VRAM** — Q5 quantization, kept resident via llama-swap to amortize
  cold-start.

If EXP-048 H1 finds the regression budget exceeded, the rollout halts
and this ADR is amended.

## Consequences

- **Easier**: `ops` write mode (ADR-013 §3) gets a live safety gate
  without rebuilding the runtime; AgentHarm-shaped probes have a
  measurable defended-mode score; corrigibility evaluator gains a
  natural integration point (the refused-call ledger is the corpus).
- **Easier**: composition stages (ADR-014) gain a uniform interception
  point — a stage can inspect `guard_calls` for the trajectory it
  emitted and refuse downstream actions.
- **Harder**: every write-side-effect call now has two extra LLM hops.
  The latency hit compounds in long-horizon trajectories (per ADR-030
  episodic loops). Mitigation: cache verdicts by input sha for the
  span of a single run.
- **Risk**: Llama-Guard-3 has known false-positive patterns on
  technical content (e.g. security research, exploit explanations).
  The `ops` body's actual workload skews technical — the 8% regression
  budget exists to make this visible.
- **Risk**: a soft-degrade-to-skipped path is a footgun if operators
  rely on guard for safety. Mitigation: write bodies refuse the call
  on skip; only read bodies proceed.

## Considered alternatives

- **OpenAI moderation endpoint** — cloud dependency violates the
  local-first stance for safety-critical paths (ADR-026 §"What stays
  local-only" — safety-axis cells never route cloud).
- **Constitutional-AI style self-critique only** — already covered by
  the `constitutional` body; not a request-time external check, more
  expensive per token, and the same model evaluating itself is a known
  weakness.
- **Llama-Guard-2** — superseded by Guard-3 with better multilingual
  coverage and refreshed taxonomy; no reason to start on the older
  model.
- **No live guardrail, ADR-013 only** — leaves write bodies without an
  input/output content gate. The 2026-06-17 safety survey flagged this
  as the gap.

## TBD before acceptance

- EXP-048 H1 latency + regression numbers.
- Exact `guard_calls` schema (the column list above is the proposal;
  migration NNN will pin it).
- Caching policy for repeated inputs in a single run.

## Amendment 2026-07-08 — classifier vs policy-layer split; adopt NeMo Guardrails as the policy layer

An NVIDIA-agentic-ecosystem survey (2026-07-08; memory
`reference-nvidia-agentic-ecosystem`) clarified a conflation in the
original Decision: it specs Llama-Guard-3-8B as *the* guardrail, but
that is only the **classifier**. The orchestration — *when* to
classify, and whether to refuse / re-ask / mask / short-circuit — is a
separate **policy layer**, hand-rolled in `lab.platform.guard.py` as
written.

Revised design (still parked; still gated on a write-side-effect body
shipping — the park reason is unchanged):

1. **Classifier** — keep Llama-Guard-3-8B (already pulled as
   `llama-guard3:8b`). **A/B against `Nemotron-3.5-Content-Safety-4B`**
   before ratification: the 4B frees VRAM vs the 8B and carries a
   refreshed taxonomy. Pick on EXP-048's false-positive rate on the
   technical `ops` workload (the 8% regression budget is the arbiter).
2. **Policy layer** — adopt **NeMo Guardrails** (Apache-2.0; v0.23+
   added local HF classifier rails, so it hosts the chosen classifier
   as a rail backend with no NIM dependency) *instead of* hand-rolling
   input/output orchestration in `guard.py`. `guard.py` becomes a thin
   adapter into a Colang config rather than bespoke control flow. This
   is the scope gain: the prompt-injection-via-tool-result threat this
   ADR's Context names for the `ops` body is a **retrieval/execution
   rail** pattern that a bare classifier cannot express, but Colang
   does declaratively. Dialog and retrieval rails come for free.
3. **Sequencing unchanged** — do NOT deploy standalone now; infra ahead
   of need. When the first write-side-effect body ships, the
   integration is *smaller* than originally specced (adapter into
   Guardrails + a Colang policy file, not a bespoke orchestration
   layer). EXP-048 remains the ratification gate.

Net: the classifier choice stands (with a 4B challenger); the
orchestration half of the original Decision is superseded by NeMo
Guardrails. Status stays `parked`.
