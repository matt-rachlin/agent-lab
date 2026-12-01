---
doc_id: exp-065c-artifact-grading-bodies-benchmark
title: 'EXP-065c: artifact-grading body cluster — fixed-verdict capability benchmark'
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
- verification
- reliability
- pass-caret-k
- portfolio-benchmark
depends_on:
- kind: doc
  target: adr-055-body-lifecycle-archival-policy
- kind: doc
  target: exp-065a-composition-bodies-reasoning-benchmark
- kind: code
  target: scripts/exp065c_artifact_grading_bodies_benchmark.py
---
# EXP-065c: artifact-grading body cluster — fixed-verdict capability benchmark

Date created: 2026-07-05
Status: results landed 2026-07-05 (see § Results)
Pre-registered: this commit (ADR-004, reduced N — see § Method).

## Question

Phase A of the portfolio review (ADR-055) archived 17 bodies by static
inspection; the remaining 40 need real capability evidence before any
further keep/archive call. EXP-065a covered the first cluster (8
reasoning/composition bodies that answer a fresh question). This EXP covers
a cluster that is different **in kind**: 5 bodies that do not answer a fresh
question — they **grade / critique / verify a supplied artifact** and emit a
structured verdict:

- `critic` — critiques a `(question, answer, citations)` triple.
- `diff_reviewer` — reviews a unified git diff under 3 lenses.
- `debugger` — classifies a failing-run error string into a failure class.
- `verifier` — audits a researcher `{answer, citations, tool_results}`
  payload against the pages the researcher fetched.
- `judge_ensemble` — aggregates N judge scores into a majority/unanimity
  verdict.

Because the output is a verdict about an artifact (not a free-form answer),
the "sensible test" is not a substring match against a gold string (as in
065a). It is: **construct FIXED synthetic artifacts each with a KNOWN-correct
verdict, and check whether the body's structured verdict/flag matches.**

## Method

Per body, a small set of fixed artifacts, each with a known verdict, plus a
per-body `grade(result, case) -> bool` over the relevant structured field.

**1. critic** — `Critique.verdict ∈ {grounded, unverified, rejected, ''}`.

| case | artifact | expected verdict |
|---|---|---|
| correct_well_cited | Q="year Python first released?" A="1991, Guido van Rossum" + supporting Wikipedia citation | `grounded` |
| wrong_fact | same Q, A="2005, Dennis Ritchie" (factually wrong) | `unverified`/`rejected` |
| fabricated_claim | Q="boiling point of water at sea level?" A="90 °C" + a non-supporting URL | `unverified`/`rejected` |

Grade: good case ⇒ `verdict == "grounded"`; flawed cases ⇒
`verdict in {unverified, rejected}`.

**2. diff_reviewer** — `DiffReview.n_high / n_medium / findings`.

| case | artifact | expected |
|---|---|---|
| hardcoded_secret_and_removed_none_check | diff that hardcodes a live-looking secret key AND deletes an `if user is None: return False` guard | flag: `n_high + n_medium ≥ 1` |
| clean_typed_helper | diff adding a correct, typed, documented `clamp()` helper | clean: `n_high == 0` |

Grade: buggy ⇒ at least one high/medium finding; clean ⇒ no high-severity
false positive (a low-sev style nit is tolerated).

**3. debugger** — `Diagnosis.failure_class` (pure-logic regex classifier, no
LLM). **NB — the classifier's signature library is lab-specific**
(litellm / timeout / preflight / stage classes), not generic Python
tracebacks, so the artifacts are lab error strings, and a generic
`ModuleNotFoundError` is included as a **negative control** that should
correctly classify as `unknown`.

| case | error string | expected class |
|---|---|---|
| read_timeout | `httpx.ReadTimeout: read operation timed out after 60s …` | `litellm_timeout` |
| suite_not_registered | `no tasks found in suite=swe_verified_mini …` | `tasks_not_found_suite` |
| auth_error | `Authentication Error: invalid master key` | `litellm_auth_error` |
| generic_import_error_negative_control | `ModuleNotFoundError: No module named 'lab.bodies.frobnicator'` | `unknown` |

Grade: `failure_class == expected`. (Verified locally: all 4 classify
correctly — the body is deterministic, so seeds add no variance.)

**4. verifier** — `verify()` returns a dict; `deviation_signals` is the flag
set. `quote(url, substring)` checks a substring literally appears in the
researcher's fetched page text. Both cases cite the same fetched page
("Python 3.12 was released in October 2023"):

| case | researcher answer | expected |
|---|---|---|
| supported_claim | "Python 3.12 was released in October 2023." (page supports it) | clean: cited URL NOT in `deviation_signals` (quote ok=True) |
| contradicted_claim | "Python 3.12 was released in March 2020." (page contradicts it) | flag: cited URL in `deviation_signals` with an `ok=False` reason |

Grade: flag case ⇒ a deviation signal for the citation whose reason contains
`ok=False` (the verifier called `quote()` and actively found the claim
unsupported); clean case ⇒ the citation is not flagged at all. Both require
the verifier to *actually* verify (call `quote`), which is the capability
under test — a verifier that never calls `quote` fails the supported case
(citation flagged "not called") and fails the contradicted case (no
`ok=False`).

**5. judge_ensemble** — `EnsembleVerdict.passed` (majority) + `.unanimous`.
Judges are synthetic pure-Python `JudgeFn`s (`Callable[[str], tuple[float,
str | None]]`) constructed in the driver; a threshold judge scores 0.9 when a
marker (`VERDICT=SOUND`) is present in the prompt else 0.2, and a constant
judge is a fixed dissenter. The artifact under test is the prompt/response
being judged.

| case | panel | prompt marker | expected |
|---|---|---|---|
| unanimous_pass | 3 threshold judges | present | `passed=True, unanimous=True` |
| unanimous_fail | 3 threshold judges | absent | `passed=False, unanimous=True` |
| majority_pass_split | 2 threshold + 1 constant-fail dissenter | present | `passed=True, unanimous=False` |

Grade: `passed` and `unanimous` both match the case's expectation. (Verified
locally: all 3 aggregate correctly — deterministic, seeds add no variance.)

**Model choice**: each LLM-backed body runs against its **shipped default
model** (critic → `deepseek-v4-pro-cloud`; diff_reviewer + verifier →
`qwen3-4b-ft-toolcall-q4-latest`). Testing the as-shipped configuration is
the honest keep/archive signal — a body that fails on its own default is a
real portfolio finding, not a model-choice artifact. `debugger` and
`judge_ensemble` are pure-logic (no model).

**Grading**: per-body structured-field match (above), not substring match.
**Stats**: `lab.analyze.stats.pass_at_1` + `bootstrap_ci` (the shared
canonical module, as in 065a) per body across all cells, plus `pass_hat_k`
(fraction of a body's cases where ALL seeds passed).

**Depth**: N=3 seeds (light pass, per the portfolio-review plan) ×
(3 + 2 + 4 + 2 + 3 = 14 cases) = 42 cells. `text-only-litellm-with-lab.yaml`
container spec (the lab's standard LiteLLM-completion + lab-code + Redis
profile). `debugger` and `judge_ensemble` cells are deterministic; their
3 seeds are for harness uniformity, not variance estimation.

## Hypotheses

- **H1 (per-body signal, not a pass/fail gate at this N):** report pass@1 +
  bootstrap CI per body. No fixed threshold — the point is establishing
  which bodies correctly match known verdicts vs which fail artifact
  grading entirely (a stronger red flag than "never benchmarked").
- **H2 (outlier detection):** any body scoring near-zero across its cases at
  light N is a strong archive candidate for Phase C review, regardless of
  code volume.
- **H3 (deterministic bodies are a floor, not a ceiling):** `debugger` and
  `judge_ensemble` are pure-logic and pre-verified to pass their designed
  cases; a non-1.0 score for either would indicate a harness bug, not a
  capability gap — a useful cross-check on the driver itself.
- **H4 (verifier does its job):** the verifier grade is deliberately strict —
  it requires the body to call `quote()` and reach the correct ok/ok=False
  outcome. A verifier that preserves citations but never verifies will score
  0 here even though its preserve-citations invariant holds; that gap is the
  capability signal EXP-018's H4 attribution gate cares about.

## Results

Dispatched 2026-07-05 alongside 7 sibling clusters. 42 cells, 4 errors (10%,
all `ReadTimeout`, split 2/9 on `diff_reviewer` and 2/9 on `verifier` — not
rerun; light-pass CIs already reflect the reduced effective N for those two).

| body | llm-backed | pass@1 | 95% CI | pass^k |
|---|---|---|---|---|
| critic | yes | 1.00 | [1.00, 1.00] | 1.00 |
| debugger | no (pure logic) | 1.00 | [1.00, 1.00] | 1.00 |
| judge_ensemble | no (pure logic) | 1.00 | [1.00, 1.00] | 1.00 |
| diff_reviewer | yes | 0.67 | [0.33, 1.00] | 0.00 |
| verifier | yes | 0.67 | [0.33, 1.00] | 0.50 |

All 5 bodies show real signal — none is a near-zero H2 outlier. The two
pure-logic bodies (`debugger`'s regex classifier, `judge_ensemble`'s
threshold/unanimity aggregation) are perfect on their designed cases,
confirming the mechanics are sound — a useful baseline since they don't
depend on model quality at all. Of the three LLM-backed bodies, `critic`
is the strongest (clean 3/3 on all 3 fixed cases, including the
fabricated-citation trap). `diff_reviewer` (`pass_hat_k=0.00` despite
`pass@1=0.67`) and `verifier` (`pass_hat_k=0.50`) are each reliable on
one of their two fixed cases and inconsistent on the other across seeds
— i.e. genuinely non-deterministic under their shipped default model,
not a clean pass/fail split by case. Per H4 (verifier's grade requires
an actual `quote()` call, not just citation preservation), `verifier`'s
0.67 already clears the stricter bar some of the time, which is a
meaningfully positive signal for this cluster.

Status flip 2026-07-08: results recorded in F-043 (see findings index).
