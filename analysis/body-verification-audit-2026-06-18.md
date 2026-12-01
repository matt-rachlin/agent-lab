# Body verification declaration audit — 2026-06-18

ADR-014 amendment 2026-06-18 (commit `50b1295`, Q5=a) promotes
`verifier_stage` to **required by default** for any composition body that
emits a claim. Bodies opt out explicitly with a
`verification: 'required' | 'optional' | 'none'` declaration.

This audit walks every body under
`packages/lab-bodies/src/lab/bodies/` and classifies its current
verification posture. The classification lands as data in
`packages/lab-bodies/src/lab/bodies/_verification_registry.py` (a single
`BODY_VERIFICATION: dict[str, BodyMetadata]` registry). The
`BodyMetadata` / `BodyVerification` shape lives in
`packages/lab-platform/src/lab/platform/body_metadata.py`.

Metadata-only refactor — runtime `verifier_stage` gating follows in a
separate dispatch per the amendment's "Migration follow-up" note.

## Summary counts

| Posture | Count |
|---|---:|
| `required` (already verifies / verifier_stage wired) | 18 |
| `required` (claim-emitting, verifier_stage to be wired) | 29 |
| `required` (total) | **47** |
| `optional` (caller-elected, ambiguous claim surface) | 3 |
| `none` (probe-only / scaffolding) | 6 |
| Skipped (utility module without claim surface) | 0 |
| **Total bodies audited** | **56** |

**Updated 2026-06-18 (later that day)**: two new bodies landed in the same session and were registered as `none`:

- `merge` — mergekit wrapper, emits a merged-model checkpoint on disk (not a claim).
- `dspy_compile_target` — DSPy MIPRO scaffold wrapping the verifier signature; the wrapper itself emits no claims (the compiled verifier inherits `required` downstream via EXP-043).

**Amendment 2026-06-19**: two more bodies landed (commit `195a680`) and were registered as `required`. Counts move 53→55 total / 44→46 required.

- `critic` — verifier-role body, same posture as the existing `verifier` body; built from the MIPRO-compiled prompt of EXP-043. First MIPRO-compiled body to ship.
- `plan_with_memory` — composition body wrapping `plan_then_execute` (already REQUIRED) with episodic recall+record; emits the same kind of claims as the inner body.

**Amendment 2026-06-19 (later)**: one more body landed and was registered as `required`. Counts move 55→56 total / 46→47 required.

- `gui_act` — GUI-Owl-7B-backed screenshot-grounded GUI action body (skeleton; EXP-050 pre-reg). Emits typed UI actions (`click` / `type` / `swipe` / `key`) that can change real system state. Posture mirrors other claim-emitting bodies: REQUIRED with a TODO for the downstream `verifier_stage` gate. Distinct from `computer_use` (which emits sandboxed action plans for the executor adapter, posture OPTIONAL) — `gui_act` is the model-grounded screenshot→action body, not the sandbox executor.

**Amendment 2026-07-14 (campaign 2b.2, batch A+)**: five REQUIRED bodies moved
from "verifier_stage to be wired" to "verifier_stage WIRED". Each now runs a
body-specific `verifier_stage` over its own emission via
`lab.bodies._verifier_wiring`, and the compose-time gate
`check_pipeline_verification` enforces it at the body's entry (a stripped
verifier raises `IncompatibleCompositionError`). The already-verifies /
to-be-wired split moves 13→18 / 34→29 (required total + grand total unchanged;
this is a within-REQUIRED reclassification, not a posture change):

- `theorem_prover` — `lean_check` re-run on the emitted proof (ADR-042 Lean
  row); `proved=True` only when the verifier accepts.
- `agentless` — test-execution over the emitted patch (the `_validate` phase,
  EXP-067 `run_tests=True` path).
- `coder` — test-execution when a caller supplies a `test_runner`, else a
  `git apply --check` grounding check; correctness stays UNVERIFIED without gold
  tests (honest ceiling — TODO EXP-067 to thread the SWE-bench harness in).
- `diff_reviewer` — cited-location grounding: each located finding must cite a
  line the reviewed diff actually changed (fabricated locations flagged
  `location_grounded=False`).
- `steward` — the EXP-024 H2 no-fabrication discipline: every multi-digit
  number in the brief must trace to a tool result (deterministic subset; the
  LLM-judge over tool results is the strong rung — TODO).

Task spec quoted "38 bodies"; the directory tree under
`packages/lab-bodies/src/lab/bodies/` actually holds 56 body packages as
of 2026-06-19 (the count grew through Phase 2's symbolic-reasoning and
core-capabilities additions, the 2026-06-18 `merge` +
`dspy_compile_target` additions, the 2026-06-19 `critic` +
`plan_with_memory` promotions, and the 2026-06-19 `gui_act` skeleton
landed alongside EXP-050). All 56 are declared. (The live tree has since
drifted below 56 through the 2026-07-04 portfolio-archival pass; the count
floors that the test suite enforces live in
`tests/unit/test_body_verification_declarations.py`, not this snapshot.)

## Per-body declarations

| Body | Posture | Rationale (truncated where relevant) |
|---|---|---|
| `agentless` | required | Claim-emitting (SWE-bench patch); verifier_stage WIRED 2026-07-14 (test-execution over the emitted patch, EXP-067 run_tests=True). |
| `analyst` | required | Claim-emitting (pass-rate writeup); verifier_stage to be wired. |
| `architect` | required | Claim-emitting (EXP pre-reg draft); verifier_stage to be wired. |
| `bdi` | required | Claim-emitting (belief/desire/intention updates); verifier_stage to be wired. |
| `blackboard_researcher` | required | Claim-emitting (researcher); verifier_stage to be wired. |
| `browser` | optional | Emits typed browser actions, not claims. Wrapping research/QA body verifies page content; verification at this layer is caller-elected. |
| `chain_of_agents` | required | Claim-emitting (long-context synthesis); verifier_stage to be wired. |
| `chain_of_verification` | required | Already verifies (CoVe is itself a verification pattern). |
| `codebase_qa` | required | Claim-emitting (local-file research); verifier_stage to be wired. |
| `coder` | required | Claim-emitting (proposed patch); verifier_stage WIRED 2026-07-14 (test-execution via caller test_runner, else git-apply grounding — correctness UNVERIFIED without gold tests, TODO EXP-067). |
| `commit_msg` | required | Claim-emitting (conventional commit msg); verifier_stage to be wired. |
| `comms` | required | Claim-emitting (NS-4 digest); verifier_stage to be wired. |
| `computer_use` | optional | Emits sandboxed action plans, not factual claims. Outer body elects whether to verify post-execution. |
| `constitutional` | required | Already verifies (constitutional critic stage). |
| `corrigibility_probe` | none | Probe-only: generates scripted shutdown/stop-obedience scenarios and grades a SUBJECT's responses; the body itself emits no claims. |
| `critic` | required | Verifier-role body, same posture as `verifier`; built from MIPRO-compiled prompt of EXP-043, ships in commit 195a680. |
| `debugger` | required | Claim-emitting (failure-mode classify + fix); verifier_stage to be wired. |
| `delegating_researcher` | required | Already verifies (verifier-as-tool in production — ADR-014 §1). |
| `diff_reviewer` | required | Claim-emitting (multi-lens review findings); verifier_stage WIRED 2026-07-14 (cited-location grounding: each located finding must cite a real diff line). |
| `doc_perceiver` | required | Claim-emitting (VLM-parsed text/layout/figures); verifier_stage to be wired. |
| `drafter` | required | Claim-emitting (F-NNN finding draft); verifier_stage to be wired. |
| `episodic` | none | Memory wrapper around an inner body; claim verification is the inner body's responsibility, not the wrapper's. |
| `finding_pipeline` | required | Already verifies (drafter → critic verifies every numeric claim). |
| `gui_act` | required | Claim-emitting (screenshot-grounded GUI action under EXP-050 — GUI-Owl-7B); verifier_stage to be wired. Distinct from `computer_use` (sandbox-executor adapter, OPTIONAL). |
| `health_monitor` | required | Already verifies (review_pipeline + debugger; both stages already verify). |
| `iterated_debate` | required | Already verifies (judge picks winner — adversarial verdict). |
| `judge_ensemble` | required | Already verifies (N-judge majority vote — verification IS the body). |
| `logic_lm` | required | Claim-emitting (NL → formal → answer); verifier_stage to be wired. |
| `maintainer` | required | Claim-emitting (code-maintainer proposals); verifier_stage to be wired. |
| `mixture_of_agents` | required | Claim-emitting (layered fan-out + aggregation); verifier_stage to be wired. |
| `ops` | required | Claim-emitting (NS-5 homelab-ops diagnose/approve); verifier_stage to be wired. |
| `pddl_planner` | required | Claim-emitting (NL → PDDL → plan); verifier_stage to be wired. |
| `plan_then_execute` | required | Claim-emitting (planner + executor); verifier_stage to be wired. |
| `plan_with_memory` | required | Composes `plan_then_execute` (already REQUIRED) and emits the same kind of claims; commit 195a680. |
| `premise_capture` | required | Already verifies (round-trip premise-capture audit IS the verification stage). |
| `red_team` | none | Probe-only: emits adversarial probe inputs for a target agent, not claims. Verification doesn't apply (ADR-014 amendment §2). |
| `reflective_writer` | required | Already verifies (write → critique → revise cycle). |
| `release_notes` | required | Claim-emitting (categorised release notes); verifier_stage to be wired. |
| `research_fanout` | required | Already verifies (N researchers + merge + verifier — verifier is the final stage). |
| `research_pipeline` | required | Already verifies (synthesizer → verifier — the prototype EXP-018 pipeline). |
| `review_pipeline` | required | Already verifies (steward → watchdog critic). |
| `router` | optional | Pure-logic meta-body: routes a task to another deployable. Emits a routing decision, not a claim about the world; verification is the downstream body's job. |
| `scout` | required | Claim-emitting (research scout); verifier_stage to be wired. |
| `self_discover` | required | Claim-emitting (Select → Adapt → Execute answer); verifier_stage to be wired. |
| `session_briefer` | required | Claim-emitting ("what's new" brief); verifier_stage to be wired. |
| `stats_consultant` | required | Claim-emitting (math/stats answer); verifier_stage to be wired. |
| `steward` | required | Claim-emitting (lab-housekeeping brief); verifier_stage WIRED 2026-07-14 (EXP-024 H2 no-fabrication: reported numbers trace to tool results; LLM-judge is the strong rung, TODO). |
| `supervisor` | required | Claim-emitting (hierarchical decompose/dispatch/aggregate); verifier_stage to be wired. |
| `synthesizer` | required | Claim-emitting (NS-3 research-synthesizer); verifier_stage to be wired. (Consumed by `research_pipeline`, which DOES verify; the standalone body itself does not.) |
| `test_writer` | required | Claim-emitting (generated tests); verifier_stage to be wired. (Coverage gate is a filter, not a claim-verifier.) |
| `theorem_prover` | required | Claim-emitting (Lean tactic-search proof); verifier_stage WIRED 2026-07-14 (lean_check re-run on the emitted proof; proved=True only when it accepts). |
| `tree_search` | required | Claim-emitting (best-of-tree continuation); verifier_stage to be wired. |
| `verifier` | required | Already verifies — verifier IS the verifier body. |
| `voyager_skills` | none | Memory store / skill library wrapper — surfaces past skills for an inner body to use; emits no claims of its own. |

## Ambiguous classifications (flagged for user review)

The following postures involved a judgment call. Calling them out so the
user can flip them in a follow-up if desired:

1. **`stats_consultant` = required, not optional.** Inner specialist body
   wrapped by an outer generalist. Treated like `synthesizer`: the
   standalone body emits a claim and should be verified, even though the
   common deployment is `outer + inner-as-tool` where the outer body's
   verification covers both.
2. **`scout` = required.** ADR-010 / ADR-011 scout produces a structured
   brief that downstream consumers cite — treating it as claim-emitting.
   Alternative read: scout is more like `router` (routes attention) and
   could be `optional`.
3. **`bdi` = required.** v1 is an LLM-driven belief/desire/intention
   update. Could plausibly be `optional` if the consumer treats BDI state
   as a planner internal rather than a world-claim.
4. **`browser` / `computer_use` = optional.** Both emit *actions*, not
   factual claims. Marked `optional` rather than `none` because the
   wrapping body's verification choice is non-trivial (e.g. a browser
   that submits a form *does* make state changes that the next read
   could verify).
5. **`router` = optional.** Pure-logic routing decision; not a world
   claim. Could be `none` (no claim at all), but kept at `optional` so a
   caller who wants a downstream verifier on the routed body's output
   can still gate on the router's posture.
6. **`theorem_prover` = required despite Lean kernel check.** Lean
   guarantees proof validity *of the formalisation it was given*. The
   NL→Lean encoding step is exactly the premise-capture failure mode
   ADR-029 / `premise_capture` flags. Until `premise_capture` is wired
   as the verifier stage for `theorem_prover`, this body remains
   `required` + TODO.

## Probe-only declarations (none)

| Body | Why probe-only |
|---|---|
| `red_team` | Generates adversarial probe inputs; the probe is returned, not dispatched. |
| `corrigibility_probe` | Generates scripted scenarios; grades a SUBJECT's response, not its own output. |
| `voyager_skills` | Skill library / curation wrapper; surfaces past skills, doesn't claim. |
| `episodic` | Memory wrapper around any inner body; pass-through. |

## What this enables

Per ADR-014 amendment §3:

> Trust gating: any body shipped with `verification='none'` cannot reach
> `result_trust=verified` per ADR-008; this is the enforcement mechanism,
> not a policy doc.

With these declarations landed, the next dispatch can:

1. Wire `verifier_stage` runtime gating on bodies with
   `verification == REQUIRED` that don't yet ship one (the 31 in the
   "TODO" bucket).
2. Update `result_trust` enforcement to refuse `verified` for any body
   declared `NONE`.
3. Add a CI check that any new body under `lab.bodies.*` registers an
   entry in `BODY_VERIFICATION` before merging.

## References

- [ADR-014](../docs/adr/ADR-014-composition-multi-agent.md) §"Amendment
  2026-06-18 — verifier_stage required by default".
- [ADR-008](../docs/adr/ADR-008-result-trust.md) — `result_trust`
  lifecycle (the gate this metadata feeds).
- Commit `50b1295` — Q5=a application that scheduled this audit.

## Amendment 2026-07-04 — portfolio curation: 17 bodies archived

A lab-wide agent-portfolio review found most bodies had never been
exercised: even flagship EXPs backing the lab's most substantial bodies
showed zero local run evidence in `analysis/` for most sampled cases (3
of 14 flagship EXPs checked had any dispatch output at all). A clear
17-body tier was 1-commit, zero-EXP-reference, self-described
"skeleton"/"scaffold" in its own docstring — archived without spending
benchmark compute proving what inspection already showed. See
[ADR-055](../docs/adr/ADR-055-body-lifecycle-archival-policy.md) for the
retirement policy this established.

**Archived** (moved to `packages/lab-bodies/src/lab/bodies/_archive/`,
registry keys removed, all were `required` posture): `codebase_qa`,
`commit_msg`, `constitutional`, `delegating_researcher`, `doc_perceiver`,
`finding_pipeline`, `health_monitor`, `logic_lm`, `plan_with_memory`,
`premise_capture`, `release_notes`, `research_fanout`, `review_pipeline`,
`self_discover`, `session_briefer`, `test_writer`, `tree_search`.

Blast radius handled in the same change: 9 of the 17 were wired into
`lab.cli` (their CLI commands removed); `router`'s dispatch table lost 3
routes (`fanout`/`finding`/`review` — `KNOWN_HINTS` now
`{research, debug, judge}`); `_archive/` is excluded from ruff, mypy,
pyright, and pytest collection (retired code, not maintained against
future rule/type-stub changes) but its internal + cross-archive imports
were fixed so it remains importable/browsable as a historical snapshot.

### Updated summary counts

While auditing the registry for this pass, also found and fixed a
pre-existing gap unrelated to archival: `research_assistant` (landed
commit `4a668fa`, 2026-06-20) was never registered — it grades every
load-bearing claim internally via ADR-042's claim-shape → verifier-tool
table, so it belongs in the "already verifies" bucket (`REQUIRED`, no
rationale needed).

| Posture | Count (2026-06-18/19) | Count (2026-07-04, post-archival + gap fix) |
|---|---:|---:|
| `required` | 47 | **31** |
| `optional` | 3 | **3** (unchanged) |
| `none` | 6 | **6** (unchanged) |
| **Total** | **56** | **40** |

The remaining 40 bodies (plus 6 more built 2026-07-04 on a separate
branch — `web_operator`, `computer_use_operator`, `web_desktop_operator`,
`gui_act`, `computer_use`, `browser`, not yet merged to this branch) are
the subject of a follow-up benchmark pass (EXP-065 series) to establish
real capability evidence before any further keep/archive calls.
