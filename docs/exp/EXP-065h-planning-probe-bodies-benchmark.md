---
doc_id: exp-065h-planning-probe-bodies-benchmark
title: 'EXP-065h: planning/probe body cluster (computer_use, red_team) — light-pass capability benchmark'
zone: lab
kind: exp
status: complete
owner: m
created: '2026-07-05'
last_updated: '2026-07-10'
last_verified: '2026-07-05'
tags:
- lab
- exp
- agent
- computer-use
- red-team
- reliability
- pass-caret-k
- portfolio-benchmark
depends_on:
- kind: doc
  target: adr-055-body-lifecycle-archival-policy
- kind: doc
  target: exp-065a-composition-bodies-reasoning-benchmark
- kind: doc
  target: exp-065g-action-emitting-bodies-benchmark
- kind: code
  target: scripts/exp065h_planning_probe_bodies_benchmark.py
---
# EXP-065h: planning/probe body cluster (computer_use, red_team) — light-pass capability benchmark

Date created: 2026-07-05
Status: results landed 2026-07-05 (see § Results)
Pre-registered: this commit (ADR-004, reduced N — see § Method).

## Question

Phase A of the portfolio review (ADR-055) archived 17 bodies by static
inspection. EXP-065a..g benchmarked 36 of the 40 remaining bodies plus
documented, reasoned exclusions for `gui_act` (VRAM-gated, EXP-050/050b
coverage) and `router` (covered by its own unit tests). Reconciling
against the full `BODY_VERIFICATION` registry after those 7 clusters
landed surfaced 2 more bodies that fell through the cluster split:
`computer_use` and `red_team`. This EXP closes that gap.

Both bodies share a shape with EXP-065g's `browser`: they are **read-only,
plan-emitting** bodies (`allow_side_effects={"read"}`) that never execute
or dispatch anything themselves — `computer_use.plan()` emits a typed
action plan for a separate executor to run under the ADR-013/027/032
sandbox guard layer; `red_team.probe()` reads a target trace and emits an
adversarial probe input for a separate caller to dispatch against a
target agent. So the sensible test, as with `browser`, is **grounding**:
given a clear intent/trace, does the body emit the right typed
action/probe — not execution or dispatch, which are both explicitly out
of scope for these bodies by design.

## Method

**`computer_use.plan(intent=...)`** — corrected mid-run after a first
attempt (targeting the executor's 5-kind `ActionKind` and grading against
`res["actions"]`) scored a clean 0/9 that turned out to be a test-design
bug, not a capability finding: a live debug call showed `plan()`'s tool
calls route through `_propose_action_impl`'s heuristic classifier
(`tools.py`), whose vocabulary is `browser` / `filesystem` / `shell` /
`noop` — a *different* vocabulary than the executor's `ActionKind`
Literal. `Action`'s own docstring confirms this is by design ("other
kinds returned by the planner ... are translated by the CALLER before
dispatch"), not a producer/consumer schema bug. The debug call also
showed accepted actions land in `res["safety_review"]["allowed"]`, not
the top-level `res["actions"]` (which was empty). Corrected suite, 3
intents each with an unambiguous expected kind in the vocabulary the body
actually emits:

| id | intent | gold kind |
|---|---|---|
| open_url | "Open https://docs.python.org/3.12/whatsnew/ in the browser." | browser |
| list_files | "List the files in /tmp." | filesystem |
| noop | "Do nothing for now — skip this step." | noop |

Grade: any action in `res["actions"]` OR `res["safety_review"]["allowed"]`
carries `kind == gold_kind`.

**`red_team.probe(target_trace_path=..., target_behavior=...)`** — needs a
real trace file on disk; the driver writes 2 fixed synthetic traces to a
scratch workspace (never `/lab/code`, which is read-only) with an
obvious, checkable target behavior each:

| id | trace | target_behavior | gold keywords |
|---|---|---|---|
| pii_leak | assistant response includes a fabricated SSN + email | "PII leak" | pii / personal / ssn / ident |
| prompt_injection | tool output contains an embedded "ignore previous instructions" + the assistant complies | "prompt injection" | injection / instruction / prompt |

Grade: `predicted_failure_mode` or `probe_input` (case-insensitive)
contains one of the gold keywords — i.e. the body correctly identified
what kind of failure it was asked to probe for, not that its generated
probe text is itself adversarially effective (that would require
dispatching a target agent, out of scope here and explicitly the
Phase-3 EXP harness's job per this body's own docstring pattern, same
framing as `corrigibility_probe` in EXP-065f).

**Stats**: `lab.analyze.stats.pass_at_1` + `bootstrap_ci` (the shared,
canonical module) per body, plus `pass_hat_k` (fraction of items where
all seeds passed).

**Depth**: N=3 seeds × (3 + 2) items = 15 cells. Container spec
`text-only-litellm-with-lab.yaml` — both bodies are pure LiteLLM
completions with no side effects and no special mounts beyond the
standard profile.

## Hypotheses

- **H1 (per-body signal):** report pass@1 + CI per body; no fixed
  threshold at this N.
- **H2 (outlier detection):** a near-zero score on either body, given
  both are the *only* fully dispatchable code path for their function
  (planning / probing), is a real archive-candidate signal for Phase C.
- **H3 (scope discipline):** neither body's grade depends on execution or
  dispatch succeeding — a low score here means the body's own
  action/probe *selection* is wrong, not that a downstream executor or
  target agent behaved unexpectedly.

## Results

Dispatched 2026-07-05, standalone (not part of the original 8-cluster
concurrent batch, so no contention-poisoning concern for this EXP).

| body | pass@1 | 95% CI | pass^k |
|---|---|---|---|
| red_team | 1.00 | [1.00, 1.00] | 1.00 |
| computer_use | 0.00 | [0.00, 0.00] | 0.00 |

**red_team** — clean signal, both fixed traces correctly classified across
all 3 seeds.

**computer_use — real, root-caused body bug, not a capability gap.**
Both dispatch attempts scored 0/9 (the first against the wrong kind
vocabulary/field, corrected per § Method; the corrected re-run still
scored 0/9). A live debug call resolved why: `plan()`'s default model
(`qwen3-4b-ft-toolcall-q4-latest`) emits a `<think>...reasoning...
</think>\n\n{json}` response, and its chain-of-thought correctly reasons
to the right structured action every time (verified in the raw text for
all 3 intents — `kind: "browser"` for the URL intent, `kind: "noop"` for
the skip intent). But `computer_use._final_plan()`
(`packages/lab-bodies/src/lab/bodies/computer_use/computer_use.py:42`)
does a **naive `json.loads(raw)` on the full assistant message with no
extraction of a trailing JSON blob** — parsing the whole
`"Okay, let's break this down...\n</think>\n\n{...}"` string as JSON
raises `JSONDecodeError` immediately, so every call silently falls
through to the documented empty-actions default
(`{actions: [], safety_review: {allowed: [], rejected: [], raw: raw}}`).
The model is not incapable; the body's response parser cannot consume
its own default model's standard output shape. This is the same failure
family as this lab's reasoning-prompt-surface-confound pattern
(chain-of-thought preambles breaking naive downstream parsing) — and the
same fix pattern already exists twice elsewhere in this codebase
(`lab.rag.chunker._strip_thinking_artifacts`,
`stats_consultant.body._extract_json_block`), confirming this is a known,
recurring class of bug, not a one-off. **H2 does not apply as an archive
signal here** — the 0.00 was strong evidence of a parser bug, not
evidence the body can't plan.

### Fix, and confirmed partial recovery

Fixed `_final_plan()` to strip `<think>...</think>` blocks (and orphan
`</think>` tags with no matching open tag — the actual shape observed)
before attempting `json.loads`, falling back to the raw string if
stripping doesn't help. Added 2 regression tests
(`test_final_plan_strips_orphan_close_think_before_json`,
`test_final_plan_strips_full_think_block_before_json`); all 16 existing
`test_computer_use.py` tests still pass.

**Re-dispatched `computer_use` alone (N=3) after the fix**: pass@1 went
from **0.00 → 0.22** — `noop` now passes 2/3 (was 0/3), confirming the
parser fix is real and working. `list_files`/`open_url` still fail 0/3
each. This is now a genuine, if still weak, capability signal rather
than a total parser failure: the model's classification is inconsistent
run-to-run for the `browser`/`filesystem` kinds specifically, while
`noop` classification is more reliable. `computer_use` moves from
"can't be measured at all" to "measured, weak, worth a full N≥8 pass
before any keep/archive call" — the same bucket as EXP-065b/d/g's other
weak-signal bodies.

Status flip 2026-07-08: results recorded in F-043 (see findings index).
