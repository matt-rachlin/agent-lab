---
name: lab-body-author
description: Write a new body in lab.bodies.* — scaffolds `packages/lab-bodies/src/lab/bodies/<name>/` (init, body.py, prompts.py if applicable), registers in BODY_VERIFICATION posture map, declares verifier_stage if applicable, adds prior_memory kwarg per the 2026-06-19 convention, writes tests, runs code-loop, bumps the body-verification audit counts. Use when the user says "write a new body for X" / "promote Y into a body" / "scaffold lab.bodies.Z" — anything that adds a new body to the framework.
tools: [Read, Edit, Write, Bash, Grep, Glob]
---

# lab-body-author

## Trigger contract

Invoke when:
- User says "write a body for X" / "scaffold lab.bodies.<name>" / "promote <X> into a body."
- A finding's named followup promotes a one-off into the body framework (e.g., F-034's MIPRO-compiled critic became `lab.bodies.critic`).
- An EXP pre-reg names a new body as a dispatch dep.

Do NOT invoke for:
- Modifications to an existing body (regular Edit).
- Helper functions / utilities (those go in `lab.core` / `lab.platform`).
- Things that aren't "bodies" in the framework sense (composition glue belongs in composition_cell; sweep helpers go in lab-sweep).

## Pre-conditions

- The body's responsibility is clearly named (claim emitter / verifier-stage / orchestrator / etc.).
- A sibling body exists that can serve as the convention template.
- CWD in `/data/lab/code` or `~/lab/code`.

## Main task

1. **Choose the name + path.** Snake_case, descriptive. Path: `packages/lab-bodies/src/lab/bodies/<name>/`. Verify no collision: `ls packages/lab-bodies/src/lab/bodies/ | grep -i <name>`.

2. **Pick the sibling template** by shape:
   - Verifier-class → `lab.bodies.verifier` or `lab.bodies.critic` (today's MIPRO body).
   - Composition wrapper → `lab.bodies.plan_with_memory` (today's body — first Phase-2 composition).
   - Tool-loop / agent-class → `lab.bodies.agentless` (today's localize fix) or `lab.bodies.plan_then_execute`.
   - Aggregator → `lab.bodies.judge_ensemble`.
   - Symbolic → `lab.bodies.theorem_prover`, `lab.bodies.pddl_planner`, `lab.bodies.logic_lm`.

3. **Read the sibling fully** before writing. Match its file layout (init, body.py, prompts.py, tools.py if applicable), function signatures, error handling, and test fixture conventions.

4. **Apply the `prior_memory` convention** (today's followup C). Every claim-emitting body's entry-point signature should accept:
   ```python
   from lab.bodies._episodic_types import PriorMemory, format_prior_memory_preamble
   def <body_name>(*, ..., prior_memory: PriorMemory = None) -> ...:
       if prior_memory:
           preamble = format_prior_memory_preamble(prior_memory)
           # prepend to first-stage prompt
   ```
   Document the convention in the body's docstring. If the body is a multi-stage composition, only the FIRST stage gets the preamble.

5. **Register in `BODY_VERIFICATION`** at `packages/lab-bodies/src/lab/bodies/_verification_registry.py`:
   - Posture choice:
     - **REQUIRED** if the body emits a final claim that affects system state or a downstream decision. Composition bodies that compose REQUIRED bodies are also REQUIRED. (Default for new bodies.)
     - **OPTIONAL** if the body is caller-elected (e.g., a steering wrapper).
     - **NONE** only if the body is a pipeline-stage helper that cannot be terminal.
   - For REQUIRED bodies that already verify (no downstream verifier_stage needed), document the rationale in the audit doc (next step).

6. **Update the audit doc** at `analysis/body-verification-audit-2026-06-18.md`:
   - Bump count by 1 (e.g., 55 → 56 total, 46 → 47 required if posture=REQUIRED).
   - Add a row in the per-body table with the new body name + posture + rationale.

7. **Update the drift test** at `tests/unit/test_body_verification_declarations.py`:
   - Bump the expected counts in `test_counts_match_audit_report` (today's followup B relaxed this to `>=`, so floor must hold).
   - The strict `test_every_importable_body_has_declaration` test will auto-cover the new body.

8. **Write tests** at `tests/lab_bodies/test_<name>.py`:
   - At minimum: smoke test that the body loads + a representative invocation pattern works (mocked LLM call OK).
   - For composition bodies: tests for each stage transition + the typed message bus envelopes if applicable.
   - For prior_memory-accepting bodies: a test that the preamble appears when prior_memory is supplied, and behavior is unchanged when None.

9. **Run code-loop** via the `code-loop` skill OR direct: `uv run ruff check packages/lab-bodies tests/lab_bodies && uv run ruff format --check packages/lab-bodies tests/lab_bodies && uv run mypy packages/lab-bodies && uv run pytest tests/lab_bodies/test_<name>.py -x -q`.

10. **Report back:**
    ```
    BODY SCAFFOLDED

    Path: packages/lab-bodies/src/lab/bodies/<name>/
    Posture: <REQUIRED | OPTIONAL | NONE>
    Verifier_stage declared: <Y/N + alias if Y>
    prior_memory kwarg: <Y/N + first-stage location>
    Tests: <path + count pass>
    Audit count bump: <X → Y total / A → B required>

    Gate outputs: <ruff/format/mypy/pytest summary>
    ```

## Artifacts

- New `packages/lab-bodies/src/lab/bodies/<name>/{__init__.py,body.py,prompts.py?}`.
- Updated `_verification_registry.py`.
- Updated `analysis/body-verification-audit-2026-06-18.md`.
- Updated `tests/unit/test_body_verification_declarations.py` (count bumps).
- New `tests/lab_bodies/test_<name>.py`.

## Conventions

- ADR-014 §5 + amendments: verifier_stage declarations are now runtime-gated as of today's commit `50e1ea2`. A new body without a declaration FAILS registry build.
- The 2026-06-19 prior_memory convention is in `docs/runbooks/prior-memory-kwarg-rollout-2026-06-19.md`. Apply to claim-emitting bodies; skip with documented reason for verifier / critic / fresh-look bodies.
- Package layout: PEP 420 — no `src/lab/__init__.py`. Canonical import: `lab.bodies.<name>`.
- Per-body README discouraged; document responsibility in the body's module docstring.

## Handoff

- Report in chat; user reviews + commits.
- If the new body's posture is unclear, surface to the user with the 3 options (REQUIRED / OPTIONAL / NONE) + the case for each.
- If the body fails the compose-time gate (e.g., REQUIRED but no downstream verifier_stage in the obvious composition), flag and ask whether to add a verifier_stage or downgrade to OPTIONAL.
