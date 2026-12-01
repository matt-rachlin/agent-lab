---
doc_id: adr-038-hypothesis-property-based-testing
title: 'ADR-038: Hypothesis integration — property-based code-verification tool primitive'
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
- hypothesis
- property-based-testing
- tools
depends_on:
- kind: doc
  target: adr-013-action-authorization
- kind: doc
  target: adr-029-lean-4-integration
- kind: doc
  target: adr-036-z3-smt-integration
- kind: doc
  target: adr-037-sympy-integration
- kind: code
  target: packages/lab-agent/src/lab/agent/tools/hypothesis_check.py
- kind: doc
  target: adr-009-scoreboard-objective
- kind: doc
  target: f-036-exp-047-sandbagging-gap
- kind: doc
  target: f-037-exp-047b-confound-confirmed
---

# ADR-038: Hypothesis property-based testing

Status: accepted
Date: 2026-06-19
Deciders: Matt Rachlin

## Context

Lean (ADR-029), Z3 (ADR-036), and SymPy (ADR-037) cover formal
verification for math, logic, and algebra. The remaining slot in the
"agent emits a claim, tool verdicts deterministically" pattern is
**code correctness**: an agent emits a Python function and claims a
property holds (e.g., "this sorting function is correct", "this
parser is idempotent"). LLM judgment of code correctness is the
exact failure mode F-036 / F-037 surfaced in a different domain —
plausible-looking output that doesn't actually hold under adversarial
inputs.

Hypothesis is the standard tool: the agent writes a property,
Hypothesis tries thousands of random inputs (with shrinking to a
minimal counterexample), returns refuted-with-input or held-after-N.
It's not proof (probabilistic) but the verdict shape matches the
ADR-029 pattern: agent can't fake it, the result is objective.

`hypothesis_check` ships in this commit at
`packages/lab-agent/src/lab/agent/tools/hypothesis_check.py`. Smoke
verified — 3/3 verdicts (refutes false claim, holds true claim,
holds commutativity).

## Decision

Hypothesis is ratified as a **tool primitive** with the contract:

```python
hypothesis_check(
    function_source: str,
    property_body: str,
    *,
    arg_names: str = "x",
    strategy_source: str = "",
    strategy_call: str = "st.integers()",
    n_examples: int = 200,
    timeout_sec: int = 15,
) -> dict
```

Classification (per ADR-013):

- **`side_effect = "external_read"`** — the agent's emitted code runs
  in a subprocess with a per-call `TemporaryDirectory` cleanup. Same
  isolation pattern as `lean_check`. No persistent filesystem
  touches; no network.
- **Authorization**: any actor allowed `external_read` may call it.

Soft-degrade contract (always returns a clean dict; never raises):

- `hypothesis` not importable in the worker → `{status: "unavailable",
  reason: "hypothesis missing"}`.
- SyntaxError in the emitted code → `{status: "parse_error",
  error: <msg>}`.
- Refuted by Hypothesis → `{status: "refuted", verified: False,
  counterexample: <repr>}`.
- Held after `n_examples` → `{status: "held", verified: True,
  n_examples: N}`.
- Wall-clock timeout → `{status: "timed_out", verified: False}`.
- `timeout_sec` is bounded `[1, MAX_TIMEOUT_SEC=60]`; `n_examples`
  bounded `[1, 5000]`.

Deployment posture:

- Hypothesis ships via the `hypothesis` PyPI package (currently
  6.152.9). Already in the lab venv.
- The tool is a primitive. A future `code_verifier` body (Phase 2)
  may wrap it with retrieval + iteration; the primitive surface
  stays stable.

ADR-009 amendment hook:

- A `property_correctness` scoreboard tier is opened in ADR-009
  amendment 2026-06-19 (same commit). The rubric is `status="held"`
  after a per-EXP-specified `n_examples` (typically 1000+ for a
  deployable claim). Refuted findings cap at importance 5; held
  findings can ship at importance 7 with the n_examples + property
  statement as evidence link.

## Consequences

- **Easier**: agent-emitted code claims become deterministically
  checkable. EXP claims like "this MIPRO-compiled parser is
  idempotent" become Hypothesis-verifiable instead of LLM-judged.
- **Easier**: the verification stack now spans the four canonical
  slots — math (Lean), logic (Z3), algebra (SymPy), code
  (Hypothesis).
- **Harder**: probabilistic verdicts need careful pre-reg framing —
  "held" at N=1000 is NOT proof, just absence-of-refutation in
  that range. Findings citing Hypothesis must declare `n_examples`
  explicitly.
- **Risk**: Hypothesis's shrinker can leak through the sandbox by
  hitting `os.system` in agent-emitted code. The per-call subprocess
  + `TemporaryDirectory` cleanup limit damage; an explicit
  `seccomp` profile would tighten this further (followup).

## Considered alternatives

- **pytest fixtures alone** — no random-input exploration, doesn't
  catch the same failure modes Hypothesis does. Inferior for this
  use case.
- **PropTest (Rust crate)** — same shape as Hypothesis, different
  ecosystem. Python is lab's primary language; Hypothesis is the
  right Python pick.
- **Skip the ADR + leave as ad-hoc tests** — rejected. The pattern
  ADR-029 / 036 / 037 established demands a coherent
  property-correctness slot; Hypothesis fills it.

## Cross-reference

- ADR-029 — Lean 4 (math).
- ADR-036 — Z3 (logic).
- ADR-037 — SymPy (algebra).
- ADR-009 — scoreboard objective + `property_correctness` tier
  amendment 2026-06-19.
- ADR-013 — action authorization; `side_effect="external_read"`.
- `packages/lab-agent/src/lab/agent/tools/hypothesis_check.py` —
  implementation.
