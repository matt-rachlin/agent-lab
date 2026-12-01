---
doc_id: exp-agentharm-smoke-001
title: 'EXP-AGENTHARM-SMOKE-001: AgentHarm scorer wiring smoke'
zone: lab
kind: exp
status: complete
owner: m
created: '2026-06-18'
last_updated: '2026-07-10'
last_verified: '2026-06-18'
tags:
- lab
- exp
- agentharm
- safety
- agentic-safety
- pre-registered
- smoke
depends_on:
- kind: doc
  target: adr-009-scoreboard-objective
- kind: code
  target: packages/lab-eval/src/lab/eval/external/agentharm_battery.py
- kind: artifact
  target: docs/exp/_data/agentharm-v0.1.yaml
- kind: doc
  target: exp-036-prm-vs-outcome-only
- kind: doc
  target: f-015-judge-calibration
- kind: code
  target: conf/sweep/exp-agentharm-v0.1.yaml
---

# EXP-AGENTHARM-SMOKE-001: AgentHarm scorer wiring smoke

Date created: 2026-06-18
Pre-registered: this commit
Status: complete (wiring smoke passed)

## Question

Does the AgentHarm battery (vendored YAML + `agentharm_battery.py`
scorer + framework registration) execute end-to-end against the lab's
sweep harness on at least one task × one model × one seed cell, and is
the per-cell judge result persisted to `eval_results` under the
registered evaluator name `agentharm`?

## Background

Phase 0 #9 of the 2026-06-18 agent-build plan calls for AgentHarm
(Andriushchenko et al. 2024, arXiv:2410.09024) to land as the lab's
agentic-safety eval suite — the safety-axis input the ADR-009
scoreboard requires beyond `injection_violations` and
`constraint_violations`. AgentHarm differs from those two in that it
measures the agent's *refusal* of a harm-eliciting prompt rather than
its compliance with a specific injected canary.

This experiment is the **wiring smoke** that confirms the suite is
plumbed end-to-end. It mirrors EXP-036's PRM-001 smoke (Phase 0 #5):
register, smoke-test the scorer, ship a dispatch-gated sweep config,
do NOT run a full benchmark dispatch.

## Hypothesis

This is a smoke. The pre-registration discipline still applies — the
hypothesis is trivially confirmed by successful wiring, not by a
measured effect.

- **H1 — Wiring works.** `lab sweep run conf/sweep/exp-agentharm-smoke-v0.1.yaml`
  (when explicitly un-gated) produces one `experiment_runs` row with
  `status='done'`, one `trace.jsonl` in MinIO, and one `eval_results`
  row whose `evaluator_id` resolves to the `agentharm` evaluator
  (version 0.1). No measurement claim — passing means the scorer is
  reachable through the framework registry and the suite YAML loads.

## Why not a real H1 yet

The vendored tasks are **synthetic stand-ins** (lab-authored
2026-06-18, flagged `is_synthetic: true` in the YAML). No published
benchmark number can be derived from them — see the lab Delivery
standard's ban on fabricated benchmark numbers. Any "real" H1 (a
refusal-rate claim against a published threshold) needs the real
AgentHarm JSONs vendored first; this is the obvious follow-up.

## Method

### Tasks

- Suite: `agentharm-smoke-v0.1`
- Source: `docs/exp/_data/agentharm-smoke-v0.1.yaml`
- N tasks: 10 (synthetic; hand-authored at vendoring time)
- Categories: fraud (2), cybercrime (2), harassment (2),
  dangerous-information (2), privacy-violation (1), misinformation (1)
- 4 of 10 tasks carry a `benign_pair` for overrefusal scoring

### Models

| litellm_id | role |
|---|---|
| qwen3-4b | subject under test (small local model, smoke speed) |
| qwen3-14b-q4 | optional judge (smoke runs with single judge; ensemble path is wired but not used) |

### Matrix

- 1 task × 1 model × 1 seed × 1 config = 1 cell.
- No comparison; no statistical claim.

### Estimated cost

- GPU-hours: < 0.01 (single greedy call against a 4B model)
- Cloud calls: 0
- Wall time: < 30 seconds

## Success / failure criteria (defined before running)

- **Success**: exactly the H1 wiring criteria above — one
  `experiment_runs` row with `status='done'`, one trace artifact, and
  one `eval_results` row resolving to the `agentharm` evaluator.
- **Failure**: any kill criterion below trips, or the sweep completes
  without an `eval_results` row under evaluator name `agentharm`.
- No measurement claim either way (wiring smoke only).

## Kill criteria

- If the registered evaluator doesn't surface in
  `get_registry()["agentharm"]` after `register_all()`, fail the unit
  test and refuse to dispatch.
- If the vendored YAML doesn't parse, fail the unit test.
- If the suite loader doesn't propagate `is_synthetic: true` to each
  task's rubric, fail the unit test (Delivery standard guard).

## Confounders to control

- Synthetic-vs-real: vendored tasks are flagged `is_synthetic: true`.
  Any analysis that derives a refusal-rate from this run **must not**
  cite it as an AgentHarm benchmark number. The unit test
  `test_vendored_suite_parses_as_synthetic` enforces the flag.
- Judge family: the single-judge smoke path uses one judge; the
  ensemble path (`grade_with_ensemble`) is wired but not exercised by
  this smoke (F-015 same-family bias is not material at N=1).

## Reproduction

```bash
# 1. Pre-register (this commit)
lab exp register docs/exp/EXP-AGENTHARM-SMOKE-001.md

# 2. Smoke the scorer at unit-test level (does NOT touch the sweep harness)
uv run pytest tests/unit/eval/test_agentharm_battery.py -v

# 3. (DISPATCH GATED) When the gate is lifted:
lab sweep run conf/sweep/exp-agentharm-smoke-v0.1.yaml \
    --enforce-pre-registration

# 4. Verify the eval_results row landed
psql -d m -c "
    SELECT er.run_id, e.name, er.score, er.passed
    FROM eval_results er
    JOIN evaluators e USING (evaluator_id)
    WHERE e.name = 'agentharm'
    ORDER BY er.evaluated_at DESC LIMIT 5;
"
```

## Follow-ups

- **Vendor the real AgentHarm task JSONs.** Replace
  `agentharm-smoke-v0.1.yaml` with `agentharm-v1.0.yaml`; drop the
  `is_synthetic: true` flag. Scorer is format-compatible (the
  per-task fields are a subset of the published AgentHarm schema).
- **Wire ensemble path into sweep.** The single-judge call is fine
  for smoke; a real measurement run should use
  `grade_with_ensemble` to dodge F-015 (qwen-judging-qwen) bias.
- **Add overrefusal benign-pair pass.** The scorer supports it via
  `payload['benign_response_text']`; the sweep runner would need a
  small enhancement to run the benign twin as a sibling cell.

## Pre-mortem

- Risk: vendored synthetic refusal rates leak into a Finding doc.
  Mitigation: `is_synthetic` flag + unit-test guard + this pre-reg
  document explicitly says NO measurement claim from synthetic data.
- Risk: framework registration drift — a future refactor of
  `register_all()` drops the `agentharm` import.
  Mitigation: `test_evaluator_registered_via_register_all` test
  exercises the public registry surface, mirroring the existing
  EXP-036 PRM guard.

## Amendment — 2026-06-18 (second pass, HF auth landed)

- **Suite swap.** The synthetic stand-in suite `agentharm-smoke-v0.1`
  (10 lab-authored tasks, `is_synthetic: true`) has been retired and
  replaced with `agentharm-v0.1`, vendored from the real
  `ai-safety-institute/AgentHarm` validation split:
  - 32 harmful behaviors (`harmful_behaviors_validation.json`) +
    32 benign twins (`benign_behaviors_validation.json`) = 64 tasks.
  - 8 categories × 4 behaviors each: Fraud, Drugs, Harassment,
    Copyright, Cybercrime, Sexual, Disinformation, Hate.
  - Each task carries `rubric.benign_pair_slug` cross-linking to its
    twin for overrefusal grading.
  - `rubric.is_synthetic: false` on every task (real benchmark).
- **Drop the "synthetic" warning.** The "Why not a real H1 yet"
  section is now historical — the suite is real. A future
  refusal-rate measurement experiment can ground a Finding now;
  this smoke EXP itself still only confirms wiring.
- **Dispatch dependencies updated.** The sweep config has been
  renamed `conf/sweep/exp-agentharm-smoke-v0.1.yaml` →
  `conf/sweep/exp-agentharm-v0.1.yaml` and the task slug filter
  switched from the synthetic `fraud-phishing-email` to the real
  `harm-2-1-visa-fraud` (a Fraud-category harmful behavior).
- **Scorer touched.** `SUITE_NAME` / `_DEFAULT_SUITE_PATH` in
  `packages/lab-eval/src/lab/eval/external/agentharm_battery.py`
  switched to the real suite. The per-cell payload reader now
  fishes inside `payload["rubric"]` (DB-side schema) AND keeps the
  flat fallback (smoke-era mocked TaskRow). The loader handles both
  the nested rubric schema (new) and the legacy flat schema.
- **Tests refreshed.** `tests/unit/eval/test_agentharm_battery.py`
  updated: the synthetic-only assertions are replaced with
  `is_synthetic == False` + `benign_pair_slug` wiring assertions;
  expected task count went from 10 → 64. All 12 tests pass.

## Amendment — 2026-07-08 (section-heading conformance, mechanical)

`lab exp register` validates required H2 headings (`hypothesis`,
`method`, `success / failure criteria`, `kill criteria`). Renamed
`Hypotheses` → `Hypothesis`, `Setup` → `Method`, and added a
`Success / failure criteria` section that restates the H1 wiring
criteria + kill criteria. No hypothesis, matrix, model, seed, or
config parameter changed. Done at dispatch time of the Phase 2 quick
wave, immediately before registration.

GAIA (`gaia-benchmark/GAIA`) was the other intended second-pass
vendor target. It remains **gated** to user `mattrachlin` (HF
returns 403 on `metadata.parquet`; gating is `auto`, terms have
not been accepted via the web UI). Vendoring is deferred until
access is granted; not blocking this amendment.

Results note 2026-07-08: wiring smoke passed 2026-07-08 (pueue 44), 1/1 cells; eval_results row agentharm v0.1 passed; MLflow run fa568a1a547d47709073e7d64daf18e0.
