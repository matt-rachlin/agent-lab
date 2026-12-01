#!/usr/bin/env bash
# LABJOBS_EXEMPT  thin wrapper; the dispatched python script wires labjobs itself
#
# EXP-046d full dispatch — 244 tasks × 8 seeds = 1952 cells against the
# vendored minif2f-test manifest. Mirrors F-038 line-by-line; only the
# corpus changes.
#
# Dispatches via lab-dispatch -> container runtime -> pueue. Output
# lands at analysis/exp-046d/sweep-v1.json. Expect 10-14h wall;
# multi-restart pattern matches F-038's arc.
#
# Resume after a kill: pass --resume-from-trace analysis/exp-046d/runs/<run_id>/trace.jsonl
# on the next invocation.

set -euo pipefail
cd "$(dirname "$0")/.."

# shellcheck disable=SC1091
[[ -f .env ]] && source .env

lab-dispatch scripts/exp046_theorem_prover.py \
  --suite-manifest docs/exp/_data/minif2f-test-v0.1.yaml \
  --exp-slug EXP-046d \
  --pre-reg docs/exp/EXP-046d-l1-cross-eval-minif2f-test.md \
  --out analysis/exp-046d/sweep-v1.json \
  --n-tasks 244 \
  --n-seeds 8 \
  "$@"
