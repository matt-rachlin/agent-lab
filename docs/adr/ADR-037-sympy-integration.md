---
doc_id: adr-037-sympy-integration
title: 'ADR-037: SymPy integration — symbolic mathematics verifier tool primitive'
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
- sympy
- tools
depends_on:
- kind: doc
  target: adr-013-action-authorization
- kind: doc
  target: adr-029-lean-4-integration
- kind: doc
  target: adr-036-z3-smt-integration
- kind: code
  target: packages/lab-agent/src/lab/agent/tools/sympy_eval.py
- kind: code
  target: packages/lab-bodies/src/lab/bodies/logic_lm/body.py
- kind: doc
  target: adr-009-scoreboard-objective
- kind: doc
  target: adr-035-open-source-cloud-driven-agents
- kind: doc
  target: adr-038-hypothesis-property-based-testing
---

# ADR-037: SymPy integration

Status: accepted
Date: 2026-06-19
Deciders: Matt Rachlin

## Context

The `sympy_eval` tool already exists at
`packages/lab-agent/src/lab/agent/tools/sympy_eval.py` (228 LOC) and
is registered + integrated via `lab.bodies.logic_lm.body`. This ADR
ratifies it formally — same shape as ADR-029 (Lean) and ADR-036 (Z3).

SymPy covers the verification slot for **algebraic equivalence and
symbolic computation**. The agent emits an expression (or system) + a
canonical operation (`simplify`, `solve`, `diff`, `integrate`,
`factor`, `expand`), SymPy returns the result. The verification angle:
two expressions are equivalent iff `simplify(a - b) == 0`. Cheap,
deterministic, can't be LLM-faked.

## Decision

SymPy is ratified as a **tool primitive** with the contract:

```python
sympy_eval(
    expression: str,
    *,
    operation: Literal["simplify", "solve", "diff", "integrate",
                       "factor", "expand"],
    variable: str | None = None,
) -> dict
```

Classification (per ADR-013):

- **`side_effect = "read"`** — pure in-process Python computation. No
  filesystem, no network. Already declared in the tool source.
- **Authorization**: any actor allowed `read` may call it.

Soft-degrade contract:

- Parse error in `sympy.parsing.sympy_parser.parse_expr` →
  `{result: None, error: "<msg>"}`.
- Operation enum mismatch → `{result: None, error: "unknown operation"}`.
- Wall-clock budget exceeded (via `multiprocessing` wrapper in tool) →
  `{result: None, error: "timeout"}`.

The fixed operation enum is a safety + clarity choice — `parse_expr`
already neutralizes `eval()`-style attacks, and a narrow API surface
forces the agent to commit up-front to what kind of result it expects.

Deployment posture:

- SymPy ships as the `sympy` PyPI package (currently 1.14.0) — pure
  Python, no system binary. `just bootstrap` pulls it via
  `pyproject.toml`.
- The tool is a primitive; bodies that need symbolic math call it
  directly. `lab.bodies.logic_lm` is the reference integration.

ADR-009 amendment hook:

- SymPy contributes to the `symbolic_correctness` tier opened by
  ADR-036 (Z3). The tier is rubric-OR: a deployable clears
  `symbolic_correctness` if EITHER its Z3-verified claims clear the
  gate OR its SymPy-verified claims do. Most workflows use both.

## Consequences

- **Easier**: the agent's algebraic claims become deterministically
  checkable. EXPs that previously had to LLM-judge "is this expression
  equivalent" get a kernel-checked answer.
- **Easier**: the symbolic trio (Z3 + SymPy + Prolog — Prolog gets
  ADR-038 only if it needs it) becomes a coherent operationally-
  ratified set.
- **Harder**: SymPy's `simplify` is not canonical — some equivalent
  expressions resist simplification. The tool already wraps
  `simplify(a - b) == 0` with a sanity fallback, but agents need to
  handle the "looked equivalent but SymPy disagreed" case
  gracefully.

## Considered alternatives

- **Mathematica / Wolfram Engine** — stronger than SymPy on niche
  identities, proprietary. Rejected — open-source unit-of-success
  (ADR-035) plus LLM training prior favors SymPy.
- **PARI/GP** — strong on number theory specifically. Out of scope;
  SymPy covers the common cases.
- **Skip the ADR** — rejected for the same reason as ADR-036:
  symmetric ratification with ADR-029 / ADR-036 / ADR-038 is the right
  shape.

## Cross-reference

- ADR-029 — Lean 4 integration (template).
- ADR-036 — Z3 SMT integration (sibling).
- ADR-038 — Hypothesis property-based-testing integration (sibling).
- ADR-009 — scoreboard objective + `symbolic_correctness` tier.
- `packages/lab-bodies/src/lab/bodies/logic_lm/body.py` — reference
  integration.
