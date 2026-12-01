---
doc_id: exp-013-r3-hard-n8
title: 'EXP-013-R3: hard-suite N=8 memorization-ceiling measurement (100% contaminated)'
zone: lab
kind: exp
status: complete
owner: m
created: '2026-06-15'
last_updated: '2026-07-10'
last_verified: '2026-06-15'
tags:
- lab
- exp
- hard-suite
- fine-tuning
- adr-004
- contamination
- exp-013-followup
depends_on:
- kind: doc
  target: exp-013
- kind: doc
  target: exp-013-r2-brutal-n8
- kind: doc
  target: adr-004-reliability-discipline
- kind: doc
  target: f-019-bfcl-perturbed-twin-contamination
- kind: code
  target: conf/sweep/ft-eval-hard-n8.yaml
- kind: code
  target: scripts/bfcl_perturbed_twin.py
---

# EXP-013-R3: hard-suite N=8 memorization-ceiling measurement

Date created: 2026-06-15
Pre-registered: this commit
Status: complete

## Background

EXP-013's hard arm (FT-EVAL-HARD-001) ran at **N=3** seeds — below ADR-004's
N≥8 floor. The hard suite (`pbs-agent-hard-v0.1`, 32 tasks) carries a
**100% disclosed task contamination**: successful hard-suite trajectories were
present in the fine-tuning dataset, and this was disclosed in EXP-013 and
reported in the findings log. The original EXP-013 pre-reg explicitly labeled
H3 as "memorization-inclusive seen-task gain."

**This experiment does NOT confirm format generalization.** It measures the
**memorization ceiling** at N=8 with bootstrap CIs. The measurement is
scientifically meaningful (knowing how much the fine-tune benefits from
memorization is part of the ablation) but MUST NOT be cited as evidence of
task-generalization ability.

## Hypothesis

- **H3-MEM (memorization ceiling at N=8)**: At N=8, the fine-tuned model achieves
  mean pass@1 ≥ base + 10pp on `pbs-agent-hard-v0.1`, AND the bootstrap 95% CI
  of (ft − base) does NOT cross zero.

This measures the **MEMORIZATION CEILING** at N=8. It does not and cannot claim
format generalization. Any writeup citing this result MUST note: "hard suite is
100% contaminated — this is memorization-bounded, not a clean H3 confirmation."

## Contamination disclosure (required in every citation)

The `pbs-agent-hard-v0.1` task set contains tasks whose successful solution
trajectories were present in the QLoRA fine-tuning dataset (xLAM/Hermes-FC/
ToolACE mix). This was disclosed in EXP-013 at pre-registration time. The
fine-tuned model may have memorized specific task solutions rather than
generalizing the format. N=8 confirmation of H3-MEM quantifies this ceiling
with statistical rigor; it does not remove the contamination flag.

For clean generalization evidence, see:
- EXP-013-R2 (brutal N=8) — clean held-out tasks
- EXP-013-R1 (BFCL N=8) — distribution-contamination bounded by F-019 perturbed-twin

## Method

Sweep config: `conf/sweep/ft-eval-hard-n8.yaml`.

- Models: `qwen3-4b` (base) and `qwen3-4b-ft-toolcall-q4-latest` (ft)
- Suite: `pbs-agent-hard-v0.1` (32 tasks)
- Scaffold: ReAct-4096 (temperature 0, top_p 1.0, max_tokens 4096)
- Seeds: [1..8]
- Cell count: 32 tasks × 8 seeds × 2 arms = **512 cells**
- Expected wall-clock: similar per-cell timing to R2 brutal;
  rough upper bound ~512 × 60 s / 4 concurrency ≈ 128 min per arm, ~4.3 hours
  total.

`max_concurrency: 4` matches the BFCL-N=8 lesson (OLLAMA_NUM_PARALLEL=4).

## Success / failure criteria

- **H3-MEM CONFIRMED** if Δ_mean ≥ +10pp AND bootstrap 95% CI of (ft − base)
  excludes 0. Reported as "memorization ceiling confirmed at N=8."
- **H3-MEM SOFT** if Δ_mean ≥ +10pp but CI crosses 0 — point estimate stands,
  statistical separation does not.
- **H3-MEM REFUTED** if Δ_mean < +10pp — investigate serving regression;
  if confirmed, update the contamination ceiling estimate downward.

## Kill criteria

- **Per-arm pass rate deviates from EXP-013 N=3 baseline by > 15pp**: stop,
  investigate serving regression.
- **Wall-clock > 10 hours**: kill, investigate per-cell latency.
- **GPU lease contention for > 1 hour**: pause, drain competing GPU consumers,
  resume from pueue queue position.

## Sequencing

This experiment is queued behind EXP-013-R2 (brutal N=8). The brutal arm is
more scientifically important — it provides the clean H2 confirmation. Hard N=8
fills in the memorization-ceiling picture for completeness.

## Out of scope

- Any claim of format generalization from the hard suite.
- BFCL arm (EXP-013-R1), brutal arm (EXP-013-R2).
- Any code, model, or training-data change.

## Execution log

### Attempt 1 — 2026-06-15T13:34..14:54 EDT — FAILED (mid-sweep abort)

Dispatched as pueue task **148**. Sweep aborted after 49 cells with
`litellm call failed: 500 Internal Server Error` on
`http://localhost:4000/v1/chat/completions`, cascading into MLflow OTEL
traces hitting `Connection refused` on port 5050.

Root cause(s):
- **MLflow was being rebound** from `100.64.0.10:5050` to
  `127.0.0.1:5050` during the audit P0.2.b service-flip window; the
  brief unavailability cascaded into OTEL trace failures and likely
  pushed the litellm proxy into an unhealthy state. Post-flip MLflow is
  loopback-only and healthy.
- **litellm itself** returned 500s on at least one cell
  (`code-sample-variance-fix` seed 2; see pueue task 148 log tail). May
  be transient or a llama-swap interaction — investigate from llama-swap
  + litellm logs before re-dispatching.

MLflow state at abort:
- **49 FINISHED** cells (base arm `qwen3-4b` only, partial: 7 tasks ×
  8 seeds = 56 expected, 49 reached). FT arm never started.
- Experiment-level tags set 2026-06-15:
  `lab.failure_reason=litellm_500_cascade_with_mlflow_unreachable`,
  `lab.failure_pueue_task=148`,
  `lab.rerun_target=EXP-013-R3-rerun`.
- (No per-run tagging — runs were FINISHED, not FAILED. The
  failure_reason lives on the experiment.)

### Attempt 2 — planned, post-SGLang-spike

Dispatch command (unchanged from P5.1 in the audit user-action SOP):

```bash
pueue add -g gpu -- bash -lc 'cd /data/lab/code && \
  /data/lab/code/.venv/bin/lab sweep run \
    /data/lab/code/conf/sweep/ft-eval-hard-n8.yaml \
    --key-file /data/lab/services/litellm-master-key'
```

Pre-flight before dispatch:
1. SGLang spike has released the GPU.
2. `pueue group gpu` is resumed.
3. litellm proxy healthy:
   `curl -s http://127.0.0.1:4000/health` returns OK and
   `journalctl -u podman-lab-litellm -n 50` shows no recent 500 cascade.
4. Decide whether to keep or discard the 49 attempt-1 FINISHED runs.
   Conservative (recommended): delete them — they ran under the partial
   service-bind window with potentially-stale litellm state, and the
   suite is only 56 cells/arm so the recompute cost is low.

The pre-registered hypothesis (memorization-ceiling measurement, NOT
generalization), sweep config, and the contamination-disclosure banner
all remain unchanged.

## Contamination probe (audit P7.12 / A2 §F12)

Per 2026-06-15 audit, any FT EXP whose eval suite may overlap its training
mix must declare a contamination-check criterion in its pre-reg. EXP-013-R3
grades the FT model on the hard suite, which derives from a BFCL family
overlapping the FT mix. The required probe:

- **Design:** paired orig/perturbed eval at **n ≥ 50, stratified by hard
  category** (use the suite's existing categorical breakdown).
- **Producer:** extend `scripts/bfcl_perturbed_twin.py` to cover hard task
  templates; if not yet available, gate this probe ON before R3 publishes
  a finding above importance 5.
- **Pass condition:** orig–perturbed pass-rate gap ≤ measurement noise band
  on the same sweep (typically ≤3pp). Larger gaps surface memorization.
- **Gate:** finding importance is capped at 5 if this probe is skipped or
  fails to clear the noise band.

Status flip 2026-07-08: results recorded in F-024 (see findings index).
