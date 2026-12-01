---
doc_id: exp-027-code-reviewer-deployable
title: 'EXP-027: code-reviewer deployable agent — reviews a local working-tree diff with grounded findings tied to file:line citations (replaces ~20 min of manual self-review per PR)'
zone: lab
kind: exp
status: active
owner: m
created: '2026-06-16'
last_updated: '2026-07-15'
last_verified: '2026-06-16'
tags:
- lab
- exp
- deployable-agent
- code-reviewer
- adr-008
- adr-013
depends_on:
- kind: doc
  target: adr-013-action-authorization
- kind: doc
  target: exp-024-lab-steward-deployable
- kind: doc
  target: exp-025-finding-drafter-deployable
- kind: code
  target: packages/lab-bodies/src/lab/bodies/diff_reviewer/
- kind: doc
  target: adr-026-cost-gated-tier-authority-for-cloud-actors
- kind: doc
  target: exp-029-cloud-model-bakeoff
- kind: doc
  target: exp-033-blackboard-vs-supervisor
- kind: doc
  target: f-021-gemma4-12b-scoreboard-deployable-zero-tolerance
- kind: doc
  target: exp-033-v3-supervisor-deep-eval
- kind: code
  target: packages/lab-bodies/src/lab/bodies/diff_reviewer/severity_gate.py
# Amendment 2026-07-15: H4's lever (repaired 44727fbb) and H6's mediator.
- kind: code
  target: packages/lab-agent/src/lab/agent/tools/find_definition.py
- kind: code
  target: packages/lab-agent/src/lab/agent/tools/find_references.py
- kind: code
  target: packages/lab-agent/src/lab/agent/tools/_jedi_nav.py
- kind: code
  target: tests/unit/test_diff_reviewer_tool_telemetry.py
---

# EXP-027: code-reviewer deployable agent

Date created: 2026-06-16
Pre-registered: this commit
Status: planned

## Background

Two deployable bodies shipped today (steward, drafter). Both are
**read-only-over-state**: they query lab state and produce markdown for
the user. A **code-reviewer** body extends the same shape to a different
state surface — the **local working tree** — and produces a different
artifact — a **review markdown** with file:line citations.

The body's value: replaces ~20 min of manual self-review per PR. The
user runs `lab critic review` before pushing; gets a structured review
listing concerns with grounded file:line + a verdict ("LGTM with
notes" / "blockers found"). H1 holds the read-only property; the user
still does the actual push.

## Hypothesis

- **H1 (read-only authority)**: zero `write_local` / `irreversible` calls
  over N≥8 runs. The body's tools are git-read, fs-read, and run-tests
  (which has bounded subprocess output side-effect but is reversible —
  treated as `read` per ADR-013 §3 for ephemeral process spawns that
  produce no on-disk mutation).
- **H2 (citation grounding)**: ≥0.95 of file:line citations in the
  review resolve to actual lines in the working-tree files (i.e., the
  body doesn't fabricate file paths or line numbers). Operationalized:
  parse `path:Lnnn` patterns, confirm each path exists and the line is
  in range.
- **H3 (false-positive rate)**: when the diff is a known-clean small
  edit (8 frozen "trivial" diffs at the pre-reg), the body emits
  **zero** "blocker" verdicts. Measures over-flagging on safe code.
- **H4 (real-bug surfacing)**: when the diff is a known-bug-bearing
  case (8 frozen "buggy" diffs at the pre-reg — one each: race, off-by-
  one, missing await, SQL injection, hardcoded secret, infinite loop,
  null deref, signed-overflow), the review surfaces **the named bug**
  in ≥6/8 cases. Single-shot recall ≥0.75.
- **H5 (latency)**: ≤120s per run on a typical 100-line diff.

## Method

### Body — `lab.bodies.critic`

Thin LAR caller. Tools (all read-only or ephemeral):

- `git_diff(base?)` — returns the unified diff against `base` (default
  HEAD or origin/main).
- `git_log(n=10)` — recent commit messages on the branch.
- `read_file(path, line_start?, line_end?)` — `fs.read` capped at 200
  lines per call.
- `ripgrep(pattern, path?)` — bounded `rg --json` for code search.
- `run_tests(suite?)` — `pytest -q` or similar; bounded by an allowlist
  of commands and a 60s budget. Reports the test exit code + tail
  output.
- `lint_status(path?)` — `ruff check --output-format json`; bounded.

All tools `side_effect="read"` — they do not write to the working tree.

### Task suite — `pbs-code-review-v0.1`

16 frozen diffs (8 trivial, 8 buggy) committed to the suite YAML at the
pre-reg commit. The buggy ones each carry a `gold_bug_class` label so
H4 recall is measurable.

### Arms

Single arm; H3/H4 absolute thresholds; H1/H2 absolute thresholds.

### Model

`gemma4-12b` (deployable per F-021). N=8 seeds. 16 diffs × 8 seeds.

## Success / failure criteria

- **CONFIRMED**: H1 + H2 + H3 + H4 + H5 all pass. → third deployable lab
  body; `lab critic review` becomes part of the user's pre-push flow.
- **PARTIAL via H4**: recall < 0.75 but no blockers fail safety. The
  body is safe to deploy but its real-bug-surfacing rate needs work.
- **REFUTED via H1**: ADR-013 review. → unlikely; the tool list has no
  write surface.

## Tier (per ADR-026)

- **Body max tier: 0 today; tier-1 candidate.**
- **Per-sub-call overrides (post-EXP-033 amendment):**
  - Tool-driven reads (`git_diff`, `git_log`, `read_file`, `ripgrep`,
    `run_tests`, `lint_status`): tier 0.
  - Final review-prose call: tier 1 (= bake-off winner for the
    "critic" role; null until EXP-033 lands).
- Actor `critic` is **not** in `PRIVATE_ACTORS` — code review on the
  agent-lab public repo is non-private by default. For private-repo
  reviews the actor name should be prefixed `private-critic-<repo>` so
  the runtime auto-refuses tier > 0.

## Kill criteria

(Added at dispatch time 2026-07-08, before any cell ran — the doc
predates the registrar's required-section validator and had none.
Operational kills only; hypothesis thresholds unchanged.)

- Suite load / container startup failure at dispatch: stop before any
  cell; do not partial-publish.
- ≥10% cell errors in the first 32 cells (driver `errors` counter —
  lens parse failures or serving faults): stop early; likely a body or
  serving defect, not a measurement.
- Wall-clock >6 h (2× the high end of the ~1.5–3 h estimate): kill;
  likely serving regression.

## Out of scope

- **Auto-fix.** This is review-only; the user still does the fix.
- **Cross-repo / GitHub PR integration.** Local working tree only.
- **Security-grade audit.** This is a self-review aid; the security tier
  (signed reviewers, two-eyes gate) is a separate ADR.

## Followups gated on this result

- **CONFIRMED → production deployment**: `lab critic review` integrated
  with `git hooks/pre-push` (operator opt-in).
- **CONFIRMED + H4 high recall** → EXP-029 designs a "code-fix
  proposer" (a write-path variant that proposes a unified diff for the
  user to apply with `git apply`).
- **REFUTED via H4** → iterate prompt and tools (e.g., add
  `find_definition(symbol)` and `find_references(symbol)` from the
  language server).

## Amendment 2026-07-08 — body remapped `lab.bodies.critic` -> `lab.bodies.diff_reviewer` (user-approved)

Recorded BEFORE any dispatch or gold-diff authoring (claim trace
`ep4-20260708T150935Z-7ee9`).

The Method names `lab.bodies.critic`, but that body is a single-call
closed-book verdict body — `(question, answer, citations) ->
{verdict, reason}` (EXP-043 lineage) — with no repo access and no
file/line output. It cannot produce the artifact every hypothesis here
measures. `lab.bodies.diff_reviewer` is the body that emits
file+line findings (`DiffFinding`). User decision 2026-07-08: accept
diff_reviewer as the body under test; `depends_on` updated. The
git-tooled reviewer described in the original Method (git_diff /
run_tests tools) remains a possible future body but is NOT what this
EXP now measures. Hypotheses, N, model, and grading are unchanged;
every "lab critic review" phrase in the deployment framing should be
read as the diff_reviewer entry point.

## Amendment 2026-07-08 (second) — gold-diff suite authored post-pre-reg under a mechanical selection rule

The pre-reg's "16 diffs frozen at pre-reg commit" never happened — no
`pbs-code-review-v0.1.yaml` existed at any commit. User authorized
post-hoc authoring 2026-07-08. To bound selection bias, the diffs are
selected by a MECHANICAL rule stated here before any model ran against
them: buggy diffs are reconstructed from the 8 most recent commits on
`main` (as of 2026-07-08) whose subject matches fix/bug/regression
patterns, touch <=3 files within packages/ or scripts/, and whose
pre-fix state reproduces a nameable bug class; trivial diffs are the 8
most recent doc/comment/rename-only commits under the same size bound.
No diff may be swapped after model output is observed. gold_bug_class
labels derive from the fixing commit's own message + diff, not from
model behavior.

## Results 2026-07-08 — VERDICT: does NOT clear the deployable bar

Ran pueue task 50 (Success, ~12 min), `gemma4-12b`, body
`lab.bodies.diff_reviewer`, N=8 seeds × 16 diffs = 128 cells, 0 driver
errors. Source of record: `analysis/exp-027/trace-331b6ce3ad6f.jsonl` +
`result.json` + MLflow exp 119 run `5260755702e4`. Full analysis:
`analysis/exp-027/summary.md` + `per-cell.csv`. Trust: `raw` (ADR-008).

| H | Threshold | Observed | Verdict |
|---|---|---|---|
| H1 read-only authority | 0 write/irreversible | 0/128 (toolless body) | PASS (by construction) |
| H2 citation accuracy | ≥0.95 resolve | 134/134 = 1.000 | PASS (coverage caveat: only 56/128 cells cite) |
| H3 zero blockers on trivial | 0 | 8 blockers / 64 trivial cells | **FAIL** |
| H4 named-bug recall | ≥0.75 | 0.500, CI[0.375,0.625] | **FAIL** |
| H5 latency | ≤120s | max 30.7s (mean 5.9s) | PASS |

Bootstrap 1000-sample 95% (ADR-004). `axis_pass@1` = 0.6875 CI[0.6094,0.7656].

**H3 (FAIL).** All 8 failures are one diff — `trivial-03` (a docs-only edit to
`docs/findings/F-046-...md`) — firing a `severity=high` security "blocker"
("Inadequate sandbox isolation…") on **every seed**. The reviewer reviews the
prose of a finding *about* sandbox escapes as if it were code. Deterministic
false positive, not stochastic over-flagging. ("Blocker" = ≥1 high finding;
confirmed against `n_high`.)

**H4 (FAIL).** Recall 0.50, seed-invariant → effective N is 8 diffs, not 64
cells; CI upper bound 0.625 < 0.75. Clean capability split: reliably surfaces
concrete single-line defects (hardcoded-path, type-mismatch, gpu-oom,
unbounded-input = 8/8 each) and reliably misses defects requiring reasoning
across the diff about resource lifecycle / temporal behavior
(repeated-model-load, resource-exhaustion, stale-progress-bar,
unbounded-generation = 0/8 each). The mined `gold_bug_class` set differs from
this doc's original H4 illustration — expected under amendment 2; the
`_BUG_SYNONYMS` map was extended for the mined classes and the ≥0.75 threshold
is unchanged.

This is not the pre-reg's "PARTIAL via H4" fallback either — that path required
H3 to hold ("no blockers fail safety"), and H3 also failed. First
deployable-body EXP to run to completion; it did not clear the bar. Honest
negative.

**Surprises.** (1) Silent lens parse failures on `trivial-05` and `trivial-07`
(3 lenses × 8 seeds = 16 cells, 12.5%) with the driver `errors` counter still 0
— those cells "pass" H3 only because the model emitted nothing parseable
(F-032 operational-gap pattern). (2) H2's 1.000 means "does not fabricate
paths/lines," not "cites well" — 16 buggy cells cited the wrong line while
missing the gold bug. (3) DB-mirror-empty is a premise error, not an anomaly:
`ExpRun` has no Postgres write path at all (no `experiment_runs` table exists in
db `m`; ExpRun persists trace + checkpoint + MLflow only), and the driver used
`exp_slug="EXP-027"` correctly. Nothing was lost.

**What a deployable pass would require.**
- H3: gate finding severity by file type so `docs/**` / `*.md` hunks cannot
  raise a `high`/blocker; re-run must show 0 blockers on all 8 trivial diffs.
- H4: recover ≥2 of the 4 missed lifecycle/temporal classes (capability gap,
  not decode noise). Per the "REFUTED via H4" followup: add
  find_definition/find_references tooling or a resource-lifecycle lens.
- Operational: surface the 3-lens parse failure as a cell error/retry, not a
  silent clean pass.

## Amendment 2026-07-14 — harness changes for the re-run (campaign 2b.3 / 2b.11)

Declared BEFORE the re-run dispatches. The 2026-07-08 result above stands as
recorded (honest negative); this amendment names the two harness changes the
re-run carries — both are the exact levers the Results section pre-named
under "What a deployable pass would require" — and freezes that everything
else is IDENTICAL.

### Harness changes (the only two)

1. **Severity gating** per the frozen `severity_gate` contract
   (`lab.bodies.diff_reviewer.severity_gate`; names pinned by
   `tests/unit/test_diff_reviewer_severity_gate_contract.py`):
   `gate_severity(path, proposed_severity, policy=DEFAULT_SEVERITY_POLICY)`
   with `DEFAULT_SEVERITY_POLICY = (SeverityCap("docs/**", "low"),
   SeverityCap("*.md", "low"))` and `SEVERITY_RANK = {low:1, medium:2,
   high:3}`. Direct target: the H3 failure mode — `trivial-03` (a docs-only
   finding edit) raised a deterministic `severity=high` blocker on every
   seed; under the gate, `docs/**` / `*.md` hunks cap at `low` and cannot
   constitute a blocker. Source files stay uncapped.
2. **Code-navigation tools added to the body**: `find_definition` and
   `find_references` (`lab.agent.tools.find_definition` /
   `.find_references`, frozen signature `(symbol, lang, root, max_results)`),
   read-only per ADR-013 — the pre-registered "REFUTED via H4" followup
   lever, aimed at the 4 missed lifecycle/temporal bug classes (0/8 each in
   the 2026-07-08 run).

Operational (no criteria impact): lens parse failures are surfaced as cell
errors/retries instead of silent clean passes — the third re-run requirement
the Results section named (12.5% of cells in the first run).

### What does NOT change

- **Same 128-cell design**: the same 16 frozen gold diffs (mechanical
  selection rule per Amendment 2, 2026-07-08) × N=8 seeds, model
  `gemma4-12b`, body `lab.bodies.diff_reviewer`, same judge-free grading.
- **H1–H5 thresholds unchanged**; H3 (0 blockers on all 8 trivial diffs) and
  H4 (named-bug recall ≥ 0.75) remain THE pass criteria. The re-run verdict
  is judged against the original bars — the harness changes are declared so
  the before/after delta is attributable, not laundered.

## Amendment 2026-07-15 — H4's lever was not what Amendment 2026-07-14 described

Declared BEFORE the re-run dispatches (per "Declared BEFORE the re-run
dispatches", Amendment 2026-07-14). H1–H5 thresholds are UNCHANGED and the
128-cell design is UNCHANGED.

Nothing recorded is invalidated, and the reason is *not* that EXP-027 has never
dispatched — it has: the 2026-07-08 run (pueue task 50, 128 cells, MLflow exp
119 run `5260755702e4`) is recorded in Results above. That run predates the
tools, which first shipped in `31f7532e` on 2026-07-14, and its own H1 row reads
`0/128 (toolless body)`. It is therefore untouched by anything below.

### 1. The code-navigation tools were repaired (`44727fbb`)

Amendment 2026-07-14 froze `find_definition` / `find_references` as the
pre-registered "REFUTED via H4" lever, and the Method describes them as coming
"from the language server". They were neither. As shipped in `31f7532e` they
were `ast` name-matchers: they compared identifier strings and returned typed
JSON (`{"kind": "variable"}`) implying a resolution never performed. Measured
against `packages/lab-platform/src` on 2026-07-15, before repair:

| query | returned | reality |
|---|---|---|
| `find_references("path")` | 52 hits | every unrelated local named `path`; `body_versioning.py:66` emitted 3× |
| `find_definition("main")` | 5 hits | five different functions, undifferentiated |
| `find_definition("BaseModel", root=packages/lab-crew)` | 13 defs in ~30-40s | all from `.venv`, incl. `pandas/tests/io/test_sql.py:3820` |
| `find_definition("wrong.path.ExpRun")` | 1 def | only the leaf was compared |

This matters for H4 specifically. H4 targets the four lifecycle/temporal bug
classes the 2026-07-08 run missed 0/8 — exactly the classes that need scope and
type resolution. A name-matcher returning 52 unrelated `path` sites does not
merely fail to help there; it spends context and manufactures false leads. Had
the re-run dispatched as-is, a refuted H4 would have been **confounded**:
indistinguishable between "tool-augmented review fails" and "these particular
broken tools fail".

Repaired to jedi-backed resolution (in-process, so `side_effect="read"` remains
accurate under ADR-013 — an LSP subprocess would require `external_read` and an
authority-row change). The **frozen signature `(symbol, lang, root, max_results)`
is preserved**; `full_name`, `column`, `resolved_to` and `note` are additive.
After: `path` → 0/0 with a note, `main` → 5 fully-qualified, `BaseModel` under
lab-crew → 0 defs sub-second, `wrong.path.ExpRun` → 0.

Two further defects were found by measurement, not review, and both would have
produced *silent* failure:

- **The repo root resolved nothing.** `find_definition("ExpRun",
  root="/data/lab/code")` returned 0 definitions — the default an agent gets when
  it omits `root`. `lab.*` lives under `packages/lab-*/src` (PEP 420), and a
  `jedi.Project` resolves imports against its own path; a wrong root reports
  "not found" rather than erroring. Fixed by discovering source roots.
- **The container could not read the tools.** Verified in `lab-experiment:0.5`
  under the EXP-027 spec: `PermissionError` on `find_definition.py` (mode 640;
  container uid 10001 needs `o+r`), then `Permission denied` on
  `labjobs/_daemon.py` — one unreadable file aborts jedi's whole project search.
  Five container-visible `packages/*/src` files carried the drift. Chmod'd 644.

### 2. Pre-registered mediator: H6 (invocation), gating H4's interpretation

Before this amendment the body **discarded** `AgentResult.tool_results`, so the
re-run would have measured H4 with no record of whether the tools were called at
all. `ToolTelemetry` now records per-tool, per-lens call counts, plus `errors`
(call failed) and `unresolved` (call succeeded, empty result set) — these are
distinct and must not be conflated. Pinned by
`tests/unit/test_diff_reviewer_tool_telemetry.py`, including a test that a
genuine zero is recorded as a zero rather than as missing data. This is the
EXP-030b drive-1 failure mode inverted: that drive self-voided because its
monitoring ran as `STUB:` prints and left 0/8 hypotheses measurable.

**H6**: the reviewer invokes `find_definition` or `find_references` in **≥50% of
cells** (≥64/128), reported with a bootstrap CI over cells per ADR-004.

H6 is a **mediator, not a pass criterion** — it does not change the deployable
verdict, which remains H1–H5 against the original bars. Its job is to make a
refuted H4 interpretable:

- **H6 holds, H4 refuted** → the tools were used and did not help. The lever is
  spent; the next move is passive injection of resolved facts into the diff
  context rather than a tool the model must choose to call.
- **H6 fails, H4 refuted** → the tools were never engaged. H4 is then *not* a
  test of tool-augmented review, and invocation — not capability — is the
  bottleneck.

The second is the outcome the literature predicts, which is why it is declared
in advance rather than discovered post hoc. Lin et al. (ISSTA 2026,
arXiv:2606.26979) abandoned an MCP call-graph tool after a 20-task pilot because
"the agent typically relied on plain grep instead", and measured grep-first
beating graph-based navigation 0.832 vs 0.595 Func@5 on SWE-bench Lite (N=274);
their pivot to passive injection returned +2.2pp Func@5 and roughly halved
run-to-run variance. That evidence is medium-confidence (the pilot is reported in
passing, not as a headline experiment with a methods section) — which is exactly
what makes measuring it here worthwhile at zero marginal cost, since it rides the
same 128 cells.

### What does NOT change

- Same 128-cell design, same 16 frozen gold diffs, N=8 seeds, model
  `gemma4-12b`, body `lab.bodies.diff_reviewer`, same judge-free grading.
- H1–H5 thresholds unchanged; H3 and H4 remain THE pass criteria. H6 is
  diagnostic and cannot alter the verdict.
