---
doc_id: exp-067-swe-bench-verified-harness-tax
title: 'EXP-067: SWE-bench Verified slice — harness-tax for coder + agentless, model held fixed'
zone: lab
kind: exp
status: proposed
owner: m
created: '2026-07-05'
last_updated: '2026-07-14'
last_verified: '2026-07-05'
tags:
- lab
- exp
- agent
- swe-bench
- coder
- agentless
- harness-tax
- pass-caret-k
- contamination
depends_on:
- kind: doc
  target: exp-066-weak-bodies-n8-verdict
- kind: doc
  target: exp-041-agentless-vs-pte
- kind: doc
  target: adr-004-reliability-discipline
- kind: doc
  target: adr-056-body-version-lifecycle
- kind: code
  target: packages/lab-eval/src/lab/eval/external/swe_bench.py
- kind: artifact
  target: docs/exp/_data/swe-bench-verified-v1.0.yaml
---

# EXP-067 — SWE-bench Verified slice: measuring harness tax

## Motivation

EXP-066 closed out the five "weak" bodies: with the right model and infra,
`coder` (qwen3-coder-30b) and `agentless` (devstral-24b) both scored **1.00**
on their EXP-065 code-fix task. But that task is a **toy** — one hand-picked
`is_even` fix. A 1.00 there means "the model + harness clear a simple bar
cleanly," **not** "as capable as the public leaderboard." The absolute number
is not comparable to SWE-bench.

The actually-actionable question the toy task cannot answer:

> **When we run our production model through our body/harness on *real*
> SWE-bench instances, do we recover the resolve-rate that same model posts on
> the public leaderboard — or does our harness cost us points?**

That delta is the **harness tax**. If it is ≈0, our bodies are *model-limited*
(the way to get better is a better model). If it is large, they are
*harness-limited* (localization, patch-application, test-loop, or prompt gaps
we can fix in code — exactly the class of bug EXP-066 already found in
agentless's diff applier). This EXP measures it.

## Hypothesis (pre-registered)

**H1 (primary).** On a stratified slice of real SWE-bench Verified instances,
each body's resolve-rate is within a modest tax of its underlying model's
public SWE-bench Verified figure:

- `coder` (qwen3-coder-30b) harness tax ≤ 15 pp below the public
  qwen3-coder-30b Verified figure.
- `agentless` (devstral-24b) harness tax ≤ 15 pp below the public devstral-24b
  Verified figure (or the published Agentless-method figure, whichever the
  model card cites).

**H0.** Resolve-rate collapses to near-0 on real instances (as it did on the
toy task *before* the fixes), indicating the harness — not the model — is the
binding constraint, and naming the next fix.

The 15 pp threshold is a pre-registered line, not a prediction; the *reported
quantity* is the measured tax with a bootstrap CI, and the finding stands
whichever side of the line it lands on.

## Design

### Suite / slice

- Source: `docs/exp/_data/swe-bench-verified-v1.0.yaml` — **50 real** Verified
  instances already vendored from `princeton-nlp/SWE-bench_Verified` (2026-06-18,
  stratified round-robin by `repo`), each carrying `repo`, `base_commit`,
  `environment_setup_commit`, `version`, `difficulty`, and the
  `FAIL_TO_PASS` / `PASS_TO_PASS` pytest selectors.
- **Slice: 12 instances**, chosen stratified across (repo, difficulty band) so
  no single library or difficulty dominates. Slice list frozen in the driver
  (`SLICE_SLUGS`) and echoed into `ExpRun.params` — pre-registration binds the
  exact instances. 12 (not the full 50, not the 20–30 first floated) is the
  compute/coverage trade: see the cost note below. The driver takes
  `--slice N` so a follow-up can widen coverage without a new pre-reg, but the
  headline verdict is on the frozen 12.

### Arms (bodies), model held fixed

| Arm | Body | Model (frozen) | Public comparison target |
|---|---|---|---|
| A | `coder` | `qwen3-coder-30b` | qwen3-coder-30b SWE-bench Verified figure |
| B | `agentless` | `devstral-24b` | devstral-24b / Agentless-method Verified figure |

Each body runs on its EXP-066 production default (commit `9dcb830`). The public
figures are **pinned with citation at analysis time** from the model cards /
the SWE-bench leaderboard — not hardcoded here, because a pre-reg must not bake
in a possibly-stale number. The comparison is our-model-through-our-harness vs.
same-model-on-the-public-board.

### Seeds / sampling / metrics

- **N = 8 seeds** per (arm, instance) — ADR-004 floor. Sampling temperature
  **0.2** (light) so seeds actually vary; greedy would make all 8 identical and
  waste the pass^k signal.
- **Primary metric — resolve-rate:** pooled pass@1 over all (instance × seed)
  cells per arm, with a **bootstrap CI over instances** (`lab.analyze.stats.
  bootstrap_ci`, resampling instances not cells, so the CI reflects
  instance-level variance — the honest unit). This is the leaderboard-comparable
  number.
- **Secondary — pass^k (k = 1, 4, 8)** per instance, averaged (`pass_caret_k`):
  does the body solve an instance *reliably* or *luckily once*.
- **Diagnostics (harness-tax decomposition):** `applied-rate` (patch applied
  cleanly), `harness-held-rate` (grader infra ran, i.e. not
  `sandbox_unavailable` / clone-fail), and mean patches-tried. These separate
  "model produced no fix" from "harness dropped a good fix" — the exact
  distinction that took agentless 0/8 → 8/8 in EXP-066.

### Grading (reuse, do not rebuild)

- Grader: `lab.eval.external.swe_bench.grade_patch(task, patch, repo_cache_dir,
  timeout_sec)` — the lab-native, `swebench`-PyPI-free harness that clones
  `repo@base_commit` (host cache at `/tmp/swe-bench-cache`), `git apply`s the
  candidate diff, best-effort installs, runs FAIL_TO_PASS then PASS_TO_PASS, and
  returns `success` iff every FAIL_TO_PASS passes AND no PASS_TO_PASS regresses.
  Soft-degrades to `applied=False, error="sandbox_unavailable"` — those cells
  are counted as harness-not-held, not as body failures.
- Body → patch wiring reuses EXP-041's proven clone-scratch + test-runner
  adapter (`_build_agentless_test_runner`, `run_arm_agentless`) verbatim for
  arm B; arm A adds the analogous coder wiring
  (`coder.code(task=, repo_root=, model=) → patch → grade_patch`).
- **Containerization (ADR-039):** the grader already runs the whole
  clone/install/test inside `lab.agent.sandbox.Sandbox`. The driver declares
  `# CONTAINER_SPEC: conf/agents/with-pddl-solver.yaml`'s sibling
  `text-only-litellm-with-lab.yaml` for the body-side model calls.
- **Persistence (ExpRun):** per-cell `trace.jsonl` flushed each grade, atomic
  checkpoint, MLflow run — a `pueue kill` mid-slice loses at most one cell.
- **Versioning (ADR-056):** `body_versions` in `ExpRun.params` records
  `coder=default@<sha>`, `agentless=default@<sha>` so this run is re-checkable
  against a future v2.

### Cost note (agent-native, not human-days)

12 instances × 8 seeds × 2 arms = **192 cells**. Each cell = cached clone +
best-effort install + FAIL_TO_PASS + PASS_TO_PASS ≈ 2–6 min wall (install
dominates; first touch of each repo warms the cache for the rest of its seeds).
Serial ≈ 10–18 h; at `max_concurrency=2` on the shared LiteLLM proxy ≈ 6–10 h.
Real schedule items: the install/test compute above, the one-time repo-cache
warm (12 shallow clones), and proxy rate-limit headroom for two tool-heavy
bodies. No user decision blocks the run once the slice is frozen.

## Contamination (declared per CLAUDE.md)

SWE-bench Verified is **fully public and in every current training mix** — so
absolute resolve-rate here is contamination-inflated. This EXP does **not**
claim an uncontaminated capability number, and the standard paired
orig/perturbed probe (PaCoST n≥100) is **not the right instrument** for the
question asked, for a specific reason:

> The quantity of interest is the **delta** `public_figure − our_resolve_rate`
> (the harness tax). Both terms are the *same model* evaluated on the *same
> public data* under the *same contamination exposure*. Contamination inflates
> both terms by (approximately) the same amount, so it **cancels in the delta**.
> The tax is contamination-invariant to first order even though the absolute
> rates are not.

Caveat named: this cancellation assumes the public figure and our run see
comparable contamination — true for an off-the-shelf model we did not fine-tune,
which is the case here (no FT; this is a harness/body eval). Because there is
no fine-tuning step, the CLAUDE.md contamination rule (scoped to *FT* EXPs whose
eval overlaps *training mix*) is satisfied by this declared reasoning rather
than by a probe.

**Optional secondary probe** (not gating): `scripts/swe_bench_perturbed_twin.py`
already exists. A follow-up can run the frozen slice's perturbed twins to bound
the absolute-inflation term directly. Out of scope for the headline verdict.

## Success criteria / what lands

- A per-arm resolve-rate with bootstrap CI over instances, the measured harness
  tax vs the pinned public figure, and the pass^8 consistency number.
- The applied-rate / harness-held decomposition, so any tax is attributed to
  *model* vs *harness*.
- Verdict feeds a finding (F-047 candidate (renumbered 2026-07-08; F-044 minted for the IOI path-patch finding)): "our coder/agentless harness
  recovers X% of the public figure on real SWE-bench Verified" — the first
  claim in this portfolio grounded on real (not toy) instances, with the
  model-vs-harness attribution the toy task could never give.

## Pre-registration

Commit of this file = pre-registration (ADR-004). The frozen 12-instance slice,
N=8, temp 0.2, the two arms/models, and the primary/secondary metrics above are
bound at commit. Driver: `scripts/exp067_swe_bench_verified_harness_tax.py`.

## Results

### Smoke gate (2026-07-05) — the verified grader was never runnable

The pre-dispatch grader smoke (one instance, no body) surfaced that
`grade_patch` has **never** worked against a real external Verified repo (EXP-041
only ever used the mini *local* grader). Three blockers, each caught at 1
instance instead of 192 cells:

1. **`git: command not found` in the grader sandbox** — FIXED. The default
   `lab-agent-sandbox` image is deliberately minimal (gVisor cold-start) and
   ships no git or build toolchain. Built a dedicated
   `lab-swe-bench-grader:0.1` (`containers/Containerfile.swe-bench-grader`:
   git + gcc/g++/gfortran + make + python3.12 + pytest) and pointed
   `grade_patch` at it (`SWE_GRADER_IMAGE`). Clone now succeeds.

2. **PyPI egress — OPEN (blocking).** `Sandbox`'s `network=[...]` is a
   *DNS-allow-list* (bakes each host's IP into `/etc/hosts`, dead-ends all
   other DNS). GitHub clone works (one stable host), but `pip install -e .`
   pulls dependencies from PyPI's Fastly **CDN** with rotating IPs, which a
   single baked `files.pythonhosted.org` IP cannot serve — so dep installs
   fail silently (swallowed by the harness's `|| true`), leaving
   `docutils` / `platformdirs` / etc. missing and pytest collection erroring.
   Proven: the same install runs clean under *unrestricted* podman network.
   `network="host"` did **not** fix it (the sandbox still injects a dead-DNS
   override → `Could not resolve host: github.com`). A real fix routes pip
   through the lab-web-egress proxy (single allow-listable host + token) or
   teaches `Sandbox` a broader-egress mode — an egress-posture decision.

3. **Per-instance environment pinning — LOOMING.** Old rows (e.g.
   `psf-requests-1142`, 2013-era) import `cgi` and won't collect under Python
   3.12 regardless of egress. SWE-bench's official harness solves this with
   per-instance conda envs pinned to each row's `environment_setup_commit`.
   Our single-image best-effort install will only ever grade the
   modern-Python-runnable subset of the vendored 50.

**Verdict:** the lab-native grade_patch harness has an exec-environment gap
(egress + per-instance env pinning) that is a real project on its own. Rather
than build it, EXP-067 adopts the **official SWE-bench harness** (below).

### Official-harness path (2026-07-05, user decision) — VALIDATED

Grade with SWE-bench's official per-instance Docker images (`swebench` 4.1.0),
which already solve env-pinning + egress. This box has a real **Docker 29.6.1**
daemon (images on `/data/docker`, 225 GB free), so the official harness runs
natively — no podman bridge.

- **Isolation:** `swebench` installed in a dedicated venv at
  `/data/lab/swebench-harness/.venv` (never touches the lab `uv.lock`, per the
  uv-sync-breaks-containers gotcha). Driver runs in the lab venv, shells out to
  the swebench venv for grading.
- **Gold-patch smoke — PASS:** `astropy__astropy-12907` graded with its gold
  patch → **resolved 1/1 in 74 s** (image build + apply + FAIL_TO_PASS +
  PASS_TO_PASS). The official harness works end-to-end here.
- **Body→harness integration — PASS:** `scripts/exp067_official_harness.py`
  drives coder body → `predictions.jsonl` → official harness → parsed report →
  aggregation → ExpRun. One-cell loop clean (submitted=1, completed=1,
  error=0, empty_patch=0). Coder produced a real diff to `requests/sessions.py`
  on `psf__requests-1142`; it legitimately did not resolve that hard 2013
  instance — the *loop* is validated, resolve-rate TBD at N=8.
- **Serving confirmed live:** litellm (:4000, `lab-litellm` container) routes
  `qwen3-coder-30b` / `devstral-24b` → Ollama (`qwen3-coder:30b`,
  `devstral:24b`).

Slice → swebench instance ids frozen in the driver's `SLICE` map (12 repos).
Metrics unchanged (resolve-rate + bootstrap CI over instances + pass^k).

### Pipeline built + validated in-container (2026-07-05)

ADR-039-compliant 3-phase split shipped (`scripts/exp067_official_harness.py`
`--phase checkout|generate|grade`, launcher `scripts/exp067_launch.sh`):
checkout (host, github egress) → generate (containerized bodies via lab-dispatch,
model over `lab-litellm:4000`) → grade (host docker, official harness). Paths are
CWD-relative so `/data/lab/code` (host) and `/lab/code` (container) agree.
Container host-service reachability fixed: `LAB_PG_DSN` + `LAB_MLFLOW_URL` routed
via the tailnet IP in the with-lab spec (same fix as `OLLAMA_HOST`; also repairs a
silent MLflow soft-degrade for every containerized EXP). Output dir pre-chmod
0777 so the uid-10001 container can write.

**Validated end-to-end in-container** (single-cell dispatches): the body reads the
mounted checkout, engages the model + tools (many `200 OK` completions), and writes
predictions; pg + MLflow reachable.

### KEY FINDING — the coder arm is *serving*-limited, not model-limited

On real multi-step SWE-bench tasks the coder body (qwen3-coder-30b via **Ollama**)
reliably aborts mid-loop with:

> `Ollama_chatException: XML syntax error ... element <function> closed by </parameter>`

i.e. the model emits a malformed tool-call and Ollama's parser 500s. Many tool
calls per task ⇒ this triggers with near-certainty (0/3 instances produced a
patch). **EXP-066's coder 1.00 was an artifact of the toy task** (a handful of
tool calls that happened to parse); real agentic coding exposes the
qwen3-coder-30b × Ollama function-calling incompatibility. This is itself a
deployability result: the coder body's real-task capability is gated by the
serving stack, not the model's coding ability. (F-047 candidate (renumbered 2026-07-08; F-044 minted for the IOI path-patch finding).)

**agentless (devstral-24b) is unaffected** — it repairs via direct completion
prompts, not Ollama function-calling. In-container it produced a valid 437-char
diff to `requests/models.py` on the first cell, no errors. → the **agentless arm
is ready for the N=8 run now**; the coder arm is gated on a serving fix (corrected
Ollama tool-call template, a non-Ollama serve for qwen3-coder, or a cloud coder
model).

### N=8 RESULT — agentless/devstral-24b, 12 instances × 8 seeds (2026-07-06)

Ran clean end-to-end (generate ~2 h containerized, grade ~15 min host docker,
96 cells, 0 grader errors). MLflow experiment 107; `result.json` under
`analysis/exp-067/official/`.

| metric | agentless / devstral-24b |
|---|---|
| **resolve-rate** | **0.00** (0/96 cells) |
| resolve-rate CI95 (over instances) | [0.00, 0.00] |
| pass^1 / pass^4 / pass^8 | 0 / 0 / 0 |
| non-empty patches | 39/96 (~40%) |
| non-empty → applied cleanly, graded, 0 errors | yes |

**This is a real result, not a plumbing fault** — the gold patch resolved 1/1 on
the same harness, the 39 non-empty patches applied and were graded with **zero**
harness errors, they were simply **wrong** (0 resolved). Per-instance: 5/12
instances always produced a (wrong) patch (django, seaborn, xarray, sphinx 8/8;
requests 7/8); the other 7/12 produced **no patch at all** (localization/repair
came up empty).

**Interpretation — the harness/scaffold tax is essentially total.** Public
Agentless-method + a ~24 B model lands near ~40–50 % on Verified; our body lands
at **0 %**. The gap is dominated by scaffold quality, not raw model capability.
Three confounds, declared:

1. **`run_tests=False`** — I disabled agentless's own test-based candidate
   *selection* loop (it normally runs reproduction + regression tests to pick the
   best of several repair candidates), because giving it per-candidate test
   feedback needs the executable environment that motivated using the official
   harness for final grading in the first place. Without selection the body
   returns an unfiltered candidate. This is likely a large factor and makes 0/12
   a **lower bound**, not a clean model verdict.
2. **Lab reimplementation** — `lab.bodies.agentless` is the lab's Agentless-style
   body, not the published Agentless pipeline (weaker localization, single-sample
   repair, no ensembling).
3. **Hard/old slice** — the frozen 12 skew old (requests 2013, django) and span
   compiled-heavy repos.

**Verdict:** on real SWE-bench Verified, our agentless body as configured resolves
0 % — the deployable-agent gap is scaffold-limited. Combined with the coder arm's
Ollama tool-call abort, EXP-067's headline is that **neither SWE body is
real-task-deployable today**, for *different* reasons (coder: serving; agentless:
scaffold). That is the honest answer to "how capable are our agents vs can be."

**Next levers** (in impact order): (a) restore agentless test-selection with a
cheap per-candidate runner; (b) fix the qwen3-coder Ollama tool-call template and
run the coder arm; (c) benchmark the *published* Agentless pipeline as an upper
bound to separate scaffold from model. F-047 candidate (renumbered 2026-07-08; F-044 minted for the IOI path-patch finding).

## Amendment 2026-07-14 — re-run declarations: run_tests=True + verifier_stage wiring (campaign 2b.2 / 2b.6 / 2b.11)

Declared BEFORE the re-run dispatches. The 2026-07-06 N=8 result above stands
as recorded (agentless 0/96, coder serving-blocked); this amendment declares
the re-run's configuration explicitly so the change is pre-registered, not
retro-fitted.

### 1. `run_tests=True` — DECLARED for the re-run

The original N=8 run executed with agentless's test-based candidate-selection
loop **DISABLED** (`run_tests=False`) — named in the Results as declared
confound #1 and judged "likely a large factor", making the 0/96 a lower
bound. The re-run flips it: **`run_tests=True`** (campaign lane 2b.6,
"agentless run_tests=True restore"), so the body runs reproduction/regression
tests to select among repair candidates before submitting a patch. This is
the pre-registered configuration change of the re-run; the prior run remains
the run_tests=False baseline the delta is measured against.

### 2. Verifier-stage wiring — harness change, noted

The `coder` and `agentless` bodies gain `verifier_stage` wiring (campaign
lane 2b.2, the ADR-014 compose-time gate compliance work). Declared as a
harness change of the re-run; it is body-plumbing, not a new hypothesis.

### 3. Coder arm — conditional, declared

The coder arm stays gated on the qwen3-coder×Ollama tool-call serving fix
(campaign lane 2b.5, the KEY FINDING above). If the fix has not landed at
dispatch time, the re-run executes **agentless-only** — declared here as a
permitted partial dispatch, not a deviation; the coder arm follows when 2b.5
clears.

### What does NOT change

Same frozen 12-instance slice, **N=8 seeds**, temperature 0.2, same
arms/models (coder=qwen3-coder-30b, agentless=devstral-24b), same official
SWE-bench harness grading path, same metrics (resolve-rate + bootstrap CI
over instances + pass^k + the applied/harness-held decomposition). H1 (≤15 pp
harness tax) and H0 remain the criteria, and the contamination
delta-cancellation posture is unchanged.
