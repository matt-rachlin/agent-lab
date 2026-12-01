---
doc_id: pbs-agent-integration-v0-1-card
title: pbs-agent-integration-v0.1 — task suite (DRAFT, UNCALIBRATED)
zone: lab
kind: card
status: draft
owner: m
created: '2026-07-10'
last_updated: '2026-07-11'
last_verified: '2026-07-11'
tags:
- lab
- card
- tasks
- pbs-agent-integration-v0.1
- orchestration
---

## Purpose

<!-- BEGIN HAND -->
> **DRAFT — 2026-07-11 mechanism upgrade + honesty banner.** The end-state gate
> has been upgraded from the spoofable `all_of` + `workspace_file_contains`
> **token proxy** to a real **agent-invisible pytest predicate**
> (`success_predicate.type: integration_pytest`, new this session). The hidden
> pytest — embedded under the predicate's `scorer_files`, mirroring
> `fixtures/<slug>/tests/test_contract.py` — IS the harness scorer now, run at
> score time in a throwaway dir **outside** the agent's editable workspace and
> **never** mounted into the sandbox, so the producing agent can neither read
> nor edit it (METR: 43x more reward-hacking when the scorer is visible). This
> retires the CARD's own "token-proxy vs pytest divergence" weakness for the
> converted tasks. Predicate + solver-snapshot wiring + unit tests + a
> correct-vs-wrong discrimination check live at
> `packages/lab-inspect/src/lab/inspect_bridge/scorer.py::_eval_integration_pytest`,
> `packages/lab-inspect/src/lab/inspect_bridge/solver.py::_collect_predicate_paths`,
> and `tests/unit/test_scorer_integration_pytest.py`.
>
> **All 12 tasks now on `integration_pytest`** (2026-07-11 expansion, DRAFT /
> UNCOMMITTED). `rename.yaml` ×2 + `signature.yaml` ×2 (already converted) +
> `field.yaml` ×2 + `bugfix.yaml` ×2 (converted this session off the legacy
> `all_of` token proxy) + **4 NEW tasks across distinct coupling types**:
> `enum.yaml` (dispatch-table exhaustiveness), `schema.yaml` (wire-version
> reader/writer agreement), `interface.yaml` (ABC method + implementers +
> factory), `invariant.yaml` (producer/consumer ordering contract). No task is
> on the token proxy anymore.
>
> **UNCALIBRATED — DO NOT GATE EXP-072 YET.** No single-agent smoke has run, so
> real headroom is UNKNOWN. The pre-reg kill criterion requires
> `0 < mean(pass_single) < 1` (neither 0/N nor N/N). Discrimination is proven
> only *mechanically* (the committed correct/wrong overlays: correct→1.0,
> wrong→0.0 on **all 12 tasks**, verified 2026-07-11), NOT against a live
> model. Now 12 tasks across 8 coupling categories — meets the 8-12 the pre-reg
> wants for a scaffold signal; per-category N is still 1-2 (underpowered for
> fine ranking).

The deterministic end-state gate for the first pre-registered multi-agent
orchestration experiment (design
`~/docs/plans/2026-07-10-orchestration-harness-v0-design.md`, decision D4).
The experiment asks whether a 2-tier orchestrator beats a single strong
agent on **tightly-coupled multi-file code changes** — the regime where
multi-agent is *expected to lose* (Cognition's documented failure case:
parallel workers make conflicting implicit decisions that must cohere).

Each of the 12 tasks is a single change that must thread coherently through
N=3–5 interdependent files. Every task has a **unique correct integration**:
a locally-plausible-but-globally-wrong choice in ONE file breaks a cross-file
contract that a deterministic pytest suite detects. That pytest suite is the
**agent-invisible end-state predicate** — it lives under
`fixtures/<slug>/tests/test_contract.py`, outside the agent's editable
workspace, and is applied by the harness (the maintainer body's
real-write-in-scratch-git-workspace + pytest pass signal, per design D4). The
suite is dependency-free (stdlib only, no network) so the gate is fully
deterministic.

All tasks reference `system_prompt_id: tool_use_system_v2` (act-don't-narrate),
matching the pbs-agent-hard-v0.1 schema exactly.

### SINGLE-AGENT-FAVORED BY DESIGN (known, intentional property)

This suite is **deliberately biased toward the single-agent null**. A solo
agent that sees all N files is expected to pass; a naive parallel fan-out that
gives each worker one file in isolation is expected to FAIL the integration
test, because the cross-file decision (a renamed wire tag, a changed return
type, a threaded field, a shared normalization helper) cannot be made
correctly from a single file's local view. **That property is the point of the
suite, not a defect.** A multi-agent *win* here is therefore real signal; a
loss cheaply and validly kills the program before more infra is built. Do not
"fix" the single-agent bias — it is the experimental control.

### Grader (post-2026-07-11 upgrade)

**All 12 tasks:** ONE grader — the hidden pytest IS the harness
`success_predicate` (`type: integration_pytest`). The same `test_contract.py`
that lives under `fixtures/<slug>/tests/` is embedded in the predicate's
`scorer_files`; the harness materialises the agent's edited files + these hidden
tests in a throwaway dir OUTSIDE the workspace and runs pytest. No token proxy,
no divergence risk, no separate "authoritative" path. The agent never receives
the test. (`field.yaml` + `bugfix.yaml` were the last two on the legacy `all_of`
token proxy; converted this session.)

Discrimination was verified 2026-07-11 for all 12 tasks against the committed
correct/wrong overlays: correct integration → 1.0, naive-fan-out (one file
locally-wrong) → 0.0.
<!-- END HAND -->

<!-- BEGIN AUTOGEN -->

## Categories

- `rename` — 2 task(s)  (rename-a-concept-across-modules)
- `signature` — 2 task(s)  (change-a-shared-interface-and-update-all-call-sites)
- `field` — 2 task(s)  (add-a-field-through-a-call-chain)
- `bugfix` — 2 task(s)  (fix-a-bug-whose-correct-fix-requires-touching-3-files)
- `enum` — 1 task(s)  (add-an-enum-member-a-dispatch-table-must-handle)
- `schema` — 1 task(s)  (bump-a-wire-version-a-reader-and-writer-must-agree-on)
- `interface` — 1 task(s)  (add-an-abc-method-every-implementer-and-a-factory-must-provide)
- `invariant` — 1 task(s)  (a-producer-and-consumer-must-both-respect-an-ordering-contract)

## Difficulty distribution

- hard: 7
- medium: 5

## Tools used (union across tasks)

- `fs_grep`
- `fs_read`
- `fs_write`
- `python_eval`
- `shell_exec`

## Budgets

- max_turns: 14–16
- tool_budget: 18–20

## Pre-reg shape

- success_predicate types:
  - `integration_pytest` — 12 task(s)  (hidden cross-file pytest under
    `scorer_files`, run outside the agent workspace; agent never sees it)
- fixture size: 3–5 interdependent Python files per task (excluding the
  agent-invisible test), ~15–60 lines each, stdlib only, no network.

<!-- END AUTOGEN -->

## Task list (coupling each exercises)

| slug | cat | diff | coupling / naive-fan-out failure mode |
|---|---|---|---|
| integ-rename-ledger-posting | rename | hard | rename `Charge`→`Posting` incl. the wire-tag string; the decoder-registry dispatch key (store.py) must equal the tag encode() writes. Leave the registry key on the old literal → decode round-trip KeyError. |
| integ-rename-shape-measure | rename | medium | rename polymorphic `area()`→`measure()` across ABC + every subclass + caller. A subclass left on `area` falls through to the base `NotImplementedError` when called via `measure()`. |
| integ-signature-retry-policy | signature | hard | `fetch(url, retries:int)` → `fetch(url, policy:RetryPolicy)`; every call site must build the object. A stale call site passing a bare int → `policy.retries` AttributeError. |
| integ-signature-return-item | signature | medium | `parse_line` return shape tuple → `Item` dataclass; consumers must switch from unpack/index to attribute access. A stale unpack → TypeError (dataclass not iterable). |
| integ-field-currency | field | medium | add required `currency` field through dataclass→parser→formatter. Miss parser → TypeError; miss formatter → silently wrong output. |
| integ-field-priority | field | hard | add `priority` through model→API→scheduler; scheduler must sort by it. Field carried but scheduler unchanged → dispatch stays FIFO (silently wrong). |
| integ-bugfix-pagination | bugfix | hard | off-by-one/ceil bug spanning page_count (ceil), page_slice ((page-1) offset), has_next (shared page_count). Fix one, leave another → slice and has_next disagree. |
| integ-bugfix-timezone | bugfix | hard | two consumers compare raw local time ignoring tz offset; correct fix is a single shared `utc_ts` helper used by both. Fix only one consumer → the other reports the wrong event. |
| integ-enum-event-handler | enum | medium | add enum member `ARCHIVED` in types.py; the `HANDLERS` dispatch table in handlers.py must register it. Leave the table unchanged → `handle(ARCHIVED)` KeyErrors and the exhaustiveness check `coverage()` (audit.py) returns False. |
| integ-schema-version-bump | schema | medium | bump wire schema v1(whole-dollars)→v2(exact-cents); writer.py and reader.py must both adopt v2. Stale reader on v1 → version mismatch / missing-field KeyError, round-trip loses sub-dollar cents. |
| integ-interface-notifier | interface | hard | add abstract `channel()` to the `Notifier` ABC; every implementer (email, sms) must override it and factory.py's `channels()` must call it. A missed implementer stays abstract → factory `make()` raises TypeError. |
| integ-invariant-merge-order | invariant | hard | producer `to_sorted` (normalize.py) must sort each stream ascending; consumer `merge_streams` (merge.py) must do a linear two-pointer merge of pre-sorted inputs. Fix only one → sorted-then-concatenated (or merged-unsorted) is not globally sorted. |

## Provenance

<!-- BEGIN HAND -->
- Authored 2026-07-10 for the D4 scaffolded orchestration EXP. All fixtures,
  prompts, tests, and correct/wrong solutions are original to this suite;
  none was drawn from published code or prior suites.
- Single source of truth: a build script (kept with the authoring notes, not
  in the repo) emits `fixtures/<slug>/{src,tests,solution_correct,solution_wrong}`
  AND the four category YAMLs from one task spec, so `sandbox.workspace_files`
  is byte-identical to `fixtures/<slug>/src`. Regenerating is idempotent.
- Each fixture ships `solution_correct/` (globally-coherent change) and
  `solution_wrong/` (every changed file correct EXCEPT one deviating file named
  in `WRONG_FILE.txt` — the faithful "N-1 workers right, one worker locally
  plausible but globally wrong" end state). `README.md` in each fixture gives
  the one-command discrimination reproduction.

## Gate results (2026-07-11 — expansion to 12 tasks, DRAFT/UNCOMMITTED)

- Suite grown from 4 → **12 tasks** all on `integration_pytest`: converted
  `field.yaml` (×2) + `bugfix.yaml` (×2) off the legacy `all_of` token proxy,
  and authored 4 NEW tasks across distinct coupling types — `enum.yaml`
  (dispatch-table exhaustiveness), `schema.yaml` (wire-version reader/writer
  agreement), `interface.yaml` (ABC method + implementers + factory),
  `invariant.yaml` (producer/consumer ordering contract). Each new task ships
  `fixtures/<slug>/{src,tests/test_contract.py,solution_correct,solution_wrong,
  README.md}`; `sandbox.workspace_files` is byte-identical to `src/`.
- **Discrimination proof (scratch `verify_discrimination.py`, no live model):**
  agent snapshot = seed `src/` overlaid with `solution_{correct,wrong}/`, run
  through the real `_eval_integration_pytest`. All 12 correct→1.0, wrong→0.0:

  | slug | cat | correct | wrong |
  |---|---|---|---|
  | integ-rename-ledger-posting | rename | 1.0 | 0.0 |
  | integ-rename-shape-measure | rename | 1.0 | 0.0 |
  | integ-signature-retry-policy | signature | 1.0 | 0.0 |
  | integ-signature-return-item | signature | 1.0 | 0.0 |
  | integ-field-currency | field | 1.0 | 0.0 |
  | integ-field-priority | field | 1.0 | 0.0 |
  | integ-bugfix-pagination | bugfix | 1.0 | 0.0 |
  | integ-bugfix-timezone | bugfix | 1.0 | 0.0 |
  | integ-enum-event-handler | enum | 1.0 | 0.0 |
  | integ-schema-version-bump | schema | 1.0 | 0.0 |
  | integ-interface-notifier | interface | 1.0 | 0.0 |
  | integ-invariant-merge-order | invariant | 1.0 | 0.0 |

- `tests/unit/test_scorer_integration_pytest.py` → 7 passed (incl.
  `test_integration_suite_scorer_hidden`, which now scans all 8 suite YAMLs and
  asserts no `scorer_files` path leaks into any task's `workspace_files`).
- ruff check + ruff format --check clean on all 4 new fixture dirs (48 files).
- contamination gate: `metadata.contamination_check.status: not_run` on every
  new YAML (honest — NOT machine-verified).
- NOT DONE (unchanged): single-agent smoke (calibration); registration into
  `lab.tasks`; multi-arm scaffold. Left UNCOMMITTED (draft).

## Gate results (2026-07-11 — integration_pytest conversion)

- `rename.yaml` + `signature.yaml` converted to `success_predicate.type:
  integration_pytest`; hidden `test_contract.py` embedded under `scorer_files`,
  never in `sandbox.workspace_files`.
- Discrimination (scratchpad `verify_discrimination.py`, agent snapshot = seed
  `src/` overlaid with `solution_{correct,wrong}/`): all 4 converted tasks
  correct→1.0, wrong→0.0.
- `tests/unit/test_scorer_integration_pytest.py` (10 tests) + existing
  `test_scorer_end_state.py` → 31 passed. Registry/tasks suite → 135 passed.
- ruff check + ruff format + mypy + pyright clean on scorer.py, solver.py,
  `scripts/exp072_orchestrator_integration.py`.
- contamination gate OK on both converted YAMLs (`status: not_run`, honest).
- labjobs + exp-persistence lint OK on the driver.
- NOT DONE: single-agent smoke (calibration); conversion of field/bugfix;
  registration into `lab.tasks`; multi-arm scaffold; growth to 8-12 tasks.

## Gate results (2026-07-10)

- Registry load: `load_tasks` on each category YAML → 2 tasks each;
  `load_suite('pbs-agent-integration-v0.1')` → 8 tasks, no duplicate slugs.
- `scripts/lint_lab_gates.py tasks/pbs-agent-integration-v0.1/*.yaml` → all OK
  (contamination block present on every file).
- `scripts/preflight_dataset_overlap.py` vs a corpus built from all 19 other
  suite directories under `tasks/` (333 task records, 317 distinct slugs):
  slug overlap 0/8, prompt-hash overlap 0, max 13-gram Jaccard 0.0 → clean.
- ruff check + ruff format --check on all 106 fixture files → clean.
- `pytest tests/unit -k 'registry or tasks'` → 139 passed, 1 skipped
  (torch-gated, unrelated).
- Discrimination: for all 8 tasks the pytest gate and the `all_of` proxy both
  pass on the correct integration and fail on the naive-fan-out end state.
<!-- END HAND -->

## Known limitations / weaknesses

<!-- BEGIN HAND -->
- **Single-agent-favored is intentional (restated as a weakness for honesty):**
  the suite cannot show multi-agent winning "for free"; it is constructed so
  the multi-agent arm must overcome a real coupling disadvantage. It measures
  exactly one regime and does not generalize to read-heavy decomposable work.
- **Contamination check NOT run.** `metadata.contamination_check.status:
  not_run` on every file. Prompts/fixtures are original and unpublished so
  verbatim-web overlap is expected nil, but that has not been machine-verified;
  do not treat as clean.
- **Token-proxy vs. pytest divergence risk — RESOLVED (2026-07-11).** No task
  uses the `all_of` `workspace_file_contains` token proxy anymore; all 12 are on
  the agent-invisible `integration_pytest` gate, so there is one authoritative
  runtime grader and no token/runtime divergence surface.
- **Difficulty is uncalibrated against a live model.** The single-agent-passes
  / naive-fan-out-fails property is proven mechanically (correct vs. wrong
  overlays), NOT yet by running a real agent. First real-model calibration is
  the scaffolded EXP itself.
- **Modest N (12 tasks, 8 coupling categories).** rename/signature/field/bugfix
  carry 2 tasks each; enum/schema/interface/invariant carry 1 each. Adequate for
  a GO/KILL scaffold signal and now spans 8 distinct coupling types; still
  underpowered for fine per-category ranking (a v0.2 would widen the four
  singleton categories to 2–3 and add couplings that also require reading
  failing test output to localize).
- **Fan-out failure is modeled by a static "wrong" overlay**, not by an actual
  parallel worker run. It encodes the *expected* incoherent decision; a real
  fan-out might fail differently (or, rarely, cohere by luck).
<!-- END HAND -->
