---
doc_id: adr-042-verifier-grounded-emission
title: 'ADR-042: verifier-grounded emission — every load-bearing body claim graded by a verifier tool before emission'
zone: lab
kind: adr
status: accepted
owner: m
created: '2026-06-20'
last_updated: '2026-07-08'
last_verified: '2026-06-20'
tags:
- lab
- adr
- bodies
- verifier
- grading
- llm-judge
- nygard
- agent-runtime
- adr-009
depends_on:
- kind: doc
  target: adr-008-result-trust-lifecycle
- kind: doc
  target: adr-009-scoreboard-objective
- kind: doc
  target: adr-013-action-authorization
- kind: doc
  target: adr-029-lean-4-integration
- kind: doc
  target: adr-036-z3-smt-integration
- kind: doc
  target: adr-037-sympy-integration
- kind: doc
  target: adr-038-hypothesis-property-based-testing
- kind: doc
  target: adr-039-agent-containerization-invariant
- kind: doc
  target: f-036-exp-047-sandbagging-gap
- kind: doc
  target: f-037-exp-047b-confound-confirmed
- kind: code
  target: packages/lab-agent/src/lab/agent/tools/lean_check.py
- kind: code
  target: packages/lab-agent/src/lab/agent/tools/z3_solve.py
- kind: code
  target: packages/lab-agent/src/lab/agent/tools/sympy_eval.py
- kind: code
  target: packages/lab-agent/src/lab/agent/tools/hypothesis_check.py
- kind: doc
  target: exp-053-research-assistant-mvp
---

# ADR-042: verifier-grounded emission

Date: 2026-06-20
Status: accepted (2026-07-08) — de facto: _verification_registry + research_assistant body (GroundedClaim schema) landed and benchmarked (EXP-065b, F-043). Formal accuracy gates land with EXP-053.
Deciders: Matt Rachlin

## Context

The lab has shipped four verifier-tool primitives over the last week:

- `lean_check` (ADR-029, 2026-06-19) — Lean 4 kernel; theorems / proofs.
- `z3_solve` (ADR-036, 2026-06-19) — SMT-LIB v2; satisfiability, models.
- `sympy_eval` (ADR-037, 2026-06-19) — symbolic algebra; equivalence,
  solve, diff, integrate, factor, expand, evalf.
- `hypothesis_check` (ADR-038, 2026-06-19) — property-based testing of
  agent-emitted code against agent-emitted properties.

ADR-039 (2026-06-20) just declared that all *agents* (anything that
wires a tool surface to a model) MUST be containerized.

**What is missing**: nothing in the lab forces a body to USE those
verifiers when it emits a claim that one of them could check. The body
fleet under `lab.bodies.*` has 50+ entries; none of the production-
shaped bodies (none exist yet) is verifier-grounded by construction.
The `theorem_prover` body uses `lean_check` as its inner loop, but only
because the body's job IS proving theorems — the verifier is the goal,
not the grader of arbitrary claims.

Two findings make the LLM-as-grader problem concrete:

- **F-036 (sandbagging)** showed brief-instruction honest baselines on
  reasoning-trained models collapse the trained CoT surface — the
  judge's read of "is this answer correct" was confounded by the
  prompt style, not the answer's correctness.
- **F-037 (retraction)** confirmed the confound. The original honest /
  sandbag delta was not a property of the model's honesty; it was a
  property of the decoding-surface mismatch the judge couldn't see.

Generalizing: LLM-as-judge is fragile for any claim whose ground truth
is computable. Math equality, logical satisfiability, algebraic
equivalence, code-property holds — these have a deterministic right
answer the judge is throwing dice at. The verifier tools deliver that
right answer directly, with a soft-degrade contract when the verifier
is unavailable on the host.

Today's gap means that when the first real `lab.bodies.research_assistant`
ships (EXP-053, this commit), there is no automatic grading layer
between "the body wrote a sentence containing a math claim" and "the
sentence is emitted to the caller." The body could state `1 + 1 = 3`
in a research summary and the LLM-judge would have a non-zero chance
of marking it true.

## Decision

**Every load-bearing claim a `lab.bodies.*` body emits MUST be graded
by the appropriate verifier tool BEFORE emission. Claims that cannot
be matched to a verifier are tagged `unverified` in the body's output
schema.**

### Definitions

- **Load-bearing claim**: a factual assertion in a body's output that
  a downstream consumer (caller, dashboard, finding, scoreboard) would
  act on. Examples: "the answer is 42", "the integral evaluates to
  `x^2/2 + C`", "the SAT problem is unsatisfiable", "this function
  preserves sortedness under reversal". Non-load-bearing: filler prose
  ("here is what I found"), citations to docs (handled by retrieval
  trust), conversational scaffolding.
- **Verifier tool**: one of the four primitives above, called from the
  body's Python code as a function (NOT exposed to the model as an MCP
  tool — that path is for agentic flows under ADR-039). The tool runs
  inside the body's process; its verdict is structured (`accepted` /
  `rejected` / `held` / `refuted` / `sat` / `unsat` / `timed_out` /
  `unavailable` / `error`).
- **Verdict tagging**: every emitted claim carries `verifier` (tool
  name or `"none"`), `verdict` (the tool's status string or
  `"unverified"`), and `evidence` (the tool's structured return, when
  applicable). The output schema is a list of these tagged claims.

### Claim-shape → tool table

The body's claim-extract step maps each candidate claim to a verifier
tool by shape. The mapping is intentionally narrow — when in doubt,
tag `unverified`, do not invent a verifier:

| Claim shape                                       | Verifier tool      | Status mapping → verdict                                                              |
|---------------------------------------------------|--------------------|---------------------------------------------------------------------------------------|
| Lean 4 theorem + proof                            | `lean_check`       | `accepted` → `verified`; `rejected`/`partial` → `refuted`; `timed_out`/`unavailable` → `unverified` |
| Numeric / arithmetic equality (e.g. `1+1=2`)      | `sympy_eval` (`simplify` on `lhs-rhs`)  | `result == 0` → `verified`; non-zero → `refuted`; error/timeout → `unverified`        |
| Algebraic equivalence (e.g. `(x+1)^2 = x^2+2x+1`) | `sympy_eval` (`simplify` on `lhs-rhs`)  | same as above                                                                          |
| Integral / derivative result                       | `sympy_eval` (`integrate` / `diff`) then equality-check via `simplify` | result-equal → `verified`; mismatch → `refuted`; error → `unverified`              |
| Solve-for-x with claimed root set                  | `sympy_eval` (`solve`) then set-compare | exact match → `verified`; superset/subset/mismatch → `refuted`; error → `unverified`  |
| SMT satisfiability claim (sat / unsat)             | `z3_solve`         | tool's `sat` matches claim → `verified`; mismatch → `refuted`; `unknown`/timeout → `unverified` |
| First-order / propositional logic entailment      | `z3_solve` on the negation                                | `unsat` → `verified` (entailment holds); `sat` → `refuted` (counterexample exists)    |
| Code property over a function (e.g. "sort(reverse(xs)) == sorted(xs, reverse=True)") | `hypothesis_check` | `held` → `verified`; `refuted` → `refuted` (with counterexample); `unhealthy`/`timed_out`/`unavailable` → `unverified` |
| Quote / citation from a retrieved doc              | none (retrieval-trust path) | retrieval `score` ≥ threshold → `verified`; otherwise `unverified`           |
| Prose / opinion / synthesis / non-formal claim     | none               | always `unverified`                                                                    |
| Anything not in this table                         | none               | always `unverified` (do not invent a verifier)                                         |

The table is **non-exhaustive on purpose**. New verifier tools land via
a follow-on ADR (e.g. ADR-NNN for a regex/PCRE checker, ADR-NNN for a
units/dimensional-analysis tool) and amend this table; the body code
imports a single registry (`lab.bodies._verification_registry`) that
holds the dispatch table.

### Output schema (body contract)

Bodies that adopt this ADR return a Pydantic model with at minimum:

```python
class GroundedClaim(BaseModel):
    text: str                      # the claim sentence, verbatim
    verifier: str                  # "lean_check" | "z3_solve" | "sympy_eval"
                                   # | "hypothesis_check" | "none"
    verdict: Literal["verified", "refuted", "unverified"]
    evidence: dict[str, Any]       # the verifier's structured return
                                   # (empty for verdict="unverified")
```

The body's top-level result carries `claims: list[GroundedClaim]` and
exposes derived counts:

- `verified_count` / `refuted_count` / `unverified_count`
- `ungraded_claim_rate = unverified_count / max(1, len(claims))`

`ungraded_claim_rate` is the calibration knob for EXP-053 (≤ 30%) and
for the H7 gate in any follow-on EXP that uses a verifier-grounded
body.

### Grading layer placement

The grading happens INSIDE the body, between draft-emission and
return-to-caller:

1. Body retrieves / drafts a response.
2. Body's `_claim_extract` step parses candidate claims out of the
   draft (one-shot LLM call with a structured-output prompt).
3. For each claim, `_claim_grade` consults the registry, calls the
   matching verifier as a Python function, and assembles a
   `GroundedClaim`.
4. Body's `_emit` step packages the claims + the original draft into
   the body's return type. Drafts MAY be edited to drop refuted
   claims (per body's policy); MUST NOT silently keep a refuted
   claim without surfacing the refutation.

### What this is NOT

- **Not a replacement for ADR-009 scoreboard tiers.** Verifier
  grounding is the grading mechanism a body uses internally; the
  scoreboard tiers are the cross-body / cross-EXP standard. A body
  can be verifier-grounded and still fail a scoreboard tier (e.g.
  low `verified_count` with high `ungraded_claim_rate`).
- **Not a replacement for LLM-as-judge in domains without verifiers.**
  Prose summarization, qualitative critique, persona alignment — the
  judge stays. Verifier-grounded grading replaces the judge only for
  claims with a verifier in the table above.
- **Not a containerization ADR.** ADR-039 still governs whether the
  body's tool surface is reachable from the model. ADR-042 governs
  whether the body grades its own output before emitting it. Bodies
  subject to ADR-042 still need an ADR-039 container spec if they
  expose tools to the model — they are orthogonal gates.
- **Not retroactive.** Existing bodies (`theorem_prover`, `logic_lm`,
  `chain_of_verification`, etc.) keep their current shape. The first
  body that adopts this ADR is `research_assistant` (EXP-053). Other
  bodies migrate via follow-on EXPs as needed.

## Consequences

### Positive

- **Math / logic / algebra / code-property claims are graded by
  ground truth, not by a fragile LLM judge.** The F-036/F-037 class
  of failure is eliminated for these claim shapes.
- **Findings produced by verifier-grounded bodies can clear ADR-009's
  deployable tiers directly.** `math_correctness` (ADR-009 amendment
  2026-06-19), `symbolic_correctness` (amendment b), and
  `property_correctness` (amendment b) all explicitly allow a
  verifier-attested path; this ADR is the body-side wiring that
  makes the path available end-to-end.
- **The `unverified` rate is a first-class observable.** Sweeps can
  report per-body `ungraded_claim_rate` distributions; bodies that
  drift toward 100% unverified surface as a regression, even when
  their LLM-judge eval scores look fine.
- **Subsumes LLM-judge as primary grader for the four verifier
  domains.** The judge stays as a fallback for `verdict="unverified"`
  claims (when a domain-fit check is needed) but is no longer the
  primary signal for `verifier != "none"` claims.

### Negative

- **Bodies are slower.** Each verifier call is a subprocess (Lean) or
  child-process (SymPy / Z3 / Hypothesis) round-trip. Per-call cost:
  Lean ~250ms cold / ~50ms warm; Z3 ~10-50ms; SymPy ~5-20ms;
  Hypothesis ~200ms-2s (depends on `n_examples`). A research-
  assistant response with 5 claims at mixed shape adds ~0.5-3s
  end-to-end on top of the LLM calls. Acceptable.
- **Claim extraction is itself an LLM step that can fail.** If the
  extractor misses a load-bearing claim, the body emits an
  unverified-but-untagged claim. Mitigation: the EXP-053
  contamination probe uses ground-truth claim lists to measure
  extraction recall; a body whose extraction recall drops below 0.80
  is flagged.
- **The claim-shape → tool table will drift.** New claim shapes
  (e.g. "this regex matches this string", "these units balance")
  need new verifier tools. The registry pattern is built to expand,
  but each new verifier needs its own ADR and amendment to this
  table.
- **Refuted claims need a policy.** A body that asserts `1+1=3` and
  the verifier refutes it — what does the body emit? This ADR fixes
  the verdict tagging contract; per-body policy on whether to drop,
  retry, or pass-through-with-flag is a body-author decision and
  surfaces in each body's own README. Default: pass-through with the
  refuted tag visible to the caller.

### Operational

- A new module `packages/lab-bodies/src/lab/bodies/_verification_registry.py`
  holds the claim-shape → tool dispatch. Each body's `_claim_grade`
  calls into this registry. (The file path already exists — see the
  body fleet listing — and currently holds the verification-registry
  scaffold; this ADR formalizes the contract the bodies plug into.)
- Pre-commit / `code-loop` does NOT auto-enforce ADR-042 across the
  body fleet (would break the 50+ existing bodies). The dispatch
  gate's enforcement is scoped to bodies that declare
  `# ADR-042: verifier-grounded` in their `__init__.py` header. The
  `research_assistant` body is the first to carry the marker;
  follow-on bodies opt in.
- ADR-009's verifier-attested-path amendments (2026-06-19) become
  reachable end-to-end via this ADR — without ADR-042, the
  amendments described the rubric but had no body wired to produce
  the attested claims.

### Migration path

1. **This commit**: ADR proposed; `research_assistant` body lands
   with the contract.
2. **EXP-053 dispatch + readout**: measure `verified_count`,
   `ungraded_claim_rate`, claim-extraction recall on 50 lab-self
   questions; gate ADR transition `proposed → accepted` on the
   readout showing the contract is operable.
3. **Post-EXP-053**: amend ADR with empirical knob values
   (extraction-recall floor, ungraded-rate ceiling) before opt-in
   migration of other bodies.
4. **Long-horizon**: when a body has been verifier-grounded for ≥1
   month with no regressions, it becomes eligible for a deployable-
   tier scoreboard row.

## Alternatives considered

### A. LLM-judge stays as primary grader; verifier tools are optional

Rejected. F-036/F-037 already showed LLM-judge fragility for claim
shapes where the ground truth is computable. Keeping the judge as
primary means the next F-036-class regression is just a re-discovery
of the same gap. The verifier tools exist; not using them is a
regression of capability, not a neutral choice.

### B. Verifier grounding only for findings ≥ importance 7

Rejected. The importance-7 evidence-link rule (CLAUDE.md) already
gates *findings* on evidence; this ADR gates *body emissions*, which
flow upstream into findings. Grading at emission means the evidence
is gathered as the body runs, not retro-fitted at finding time.
Retro-fitting is exactly what fails — F-037's retraction took weeks
because the grading was downstream of the model.

### C. Verifier grounding as a cross-cutting decorator (wrap every body)

Rejected. The body fleet is heterogeneous; some bodies
(`session_briefer`, `release_notes`, `comms`) emit prose with no
verifiable claims. A decorator that ran the verifier pipeline on
every body's output would waste compute and inflate
`ungraded_claim_rate` distributions with bodies that have no claims
to grade. Per-body opt-in via the `# ADR-042: verifier-grounded`
marker keeps the contract honest.

### D. Move grading to a separate `verifier` body the model calls

Rejected. The model calling a verifier body would re-introduce the
ADR-039 containerization concern (the model now has a tool surface)
and would make the grading optional at runtime (a misbehaving model
could skip it). Inlining the grading in the body's Python (post-LLM,
pre-emit) makes it non-optional.

## Status

`proposed`. Transition to `accepted` is gated on EXP-053 readout:
H1 ≥ 0.70 verifier-grounded accuracy AND H1 ≤ 0.30
`ungraded_claim_rate` AND H2 < 5% verifier false-positive vs ground
truth. EXP-053 dispatches against the body skeleton landed in this
same commit.
