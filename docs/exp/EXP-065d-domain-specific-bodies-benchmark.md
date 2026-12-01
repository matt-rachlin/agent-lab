---
doc_id: exp-065d-domain-specific-bodies-benchmark
title: 'EXP-065d: domain-specific body cluster — bespoke-task capability benchmark'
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
- bodies
- reliability
- pass-caret-k
- portfolio-benchmark
depends_on:
- kind: doc
  target: adr-055-body-lifecycle-archival-policy
- kind: doc
  target: exp-065a-composition-bodies-reasoning-benchmark
- kind: code
  target: scripts/exp065d_domain_specific_bodies_benchmark.py
---
# EXP-065d: domain-specific body cluster — bespoke-task capability benchmark

Date created: 2026-07-05
Status: results landed 2026-07-05 (see § Results)
Pre-registered: this commit.

## Question

Phase A of the portfolio review (ADR-055) archived 17 bodies by static
inspection. The remaining 40 need real capability evidence before any
further keep/archive call. EXP-065a covered the 8-body general-purpose
reasoning/composition cluster (one shared call shape, one shared suite).
This EXP covers a very different cluster: **6 domain-specific bodies that
each operate in a different domain and therefore each need their OWN
small, bespoke task and grader** — there is no meaningful shared suite
across a coding agent, a Lean prover, a PDDL planner, a stats consultant,
a BDI deliberator, and a SWE-bench-style repair agent.

The bodies: `coder`, `theorem_prover`, `pddl_planner`, `stats_consultant`,
`bdi`, `agentless`.

The point of this pass is the same as EXP-065a's: establish which bodies
show real signal on a trivially-checkable domain task vs which fail
outright (a stronger archive signal than "never benchmarked"), plus surface
which bodies are **undispatchable in this environment for lack of an
external binary** — an orthogonal fact from body quality.

## Environment availability (checked 2026-07-05, before pre-registration)

Two of these bodies depend on an external solver binary. Both were checked
against this box rather than assumed:

- **Lean 4 (theorem_prover): AVAILABLE.** `/home/user/.elan/toolchains/` holds
  `leanprover--lean4---v4.32.0-rc1` (plus v4.31.0), and
  `/data/lab/datasets/mathlib4` exists. `conf/agents/with-lean.yaml`
  bind-mounts `/home/user/.elan` → `/opt/elan` and pins that exact toolchain
  on PATH (matching what EXP-046 used). So the Lean cell is genuinely
  runnable — it must be dispatched under `with-lean.yaml`, NOT the default
  spec (the default `text-only-litellm-with-lab.yaml` does not mount Lean).
- **Fast Downward (pddl_planner): NOT AVAILABLE.** `fast-downward` /
  `downward` is absent from the host PATH, is not installed in the
  `localhost/lab-experiment:0.4` image (`containers/Containerfile.lab-experiment`
  installs no planner), and no container spec bind-mounts a planner binary.
  `tests/unit/agent/test_pddl_solve.py` confirms the smoke fixtures are
  skipped in CI with reason `"downward / fast-downward binary not installed"`.
  Per `conf/sweep/exp-045-bdi-modulo-neurosymbolic.yaml` the Fast Downward
  install was always a prerequisite that was never met on this box.

  **Consequence, stated plainly:** with no solver present, `pddl_solve`
  returns `status="unavailable"`, so `pddl_planner` returns
  `status="unavailable"` and the pddl cell WILL score 0/N in this
  environment. That is an environment limitation, not evidence the body is
  broken — the NL→PDDL formalize step and the verbalize step still run; only
  the solve step degrades. The task + grader below are written and committed
  so the cell is **ready to run unchanged the moment Fast Downward is
  installed and SHA-pinned** (per ADR-055 the design-intent bodies get a
  real benchmark pass before an archival call, and this keeps that promise
  honest rather than silently shipping an untestable cell as if it passed).
  The Phase-C keep/archive decision for `pddl_planner` must NOT be made from
  this run's pddl score; it needs a Fast-Downward-enabled re-run.

## Method

**Bespoke task + grader per body** (each grader is trivially checkable by
construction; correctness is functional, not recall, so there is no
contamination risk):

| body | task / artifact | gold / grader |
|---|---|---|
| `coder` | Synthetic scratch repo (written fresh at runtime under `/workspace`, never under the ro `/lab/code`) with `calc.py::sum_to_n(n)` carrying an off-by-one bug (`range(1, n)` — excludes `n`). Docstring states it must sum 1..n inclusive. Task: "fix the bug so it matches its documented behavior." | Apply the returned `patch` with `git apply`, exec `calc.py`, require `sum_to_n(5) == 15` and `sum_to_n(1) == 1`. |
| `theorem_prover` | Prove the Lean 4 theorem `theorem exp065d_add_zero (n : Nat) : n + 0 = n` (trivial; `rfl` / `simp` / `omega` all close it). | `result.proved is True`. Runs under `with-lean.yaml`. |
| `pddl_planner` | `goal_nl="The light is on."`, `world_state_nl="The light is off. There is a switch that toggles the light."` | `status == "plan_found"` and non-empty `plan`. **Expected 0 here** (no Fast Downward — see § Environment availability). |
| `stats_consultant` | `question="What is the arithmetic mean of the array x?"`, `data={"x": [1,2,3,4]}`. Mean = 2.5 (chosen so the gold token `2.5` is distinctive and not a member of the echoed data array). | `"2.5"` appears in `interpretation` / `raw_answer` / `result`. |
| `bdi` | `observation="The kettle is boiling over and is about to overflow onto the stove."` | Keyword match on the returned `action`+`rationale`: any of turn/switch/shut off, remove/take off/lift, unplug, reduce/lower heat, off the heat/stove/burner. |
| `agentless` | Synthetic repo (`mypkg/mathutil.py::is_even` uses `% 2 == 1` — wrong operator; plus a padding module so localization has a real choice) + an issue naming `mathutil.is_even` and the symptom. A minimal in-process `test_runner` is injected (no real test suite in a scratch repo): it copies the repo, applies the produced patch, execs `mathutil.py`, and asserts `is_even(4) is True and is_even(3) is False`. | `result.tests_passed is True` (i.e. the injected runner's verdict). |

**Container specs.** The file-level `# CONTAINER_SPEC` header is
`conf/agents/text-only-litellm-with-lab.yaml`, which covers 5 of the 6
bodies. `theorem_prover` is the exception — it needs
`conf/agents/with-lean.yaml` (Lean toolchain bind-mount, as EXP-046 used).
The driver records the intended spec per body in its params and in every
cell, and the `--bodies` subset arg lets `theorem_prover` be dispatched
separately under `with-lean.yaml`:

- Dispatch 1 (default spec): `--bodies coder,pddl_planner,stats_consultant,bdi,agentless`
- Dispatch 2 (with-lean spec): `--bodies theorem_prover`

**Grading**: functional per the table above. **Stats**:
`lab.analyze.stats.pass_at_1` + `bootstrap_ci` (the canonical shared module),
computed per body across its N seed cells.

**Depth**: N=3 seeds (light pass, per the portfolio-review plan) × 6 bodies
= 18 cells (15 under the default spec + 3 under `with-lean.yaml`). Per-body
task, so each body's pass@1 is over its 3 seeds.

## Hypotheses

- **H1 (per-body signal, not a pass/fail gate at this N):** report pass@1 +
  bootstrap CI per body. No fixed threshold — the point is separating bodies
  with real domain capability from bodies that fail their own trivial task.
- **H2 (outlier detection):** any body scoring 0/3 on its trivial task at
  this N (other than `pddl_planner`, whose 0 is a known environment
  limitation, not a body defect) is a strong Phase-C archive candidate.
- **H3 (environment vs body):** `pddl_planner` is expected to score 0 here
  purely because Fast Downward is absent. Its keep/archive decision is
  explicitly deferred to a solver-enabled re-run; this run must not be cited
  against it. `theorem_prover`, by contrast, has a genuinely available Lean
  toolchain, so its score IS load-bearing.

## Results

Dispatched 2026-07-05 alongside 7 sibling clusters. `coder` and
`stats_consultant`'s first-pass cells were mostly/entirely
`ReadTimeout`-poisoned by that concurrency; both, plus `theorem_prover`
(2/3 timeouts, under `with-lean.yaml`), were re-dispatched alone
afterward. Numbers below are the clean re-run for those three; `bdi`,
`agentless`, `pddl_planner` are from the original concurrent pass (their
failures were not timeout-shaped — see per-body notes).

| body | pass@1 | 95% CI | note |
|---|---|---|---|
| bdi | 0.67 | [0.00, 1.00] | 2/3 seeds passed cleanly, no errors |
| pddl_planner | 0.00 | [0.00, 0.00] | environment-gated, see below — not a capability verdict |
| agentless | 0.00 | [0.00, 0.00] | ran clean (~8.5s/cell, no errors), patch didn't fix the bug |
| coder (re-run, clean) | 0.00 | [0.00, 0.00] | ran clean (41–102s/cell, no errors), patch didn't fix the bug |
| stats_consultant (re-run) | 0.00 | [0.00, 0.00] | **inconclusive** — all 3 seeds hit the 60s tool-call timeout even in isolation; not a capability verdict, see below |
| theorem_prover (re-run, clean, `with-lean.yaml`) | 0.00 | [0.00, 0.00] | ran clean (9–13s/cell), Lean kernel rejected every proof attempt |

**pddl_planner** — confirmed, per the pre-reg's flagged environment gap,
that Fast Downward is genuinely absent from this image; the body
correctly returns `status="unavailable"` rather than crashing. The 0.00
here is an environment limitation, not a body-capability finding; Phase
C should defer `pddl_planner`'s keep/archive call to a solver-enabled
re-run rather than citing this number.

**stats_consultant** — the clean re-run (no cross-cluster contention)
*still* hit `ReadTimeout: timed out` at the 60s mark on all 3 seeds. That
rules out cross-experiment concurrency as the cause but does not
establish incapability — it means the body's default `timeout=60` is too
tight for its shipped tool-calling loop on this task, full stop. This is
a config/harness-tuning finding, not a capability finding: Phase C
should re-run with a longer timeout before drawing any conclusion about
`stats_consultant`.

**coder / agentless / theorem_prover** — all three are now clean,
non-timeout, genuine failures: `coder` produced a patch that didn't fix
`sum_to_n`'s off-by-one across all 3 seeds; `agentless` similarly failed
to produce a passing patch for the injected `is_even` bug; `theorem_prover`
produced `status=rejected, proof=None` on all 3 seeds for the trivial
`n + 0 = n` goal — notably, the driver's log shows "premise retrieval is
a Phase 2 stub (no Mathlib KB)" on every call, so the LLM had to write
Lean 4 syntax from its own weights with zero retrieved lemma context;
this may be a config/RAG-completeness gap rather than a pure model
capability gap (worth a follow-up re-run once Mathlib premise retrieval
is wired, before treating this as a hard archive signal against
`theorem_prover`).

**bdi** is the one clear positive in this cluster: 2/3 seeds correctly
proposed a sensible kettle-related intention with no errors.

## Results — environment-gap fixes (2026-07-05, post-merge follow-up)

Two of this cluster's three environment-limited bodies were fixed and
re-run; the third turned out to be a deeper problem and was deferred.

| body | before | after fix | fix |
|---|---|---|---|
| stats_consultant | 0.00 (60s timeout, all seeds) | **1.00** (3/3, no errors) | default `timeout` 60→120 in `consult()` — the tool surface's own per-call budget (8 tool calls × 20s python_consult cap) can exceed 60s, so the outer budget was tighter than the inner one allowed |
| pddl_planner | 0.00 (`status="unavailable"`) | 0.00 (`status="parse_error"`) — **now a real capability signal** | built Fast Downward from source (`aibasel/downward`, no distro package) at `/data/lab/tools/fast-downward`, bind-mounted ro via a new `conf/agents/with-pddl-solver.yaml` spec; driver's `BODY_SPEC` now routes `pddl_planner` there |
| theorem_prover | 0.00 (retrieval stub) | **deferred — not fixed** | see below |

**pddl_planner is now genuinely measurable.** With the solver present,
the body no longer soft-degrades to `unavailable`; it emits real PDDL and
the solver rejects it (`parse_error`) because the model hallucinates
invalid requirement flags (`:fluents :additive :non-preventive`) and
unbalanced/contradictory effects. That 0.00 is now a real weak-capability
signal (the formalizer LLM can't produce valid PDDL for a trivial
light-toggle task), exactly what the N=8 run should characterize — not
an infra gap. **Durability note:** the Fast Downward build lives on
`/data` (RAID0, re-buildable from git — not unique work); if `/data` is
wiped it must be rebuilt via `python3 build.py` (use `PATH=/usr/bin:$PATH`
to avoid the `~/.local/bin/cc` tmux-launcher shadow).

**theorem_prover — retrieval wiring attempted, reverted, deferred as real
follow-up work.** The pre-reg flagged the missing Mathlib premise
retrieval as a possible confound. Attempting to wire it via the shared
`kb_query` tool against the existing `mathlib4` KB surfaced two blocking
problems, both verified empirically:

1. **Embedder dimension mismatch.** The `mathlib4` KB index was built with
   `Qwen3-Embedding-0.6B` (1024-dim, per its manifest), but `kb_query` /
   `hybrid_query` default to `DEFAULT_EMBED_MODEL = "qwen3-embedding:8b-q8_0"`
   (4096-dim, confirmed by a direct Ollama embed call). The general tool
   is simply the wrong instrument for this KB.
2. **Full-table BM25 scan.** With `fusion="rrf"`, `hybrid_query` pulls all
   200,268 rows into memory (`tbl.to_arrow().to_pylist()`) and JSON-parses
   a sparse vector per row on every query — a direct host timing test
   exceeded 180s and was killed. Plus the 0.6B→9GB-model-load cost on
   first query in each fresh container.

Wiring the retrieval as attempted *regressed* the body from a working
~10s/cell to a 120s timeout, so it was reverted. The **correct** approach
is the one `scripts/exp046_theorem_prover.py` already uses: load the
matching `Qwen3-Embedding-0.6B` SentenceTransformer in-process, use
dense-only `_dense_search` (not the hybrid BM25 path), and cache the
opened table across calls. That is a real, scoped piece of work — port
exp046's cached-dense retrieval into the body — not a quick environment
fix, and is deferred rather than rushed. **Consequence for the verdict:**
`theorem_prover`'s 0.00 stands as a retrieval-free capability signal (the
model can't prove even `n + 0 = n` from its own weights); the
"retrieval confound" is downgraded from "quick fix pending" to "genuine
follow-up: port cached-dense mathlib4 retrieval per exp046."

Status flip 2026-07-08: results recorded in F-043 (see findings index).
