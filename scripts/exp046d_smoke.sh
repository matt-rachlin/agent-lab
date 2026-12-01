#!/usr/bin/env bash
# LABJOBS_EXEMPT  thin wrapper; the dispatched python script wires labjobs itself
#
# EXP-046d smoke (16 cells) — 2 algebra tasks × 8 seeds via the
# parameterized F-038 runner against the vendored minif2f-test manifest.
#
# Dispatches via lab-dispatch -> container runtime -> pueue. Output
# lands at analysis/exp-046d/smoke-v1.json. Watch in `runs` TUI or
# `pueue status`.

set -euo pipefail
cd "$(dirname "$0")/.."

# shellcheck disable=SC1091
[[ -f .env ]] && source .env

lab-dispatch scripts/exp046_theorem_prover.py \
  --suite-manifest docs/exp/_data/minif2f-test-v0.1.yaml \
  --exp-slug EXP-046d \
  --pre-reg docs/exp/EXP-046d-l1-cross-eval-minif2f-test.md \
  --out analysis/exp-046d/smoke-v1.json \
  --smoke
