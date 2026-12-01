---
doc_id: adr-045-reflexion-wrapper
title: 'ADR-045: Reflexion wrapper — body-decorator + run_with_reflexion helper that turns any body into iterative reflect-on-fail with a binary evaluator'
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
- reflexion
- bodies
- composition
- verifier
- memory
- nygard
- adr-031-supersedes
depends_on:
- kind: doc
  target: adr-008-result-trust-lifecycle
- kind: doc
  target: adr-009-scoreboard-objective
- kind: doc
  target: adr-014-composition-multi-agent
- kind: doc
  target: adr-030-episodic-memory-store
- kind: doc
  target: adr-031-reflexion-harness
- kind: doc
  target: adr-039-agent-containerization-invariant
- kind: doc
  target: adr-042-verifier-grounded-emission
- kind: doc
  target: f-036-exp-047-sandbagging-gap
- kind: doc
  target: f-037-exp-047b-confound-confirmed
- kind: code
  target: packages/lab-platform/src/lab/platform/composition.py
- kind: code
  target: packages/lab-platform/src/lab/platform/memory_store.py
- kind: code
  target: packages/lab-bodies/src/lab/bodies/verifier/
- kind: code
  target: packages/lab-bodies/src/lab/bodies/research_assistant/
- kind: doc
  target: adr-029-lean-4-integration
- kind: doc
  target: adr-036-z3-smt-integration
- kind: doc
  target: adr-037-sympy-integration
- kind: doc
  target: adr-038-hypothesis-property-based-testing
- kind: doc
  target: exp-053-research-assistant-mvp
---

# ADR-045: Reflexion wrapper

Date: 2026-06-20
Status: accepted (2026-07-08) — de facto: lab.platform.reflexion decorator + run_with_reflexion landed (supersedes ADR-031's Stage shape). verifier_battery default-evaluator wiring + EXP-055 remain follow-ups.
Deciders: Matt Rachlin
Supersedes (in shape, not intent): ADR-031 (Reflexion harness as a
composition `Stage` subclass) — the substance of ADR-031 lands here as
a decorator + helper rather than a stage class because the surveyed
2025-26 implementations (LangGraph, OpenAI Agents SDK, the reference
Reflexion repo) all converged on a wrap-the-body pattern that the
`Stage` ABC in `composition.py` does not need to grow to host.

## Context

[The Reflexion paper (Shinn et al., NeurIPS 2023)](https://arxiv.org/abs/2303.11366)
is **verbal reinforcement learning**: an Actor attempts a task, an
Evaluator scores the trajectory with a real signal (unit test, judge,
verifier), a Self-Reflection module writes a short post-mortem to an
episodic buffer, and the next attempt runs with the post-mortem
prepended to context. No weight updates. Reported gains: HumanEval
91% pass@1 vs 80% GPT-4 base; AlfWorld 130/134 vs 108/134 ReAct;
HotPotQA +20pp over CoT — full numbers per
`docs/research/rag-context-survey-2026-06-20/07-reflexion-cove.md`.

The survey item flagged Reflexion as the **#1 pick for this lab**
because the lab's verifier stack — `lean_check` (ADR-029),
`z3_solve` (ADR-036), `sympy_eval` (ADR-037),
`hypothesis_check` (ADR-038), composed in the
`lab.bodies.verifier_battery` body — is a perfect Evaluator:
**real binary pass/fail, not LLM-as-judge**. The published Reflexion
work used unit tests as the Evaluator on HumanEval; the lab's
verifier_battery generalizes that to math, logic, code-property, and
theorem domains with the same binary signal. F-036/F-037 make the
LLM-judge fragility concrete: a reasoning-trained judge can collapse
the trained CoT surface and produce noisy pass/fail. The verifier
battery sidesteps that confound by construction.

ADR-031 (2026-06-18) opened the file on this work and sketched a
`Stage`-subclass shape. Two things changed since:

1. **ADR-042 (2026-06-20)** introduced the verifier-grounded emission
   contract and the `verifier_battery` body. ADR-031's "judge produces
   the reflection" is now better split into two slots: a **binary
   evaluator** (verifier_battery, returns `(passed, critique)`) and an
   optional **reflection generator** (a separate LLM call that
   converts the critique into a lesson). The two-slot shape was not
   on the table when ADR-031 was authored.
2. The 2026-06-19 EXP-053 work landed `research_assistant` as the
   first production-shaped body and ADR-039 made containerization
   non-negotiable. A decorator that wraps any body without modifying
   it composes cleanly with both — it does not need the body to
   inherit from a `Stage` ABC, and it preserves the body's
   container_spec because the decorator runs inside the same
   container as the body.

ADR-031 marked the substance ("on every failed attempt, the body
asks why and stores the reflection") and the dependency on the
memory store (ADR-030). ADR-045 ships the concrete API in the shape
the lab now wants and points ADR-031 at this file.

## Decision

**Reflexion is a body decorator.** The platform exposes:

- `@reflexion(evaluator, max_loops=3, ...)` — decorator that wraps any
  body callable into iterative reflect-on-fail.
- `run_with_reflexion(body, input, evaluator, max_loops, ...)` —
  async helper for the same loop without using the decorator syntax
  (useful when the body callable is constructed dynamically from a
  factory, or when the caller needs to pass per-call kwargs that a
  decorator binding can't reach).
- `ReflexionConfig` dataclass — frozen knobs (`max_loops`,
  `critique_template`, `prepend_strategy`, `episodic_role`,
  `episodic_agent`, `store_each_attempt`).
- `ReflexionResult` dataclass — `final_output`, `passed`,
  `loops_run`, `attempts: list[ReflexionAttempt]`, `total_critique`,
  `error` (and `ok` property).
- `ReflexionAttempt` — per-loop record `(loop_index, output,
  passed, critique, evaluator_error)`.

**`verifier_battery` is the canonical default evaluator.** The
decorator's signature is `evaluator: Evaluator`, where `Evaluator`
is the protocol `Callable[[Input, Output], (passed, critique)]` —
synchronous OR async. The default wiring in
`lab.bodies.verifier_battery.as_reflexion_evaluator()` returns an
evaluator that runs the body's output through the verifier battery
and reduces the per-tool verdicts into `(all_verified, formatted
critique)`. Callers can substitute any other binary evaluator (unit
test runner, `lean_check` alone, a heuristic, an LLM judge for
non-formal domains) — the contract is the same.

**The loop:**

1. `attempt 0`: run `body(input)` → `output_0`.
2. Run `evaluator(input, output_0)` → `(passed_0, critique_0)`.
3. If `passed_0`: return early with `passed=True`, `loops_run=1`.
4. Else: format `critique_0` via `critique_template`, **prepend** it to
   `input` (or to a context field; see `prepend_strategy`), and run
   `body(input_with_critique)` → `output_1`. Write a `failure`-role
   entry to episodic memory (`memory_store.remember(agent, role,
   content)`) with the critique + the failed output excerpt.
5. Repeat up to `max_loops` total attempts (default 3 = one initial
   attempt + up to two reflect-and-retry passes). On the final
   failing attempt, write a `reflection`-role entry summarising the
   sequence so a future call can `recall(agent, query)` it.
6. Return `ReflexionResult` carrying every attempt's output +
   critique + the final verdict.

**Episodic-memory integration (ADR-030 / ADR-031 §"Episodic
recall"):** every failed attempt's critique is written to the lab's
episodic store via `lab.platform.memory_store.remember`. The decorator
takes `episodic_agent` (the LAR actor name to attribute writes to;
defaults to the wrapped body's `__qualname__`) and `episodic_role`
(defaults to `"failure"` for per-attempt writes, with a final
`"reflection"` summary at loop end). On a subsequent call to the
same wrapped body, the caller MAY prepend `memory_store.recall(
agent, query=input, k=3)` to inject prior reflections — this is
ADR-031's across-trial learning, opt-in via
`recall_prior=True` on the decorator (default OFF so first-time
callers get a deterministic single-call loop without surprise
cross-call dependencies).

**Container posture (ADR-039):** the decorator runs **inside the
wrapped body's container**. It does not introduce a new agent or new
tool surface — it only wraps a Python callable in a loop and writes
to the lab's Postgres memory store. The wrapped body's
`# CONTAINER_SPEC:` declaration is the operative one. The decorator
itself carries no container_spec.

**Trust posture (ADR-008):** `ReflexionResult.passed=True` rolls
forward to `result_trust=verified` **only if the evaluator is a
verifier-stack call** (not an LLM judge). The decorator records the
evaluator name in `ReflexionResult.evaluator_name` so the trust
lifecycle gate downstream can read it. An LLM-judge evaluator
produces at most `result_trust=validity_passed` — the lab keeps
the F-036/F-037 calibration discipline.

### Decorator signature

```python
def reflexion(
    *,
    evaluator: Evaluator,
    max_loops: int = 3,
    critique_template: str = DEFAULT_CRITIQUE_TEMPLATE,
    prepend_strategy: PrependStrategy = "prefix_user",
    episodic_agent: str | None = None,
    episodic_role: EpisodicRole = "failure",
    store_each_attempt: bool = True,
    recall_prior: bool = False,
    recall_k: int = 3,
    early_exit_on_pass: bool = True,
) -> Callable[[Body], Body]: ...
```

### Critique template (default)

The critique returned by the evaluator is a free-form string. The
decorator wraps it in a uniform header so the wrapped body's prompt
can pattern-match on it, and so the episodic-store entries are
self-describing:

```text
[reflexion: attempt {loop_index} failed]
{critique}
[reflexion: revise the prior answer and try again]
```

The header is stable across attempts; the body only sees the
critique change. `critique_template` is a format string with
`{loop_index}` and `{critique}` placeholders — callers may
substitute (e.g. to include `{prior_output_excerpt}` for richer
context, or to reflect-in-foreign-language for cross-lingual EXPs).

### Prepend strategies

`prepend_strategy` controls where the formatted critique lands in
the input for the next attempt:

- `"prefix_user"` (default): treat `input` as a string and
  concatenate `formatted_critique + "\n\n" + input`. The simplest
  wiring; works for any body whose input is a single user-message
  string.
- `"prefix_dict_field"`: treat `input` as a dict and concatenate
  into the field named by `dict_field` (defaults to `"input"`).
  For dict-shaped body inputs.
- `"append_context"`: treat `input` as a dict, look up (or create)
  a `"context"` list, and **append** the critique as a new entry
  (preserves the original input verbatim, useful when the body
  has a fixed input contract and the critique should be a side
  channel).
- `"custom"`: caller passes a `prepend_fn: Callable[[Input,
  str], Input]` — the decorator calls it. Full escape hatch.

### NOT in scope for v0

- **Multi-evaluator ensembles** (run >1 evaluator, aggregate). The
  caller composes evaluators externally (a wrapper evaluator that
  calls two and AND-reduces) — the decorator stays single-evaluator
  to keep the contract clean.
- **Branching / search** (multiple parallel reflections per loop,
  pick the best). That's a different pattern (tree-search /
  Reflexion-T per the literature); the decorator is linear and
  deterministic.
- **In-decorator critic LLM call.** The "ask a judge why it failed"
  call is the **evaluator's** job, not the decorator's. Callers
  who want a richer critique compose a verifier-then-judge
  evaluator outside the decorator (the survey's CoVe + Reflexion
  composition pattern). The decorator does not call any LLM
  directly.
- **Cross-call gradient.** `recall_prior=True` injects prior
  reflections but the loop within one call is independent — there
  is no shared state across `run_with_reflexion` calls beyond the
  episodic store.

## Consequences

**Positive:**

1. **Verifier-stack-shaped from day one.** The decorator's default
   evaluator is the verifier_battery body, whose verdicts are real
   pass/fail. The survey numbers for Reflexion on tasks with real
   verifiers (HumanEval +11pp, AlfWorld +22pp) are the regime the
   lab is in — math, logic, code-property, theorem-proving.
   LLM-judge evaluators are supported but flagged in the trust
   posture above.
2. **Any body, no inheritance.** `@reflexion(...)` wraps any
   `Callable[[Input], Output]`. `research_assistant` (EXP-053),
   `theorem_prover`, `logic_lm`, `dspy_compile_target`, the
   verifier-battery driver itself — all can be wrapped without
   modifying their internals. Mirrors `lab.platform.composition`'s
   pure-callable contract.
3. **Episodic memory closes the loop.** ADR-030's store gets its
   first production consumer. The `recall_prior` opt-in keeps the
   default deterministic while exposing the across-trial learning
   path for follow-on EXPs.
4. **ADR-031 graduates.** ADR-031's substance ships in a
   convergent industry shape (decorator) rather than a bespoke
   `Stage` subclass. The `Stage`-class shape in `composition.py`
   does not grow.
5. **Container neutrality.** No new container_spec, no new MCP tool.
   The decorator is pure Python wrapping pure Python.
6. **Pre-registration shape.** EXP-054 (or EXP-055 if there's a
   collision — see EXP-NNN below) preregisters a clean A/B:
   1-shot baseline vs 3-loop Reflexion at deepseek-r1-7b on the
   lab-self research-assistant suite. Clean H1 (+8pp accuracy)
   and H2 (avg loops-to-pass ≤ 1.8) gates.

**Negative / cost:**

1. **Token cost: ~3-10× single-shot** per the survey. Mitigation:
   `max_loops=3` default; `early_exit_on_pass=True` default. On
   the L1 deepseek-r1-7b the wall-clock cost is the dominant
   constraint, not dollars.
2. **Evaluator-signal-strength dependency.** Reflexion's gains
   shrink when the evaluator's signal is weak; on open-ended
   generation Reflexion is basically self-talk. Mitigation:
   the lab's default evaluator (verifier_battery) is binary and
   real, not LLM-judge. EXP-054's H1 explicitly tests the gain on
   verifier-grounded accuracy, not LLM-judge accuracy.
3. **No automatic critique improvement.** The decorator passes the
   evaluator's critique verbatim. If the verifier_battery's
   critique formatter is uninformative ("3 of 5 claims refuted"
   without naming which), the body can't learn from it. Mitigation:
   ADR-042 §"Output schema" already gives per-claim
   `verdict + evidence + verifier`; the
   `as_reflexion_evaluator()` adapter formats those into a
   readable critique string. F-NNN follow-on if critique quality
   is the bottleneck.
4. **Cross-call interference (when `recall_prior=True`).** Prior
   reflections in the episodic store can poison later calls if
   the suite has drift between calls (e.g. retrieval over a doc
   that has since been re-embedded). Mitigation: opt-in default
   OFF; `episodic_agent` lets the caller scope writes to a
   per-EXP namespace so the production agent's memory is not
   polluted by experimental runs.
5. **Loop divergence on a wrong evaluator.** If the evaluator is
   wrong (false positives), the loop exits early with `passed=True`
   on a wrong output. Mitigation: evaluator correctness is its
   own concern (verifier_battery is the lab's most-tested
   evaluator; F-037 is the warning shot for LLM-judge
   evaluators). The decorator does NOT defend against evaluator
   bugs.
6. **ADR-031 status churn.** ADR-031 stays `proposed` and gets a
   "Superseded-in-shape-by ADR-045" header pointing here; the
   prior `Stage`-subclass sketch is retained as historical
   context for why the decorator shape won. No code is removed
   because no code was ever written against ADR-031.

## Alternatives considered

- **Reflexion as a `Stage` subclass (ADR-031's original shape).**
  Rejected for v0: requires every body to grow a stage interface
  to be wrappable, and the lab's bodies converged on plain
  Python callables (the `composition.py` `Stage` is a `Callable`
  type alias). The decorator shape is strictly more general.
- **Reflexion as a sweep-runner cell type.** Rejected: confines
  Reflexion to sweep dispatch, blocks production use of a
  Reflexion-wrapped body in `research_assistant` calls outside
  a sweep. Plus the sweep runner already has cell-side
  registration for any body; wrapping the body BEFORE
  registration is a one-line change versus adding a sweep
  primitive.
- **Reflexion via prompt engineering only (in-body try/retry
  via system prompt).** Rejected: scattered policy, no
  episodic memory, no evaluator separation, no shared
  contract for the trust lifecycle. The decorator gives one
  named place to enforce all of those.
- **Tree-search over reflections (Reflexion-T variant).**
  Rejected for v0; deferred. Linear deterministic loop first,
  branching loop after a clean EXP-054 readout.
- **Reflexion + CoVe composition baked into the decorator.**
  Rejected: CoVe is per-turn (factored verification questions);
  Reflexion is across-turns (retry on fail). Composing them is
  caller-side: wrap the body in CoVe first, then in Reflexion.
  Keeping the decorator single-purpose is cheaper to reason
  about.

## References

- [Reflexion: Language Agents with Verbal Reinforcement Learning (Shinn et al., NeurIPS 2023)](https://arxiv.org/abs/2303.11366)
- [Reflexion reference implementation (noahshinn/reflexion)](https://github.com/noahshinn/reflexion)
- `docs/research/rag-context-survey-2026-06-20/07-reflexion-cove.md`
- ADR-008 — trust lifecycle (this ADR threads `result_trust`).
- ADR-009 — scoreboard objective (per-tier gates).
- ADR-014 — composition primitives (decorator composes with `pipeline`
  / `agent_as_tool` / `explore_then_verify`).
- ADR-030 — episodic memory store (the substrate writes land in).
- ADR-031 — Reflexion harness (predecessor; superseded-in-shape).
- ADR-039 — agent containerization invariant (decorator is
  container-neutral).
- ADR-042 — verifier-grounded emission (the verifier_battery body the
  default evaluator wraps).
- F-036 / F-037 — LLM-judge fragility findings (motivation for the
  trust-posture caveat).
- EXP-054 (this commit) — first Reflexion EXP on research_assistant.
