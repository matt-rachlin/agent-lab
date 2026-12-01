---
doc_id: research-lean-4-integration-2026-06-17
title: 'Lean 4 integration framing — proof-assistant complement to Z3 / SymPy / Prolog'
zone: lab
kind: guide
status: active
owner: m
created: '2026-06-17'
last_updated: '2026-06-17'
last_verified: '2026-06-17'
tags:
- lab
- research
- symbolic-reasoning
- lean
- proof-assistant
references:
- kind: doc
  target: research/symbolic-reasoning-survey-2026-06-17/theorem_proving.md
- kind: doc
  target: research/symbolic-reasoning-survey-2026-06-17/mathematical_reasoning.md
- kind: doc
  target: runbook-symbolic-integration-decision-rules
- kind: doc
  target: adr-013-action-authorization
- kind: doc
  target: runbook-lean-4-integration
---

# Lean 4 integration framing

The symbolic-reasoning posture (ADR-013 amendment, 2026-06-17) wired
the lab's first symbolic tier: Z3 + SymPy + SWI-Prolog. Those three
cover decidable fragments, symbolic algebra, and Datalog-shaped
deduction. The fourth slot — formal proof over expressive
dependent-type mathematics — is left open. This document scopes how a
Lean 4 tool would slot into that posture **without committing the lab
to a Lean wiring this milestone**. The deliverable here is design and
defensible scope, not code.

## What Lean 4 is

Lean 4 is an interactive theorem prover (ITP) with a dependent type
theory (Calculus of Inductive Constructions, similar to Coq/Rocq) and
a full-blown programming language. Proofs are programs whose types
are the theorems they prove; the **kernel** is a small,
audit-friendly type checker, so any term the kernel accepts is, by
construction, a machine-checked proof. Its standard library
**mathlib4** is the largest aligned formal-mathematics corpus in
existence (~1.5M declarations, ~4 GB compiled), spanning analysis,
algebra, number theory, combinatorics, and category theory.

Two operational facts that shape any integration:

- The kernel is the ground truth. There is no "almost a proof" — the
  binary signal is `accepted` or `not accepted`. This is the property
  that makes Lean a *verifier*, not a heuristic.
- The compiler is slow. A cold compile of a single mathlib import can
  take tens of seconds; building mathlib end-to-end is hours. Any
  production-shaped integration must amortize compile cost
  aggressively (precompiled `.olean` cache, persistent server, or
  long-lived container).

The 2024–2026 prover wave (DeepSeek-Prover V2, Kimina-Prover,
AlphaProof, Goedel-Prover-V2) all use Lean 4 as the kernel. See
`research/symbolic-reasoning-survey-2026-06-17/theorem_proving.md` for
the detailed state-of-the-art.

## Interface contract

The agent-facing contract has two directions:

**Prompt-to-Lean.** The agent (or a body) emits a Lean text fragment:
either (a) just a `theorem` / `example` statement and a tactic-mode
proof body, or (b) a full self-contained `.lean` file with
declarations and proofs. The fragment is handed to the toolchain.

**Lean-to-prompt.** The toolchain returns one of a small,
machine-readable set of outcomes:

| Outcome | Semantics |
|---|---|
| `accepted` | kernel accepts the term; the theorem is proved relative to imports |
| `partial` | proof script compiles up to a `sorry` or open goal; useful as a planning signal, not as proof |
| `rejected` | type-checking failed; the structured error message (with file:line) is returned |
| `timed_out` | wall-clock budget exhausted before the kernel concluded |
| `error` | toolchain failure unrelated to proof correctness (missing import, syntax error, OOM) |

The error message channel matters. A skilled Lean prover (model or
human) iterates on the error: the kernel's complaint is the dominant
training/eval signal in every modern Lean LLM system. Surfacing it as
`output` (raw text) in the tool's return shape is non-negotiable.

## Comparison vs other symbolic backends

The lab's existing tier and where Lean sits next to it:

| Backend | Domain | Decidability / completeness | Speed | Maturity in lab |
|---|---|---|---|---|
| **Z3** | SAT/SMT — Booleans, linear integer/real arithmetic, bitvectors, arrays, some quantifier-free fragments | Decidable on its target fragments; semi-decision over quantifiers | Sub-second on lab-scale problems | Wired (`z3_solve`) |
| **SymPy** | Symbolic algebra — simplify, factor, differentiate, integrate, solve in known unknowns | Incomplete but very wide; falls through on hard cases | Milliseconds to seconds | Wired (`sympy_eval`) |
| **Prolog (SWI)** | Datalog / Horn-clause deduction, multi-hop traversal | Sound; complete on Datalog; depth-bounded on general Prolog | Sub-second | Wired (`prolog_query`) |
| **Lean 4** | Formal proof over dependent-type mathematics — anything statable in mathlib's language | Sound (kernel-checked); proof search is undecidable in general | Tens of seconds to minutes per non-trivial theorem | **Not wired** — this doc |
| Coq/Rocq | Same domain class as Lean | Same | Same | Out of scope |
| Isabelle/HOL | Same domain class as Lean; classical logic; Sledgehammer integration with external ATPs | Same | Same | Out of scope |

The bright lines for routing (this complements the existing
`symbolic-integration-decision-rules` runbook):

- **Z3 vs Lean.** If the question is "does a satisfying assignment
  exist in a decidable fragment?", route to Z3. If the question is
  "is this universal statement *true* and produce a checkable
  certificate?", route to Lean. Z3 returns yes/no fast; Lean returns
  a kernel-checked proof slowly.
- **SymPy vs Lean.** SymPy does *computational* algebra
  (transform an expression). Lean does *propositional* algebra
  (prove a statement *about* expressions). Symbolic integration of
  `∫ x² dx` is SymPy; proving `∀ n : ℕ, ∑ i ≤ n, i = n*(n+1)/2` is
  Lean.
- **Coq/Rocq vs Lean.** The lab picks Lean over Coq because mathlib4
  is the larger corpus, the open-weight LLM provers (DeepSeek,
  Kimina, Goedel) target Lean, and the LeanDojo/Pantograph
  infrastructure is the de-facto research substrate. Coq's recent
  Rocq rename is a churn signal we don't need to absorb. Isabelle is
  the strongest classical-logic alternative but suffers the same
  ecosystem-size gap.

## Integration architectures

Three shapes are worth considering. Only the first is realistic in
the current milestone.

### 1. Lean-as-tool — the recommended starter

The agent emits Lean code; a subprocess calls the `lean` binary;
output is parsed; a structured result is returned. The body is
single-call, stateless, side-effect-classified as `external_read`
per ADR-013 (subprocess execution is the local analogue of
network egress).

- Side_effect: `external_read`.
- Authorization: `gate=auto` within the host's binary allowlist,
  matching `prolog_query` and `link_check`.
- Cost: bounded wall-clock per invocation; no persistent state
  between calls.
- Failure mode: kernel rejection is a *successful* tool call
  returning `verified=False`; the body's planner consumes the
  error and either retries or gives up.

This is the right entry point. It mirrors the
`prolog_query` pattern verbatim and lets a body learn to use Lean
without the lab investing in proof search or a stateful prover server.

### 2. Lean-as-judge — heavier, deferred

A Lean tool is wired into an **evaluator**, not a body's tactic
toolkit. The eval emits a candidate (statement, proof); the
evaluator's rubric reads `verified == True` as ground truth.
This is the shape that gives Lean the most value: it turns a slow,
expensive tool into a clean binary signal at the rubric layer,
where latency tolerates seconds-to-minutes.

- Side_effect: `external_read` still.
- Authorization: same, but the eval driver imposes its own budget.
- Use case: math-reasoning agent evals where the rubric needs a
  verifier, not an LLM judge. This is the shape DeepSeek-Prover
  and AlphaProof use internally.

Deferred to a follow-on ADR — the math-reasoning eval suite needed
to motivate this isn't on this milestone's roadmap.

### 3. Lean-as-cotraining-signal — out of scope

The fully ambitious shape: proof-search trajectories (model
proposes tactic, Lean accepts/rejects, reward signal feeds back)
drive RLHF or DPO over a math LLM. AlphaProof and DeepSeek-Prover
V2 are the public exemplars; both used hundreds to thousands of
GPU-hours and a 70B–671B base. On 12 GB VRAM with one consumer
GPU, this is structurally infeasible. Out of scope until the lab's
hardware tier moves, or a tier-1/2 cloud arrangement makes it
economical (see charter §"Tier model").

## Recommended starter

A single tool, mirroring `prolog_query`'s shape:

```python
def lean_check(
    theorem: str,
    proof: str,
    *,
    timeout_sec: int = 30,
) -> dict[str, Any]:
    """Run Lean 4 on (theorem + proof), return verification outcome.

    Returns:
        {
            "verified": bool,          # kernel accepted
            "outcome": str,            # accepted | partial | rejected | timed_out | error
            "output": str,             # raw stdout+stderr (the kernel's error text)
            "elapsed_ms": int,
        }
    """
```

Wiring conventions:

- **side_effect**: `"external_read"` (subprocess; ADR-013 amendment
  §"External-binary subprocess").
- **gate**: `auto` within the binary allowlist.
- **Tool definition style**: matches `lab.agent.tools.prolog_query`
  and `lab.bodies.verifier.tools.link_check`. Stateless impl,
  defensive defaults, structured dict return.
- **Lands in**: a future `lab.bodies.theorem_prover` body, not the
  generalist agent's default toolkit. The body is opt-in per EXP.
- **Body tier**: tier-0 local (no LLM in the tool itself), but the
  body's *planner* (the model emitting Lean) will frequently be
  tier-1 or higher because mathematical reasoning is the hardest
  sub-call.

## Cost considerations

- **Mathlib footprint.** Compiled mathlib4 is ~4 GB on disk;
  source is ~1 GB. Distribute as a precompiled `.olean` set or
  cache the toolchain inside a container image.
- **Cold-compile latency.** First import of a mathlib file in a
  fresh process can take 30–60s. The lean-as-tool wrapper should
  default to a non-mathlib smoke (no imports) and require explicit
  opt-in for mathlib-backed proofs. A daemon shape (persistent
  Lean server, e.g., LeanDojo / Pantograph) is the right answer
  but a v2 concern.
- **VRAM.** Lean does not use the GPU; this is pure CPU + RAM.
  The constraint is the 12 GB VRAM that *the prover model* sits
  in, not Lean itself.
- **Deployment posture.** Recommend a docker-based (podman in
  this lab) Lean toolchain image:
  `ghcr.io/leanprover/lean4:nightly` is the upstream-published
  base. The wrapper invokes `podman run --rm -v workdir:/work`
  per call; this is the safest sandbox boundary for a subprocess
  that compiles arbitrary user-emitted code.

## Why not now

- The existing trio (Z3 / SymPy / Prolog) covers everything the
  current EXP roadmap needs.
- No active eval suite is bottlenecked on a Lean verifier
  (the math-reasoning agent shape in
  `docs/runbooks/math-reasoning-agent-shape.md` is not yet a
  funded EXP).
- The first useful Lean integration costs the lab a docker image,
  a body, a tool, an eval suite, and a benchmark choice
  (miniF2F or ProofNet). That's a phase, not a sprint.

This framing exists so the slot is documented before the phase
opens, not because the phase is open today.

## Open questions

- **Persistent server vs subprocess-per-call.** LeanDojo's RPC
  pattern (state-machine over `(goal, history) → tactic`) is the
  community standard for tactic-level interaction. The
  subprocess-per-call shape only fits whole-proof submission. The
  lab will eventually need both; subprocess is the right starter.
- **Autoformalization.** Translating an English statement to a
  Lean statement is itself an LLM task; the
  Kimina Autoformalizer is the open-weight reference. Whether
  the lab does this in-tier-0 or via a tier-1 cloud call is a
  later decision.
- **Coq/Rocq dual-targeting.** A second backend (Coq via
  `coq-lsp`, or Isabelle via Sledgehammer) would be cheap once
  the Lean wrapper exists; defer until a concrete EXP needs it.

## Links

- Runbook: `runbooks/lean-4-integration.md` (operational install +
  smoke test + tool sketch).
- ADR slot: ADR-029 (proposed) — scope, side_effect classification,
  deployment posture.
- Survey: `research/symbolic-reasoning-survey-2026-06-17/theorem_proving.md`
  (state of the art, 2024–2026).
- Decision rules: `runbooks/symbolic-integration-decision-rules.md`
  (when to pick Lean over Z3/SymPy/Prolog).
