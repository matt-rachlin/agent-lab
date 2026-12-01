---
doc_id: exp-013-r2-brutal-n8
title: 'EXP-013-R2: brutal-suite N=8 confirmation pass — H2 at ADR-004 discipline'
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
- brutal-suite
- fine-tuning
- adr-004
- exp-013-followup
depends_on:
- kind: doc
  target: exp-013
- kind: doc
  target: exp-013-r1-bfcl-n8
- kind: doc
  target: adr-004-reliability-discipline
- kind: doc
  target: f-019-bfcl-perturbed-twin-contamination
- kind: doc
  target: exp-013-r3-hard-n8
- kind: code
  target: conf/sweep/ft-eval-brutal-n8.yaml
- kind: code
  target: scripts/bfcl_perturbed_twin.py
---

# EXP-013-R2: brutal-suite N=8 confirmation

Date created: 2026-06-15
Pre-registered: this commit
Status: complete

## Background

EXP-013's brutal arm (FT-EVAL-BRUTAL-001) ran at **N=3** seeds. The 2026-06-14
perfect-order audit (wave-2) flagged this as below ADR-004's N≥8 floor. The
brutal suite (`pbs-agent-brutal-v0.1`, 24 tasks) is the **most defensible**
single result in EXP-013 because:

- Tasks post-date the training dataset cutoff — no verbatim task contamination.
- The +22.2pp / ~9× improvement on a held-out suite is the core "format
  generalization" claim.
- F-019's perturbed-twin probe shows FT *reduces* the memorization gap vs base,
  consistent with structural learning rather than surface memorization.

N=3 was sufficient to flag H2 as plausible; N=8 with bootstrap CIs is required
before citing it in the public writeup or the scoreboard's `result_trust =
'verified'` gate.

## Hypothesis

- **H2 (confirm)**: At N=8, the fine-tuned model (`qwen3-4b-ft-toolcall-q4-latest`)
  achieves mean pass@1 ≥ base + 2/24 tasks (≈ +8.3pp) on `pbs-agent-brutal-v0.1`,
  AND the bootstrap 95% CI of (ft − base) does NOT cross zero.

This is a re-confirmation of H2 from EXP-013 with proper statistical discipline.
The original N=3 result was ft=22.2%, base=0% — a very large effect. N=8 is
expected to confirm easily, but must run to satisfy ADR-004.

## Method

Sweep config: `conf/sweep/ft-eval-brutal-n8.yaml`.

- Models: `qwen3-4b` (base) and `qwen3-4b-ft-toolcall-q4-latest` (ft)
- Suite: `pbs-agent-brutal-v0.1` (24 tasks)
- Scaffold: ReAct-4096 (temperature 0, top_p 1.0, max_tokens 4096)
- Seeds: [1..8]
- Cell count: 24 tasks × 8 seeds × 2 arms = **384 cells**
- Expected wall-clock: brutal tasks average ~30-90 s each at max_concurrency=4;
  rough upper bound ~384 × 60 s / 4 concurrency ≈ 96 min per arm, ~3.2 hours
  total. (Agent-loop tasks are much shorter than request_timeout_sec=1800.)

`max_concurrency: 4` matches the lesson from EXP-013-R1 BFCL launch: the
ollama systemd override runs `OLLAMA_NUM_PARALLEL=4`, so 4 concurrent cells
avoids queueing without oversubscribing.

## Success / failure criteria

- **H2 CONFIRMED** if Δ_mean ≥ +8.3pp AND bootstrap 95% CI of (ft − base) excludes 0.
- **H2 SOFT** if Δ_mean ≥ +8.3pp but CI crosses 0 — point estimate stands,
  statistical separation does not. Public writeup must declare CI explicitly.
- **H2 REFUTED** if Δ_mean < +8.3pp — requires investigation of serving
  regression or task-set instability before the result can be cited.

## Kill criteria

- **Per-arm pass rate deviates from EXP-013 N=3 baseline by > 15pp**: stop,
  investigate serving-stack drift (llama-swap, litellm proxy, model digest).
- **Wall-clock > 8 hours**: kill, investigate per-cell latency.
- **GPU lease contention for > 1 hour**: pause, drain competing GPU consumers,
  resume from the pueue queue position.
- **Both arms collapse to zero-variance across 3 seeds**: accept at N=3 with
  ADR-004 deviation note, do not burn remaining seeds.

## Why N=8 despite temperature=0

See EXP-013-R1 rationale (same logic applies): the lab's serving stack
(ollama + llama-swap + LiteLLM + continuous batching) introduces per-seed
variation through KV cache pressure, float-point order in batched matmul, and
llama.cpp `--parallel` non-determinism. For an agentic scaffold (ReAct with
multiple tool-call rounds), this variance compounds across turns.

## Out of scope

- BFCL arm (handled by EXP-013-R1).
- Hard suite (handled by EXP-013-R3 — note contamination caveat there).
- Any code, model, or training-data change.
- Re-running the original EXP-013 sweep configs at N=8 for seeds already in DB
  (resume will skip completed cells).

## Execution log

### Attempt 1 — 2026-06-15T12:28..13:34 EDT — FAILED (runner crash)

Dispatched as pueue task **147**. Sweep runner died in the rich Progress
display before any cell could be graded — `ModuleNotFoundError: No module
named 'rich._unicode_data.unicode17-0-0'`.

Root cause: the venv at the time of dispatch was Python 3.13 with a `rich`
build that resolved `unicode_version = "latest"` to `17.0.0` against an
incompatible `unicodedata.unidata_version`. Audit P1.4 subsequently pinned
`requires-python = ">=3.12,<3.13"` and rebuilt `.venv` against uv-managed
Python 3.12.12; in the new venv `from rich._unicode_data import load;
load("auto")` smoke-tests clean.

MLflow state at crash:
- 384 cells created (24 tasks × 8 seeds × 2 arms — full sweep enumerated)
- **305 FAILED** (most cells; runner died before they could run)
- **79 FINISHED** (cells that completed before the runner reached the
  crashing Progress repaint; outputs were graded normally — the crash was
  in the orchestrator's display, not the cell subprocess)
- All 305 FAILED runs tagged 2026-06-15 with
  `lab.failure_reason=sweep_runner_died_rich_unicode17_modulenotfound`,
  `lab.failure_pueue_task=147`, `lab.rerun_target=EXP-013-R2-rerun`.
- Experiment-level tags set so a re-run dispatcher can see the prior
  attempt's status without per-run inspection.

### Attempt 2 — planned, post-SGLang-spike

Dispatch command (unchanged from P5.1 in the audit user-action SOP):

```bash
pueue add -g gpu -- bash -lc 'cd /data/lab/code && \
  /data/lab/code/.venv/bin/lab sweep run \
    /data/lab/code/conf/sweep/ft-eval-brutal-n8.yaml \
    --key-file /data/lab/services/litellm-master-key'
```

Pre-flight before dispatch:
1. SGLang spike has released the GPU (check `vram` TUI or `nvidia-smi`).
2. `pueue group gpu` is resumed (`pueue start --group gpu`).
3. `uv run python -c 'from rich._unicode_data import load; load("auto")'`
   exits 0 (smoke-tests the env that the crash exposed).
4. Decide whether to keep or discard the 79 attempt-1 FINISHED runs.
   Conservative (recommended): delete them from MLflow before dispatch so
   the new sweep produces a self-contained N=8 dataset under one venv.
   `lab sweep run` with `--resume` (default) would otherwise skip them.

The pre-registered hypothesis, sweep config, and grading remain unchanged.

## Contamination probe (audit P7.12 / A2 §F12)

Per 2026-06-15 audit, any FT EXP whose eval suite may overlap its training
mix must declare a contamination-check criterion in its pre-reg. EXP-013-R2
grades the FT model on the brutal suite, which derives from BFCL families
the FT mix was built on. The required probe:

- **Design:** paired orig/perturbed eval at **n ≥ 50, stratified by brutal
  category** (use the same axes the brutal suite ships).
- **Producer:** extend `scripts/bfcl_perturbed_twin.py` to cover brutal
  task templates; if not yet available, gate this probe ON before R2
  publishes a finding above importance 5.
- **Pass condition:** orig–perturbed pass-rate gap ≤ measurement noise band
  on the same sweep (typically ≤3pp). Larger gaps surface memorization.
- **Gate:** finding importance is capped at 5 if this probe is skipped or
  fails to clear the noise band.

Status flip 2026-07-08: results recorded in F-023 (see findings index).
