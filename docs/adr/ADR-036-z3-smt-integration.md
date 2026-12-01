---
doc_id: adr-036-z3-smt-integration
title: 'ADR-036: Z3 SMT integration — first-order-logic verifier tool primitive'
zone: lab
kind: adr
status: accepted
owner: m
created: '2026-06-19'
last_updated: '2026-06-19'
last_verified: '2026-06-19'
tags:
- lab
- adr
- symbolic-reasoning
- z3
- smt-lib
- tools
depends_on:
- kind: doc
  target: adr-013-action-authorization
- kind: doc
  target: adr-016-lab-agent-platform
- kind: doc
  target: adr-029-lean-4-integration
- kind: code
  target: packages/lab-agent/src/lab/agent/tools/z3_solve.py
- kind: code
  target: packages/lab-bodies/src/lab/bodies/logic_lm/body.py
- kind: doc
  target: adr-009-scoreboard-objective
- kind: doc
  target: adr-037-sympy-integration
- kind: doc
  target: adr-038-hypothesis-property-based-testing
---

# ADR-036: Z3 SMT integration

Status: accepted
Date: 2026-06-19
Deciders: Matt Rachlin

## Context

The `z3_solve` tool already exists at
`packages/lab-agent/src/lab/agent/tools/z3_solve.py` (215 LOC) and is
registered in `lab.agent.tools.__init__.TOOL_REGISTRY`. It's exercised
by `lab.bodies.logic_lm.body` (commit history shows it shipped under
"Master-plan §6 — symbolic-reasoning trio"). What's missing — until
this ADR — is **formal ratification** of its classification, scope, and
ADR-009 scoreboard hook, matching the shape ADR-029 established for
`lean_check`.

Z3 covers the verification slot that LLM judgment most reliably fakes:
**SAT / UNSAT verdicts over first-order logic with theories** (linear
arithmetic, bit-vectors, arrays, uninterpreted functions). An agent
emits an SMT-LIB v2 problem; Z3 returns a deterministic
`sat / unsat / unknown` verdict that can't be hallucinated. This is the
same shape as Lean's kernel verdict, scoped to logic rather than
math proofs.

## Decision

Z3 is ratified as a **tool primitive** with the contract:

```python
z3_solve(smtlib: str, *, timeout_sec: int = 30) -> dict
```

Classification (per ADR-013):

- **`side_effect = "read"`** — Z3 runs purely on the in-memory SMT-LIB
  string. No filesystem touch, no network. The tool source already
  declares this.
- **Authorization**: any actor allowed `read` may call it; no extra
  promotion needed.

Soft-degrade contract (always returns a clean dict; never raises):

- Parse / lexer error → `{sat: None, model: None, error: "<msg>"}`.
- Solver returns `unknown` → `{sat: None, status: "unknown", error: None}`.
- Wall-clock timeout → `{sat: None, timed_out: True, error: "timeout"}`.
- `timeout_sec` is bounded `[1, MAX_TIMEOUT_SEC]` (clamped in tool).

Deployment posture:

- Z3 ships as the `z3-solver` PyPI package (currently 4.16.0) — pure
  Python import, no system binary install required. `just bootstrap`
  pulls it via `pyproject.toml`.
- The tool stays a **primitive**. Bodies that need symbolic reasoning
  call it directly. The existing `lab.bodies.logic_lm` body is the
  reference integration; new bodies follow the same pattern.

ADR-009 amendment hook:

- A `symbolic_correctness` scoreboard tier is unblocked (see ADR-009
  amendment 2026-06-19 — landed in the same commit as this ADR). The
  rubric is `z3_solve(claim).sat == "unsat"` for properties stated as
  "this constraint set is unsatisfiable" — i.e., the agent's claim
  becomes a Z3-verifiable theorem.

## Consequences

- **Easier**: future EXPs can pre-register a Z3-verified hypothesis as
  the headline (e.g., agents proving program properties, invariants,
  refutation of incorrect simplifications). No further ADR work
  required.
- **Easier**: the scoreboard `symbolic_correctness` tier admits
  Z3-checked verdicts on the same footing as Lean-checked
  (`math_correctness`).
- **Harder**: Z3's `unknown` verdict (timeout / undecidable fragment)
  is structurally different from Lean's clean accept/reject. EXP
  pre-regs must handle `unknown` as `inconclusive`, not pass or fail.
- **Risk**: SMT-LIB injection — an agent could craft an SMT-LIB
  payload that exhausts wall-clock. Mitigation: the `timeout_sec`
  bound + the tool's in-memory-only contract prevent damage beyond
  CPU burn.

## Considered alternatives

- **CVC5** — competitive SMT solver with similar coverage. Z3 chosen
  because (a) more established LLM training prior, (b) Python package
  is mature (`z3-solver` 4.16.0), (c) `logic_lm` body already wires
  Z3. CVC5 stays available as a follow-up if Z3 hits a coverage gap.
- **Skip the ADR, leave the tool ratification implicit** — rejected.
  The pattern ADR-029 established for `lean_check` is the right
  shape; symmetric ratification for the symbolic trio (this ADR +
  ADR-037 SymPy + ADR-038 Hypothesis) closes the loop.

## Cross-reference

- ADR-029 — Lean 4 integration (the structural template this ADR
  mirrors).
- ADR-037 — SymPy integration (sibling).
- ADR-038 — Hypothesis property-based-testing integration (sibling).
- ADR-009 — scoreboard objective + the `symbolic_correctness` tier
  amendment that lands alongside this.
- ADR-013 — action authorization; `side_effect="read"` classification.
- `packages/lab-bodies/src/lab/bodies/logic_lm/body.py` — current
  reference integration.
