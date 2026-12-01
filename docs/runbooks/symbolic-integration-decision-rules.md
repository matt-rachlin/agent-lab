---
doc_id: runbook-symbolic-integration-decision-rules
title: 'Symbolic integration decision rules: Z3 vs SymPy vs Prolog vs Lean'
zone: lab
kind: guide
status: active
owner: m
created: '2026-06-17'
last_updated: '2026-06-17'
last_verified: '2026-06-17'
tags:
- lab
- guide
- symbolic-reasoning
- z3
- sympy
- prolog
- lean
- adr-013
- adr-014
- runbook
depends_on:
- kind: doc
  target: plan-master-2026-06-17
- kind: doc
  target: runbook-authority-union-trust-pattern
- kind: doc
  target: adr-013-action-authorization
- kind: doc
  target: adr-014-composition-multi-agent
- kind: code
  target: packages/lab-agent/src/lab/agent/tools/prolog_query.py
- kind: code
  target: packages/lab-agent/src/lab/agent/tools/sympy_eval.py
- kind: code
  target: packages/lab-agent/src/lab/agent/tools/z3_solve.py
references:
- kind: doc
  target: research/symbolic-reasoning-survey-2026-06-17/index.md
- kind: doc
  target: research/symbolic-reasoning-survey-2026-06-17/sat_smt.md
- kind: doc
  target: research/symbolic-reasoning-survey-2026-06-17/theorem_proving.md
- kind: doc
  target: research/symbolic-reasoning-survey-2026-06-17/first_order_logic.md
- kind: doc
  target: research/symbolic-reasoning-survey-2026-06-17/mathematical_reasoning.md
---

# Symbolic integration decision rules

How a lab agent picks which symbolic backend to delegate to when the
LLM's text-only reasoning is not enough. Master-plan §6 promises the
trio of Z3 + SymPy + Prolog at the tool layer (Lean is on the long-term
roadmap, scoped to theorem-adjacent work). This document is the
routing rule the body's planner consults.

## TL;DR routing table

| Problem shape | First-line tool | Backup |
|---|---|---|
| Boolean / linear arithmetic SAT, constraint satisfaction over integers / reals / bitvectors / arrays | `z3_solve` | — |
| Symbolic algebra: simplify, factor, expand, differentiate, integrate, solve a single equation in known unknowns | `sympy_eval` | `z3_solve` for nonlinear over Real |
| Datalog-shaped reasoning: facts + rules + multi-hop deduction, family-tree / knowledge-graph traversal, recursive predicate definitions | `prolog_query` | `z3_solve` with `Solver(...).add(...)` if the problem is also unambiguously SAT |
| Numerical computation (no closed form needed, just a number) | `python_eval` with `numpy`/`scipy` | `sympy_eval` with `evalf` |
| Formal proof, theorem about an algebraic structure, dependent-type reasoning | **Lean (out of scope this milestone — see "Lean horizon" below)** | — |

Apply the table top-to-bottom. The first match wins. If none match, the
agent should reason in natural language and explain why a symbolic tool
was not appropriate.

## When the LLM should NOT pick a symbolic tool

- The problem is *open-ended*: there is no single ``X`` to solve for,
  just a discussion to write.
- The problem is *adversarial / contested*: symbolic tools assume the
  inputs are correct premises. If half the work is deciding which
  premises to keep, do that first in natural language.
- The problem is *small enough that the LLM nails it without help*.
  Pythagorean simplification, single-digit arithmetic, and trivial
  satisfiability waste a tool round-trip.
- See [`docs/research/symbolic-reasoning-survey-2026-06-17/when_not_symbolic.md`](../research/symbolic-reasoning-survey-2026-06-17/when_not_symbolic.md)
  for the survey's full enumeration.

## When the LLM SHOULD reach for a symbolic tool

- *Apple GSM-Symbolic* and the *Illusion-of-Thinking* result (Apple,
  ICLR 2025) document a complexity threshold past which LRMs collapse
  even when handed the algorithm. Past the threshold, delegate.
- *Logic-LM* (Pan et al. 2023) shows the LLM-to-symbolic pipeline beats
  CoT on FOL benchmarks by ~18 pp average, *because* the symbolic
  layer never hallucinates the model.
- See [`when_symbolic.md`](../research/symbolic-reasoning-survey-2026-06-17/when_symbolic.md)
  for the survey's per-domain decision rules.

## Per-tool detail

### `z3_solve` — SMT-LIB v2 to Z3

- **Source-of-truth**: [`packages/lab-agent/src/lab/agent/tools/z3_solve.py`](../../packages/lab-agent/src/lab/agent/tools/z3_solve.py).
- **Authority**: ``side_effect="read"`` per ADR-013 (pure computation,
  no IO). Authority-union runbook: a composition that includes
  `z3_solve` keeps the lowest authority band unless paired with a
  higher-effect node.
- **Surface**: SMT-LIB v2 string in, ``{sat, model, status, error,
  timed_out}`` out. The model picks the SMT theory (Int, Real, BV,
  Array). Wall-clock cap 60 s; soft memory cap 1 GiB.
- **Pick it when**: scheduling, n-queens, sudoku, register allocation,
  pricing/bidding constraints, taint-flow constraints, bit-vector
  arithmetic for compiler / crypto reasoning, anywhere the question is
  "does there exist X such that all of these hold".
- **Don't pick it when**: the question is "simplify this expression
  symbolically" (use SymPy), or the search space is infinite real-valued
  (Z3's NRA solver is limited; SymPy or a numerical solver is better).
- **Survey reference**:
  [`sat_smt.md`](../research/symbolic-reasoning-survey-2026-06-17/sat_smt.md),
  [`first_order_logic.md`](../research/symbolic-reasoning-survey-2026-06-17/first_order_logic.md).

### `sympy_eval` — symbolic algebra

- **Source-of-truth**: [`packages/lab-agent/src/lab/agent/tools/sympy_eval.py`](../../packages/lab-agent/src/lab/agent/tools/sympy_eval.py).
- **Authority**: ``side_effect="read"``.
- **Surface**: one of ``simplify | solve | diff | integrate | factor |
  expand | evalf``. Wall-clock 30 s, expression cap 4000 chars. Returns
  ``{result, latex, error, timed_out}``; ``latex`` is included for
  downstream rendering by the comms body.
- **Pick it when**: solving a single algebraic equation in known
  unknowns, computing a closed-form derivative or antiderivative,
  factoring a polynomial, simplifying a trigonometric identity, getting
  a numeric value of a symbolic expression (``evalf``).
- **Don't pick it when**: the problem is a constraint-satisfaction
  problem with many variables (use Z3) or a system of recursive
  predicates (use Prolog).
- **Survey reference**:
  [`mathematical_reasoning.md`](../research/symbolic-reasoning-survey-2026-06-17/mathematical_reasoning.md).

### `prolog_query` — SWI-Prolog with in-memory program

- **Source-of-truth**: [`packages/lab-agent/src/lab/agent/tools/prolog_query.py`](../../packages/lab-agent/src/lab/agent/tools/prolog_query.py).
- **Authority**: ``side_effect="read"``. *Hard constraint*:
  ``consult/1``, ``use_module/1``, ``shell/1``, ``process_create/3``,
  ``open/3-4``, ``see/1``, ``tell/1``, ``load_files/1``, and
  ``ensure_loaded/1`` are rejected at the tool boundary by a directive
  filter. Only in-memory predicates are allowed. If the survey or a
  future ADR opens external knowledge to Prolog, that's a
  ``side_effect="external_read"`` upgrade and lives behind a
  feature-flag tool name (e.g. ``prolog_query_with_kb``), not a flag on
  this one.
- **Surface**: facts/rules + a single goal, returns
  ``{bindings: list[dict[str, str]], status, error, timed_out}``.
  Solutions capped at 50; wall-clock cap 30 s.
- **Pick it when**: family-tree style multi-hop reasoning, rule-based
  inference where the rules are short and finite (kinship, tax-bracket
  routing, eligibility logic, simple ontology traversal), exploring a
  finite search space via backtracking, prototyping a Datalog query
  before deciding whether to invest in a graph DB.
- **Don't pick it when**: the rule base is large (>50 clauses) — the
  per-call wall-clock cap will hurt and a real KG store is the right
  next step; or the problem is genuinely arithmetic (use Z3 or SymPy).
- **Survey reference**:
  [`first_order_logic.md`](../research/symbolic-reasoning-survey-2026-06-17/first_order_logic.md),
  [`knowledge_graphs.md`](../research/symbolic-reasoning-survey-2026-06-17/knowledge_graphs.md).

### Lean horizon — *out of scope this milestone*

Lean 4 + LLM (the AlphaProof lineage) is the right backend for formal
theorem proving and large algebraic structures. The lab does not ship
a `lean_check` tool in this milestone. Master plan §6 row 5 marks it as
a 2-week effort with a 3+ month horizon, gated on:

1. A lab finding that a Lean-shaped task class is on the deployable
   path (currently no body has Lean in its job description).
2. Sandbox image with Lean 4 + mathlib4 cache: that's a multi-GB
   dependency the gVisor image currently doesn't carry.

Survey reference:
[`theorem_proving.md`](../research/symbolic-reasoning-survey-2026-06-17/theorem_proving.md).

**Routing rule in the meantime**: if a task genuinely demands a formal
proof, the agent should write a natural-language sketch and flag the
gap in its trace ("would benefit from Lean here"). Do not pretend
SymPy/Z3 can verify equivalence under arbitrary algebraic structures.

## How the body's planner consults this runbook

1. Read the LLM's draft plan.
2. For each step that involves "solving" or "computing" something, run
   the TL;DR table top-to-bottom. The first match is the tool the
   step should delegate to.
3. If the step matches no row, leave the step as plain LLM reasoning
   and add a one-line trace note ("no symbolic backend chosen because
   X").
4. Authority-union: per the
   [authority-union runbook](authority-union-trust-pattern.md), adding
   any of these three tools never *raises* the composition tier above
   the maximum already-present node. A `read`-tier body that calls a
   `write_local` sub-agent and `z3_solve` is still `write_local` —
   not `read + read + write_local = write_local`. Confirm against the
   sub-agent inventory before declaring a composition's tier.

## Sandbox provisioning

- Z3 + SymPy ship as Python packages, declared in
  `packages/lab-agent/pyproject.toml`. No image work beyond `uv sync`.
- SWI-Prolog requires the host binary on PATH. On Fedora:
  ``sudo dnf install pl`` (the Fedora package name is ``pl``, version
  ``9.2.9`` as of 2026-06-17). The gVisor sandbox image must include
  ``swi-prolog`` for the tool to be usable inside the sandbox; the host
  binary is sufficient for the unit-test harness which runs on the
  host directly.
- Tests skip cleanly when ``swipl`` is not on PATH (see
  [`tests/unit/agent/test_prolog_query.py`](../../tests/unit/agent/test_prolog_query.py)).

## Related work

- Master plan §6: [`docs/plans/master-2026-06-17.md`](../plans/master-2026-06-17.md)
  rows 1-2 (Z3 + SymPy) — landed in this milestone. Row 3 (Logic-LM
  EXP pre-reg) is the next step; row 5 (Lean) is the long-term horizon.
- ADR-013 (side-effect authorization): all three tools are
  ``side_effect="read"``.
- ADR-014 (composition): tools are leaves in the composition graph;
  the runbook's "use" rule applies wherever a body includes them in
  its tool list.
- [Authority-union trust pattern](authority-union-trust-pattern.md):
  why "max" is the right aggregator for composition tier.
