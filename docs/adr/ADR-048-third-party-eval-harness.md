---
doc_id: adr-048-third-party-eval-harness
title: 'ADR-048: third-party agent eval harness — adopt BFCL v3 as the lab''s first cross-published comparable benchmark'
zone: lab
kind: adr
status: proposed
owner: m
created: '2026-06-20'
last_updated: '2026-07-08'
last_verified: '2026-06-20'
tags:
- lab
- adr
- eval
- bfcl
- tool-calling
- third-party-benchmark
- nygard
- adr-008
- adr-009
- adr-035
- adr-039
depends_on:
- kind: doc
  target: adr-004-reliability-discipline
- kind: doc
  target: adr-008-result-trust-lifecycle
- kind: doc
  target: adr-009-scoreboard-objective
- kind: doc
  target: adr-035-open-source-cloud-driven-agents
- kind: doc
  target: adr-039-agent-containerization-invariant
- kind: doc
  target: f-035-exp-044-contextual-retrieval-ceiling
- kind: doc
  target: f-037-exp-047b-confound-confirmed
- kind: code
  target: packages/lab-eval/src/lab/eval/external/bfcl.py
- kind: code
  target: packages/lab-agent/src/lab/agent/tools/__init__.py
- kind: code
  target: conf/agents/text-only-litellm-with-lab.yaml
- kind: doc
  target: adr-026-cost-gated-tier-authority-for-cloud-actors
- kind: doc
  target: exp-001
- kind: doc
  target: exp-046-theorem-prover-001
- kind: doc
  target: exp-053-research-assistant-mvp
- kind: doc
  target: exp-058-bfcl-first-eval
---

# ADR-048: third-party agent eval harness (BFCL v3)

Date: 2026-06-20
Status: proposed
Deciders: Matt Rachlin

## Context

The lab has 60+ internal experiments (EXP-001 → EXP-053) and ~30
findings, all graded against lab-authored eval suites: the BFCL-derived
`bfcl-v3-ast` cells (Phase 17.5 vendored grader, `lab.eval.external.bfcl`),
the lab-self KB probes, the EXP-046 theorem-prover suite, etc. Every
number on the lab scoreboard (ADR-009) is **lab-internal**.

This is a measurement gap, not a capability gap. The lab knows whether
`kimi-k2.6-cloud` beats `deepseek-r1-7b` at *the lab's own bench*. It
does NOT know:

- Where any of our subjects sit on a **published leaderboard** the rest
  of the field uses.
- Whether our internal BFCL adoption (Phase 17.5 vendored AST grader)
  reproduces the **upstream BFCL number** for a model we can also score
  via the upstream harness — i.e. whether our adapter introduces
  systematic bias.
- Whether the L1/L2/L3 ordering on lab tasks (ADR-035) generalizes to a
  published agent benchmark, or only to lab-shaped tasks.

The Phase 17.5 BFCL adapter at `packages/lab-eval/src/lab/eval/external/bfcl.py`
**vendors a Python-only subset of the upstream AST grader** and rides the
lab's own sweep runner. That was the right call for the AST categories
(simple / multiple / parallel / parallel_multiple), but it intentionally
left out the categories where BFCL has the most published signal:
`live_*` (the realistic subset that BFCL leaderboard ranks against),
`multi_turn_*` (the stateful simulator), and the `missing_function` /
`hallucination` categories.

The research note at
`docs/research/rag-context-survey-2026-06-20/13-agent-eval-harnesses.md`
surveys the four "carry the signal" agent benchmarks for 2025-26:
**BFCL v3**, **SWE-bench Verified**, **GAIA**, **OSWorld**. We need to
pick one as the lab's first third-party harness — running all four is a
multi-month effort and the value-add of cross-published-comparable
numbers shows up at the first one.

## Decision

**Adopt BFCL v3 (Berkeley Function-Calling Leaderboard) as the lab's
first third-party eval harness.** Wrap the upstream harness via
subprocess — do NOT fork or re-implement it — and surface its scores
through a lab-side adapter `lab.eval.external.bfcl_harness` (Phase 2
adapter, distinct from the Phase 17.5 `lab.eval.external.bfcl` vendored
grader; the two coexist).

### Why BFCL over GAIA / SWE-bench / OSWorld

- **BFCL matches the lab's surface directly.** The lab's 19 MCP tools
  (`lab.agent.tools.TOOL_SERVERS`) ARE a function-calling surface. BFCL
  grades function-call emission against ground truth on the same shape
  the lab agents already emit. Adapter cost is mechanical (schema
  translation, dataset download, subprocess call); no new tool surfaces
  needed.
- **GAIA requires multi-modal + open web browsing.** The lab's
  `web_search` / `fetch_url` / `arxiv_search` cover part of it, but
  GAIA Level 2-3 questions need vision (image + PDF), and the
  ADR-039 container spec for a GAIA agent is heavier than what
  `text-only-litellm-with-lab` provides. Re-litigates ADR-039.
- **SWE-bench Verified requires full repo clone + test execution.**
  The `lab.eval.external.swe_bench` adapter already exists for the
  Agentless / patch-emit path, but running the full 500-issue suite
  inside the lab's runsc sandbox is multi-hour per model per seed and
  the per-issue container memory ceiling is fragile. The lab has
  swe-bench infrastructure but the upstream comparable number takes a
  separate harness fork — heavier than BFCL.
- **OSWorld is out of scope** until the lab adds a GUI-agent surface
  (no GUI-driving tools in `TOOL_SERVERS` today).

BFCL is the **lowest-friction first cross-published harness** given the
lab's existing tool surface and container spec.

### Vendoring policy: wrap, do not fork

- **Do not fork BFCL into the lab repo.** BFCL ships ~1k cases across
  shifting category schemas (v3 → v4 in 2026), per-tier handler
  registry, and a continuously-updated leaderboard. Forking creates a
  drift surface that benefits the lab zero (we don't need the leaderboard
  publication path; we need the score).
- **Subprocess-wrap the upstream `bfcl` CLI** (installed as a pinned
  PyPI dep in the `lab-experiment:0.4` container). The lab-side adapter:
  1. Calls `bfcl generate --model <id> --test-category <cat> --skip-server-setup`
     pointing at the lab's LiteLLM proxy as an OpenAI-compatible endpoint.
  2. Calls `bfcl evaluate --model <id> --test-category <cat>` to get the
     score artifact.
  3. Parses the `result/<model>/*.json` outputs into lab `RunRow` /
     `EvalResult` shapes that ride the existing sweep runner.
- **Pin the BFCL version.** Image `lab-experiment:0.4` pins `bfcl-eval`
  to a specific PyPI version recorded in
  `conf/lab-experiment-image.sha`'s build manifest. Bumping that
  version is its own ADR amendment (lab leaderboard numbers must be
  reproducible against a frozen harness version).
- **Custom handler registration**: BFCL's adapter pattern asks for a
  subclass of `base_handler.py` per model. For models we serve via
  LiteLLM (all L1 + L2 models in the eval matrix below), the lab uses
  BFCL's built-in OpenAI handler with the `--skip-server-setup` flag —
  no subclassing needed, no PR to upstream required. This is a load-
  bearing simplification (forks-and-PRs would re-create the
  do-not-fork problem).

### Eval matrix (initial cohort)

Run BFCL v3 Live (the realistic subset BFCL's leaderboard ranks against)
on the following models. L3 frontier deferred to a follow-on EXP after
L1/L2 numbers land — frontier API spend is governed by ADR-026 and
needs separate authorization.

| litellm_id | tier (ADR-035) | role |
|---|---|---|
| `deepseek-r1-7b` | L1 local (bf16 on 3080 Ti) | subject |
| `qwen3-14b-q4` | L1 local (Q4_K_M on 3080 Ti) | subject |
| `kimi-k2.6-cloud` | L2 Ollama Cloud Pro | subject |
| `minimax-m3-cloud` | L2 Ollama Cloud Pro | subject |

Four models × N=4 seeds × BFCL Live category set = the EXP-058 matrix.
BFCL has its own variance-handling (the harness reports per-category
breakdown + an overall number), so N=4 seeds is plenty for the
contamination + adapter-bias checks the lab needs; the lab's ADR-004
N≥8 floor relaxes for benchmarks with published variance baselines (the
floor is for lab-internal pre-registered claims, not for measuring
where we sit on a published bench).

### Trust + dispatch posture

- **Container spec**: `conf/agents/text-only-litellm-with-lab.yaml`
  (existing). BFCL is pure function-call emission against a textual
  prompt — no GPU, no Lean / Z3 / SymPy / Hypothesis verifier
  subprocesses, no web tools. The existing text-only profile is the
  right fit; no new spec.
- **ADR-039 invariant**: the BFCL adapter is NOT itself an agent
  (BFCL invokes the model directly, grades the response off-band, and
  does not give the model a tool surface to call back into the lab).
  ADR-039 containerization applies because the adapter still runs the
  full dispatch path (the model call originates from inside the lab's
  container fleet), and the existing `text-only-litellm-with-lab`
  spec satisfies that.
- **Trust gate (ADR-008)**: BFCL numbers land as `raw`. Promotion to
  `validity_passed` requires:
  1. **Adapter-bias check** (H1 of EXP-058): each L1+L2 model lands
     within 15pp of its published BFCL number. If a model has no
     published BFCL number, the adapter is run twice on the same
     model under different seeds and the spread is < 5pp (intra-
     adapter reproducibility floor).
  2. **No contamination caveats** beyond what BFCL itself documents.
     The F-035 paired-perturbed protocol (n≥100 stratified) does
     **not apply** to BFCL — its eval cases are synthetic function-
     calling prompts, not retrieved docs the model could memorize.
     BFCL's own held-out subset (the Live category, refreshed on a
     schedule) is the upstream contamination control.
  3. **Pre-reg lands first** (EXP-058 commit SHA recorded before
     the sweep dispatches).
- **Scoreboard (ADR-009)**: BFCL overall accuracy is a new candidate
  scoreboard column — `external_bfcl_v3_live` — under the
  `symbolic_correctness` tier (function-call AST equality is
  symbolic). Threshold for "deployable on this column": 95% CI
  lower bound ≥ 0.70. Promotion of the column from "candidate" to
  "live" is gated on EXP-058 + EXP-059-NNN-L3 readouts both
  landing.

## Consequences

### Positive

- **First lab number comparable to published leaderboard.** Whoever
  reads a lab finding can sanity-check "is this model normal-shaped or
  unusual?" against the BFCL leaderboard. Resolves the "the lab is
  measuring itself" axis of the lab-vs-field gap.
- **Adapter-bias floor for the Phase 17.5 vendored BFCL grader.** Once
  EXP-058 publishes a per-model BFCL number that matches the upstream
  within 15pp, the Phase 17.5 `lab.eval.external.bfcl` (the vendored
  grader) is validated as a faithful subset — internal sweeps that
  use it (EXP-013 r1, EXP-D5-BASELINE-BFCL, PHI-TOOLCHOICE-001, etc.)
  inherit the cross-published trust. Without an upstream comparison,
  the vendored grader's score is an internal-only number with no
  external anchor.
- **Cheap to repeat.** Subprocess + pinned harness version + frozen
  dataset means every model bake-off (EXP-029 cloud cohort, future
  L3 cohort) gets the BFCL number for negligible per-model cost
  (one cell ≈ minutes of wall clock per category × ~10 categories).
  Becomes a free regression suite for any tool-calling change.
- **Path to second harness is now clear.** GAIA / SWE-bench Verified
  / OSWorld follow the same wrap-don't-fork pattern; the only new
  work per harness is the container spec + the dataset download
  policy.

### Negative

- **Two BFCL paths in the lab.** Phase 17.5
  `lab.eval.external.bfcl` (vendored AST grader, rides lab sweep
  runner) AND ADR-048 `lab.eval.external.bfcl_harness` (subprocess
  wrapper, runs upstream CLI). They will produce slightly different
  numbers on the same model (different categories, possibly different
  ground-truth versions). **Disambiguation rule**: the vendored
  grader is for internal sweeps + verifier batteries (fast, lives
  in the lab's runner); the harness is for published-comparable
  numbers (slow, lives in its own EXP). Findings must name which one
  the number came from.
- **Upstream version drift is now a maintenance item.** BFCL v3 → v4
  is in progress as of 2026-04 (per upstream README); the lab's pinned
  version will lag. Mitigation: the `conf/lab-experiment-image.sha`
  build manifest records the `bfcl-eval` version; bump requires an
  ADR amendment + a re-run of the cohort to confirm numbers shifted
  expectedly.
- **No L3 numbers in the initial cohort.** Frontier (claude / gpt-5 /
  gemini) is the most informative datapoint for a published bench
  (their numbers dominate the leaderboard) but their cost-gating
  (ADR-026) and the lab's L3-only-with-explicit-authorization rule
  means EXP-058 ships L1+L2 first; L3 is queued as a follow-on EXP
  with cost pre-authorization.
- **The lab's "deployable" definition is not redefined by adding
  BFCL.** A model can post a top-decile BFCL number and still fail
  the lab scoreboard's `math_correctness` or `property_correctness`
  tiers — BFCL is a per-call-correctness signal, not an end-to-end
  agent-task signal. Findings that confuse the two will be flagged.

### Operational

- New module `packages/lab-eval/src/lab/eval/external/bfcl.py` is
  **already in tree** (Phase 17.5 vendored grader). This ADR adds
  capability to the SAME module file (Phase 2 subprocess wrapper) —
  one file, two adapter classes, distinct public surface. The
  Phase 2 wrapper class is `BFCLHarnessAdapter`; the existing Phase
  17.5 surface (`load_bfcl_tasks`, `grade_bfcl_response`,
  `SUITE_NAME`, `DEFAULT_CATEGORIES`) is preserved unchanged.
- New tool-schema translator: BFCL's expected JSON Schema format
  for function specs is a strict subset of OpenAI's. The lab's
  `lab.core.data_normalize.to_litellm_tool_spec` already produces an
  OpenAI-compatible spec from a BFCL example; the reverse direction
  (lab `TOOL_SERVERS` → BFCL spec) is the new piece this ADR adds,
  in `BFCLHarnessAdapter._tool_schema_for_lab_surface`.
- `lab-experiment:0.4` image bump to install `bfcl-eval`: deferred
  to image rev `0.5` (the dispatch script for EXP-058 declares
  `image: lab-experiment:0.5` and the rebuild lands as a separate
  commit). Until 0.5 ships, EXP-058 is dispatch-blocked.
- ADR-008 promotion of any `external_bfcl_v3_live` number to
  `verified` requires the H1 adapter-bias check AND a third-party
  re-run by a second contributor (the existing ADR-008 dual-grader
  pattern applies; for an external harness the second grader is
  "the published number on the BFCL leaderboard for the same
  model+date").

### Migration path

1. **This commit**: ADR-048 proposed; EXP-058 pre-reg landed;
   `BFCLHarnessAdapter` skeleton in `lab.eval.external.bfcl` (this
   ADR does NOT invoke BFCL; it scaffolds the interface).
2. **Image rev `lab-experiment:0.5`**: build adds `bfcl-eval` PyPI
   dep at a pinned version; ADR-048 amended with the version SHA.
3. **EXP-058 dispatch**: full L1+L2 cohort × 4 seeds × BFCL Live
   categories; per-model adapter-bias check; finding F-NNN published.
4. **ADR-048 transition `proposed → accepted`** gated on EXP-058
   readout showing H1 (adapter bias < 15pp per L1+L2 model) AND H2
   (L2 best > L1 best by ≥ 10pp on overall) confirmed.
5. **Follow-on EXP-059-NNN-L3** (post-acceptance): L3 frontier
   cohort under ADR-026 cost authorization; scoreboard column
   `external_bfcl_v3_live` promoted from candidate to live.
6. **Second third-party harness** (post-EXP-059): SWE-bench Verified
   wrap (`lab.eval.external.swe_bench` already has the Agentless
   path; ADR-049 will add the upstream-harness wrap for published
   comparability). GAIA / OSWorld remain deferred per the cost +
   container-spec arguments above.

### Implementation note (2026-07-08) — `BFCLHarnessAdapter` landed

Migration-path step 1's skeleton is now a working subprocess wrapper.
`BFCLHarnessAdapter` in `packages/lab-eval/src/lab/eval/external/bfcl.py`
no longer raises `NotImplementedError` for its three load-bearing
methods; the Phase 17.5 vendored surface
(`load_bfcl_tasks` / `grade_bfcl_response` / `SUITE_NAME` /
`DEFAULT_CATEGORIES`) is byte-for-byte untouched so H1's
adapter-vs-vendored comparison stays valid.

What landed:

- **`load_test_set()`** — materialises `BFCLHarnessCase` rows by reading
  the BFCL Live category question JSONs from `data_dir` (downloading from
  the pinned HF revision when absent, same mechanism as the AST-category
  `fetch_category`). No `bfcl` invocation; works from a purely local root
  (unit-tested against fixtures).
- **`run_case()` / `generate_category()`** — subprocess-wrap
  `bfcl generate --model … --test-category … --skip-server-setup
  --temperature 0.0 --result-dir …`. Because the upstream CLI is
  category-batch (no per-case flag), `run_case` memoises the generate
  process per `(model, seed, category)` — the pre-registered per-case
  contract is honoured while paying exactly one subprocess per category.
- **`evaluate()` + `score()`** — subprocess-wrap
  `bfcl evaluate … --result-dir … --score-dir …`, then parse
  `score/<model>/BFCL_v3_<cat>_score.json` summary lines. `score()`
  aggregates across seeds: per-category = mean over seeds; overall =
  case-weighted total_correct/total_cases (matches BFCL's overall
  column); fails loud (`FileNotFoundError`) if a score file is missing.
- **`load_generation_results()`** — the H1 seam: recovers per-case model
  outputs from `result/<model>/BFCL_v3_<cat>_result.json` and re-shapes
  each into the OpenAI-style `tool_calls` list `grade_bfcl_response`
  consumes, so the same outputs can be graded by both the upstream
  harness (`score()`) and the vendored grader — making the adapter-bias
  number computable per EXP-058 H1.
- **`_ensure_available()`** — resolves the `bfcl` binary from `bfcl_venv`
  (isolated venv, NOT the lab uv workspace) or PATH (the container-image
  case) and **fails loud** with `UPSTREAM_INSTALL_HINT` when absent —
  never silently no-ops.
- **`_tool_schema_for_lab_surface()`** — deliberately still
  `NotImplementedError` (EXP-058 §"Out of scope"; reserved for the
  lab-tools-on-BFCL follow-on).

The single subprocess boundary (`_run_bfcl`) is injectable
(`subprocess_run=`), so the adapter is fully unit-tested against a
mocked boundary + golden result/score fixtures with the heavyweight
`bfcl-eval` dep still uninstalled (dispatch-blocked posture preserved).

**Verify-on-install caveats** (confirm during the EXP-058 smoke step,
before dispatch — the exact CLI flag names + BFCL's on-disk result/score
layout are version-pinned and were coded against the documented v3 CLI,
not a live install):
1. `bfcl-eval` must be installed in the `lab-experiment:0.5` image or an
   isolated venv passed via `bfcl_venv=` — install command:
   `python -m pip install 'bfcl-eval'` (pin the version in
   `conf/lab-experiment-image.sha` before dispatch). It is intentionally
   NOT added to the lab uv workspace / `pyproject`.
2. The generate/evaluate argv (`_generate_args` / `_evaluate_args`) and
   the `result/` + `score/` path layout (`_result_file` / `_score_file`)
   are the two things to reconcile against the pinned CLI; both are
   isolated one-liners for a cheap fix if upstream renamed a flag.
3. The BFCL `result` entry serialization consumed by
   `load_generation_results` handles the decoded-AST and OpenAI
   function-object shapes; confirm which shape the pinned OpenAI handler
   writes and extend `_result_to_tool_calls` if it differs.

Remaining before EXP-058 can dispatch (unchanged from the pre-reg's
"Un-met dispatch dependencies"): image rev `lab-experiment:0.5`, the
decoding-surface calibration + published-baseline + smoke + full-sweep
driver scripts, and the GPU-calendar / Ollama-Cloud-Pro-parallelism
gates.

## Alternatives considered

### A. Adopt GAIA as the first third-party harness

Rejected. GAIA's signal is more valuable for the lab's end-state
(deployable agents that browse + reason), but the per-question
container spec (multi-modal, web egress, file manipulation) re-
litigates ADR-039 and the L2 cloud models in the lab's cohort don't
expose tool-calling against a browser. The lab would land a harness
with no model to score on it without first ADR-ing a GUI/browser
container spec. ADR-048 with GAIA becomes ADR-048 + ADR-049 + ADR-050;
deferred to a future cycle.

### B. Adopt SWE-bench Verified as the first third-party harness

Rejected for first slot. The lab already has SWE-bench infrastructure
(`lab.eval.external.swe_bench` patch-runner). Wrapping the upstream
harness on top would mostly be re-running a subset we can already
score — the marginal value is the comparable-to-leaderboard
number, but per-issue wall clock (clone + install + test) is multi-
minute, the 500-issue suite is multi-hour per model per seed, and
the lab's GPU calendar (pueue 237 + 238 + EXP-053 queue) is full.
Queue as ADR-049 once BFCL is landed and the harness pattern is
validated.

### C. Adopt OSWorld

Rejected. No GUI/desktop-driving tools in the lab's `TOOL_SERVERS`
today. Adoption requires a new tool surface ADR (e.g. ADR for
`xdotool_exec` / `gui_screenshot` / `gui_click`) and a new container
spec that ships a GUI VM. Out of scope.

### D. Fork BFCL into the lab repo (vendor everything)

Rejected. The vendoring policy section above covers this. Forking
buys reproducibility-of-the-harness at the cost of drift-from-
upstream — and the lab can already get harness reproducibility by
pinning the upstream PyPI version, which is what the wrap-don't-
fork path does.

### E. Re-run the Phase 17.5 vendored grader and call it "the lab's
BFCL number"

Rejected as a substitute for cross-published comparability. The
vendored grader covers only 4 of BFCL's ~10 categories and was
intentionally a Phase 17.5 subset. The whole point of "first
third-party harness" is to land a number an outside reader could
verify by re-running BFCL themselves. The vendored grader cannot
produce that number even if it were extended to all categories —
upstream grader changes / dataset refreshes drift the score, and
the lab is downstream of those.

### F. Skip third-party harnesses; keep all evals lab-internal

Rejected. The lab has internal evals; the gap is in cross-published
comparability, not internal-eval coverage. Without a published-
comparable number for any subject, lab findings carry an
unavoidable "trust the lab's bench" caveat that BFCL adoption
removes for the function-calling subset.

## Status

`proposed`. Transition to `accepted` gated on EXP-058 readout:
H1 (adapter-bias < 15pp per L1+L2 model) AND H2 (L2 best > L1 best
by ≥ 10pp on overall accuracy) both confirm. Until then, BFCL
harness numbers ship as `raw` per ADR-008, the scoreboard column
`external_bfcl_v3_live` is `candidate` (not `live`), and downstream
findings must name the source as "BFCL harness wrapper, ADR-048
proposed".
