---
doc_id: exp-058-bfcl-first-eval
title: 'EXP-058: BFCL v3 first cross-published eval — do L1+L2 lab models land within 15pp of their published BFCL Live numbers, and does L2 beat L1 by >=10pp overall?'
zone: lab
kind: exp
status: planned
owner: m
created: '2026-06-20'
last_updated: '2026-07-14'
last_verified: '2026-07-14'
tags:
- lab
- exp
- eval
- bfcl
- third-party-benchmark
- tool-calling
- adr-048
- adr-008
- adr-009
- adr-035
- adr-039
- pre-registered
- dispatch-gated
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
  target: adr-048-third-party-eval-harness
- kind: doc
  target: f-035-exp-044-contextual-retrieval-ceiling
- kind: doc
  target: f-037-exp-047b-confound-confirmed
- kind: code
  target: packages/lab-eval/src/lab/eval/external/bfcl.py
- kind: code
  target: conf/agents/text-only-litellm-with-lab.yaml
- kind: doc
  target: adr-026-cost-gated-tier-authority-for-cloud-actors
- kind: doc
  target: exp-046-theorem-prover-001
- kind: doc
  target: exp-053-research-assistant-mvp
- kind: doc
  target: f-017-bfcl-tool-choice-artefact
---

# EXP-058: BFCL v3 first cross-published eval

Date created: 2026-06-20
Status: planned (DISPATCH-GATED)
Pre-registered: this commit

## Question

Does the lab's L1+L2 cohort, scored via the upstream BFCL v3 harness
(wrapped per ADR-048 by `lab.eval.external.bfcl.BFCLHarnessAdapter`),
land within 15 percentage points of each model's published BFCL Live
number — confirming the lab's adapter introduces no systematic bias —
and does the L2 cohort beat the L1 cohort by at least 10pp on overall
BFCL Live accuracy, confirming the ADR-035 tier ordering holds on a
cross-published bench? Separately, does the L2 cohort cross the
scoreboard's deployable threshold (95% CI lower bound ≥ 0.70 on
`external_bfcl_v3_live`)?

This is the lab's first third-party benchmark and the gating
experiment for ADR-048's transition from `proposed` to `accepted`. The
output is the first lab finding that an outside reader can sanity-check
against the public BFCL leaderboard.

## Method

### Dispatch addendum (2026-07-14) — cloud-only, AST suite

This EXP was dispatched CLOUD-ONLY (local GPU parked). Reconciliation of the
plan vs the dispatch (`conf/sweep/exp-058-bfcl-first-eval.yaml`):

- **L1 arm HELD.** `deepseek-r1-7b` / `qwen3-14b-q4` (local) are not run; the
  GPU is parked. **H2 (L2 > L1 by ≥10pp) is not evaluable from this run** — it
  must reuse existing local BFCL-AST numbers (e.g. `qwen3-14b-q4` = 0.910 from
  EXP-005 / OLLAMA-BFCL) or wait for the L1 arm.
- **Suite substitution.** The plan named `bfcl-v3-harness-live`
  (`BFCLHarnessAdapter`), but that adapter is a stub with ZERO tasks registered
  in `lab.tasks`. The dispatched run uses the working Phase-17.5 vendored AST
  suite `bfcl-v3-ast` (1000-task pool; graded by `bfcl_ast_match` via the
  runner's `bfcl` cell lane). H1's "within 15pp of published BFCL" is therefore
  vs published **AST** numbers (or the intra-adapter reproducibility clause).
- **Cohort.** kimi-k2.6-cloud, glm-5.1-cloud, qwen3-coder-480b-cloud,
  gpt-oss-120b-cloud (all tier-1 / L2). `deepseek-v4-pro-cloud` DROPPED at
  preflight: emits zero tool calls even under `tool_choice="required"` (F-037
  decoding-surface collapse → BFCL emission-collapse kill criterion).
- **Matrix.** 4 models × 8 seeds × 100 tasks (stratified 25/category, seed=58)
  = 3200 cells. N=8 per ADR-004.

### KB / corpora (if any)

| field | value |
|---|---|
| name | n/a (BFCL is pure function-calling, no retrieval) |

### Tier declaration (ADR-035 — REQUIRED)

| field | value |
|---|---|
| **primary_layer** | mixed (L1 + L2, with L1 being primary subject) |
| **rationale_for_not_L1** | L2 IS evaluated; L1 is also evaluated. Both bands are subjects under test — the experiment compares them. |
| **rationale_for_not_L2** | L2 IS evaluated. L3 frontier deferred to EXP-059-L3 per ADR-048 §"Eval matrix" (frontier cost-gated under ADR-026; needs explicit authorization). |

### Models

| litellm_id | layer | role |
|---|---|---|
| `deepseek-r1-7b` | local (L1, bf16) | subject |
| `qwen3-14b-q4` | local (L1, Q4_K_M) | subject |
| `kimi-k2.6-cloud` | cloud (L2, Ollama Cloud Pro) | subject |
| `minimax-m3-cloud` | cloud (L2, Ollama Cloud Pro) | subject |

No judge model — BFCL's grader is deterministic (AST equality + state-
based checks). The L1 models are pinned at their lab-canonical
quantizations; L2 models are routed via the Ollama Cloud Pro endpoint
the lab's LiteLLM proxy already serves (per memory note "Ollama Cloud
Pro parallelism — 4 parallel requests per loaded model").

### Matrix

- models: 4
- categories: BFCL Live subset — 6 categories per
  `DEFAULT_HARNESS_CATEGORIES` in `lab.eval.external.bfcl`:
  - `live_simple`
  - `live_multiple`
  - `live_parallel`
  - `live_parallel_multiple`
  - `live_irrelevance`
  - `live_relevance`
- seeds: [1, 2, 3, 4]
- total cells: 4 models × 4 seeds × 6 categories × ~N_cases_per_cat
  (BFCL Live ≈ 250 cases per category) ≈ **24,000 case-cells**
  (~6,000 per model). N=4 is a relaxation of ADR-004's N≥8 floor,
  justified by ADR-048 §"Eval matrix" (BFCL ships its own variance
  baseline; N=4 captures intra-adapter reproducibility without
  recomputing the leaderboard).

### Tasks

- Suite: `bfcl-v3-harness-live` (the
  `HARNESS_SUITE_NAME` constant in `lab.eval.external.bfcl`).
- Slug filter: none — full Live subset.
- N tasks: ~1,500 cases per model per seed (sum across the 6
  categories).

### Estimated cost

- **GPU wall (L1 models)**: deepseek-r1-7b at bf16 on the 3080 Ti is
  ~30 cases/min at temp=0; qwen3-14b-q4 is ~20 cases/min. Per L1
  model × 4 seeds × 1,500 cases ≈ 3-5 hours wall clock. L1 total ≈
  6-10 hours.
- **Cloud spend (L2 models)**: 4 seeds × ~1,500 cases × 2 models =
  ~12,000 calls. Ollama Cloud Pro is included in the lab's existing
  subscription per the memory note; marginal cost is the parallelism
  ceiling (4 concurrent per model). Wall: ~2-3 hours per L2 model,
  ~4-6 hours total assuming sequential L2 runs.
- **Wall time end-to-end**: ~10-16 hours pueue-job, schedulable after
  pueue 237 (EXP-046 sweep) completes. Run L1 and L2 in parallel via
  separate pueue groups since L1 is GPU-bound and L2 is network-bound.

## Hypothesis

These hypotheses are independent; each is judged on its own evidence.

- **H1 — adapter-bias floor (the gating hypothesis).** For each L1+L2
  model, the lab's measured `external_bfcl_v3_live` overall accuracy
  is within **15 percentage points** (absolute) of the model's most
  recent published BFCL Live number from the upstream leaderboard.
  - Operational rule: `|lab_acc - published_acc| < 0.15` for each
    of {deepseek-r1-7b, qwen3-14b-q4, kimi-k2.6-cloud,
    minimax-m3-cloud}. If a model has no published BFCL Live number
    on the upstream leaderboard as of dispatch date, the H1 check
    for that model is replaced with an intra-adapter
    reproducibility check: spread across the 4 seeds < 0.05
    absolute.
  - H1 is the adapter-bias check. PASS means the wrap-don't-fork
    policy worked: lab numbers are comparable to published numbers.
    FAIL means the adapter is biased (likely a tool-spec
    translation artifact, a LiteLLM proxy quirk, or a category-
    coverage mismatch) and the BFCL numbers cannot be cited as
    comparable to the leaderboard.
- **H2 — L2 > L1 by ≥ 10pp overall.** `max(L2_models).overall_acc -
  max(L1_models).overall_acc >= 0.10` AND the 95% bootstrap CI
  excludes zero.
  - PASS means the ADR-035 tier ordering (L1 → L2 → L3 by capability)
    holds on a cross-published bench, not just on lab-internal evals.
    FAIL means the tier ordering is lab-bench-specific and either
    (a) the L2 models we picked are weaker than expected on
    function-calling specifically, or (b) the L1 models are unusually
    strong on this surface.
- **H3 — deployable threshold on `external_bfcl_v3_live`.** At least
  one L2 model crosses the ADR-009 deployable threshold for the new
  candidate column: overall accuracy 95% CI lower bound ≥ **0.70**.
  - PASS means the lab has a deployable model on the BFCL surface and
    the scoreboard column promotes from `candidate` to `live` in the
    finding.
  - FAIL means no L2 model clears the bar; the column stays
    `candidate` and a follow-on EXP either picks new L2 models or
    queues L3.
- **H4 — per-category coverage.** Mean per-category accuracy (across
  the 6 Live categories) for the best L2 model has spread <= 0.25
  absolute (max_category - min_category ≤ 0.25).
  - PASS means the model is broadly competent across the Live
    categories, not just spiking on one easy category.
  - FAIL flags the per-category breakdown in the finding — a model
    that nails `live_simple` but tanks `live_parallel_multiple` is
    not truly deployable for function-calling end-to-end.

## Success / failure criteria

Pass/fail is judged per hypothesis (see Hypothesis section for the operational
rules): **H1** `|lab_acc − published_acc| < 0.15` per model, else seed-spread
< 0.05; **H3** ≥1 L2 model overall-accuracy 95% CI lower bound ≥ 0.70; **H4**
best-L2 per-category spread ≤ 0.25. **H2 is HELD** (L1 arm parked — GPU).
Importance target 6 (H2 deferred): 7 only if a later L1 arm confirms H2.

## Kill criteria

- **Harness install failure**: if `lab-experiment:0.5` image fails to
  ship `bfcl-eval` at the pinned version (`BFCLHarnessAdapter.upstream_version()`
  returns `None` at smoke time), halt; the ADR-048 image-rev
  dependency is unmet.
- **Per-cell timeout**: a BFCL Live case is seconds-each upstream; if
  the lab's median per-case wall clock exceeds 60s on any model, the
  LiteLLM proxy or the model's tool-calling parser is broken. Halt
  and investigate.
- **Tool-call emission collapse**: if any model emits zero tool calls
  on > 30% of cases for any category, the decoding-surface confound
  per F-037 is in play (the model's trained CoT surface is collapsed
  by BFCL's system prompt). Halt and recalibrate the surface — do
  not let the sweep finish under collapse.
- **Cloud rate-limit thrash**: if `kimi-k2.6-cloud` or
  `minimax-m3-cloud` hit Ollama Cloud Pro's per-model concurrency
  ceiling (>4 concurrent) and the runner backs off to single-
  threaded, the L2 wall clock blows up. Halt at 2× the estimated L2
  wall budget.
- **Smoke**: a 24-case smoke run (4 models × 6 categories × 1 case
  each) at seed=1 must complete in < 5 minutes wall clock AND
  produce a non-empty `tool_calls` list on ≥ 80% of cases before the
  full sweep dispatches.

## Confounders to control

- **Harness version drift**: `bfcl-eval` PyPI version is pinned in
  `conf/lab-experiment-image.sha`'s build manifest for image
  `lab-experiment:0.5`. The harness version is recorded in run
  metadata per ADR-048 §"Operational" via
  `BFCLHarnessAdapter.upstream_version()`. Any mid-sweep image
  rebuild invalidates the run.
- **BFCL dataset version**: the lab pins the dataset revision via
  `lab.rag._hf_pins.dataset_revision("gorilla-llm/Berkeley-Function-Calling-Leaderboard")`
  (same machinery the Phase 17.5 vendored grader uses). Recorded in
  the smoke output before dispatch.
- **Decoding-surface calibration (F-037 follow-up)**: per the
  feedback memory, before dispatch a 6-case calibration cell per
  model verifies brief-instruction tool-calling does NOT collapse
  the model's trained CoT surface. BFCL's stock system prompt is
  the calibration prompt; if any model emits zero tool calls on > 1
  of the 6 calibration cells, recalibrate the prompt for that model
  before dispatching the full sweep. (This is a per-model surface
  fix, not a BFCL-side change — the lab's prompt-wrapping happens
  in `_tool_choice_for` and the system message envelope before the
  call hits BFCL's handler.)
- **LiteLLM proxy quirks**: BFCL's OpenAI handler with
  `--skip-server-setup` POSTs to the LiteLLM endpoint as if it were
  the OpenAI API. Lab-side quirks (tool_choice="required" vs "auto"
  per backend, per memory note + F-017 fix) are pre-checked: a
  smoke cell per model verifies tool_choice="required" is honored
  (it is for litellm/openai routes; it isn't for Ollama, where we
  pass "auto"). Recorded in run metadata.
- **Frozen lab code SHA**: `lab.eval.external.bfcl` and the EXP-058
  dispatch script are frozen at this commit. Any mid-sweep edit
  invalidates the run.
- **GPU contention**: pueue 237 (EXP-046, ~5h) must complete before
  L1 dispatches; pueue 238 (exp043b) coordinated. EXP-053 is also
  queued at the same driver tier — sequence after EXP-053 if
  EXP-053 dispatches first.
- **Per-model temperature**: all calls at temp=0.0, top_p=1.0,
  seed pinned per BFCL handler convention. (BFCL's "seed" is the
  call-time seed, not a corpus seed; the 4 seeds in this EXP are
  4 independent re-runs of the same case set.)

### Contamination posture

Per ADR-048 §"Trust gate": the 2026-06-17 PaCoST-style probe (n≥100
stratified paired orig/perturbed) **does NOT apply** to BFCL. BFCL's
cases are synthetic function-calling prompts authored by the upstream
team; they are not retrieved documents the model could have memorized
in a finding-relevant way.

What DOES apply:
- **Upstream contamination disclosures.** BFCL publishes a held-out
  Live category that the upstream team refreshes on a schedule; the
  lab uses the latest pinned revision via
  `lab.rag._hf_pins.dataset_revision(...)`. Any per-model number
  cited from this EXP must include the BFCL dataset revision SHA in
  the finding.
- **Per-model leakage caveats from model providers.** If a provider
  (e.g. DeepSeek, Qwen) publishes a BFCL-specific contamination
  audit at the model card level, the finding cites it. Absence of
  such an audit is itself a recorded caveat.

## Reproduction

```bash
# 1. Register the plan (this file).
lab exp register docs/exp/EXP-058-bfcl-first-eval.md

# 2. Image rev gate (ADR-048 §"Migration path"):
#    lab-experiment:0.5 must ship `bfcl-eval` at the pinned PyPI version.
#    Build + push happens as a separate commit; verify before dispatch:
podman run --rm localhost/lab-experiment:0.5 python -c \
  "from importlib.metadata import version; print(version('bfcl-eval'))"

# 3. Per-model decoding-surface calibration (F-037 follow-up):
python scripts/exp058_decoding_surface_calibration.py \
  --models deepseek-r1-7b,qwen3-14b-q4,kimi-k2.6-cloud,minimax-m3-cloud \
  --out analysis/exp-058/calibration.json

# 4. Smoke run (24 cells = 4 models x 6 categories x 1 case):
~/scripts/lab-dispatch scripts/exp058_bfcl_smoke.py \
  --container-spec conf/agents/text-only-litellm-with-lab.yaml

# 5. Lookup published BFCL Live numbers for the H1 floor:
python scripts/exp058_fetch_published_bfcl_numbers.py \
  --models deepseek-r1-7b,qwen3-14b-q4,kimi-k2.6-cloud,minimax-m3-cloud \
  --out analysis/exp-058/published-baseline.json
# (If a model has no published number, the H1 check switches to the
#  intra-adapter reproducibility test per H1's secondary clause.)

# 6. DISPATCH-GATED — only after image-rev check, calibration, and
#    smoke all pass:
~/scripts/lab-dispatch \
  scripts/exp058_bfcl_full_sweep.py \
  --enforce-pre-registration \
  --container-spec conf/agents/text-only-litellm-with-lab.yaml \
  --image lab-experiment:0.5

# 7. Analyze + write F-NNN. Target importance:
#    - H1 + H2 + H3 + H4 all confirm: importance 7
#      (ADR-048 transitions proposed -> accepted; scoreboard column
#       `external_bfcl_v3_live` promotes candidate -> live).
#    - H1 + H2 confirm, H3 fails: importance 6 (adapter works,
#      tier ordering holds, no L2 deployable; queue L3 EXP).
#    - H1 fails for any model: importance 4 with ADR-048 staying
#      proposed; finding names the per-model bias and queues an
#      adapter-fix EXP.
```

## Pre-mortem

- **Risk**: BFCL's upstream OpenAI handler hard-codes the OpenAI
  API base URL or refuses to honor `--skip-server-setup` for some
  models. Mitigation: the smoke step (#4) verifies one happy-path
  call per model end-to-end through the LiteLLM proxy. If the
  smoke fails, the fix is either (a) BFCL CLI flag the lab missed,
  (b) a minimal upstream PR to expose the base URL, or (c) bypass
  the upstream CLI for the model-call leg and use BFCL's grader
  on the lab's own generation output. Option (c) is the bail-out
  and is documented in the ADR-048 alternatives section.
- **Risk**: `qwen3-14b-q4` at Q4 quantization tanks on tool-calling
  parse (quantization can degrade JSON-mode fidelity). H1 against
  the published Qwen3 BFCL number (which is at full precision)
  would fail by > 15pp for that model — a quantization signal, not
  an adapter signal. Mitigation: the finding splits the H1 per
  model and explicitly names the quantization tier; the column
  `external_bfcl_v3_live` is recorded WITH the quantization in the
  model card.
- **Risk**: BFCL v4 lands during the dispatch window. Per ADR-048
  the lab pins v3; if upstream archives the v3 dataset or
  deprecates the CLI, dispatch fails at step #2 and a follow-on
  ADR amendment moves the lab to v4 with a re-run.
- **Risk**: H3 fails for all L2 models (no L2 clears 0.70 CI lower
  bound). The deployable claim caps at "L2 best is N (95% CI
  [low, high]); below the 0.70 deployable threshold". The finding
  is still useful (it grounds the lab's tier expectations) but
  importance caps at 5 and a follow-on EXP queues L3 frontier
  evaluation under ADR-026 cost authorization.
- **Risk**: per-category spread (H4) is huge — some L2 model nails
  `live_simple` at 0.95 and tanks `live_parallel_multiple` at
  0.30. The finding reports per-category numbers and the
  scoreboard column uses the OVERALL number for the deployable
  threshold but flags the spread as a deployment caveat. This is
  the most informative failure mode — surfaces what BFCL Live
  actually tests beyond the headline number.

## Out of scope

- **L3 frontier models.** Per ADR-048 §"Eval matrix", L3 (claude,
  gpt-5, gemini) is deferred to EXP-059-L3 under ADR-026 cost
  authorization. Inclusion would 3× the cloud spend and the
  insight ("L3 dominates BFCL") is already published by the
  upstream leaderboard; the lab's marginal value is the L1+L2
  cohort comparison.
- **BFCL multi-turn / hallucination / missing-function categories.**
  Live is the realistic subset and is what ADR-048 §"Eval matrix"
  scopes; non-Live categories are queued for a follow-on EXP if
  EXP-058 lands cleanly.
- **The lab's OWN tools graded by BFCL.** The
  `_tool_schema_for_lab_surface` helper exists in the adapter but
  is NotImplementedError; it's reserved for a follow-on EXP that
  scores the lab's 19 MCP tools against BFCL's grader. Distinct
  from EXP-058 which scores L1+L2 models on the upstream BFCL
  dataset.
- **Comparison vs the Phase 17.5 vendored grader.** Per ADR-048
  §"Consequences > Negative", the two BFCL paths produce slightly
  different numbers; a follow-on EXP can do an apples-to-apples
  reconciliation on the AST-overlap categories (simple / multiple /
  parallel / parallel_multiple). Not in this EXP's scope.

## Files

- `packages/lab-eval/src/lab/eval/external/bfcl.py` — extended in
  this commit with `BFCLHarnessAdapter` skeleton + `BFCLHarnessCase`,
  `BFCLHarnessScore`, `DEFAULT_HARNESS_CATEGORIES`,
  `HARNESS_SUITE_NAME` (Phase 17.5 surface preserved unchanged).
- `conf/agents/text-only-litellm-with-lab.yaml` — container spec,
  no changes needed (existing profile fits per ADR-048 §"Trust +
  dispatch posture").
- `scripts/exp058_decoding_surface_calibration.py` — TBD, per-model
  6-case calibration cell per F-037.
- `scripts/exp058_bfcl_smoke.py` — TBD, 24-cell smoke run.
- `scripts/exp058_fetch_published_bfcl_numbers.py` — TBD, scrape
  or API-query the upstream BFCL leaderboard for the H1 baseline.
- `scripts/exp058_bfcl_full_sweep.py` — TBD, full 4×4×6 dispatch
  driver, calls into `BFCLHarnessAdapter.load_test_set()` /
  `run_case()` / `score()`.
- `analysis/exp-058/` — post-run analysis dir; includes
  per-model H1 deltas, per-category breakdown table, deployable-
  threshold CI computation, BFCL dataset revision + harness version
  recorded for the ADR-008 audit trail.

## Followups gated on this result

- **H1 + H2 + H3 + H4 confirmed** → ADR-048 transitions `proposed →
  accepted`; scoreboard column `external_bfcl_v3_live` promoted
  `candidate → live`; finding F-NNN published at importance 7
  (first cross-published-comparable lab number).
- **H1 + H2 confirmed; H3 fails (no L2 deployable)** → ADR-048
  accepts; EXP-059-L3 dispatches at L3 frontier under ADR-026
  authorization; scoreboard column stays `candidate`.
- **H1 fails for any model** → ADR-048 stays `proposed`; finding
  documents the per-model bias direction; queue an adapter-fix
  EXP (likely a LiteLLM proxy mismatch or a tool-spec
  translation artifact). The BFCL numbers from this run are
  recorded but not citeable as comparable to the leaderboard.
- **H2 fails (L2 not > L1 by 10pp)** → unexpected; re-examine the
  ADR-035 tier ordering for function-calling specifically;
  follow-on EXP varies the L2 cohort (swap kimi-k2.6 / minimax-m3
  for other Ollama Cloud Pro models the lab routes).
- **H4 fails (per-category spread > 0.25)** → finding reports the
  per-category breakdown as a deployment caveat; deployable column
  promotion is gated on a follow-on per-category drill-down EXP.

## Un-met dispatch dependencies (2026-06-20 update)

1. **ADR-048 proposed** — proposed in this commit; transition to
   `accepted` gated on this EXP's readout.
2. **`BFCLHarnessAdapter` skeleton** — landed in this commit in
   `packages/lab-eval/src/lab/eval/external/bfcl.py` with
   NotImplementedError stubs; `load_test_set` / `run_case` /
   `score` implementations land with the EXP-058 dispatch commit
   (this pre-reg gates that work).
3. **Image rev `lab-experiment:0.5`** — must ship `bfcl-eval` at
   a pinned PyPI version; build manifest recorded in
   `conf/lab-experiment-image.sha`. Until 0.5 lands, EXP-058 is
   dispatch-blocked.
4. **Decoding-surface calibration script** — TBD per F-037 amendment.
5. **Published-baseline fetcher** — TBD; pulls the upstream BFCL
   Live numbers for the H1 floor.
6. **Smoke run** — TBD (24 cells; must pass kill criteria).
7. **GPU calendar** — pueue 237 (EXP-046) must complete; EXP-053
   queued at same L1 tier — sequence after EXP-053 dispatches.
8. **Ollama Cloud Pro parallelism budget** — confirm 4-concurrent
   ceiling per L2 model is honored by the dispatch runner (per
   memory note "Ollama Cloud Pro parallelism").
