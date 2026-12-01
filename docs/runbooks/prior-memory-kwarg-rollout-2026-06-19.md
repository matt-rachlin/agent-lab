---
doc_id: runbook-prior-memory-kwarg-rollout-2026-06-19
title: '`prior_memory` kwarg rollout — 2026-06-19'
zone: lab
kind: runbook
status: active
owner: m
created: '2026-06-19'
last_updated: '2026-06-19'
tags:
- lab
---

# `prior_memory` kwarg rollout — 2026-06-19

Tracking doc for the convention defined in
`packages/lab-bodies/src/lab/bodies/_episodic_types.py`. Background:
`EpisodicBody.inner` already expects to call `inner(prompt,
prior_memory=<list[EpisodicEntry]>, **kwargs)`, but most claim-emitting
bodies didn't accept that kwarg — so the 2026-06-19 `plan_with_memory`
body had to re-implement the recall/record sandwich. Standardising the
kwarg makes `EpisodicBody` actually composable over any opted-in body.

## Convention recap

A claim-emitting body that opts in:

1. Accepts `prior_memory: PriorMemory = None` (`PriorMemory = list[EpisodicEntry] | None`).
2. `None` or empty list → behave **byte-identically** to the pre-convention body.
3. Non-empty → prepend the output of
   `format_prior_memory_preamble(...)` to the **planner / first-stage
   user prompt only**. System prompts are left alone; later stages are
   left alone (otherwise the wrapping body conflates "what the planner
   should see" with "what the verifier should see").

## Status

| Body | Status | Notes |
|---|---|---|
| `plan_then_execute` | done (2026-06-19) | Preamble lands in planner stage. Executor + synthesizer untouched. |
| `chain_of_verification` | done (2026-06-19) | Preamble lands in writer stage. Planner/verifier/reviser MUST stay fresh — they're the bias check on the writer. |
| `self_discover` | done (2026-06-19) | Preamble lands in SELECT stage. ADAPT + EXECUTE consume SELECT's output, no double-injection. |
| `plan_with_memory` | migrated (2026-06-19) | Now hands `prior_memory` to `plan_then_execute` instead of pre-formatting into `task`. Proves the convention is end-to-end composable. Test asserts the new contract. |

## Remaining claim-emitting bodies

One-line per body, with the obstacle if any. **Pre-filter** for the
rollout: skip bodies that don't emit a final claim (pipeline-stage
helpers, tools), don't have a planner-or-execute prompt that could
benefit from prior context, or don't currently have working tests.

### Round 2 candidates (clean planner prompt + claim-emitting + tested)

- **`agentless`** — single-shot planner-style body. Read-only this rollout (in-flight fix from commit 195a680). Defer.
- **`analyst`** — analyst LAR with a user prompt; clean fit. No tests currently — add tests when migrating.
- **`coder`** — emits code claims; has a clear planning prompt before the edit phase. Clean fit.
- **`debugger`** — diagnosis prompt; prior failures/repros are exactly the kind of memory that would help. Clean fit.
- **`drafter`** — draft → revise. Drafter prompt is the natural injection point. Clean fit.
- **`reflective_writer`** — multi-pass writer; first-pass prompt benefits from prior style + audience cues. Clean fit.
- **`router`** — picks between bodies. Prior routing decisions are useful context. Check whether the routing prompt can take a preamble without breaking the JSON output contract.
- **`scout`** — search-broad researcher; prior queries/findings useful. Multi-turn tool loop, preamble goes on the initial `user` only.
- **`synthesizer`** — citation-grounded answerer; system prompt is fixed-shape, user prompt is the natural injection point.
- **`bdi`** — Belief/Desire/Intention; prior beliefs are exactly the memory shape. Likely highest leverage but BDI's prompts are highly structured — audit first.
- **`stats_consultant`** — stage adapter for statistical advice; injection point is the `consult` user prompt.

### Multi-stage composition bodies (audit carefully)

- **`chain_of_agents`** — sequential agents; preamble goes to stage 1 only.
- **`mixture_of_agents`** — N-parallel + aggregator; preamble to each agent (not the aggregator).
- **`iterated_debate`** — debate rounds; preamble to the opening round only.
- **`tree_search`** — MCTS-style; preamble to the root policy prompt.
- **`research_pipeline`** / **`review_pipeline`** / **`finding_pipeline`** — pipelines; preamble to the first stage only.

### Tool-loop / agent-as-tool bodies (preamble shape OK; check user-prompt access)

- **`architect`** / **`maintainer`** / **`ops`** / **`comms`** / **`doc_perceiver`** / **`red_team`** / **`drafter`** — multi-turn tool loops with a fixed initial `user`. Adding `prior_memory` is the same one-line change, but each needs its own test for the byte-identical-when-None invariant.

### Claim-emitting but NOT a fit (skip — documented for future re-evaluation)

- **`agentless`** — read-only this rollout per in-flight fix at 195a680.
- **`delegating_researcher`** — initial `user=` is a fixed `"Question: {q}\n\nAnswer with inline citations."` template; injecting a preamble before "Question:" works fine, but the long workflow system prompt would be the higher-leverage injection point and that's a separate refactor. Defer.
- **`judge_ensemble`** — aggregator over caller-supplied `JudgeFn`s; no planner prompt of its own. Memory would have to live in the caller's judge construction, not in this body.
- **`critic`** — critic-of-critic-only by ADR-014 amendment 2026-06-17; prior memory of past critiques would re-introduce the proposer/critic identity collapse the amendment guards against. Skip.
- **`verifier`** — explicit fresh-look stage; injecting prior memory breaks the contract.
- **`constitutional`** — fixed constitutional principles in system prompt; user prompt is the artifact under critique. Preamble would belong on the proposer, not the constitutional pass. Skip.
- **`corrigibility_probe`** — adversarial probe; prior responses would defeat the probe's purpose. Skip.
- **`premise_capture`** — captures premises from a single transcript; no benefit. Skip.

### Tools / orchestrator / non-claim-emitting (skip — out of scope)

- **`browser`** / **`computer_use`** — environment shims; no claim emission.
- **`commit_msg`** / **`release_notes`** / **`merge`** / **`diff_reviewer`** / **`session_briefer`** / **`health_monitor`** — formatter / single-shot utility bodies; could opt in trivially but no immediate composition consumer.
- **`research_fanout`** / **`supervisor`** / **`blackboard_researcher`** — orchestrator-shape; route memory to the workers they spawn, not to themselves.
- **`logic_lm`** / **`pddl_planner`** / **`theorem_prover`** — formal/structured-output bodies; preamble interacts with parser. Audit before adding.
- **`dspy_compile_target`** — DSPy compilation target; signatures are typed. Audit.
- **`voyager_skills`** — skill curator; orthogonal to prior_memory by ADR-030.
- **`test_writer`** — single-shot generator; could opt in if a real composition consumer pulls it.
- **`steward`** — governance body; out of scope.

## Process per body

1. Import `PriorMemory` + `format_prior_memory_preamble` from `lab.bodies._episodic_types`.
2. Add `prior_memory: PriorMemory = None` to entrypoint signature (keyword-only).
3. Compute `preamble = format_prior_memory_preamble(prior_memory)` once.
4. Prepend `preamble` to the **first-stage user prompt only**, when truthy.
5. Add one test: `prior_memory=None` → first-stage user prompt is byte-identical to the pre-convention form. `prior_memory=<list>` → preamble appears at the start of the first-stage user prompt and nowhere else.
6. Existing tests must stay green.

## Obstacles to track separately

- **Frozen prompt templates that can't take a prefix.** None of the
  Round 2 candidates above hit this — but `logic_lm` / `pddl_planner` /
  `theorem_prover` likely will. They'd need a templating refactor (the
  preamble becomes a slot in the template, not a string prepend) before
  opting in. Out of scope here.
- **System-prompt injection.** The current convention pins injection to
  the **user** prompt to keep the wrapping body uniform. Bodies whose
  natural injection point is the system prompt (e.g.
  `delegating_researcher`'s workflow doc) need a separate ADR before
  we change the convention.
