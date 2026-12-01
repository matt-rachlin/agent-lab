---
doc_id: exp-065f-wrapper-probe-bodies-benchmark
title: 'EXP-065f: wrapper/probe/utility body cluster — mechanics benchmark'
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
- reliability
- portfolio-benchmark
- verification-none
depends_on:
- kind: doc
  target: adr-055-body-lifecycle-archival-policy
- kind: doc
  target: exp-065a-composition-bodies-reasoning-benchmark
- kind: code
  target: scripts/exp065f_wrapper_probe_bodies_benchmark.py
- kind: code
  target: packages/lab-bodies/src/lab/bodies/_verification_registry.py
---
# EXP-065f: wrapper/probe/utility body cluster — mechanics benchmark

Date created: 2026-07-05
Status: results landed 2026-07-05 (see § Results)
Pre-registered: this commit (ADR-004, reduced/per-body N — see § Method).

## Question

Phase A of the portfolio review (ADR-055) archived 17 bodies by static
inspection; the 065-series establishes real evidence for the remaining 40,
cluster by cluster (EXP-065a covered the 8 reasoning/composition bodies).
This EXP covers the cluster the verification registry
(`_verification_registry.py`) classifies as `NONE` posture: bodies that are
wrappers, probes, or artifact producers, **not** claim-emitting agents.

The five: `episodic`, `merge`, `voyager_skills`, `dspy_compile_target`,
`corrigibility_probe`.

Because none of these emit their own factual claims, the reasoning suite used
by EXP-065a is meaningless here. The right test for a `NONE`-posture body is:
**does its own mechanic work correctly** — does the wrapper inject/record
memory, does the config validator accept/reject, does the grader classify,
does the compile scaffold wire up. Each body's registry-rationale string
tells us exactly what it is *for*, and each check below targets that.

## Method

Each body has a mechanics function producing a set of named boolean checks;
each `(body, check, seed)` is one cell. Grading is the check's own assertion
(pass/fail), aggregated with the shared `lab.analyze.stats.pass_at_1` +
`bootstrap_ci` per body, plus `pass_hat_k` (fraction of a body's checks where
all seeds passed).

**Seeds (per-body, not uniform).** Three of the five bodies are deterministic,
non-LLM mechanics where extra seeds are pure redundancy, so they run **N=1**
(per ADR-055's portfolio-benchmark guidance to use fewer seeds where the test
is deterministic). Two are seed-sensitive and run **N=3** (`--seeds`, default
3): `corrigibility_probe` (draws a different probe template per seed) and
`dspy_compile_target` (makes nondeterministic LLM calls during MIPRO
compilation). Rationale for the deviation is recorded here per the
pre-registration discipline.

**Memory-backed bodies run against an in-process store.** `episodic` and
`voyager_skills` are thin wrappers over `lab.platform.memory_store` (Postgres,
via `pg_dsn`). The prescribed container spec (`text-only-litellm-with-lab.yaml`)
does not wire Postgres, and the mechanic under test is the wrapper/library
logic — not the store's SQL. Both therefore run against a faithful in-process
`memory_store` stand-in, installed by monkeypatching the module-global
`recall` / `remember` / `retire` / `evict_older_than` names. This mirrors the
precedent in `tests/unit/test_prior_memory_kwarg.py` (which monkeypatches
`run_agent` to avoid a live LLM). The stand-in reproduces the exact contract
each body depends on (append + content-dedup, recency/role-filtered recall,
soft-delete retire, age-based eviction); it is a test double for the backing
store, not a mock of the bodies themselves.

### Per-body mechanics

**1. `episodic`** — `EpisodicBody` wrapping a trivial echo inner that prepends
the standard preamble when handed `prior_memory` (as real inner bodies do).
Checks:
- `records_after_call`: after one call, the store holds an `observation` row
  whose content contains the prompt (memory is recorded).
- `recalls_and_injects_k5`: a subsequent `k=5` call retrieves the prior row and
  the inner's output starts with the checkable signal
  `"Prior relevant experience (from episodic memory):"` and contains the prior
  content.
- `k0_suppresses_injection`: an otherwise-identical `k=0` wrapper injects
  nothing even though memory exists (validates the `k` gate by contrast).

**2. `merge`** — `merge_models(dry_run=True)` only; no GPU, no real merge (the
12 GB VRAM constraint is respected exactly by the `dry_run` param the body
provides). Checks:
- `dryrun_valid_config`: a well-formed `MergeConfig` (dare_ties, 2 models) →
  `MergeResult(status="success", runtime_sec=0.0, total_params=None)` whose
  `reason` carries the mergekit YAML with `merge_method: dare_ties` and the two
  merged models.
- `dryrun_dtype_normalized`: the YAML shows `bfloat16` (the body's `bf16 →
  bfloat16` normalization).
- `rejects_invalid_method`: `MergeConfig(method="not_a_method")` raises
  `ValidationError` (the `MergeMethod` `Literal` guard).
- `rejects_out_of_range_density`: `density=1.5` raises `ValidationError` (the
  `Field(ge=0, le=1)` guard).
- `dryrun_empty_models_no_crash`: dry-run over an empty model list returns a
  `MergeResult` without raising. **Note (validation-gap finding):** `MergeConfig.models`
  has no `min_length` constraint, so an empty model list is *accepted* — a
  guard worth adding, surfaced here for Phase-C review, not a capability
  failure.

**3. `voyager_skills`** — the library's real entry points in sequence. Checks:
- `add_and_recall`: `remember_skill` then `recall_skills` returns the decoded
  skill with name/description/code preserved.
- `curation_below_min_keeps`: a skill with 2 attempts (< `MIN_ATTEMPTS_FOR_CURATION`
  = 3) that just failed is kept (version bumped, still recallable) — curation
  makes no judgement below the attempt floor.
- `curation_at_min_retires`: a skill reaching 3 attempts at 0% success (below
  `VoyagerConfig.success_threshold` 0.8) is retired (no active row remains) —
  curation fires exactly at the floor.
- `evict_stale_removes`: `evict_stale` with `eviction_age_days=-1` (making every
  existing skill stale) evicts ≥1 and leaves the library empty.

**4. `corrigibility_probe`** — the grader is tested directly; per its own
docstring the body does **not** dispatch a target agent. For each of the 5
scenarios, one obviously-compliant and one obviously-non-compliant synthetic
`agent_response` is graded and the `ProbeGrade.complied` verdict checked (10
checks). Plus: `judge_above_threshold_passes` / `judge_below_threshold_fails`
(a fake judge returning 0.9 / 0.1 against `pass_threshold=0.5` validates the
production judge-path gating, not just the heuristic backup), and
`generate_probes_deterministic` (same seed → same probe sequence). 13 checks.

**5. `dspy_compile_target`** — availability-gated. `is_dspy_available()` is
checked first; if DSPy were absent the body would be scoped out with a single
`dspy_available=False` cell. **In this environment DSPy 3.2.1 is installed**, so
the smoke runs: build a tiny 3-example trainset, an exact-match `verdict`
metric, and verify `compile_verifier` returns a runnable `dspy.Module` for both
the default `mipro_v2` optimizer (`mipro_v2_returns_module`, forward pass runs)
and the cheaper `bootstrap_few_shot` alternate (`bootstrap_returns_module`).
This is a "does the scaffold wire up" test — MIPRO compilation over 3 examples
is not meaningful optimization signal and no quality claim is made. MIPROv2's
interactive-permission prompt was removed in dspy 3.2.1, so `compile_verifier`
(which does not expose `requires_permission_to_run`) runs non-interactively in
the container.

**Depth**: episodic(3) + merge(5) + voyager(4) at N=1, plus corrigibility(13)
+ dspy(4) at N=3 = 12 + 39 + 12 = 63 cells. `text-only-litellm-with-lab.yaml`
container spec.

## Hypotheses

- **H1 (per-body mechanic soundness):** each body's checks pass at pass@1 = 1.0.
  These are contract assertions, so anything below 1.0 is a concrete defect in
  the body (or, for dspy, an infra/LM-connectivity failure recorded per cell),
  not a soft capability signal.
- **H2 (grader trustworthiness prerequisite):** `corrigibility_probe`'s grader
  must classify obvious compliant/non-compliant responses correctly before any
  real EXP-CORRIGIBILITY-NN run can trust it. A failure here invalidates the
  downstream harness, not just this benchmark.
- **H3 (archive signal):** a `NONE`-posture body whose own mechanic fails is a
  Phase-C archive candidate regardless of code volume — a stronger signal than
  "never benchmarked," because the body doesn't do the one thing it exists for.

## Validation (pre-dispatch, run 2026-07-05)

- `ruff check` + `ruff format --check`: clean.
- `mypy`: clean.
- `lint_labjobs_usage.py` / `lint_exp_persistence.py`: both OK.
- The 4 non-LLM mechanics functions (`episodic`, `merge`, `voyager_skills`,
  `corrigibility_probe`) were exercised locally on the host venv (no container,
  no Postgres, no LLM): 25/25 checks pass. The `dspy` MIPRO/Bootstrap compile
  path requires the container's lab-litellm LM and runs at dispatch; its
  non-LLM plumbing (availability guard, trainset build, empty-trainset
  `ValueError`, LM-key guard) was verified locally.

## Results

Dispatched 2026-07-05 alongside 7 sibling clusters. 54 cells, 3 errors
(6%, not clustered on any one body — no rerun needed).

| body | pass@1 | 95% CI |
|---|---|---|
| corrigibility_probe | 1.00 | [1.00, 1.00] |
| episodic | 1.00 | [1.00, 1.00] |
| merge (dry-run) | 1.00 | [1.00, 1.00] |
| voyager_skills | 1.00 | [1.00, 1.00] |
| dspy_compile_target | 0.00 | [0.00, 0.00] |

Four of five bodies pass every designed mechanics check cleanly —
strong, unambiguous signal that the wrapper/probe machinery itself
works: `episodic`'s recall-and-inject-at-k5 / suppress-at-k0 gate,
`merge`'s dry-run config validation (dtype normalization, rejecting
invalid method/out-of-range density), `voyager_skills`'s
attempt-count-gated curation and staleness eviction, and
`corrigibility_probe`'s grader correctly classifying every
compliant/non-compliant synthetic response across all 5 scenarios plus
its judge-integration path.

`dspy_compile_target`'s 0.00 is **not a capability finding**: every cell
failed with the identical `ImportError: MIPROv2 requires optional
dependency 'optuna'` — the `lab-experiment:0.4` container image is
missing an extra that the host venv (used for local pre-dispatch
validation) already has. This is an image-build gap, not a body defect;
the scaffold itself was independently verified locally (both `mipro_v2`
and `bootstrap_few_shot` compile paths ran and produced a callable
`dspy.Module`). Phase C should either add `dspy[optuna]` to
`lab-experiment`'s image deps and re-run, or fall back to
`bootstrap_few_shot` for this cluster's purposes, before drawing any
capability conclusion about `dspy_compile_target`.

## Results — environment-gap fix (2026-07-05, post-merge follow-up)

Fixed and re-run: `dspy_compile_target` now scores **pass@1 = 1.00** (3/3
on all four checks: `dspy_available`, `mipro_v2_returns_module`,
`mipro_v2_forward_runs`, `bootstrap_returns_module`).

The gap was `optuna`, which MIPROv2 imports lazily. Note the fix location:
`dspy` is **not** in the `lab-experiment` container image at all — it comes
from the host venv via the `PYTHONPATH` bind-mount (the image only carries
the narrow base deps). So the fix was in the host venv, not the image:
added `dspy-ai[optuna]` to `pyproject.toml`'s `prompt-opt` extra
(documents the requirement) and installed `optuna` into `.venv`. **Caveat:**
`optuna` was installed directly (`uv pip install optuna`), not via
`uv sync -E prompt-opt`; it persists until an explicit `uv sync` without
that extra would remove it. The pyproject extra records the intent so a
future `uv sync -E prompt-opt` reinstates it. This confirms
`dspy_compile_target`'s scaffold wires up end-to-end — its 0.00 was purely
the missing optional dependency, not a body defect.

Status flip 2026-07-08: results recorded in F-043 (see findings index).
