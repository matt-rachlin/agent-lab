#!/usr/bin/env bash
# EXP-067 launcher — ADR-039-compliant 3-phase SWE-bench Verified dispatch.
#
#   phase 1  checkout  (host)       git-clone slice repos@base_commit
#   phase 2  generate  (container)  bodies -> predictions.jsonl, via lab-dispatch
#   phase 3  grade     (host docker) official swebench harness -> results.json
#
# Usage:  scripts/exp067_launch.sh [ARMS] [SEEDS] [SLICE]
#   ARMS   default "coder,agentless"
#   SEEDS  default 8   (ADR-004 floor)
#   SLICE  default 12  (frozen instance count)
#
# Phase 1 runs inline (cheap). Phase 2 is dispatched to pueue via lab-dispatch
# (containerized bodies — GPU-bound, the long part). Phase 3 is queued to run
# AFTER phase 2 completes, on the host (needs docker), and writes the
# authoritative analysis/exp-067/official/results.json.
set -euo pipefail
cd /data/lab/code

ARMS="${1:-coder,agentless}"
SEEDS="${2:-8}"
SLICE="${3:-12}"
PY=.venv/bin/python
DRIVER=scripts/exp067_official_harness.py

echo "[exp067] phase 0 — reclaim container-owned files + clean prior outputs"
# Prior containerized runs leave files owned by a podman subuid that uid 1000
# cannot chmod/rm. Reclaim to uid 1000 (0:0 inside the userns), then clear the
# output tree so the generate container writes a clean slate it can own.
podman unshare chown -R 0:0 analysis/exp-067 2>/dev/null || true
rm -rf analysis/exp-067/official

echo "[exp067] phase 1/3 — checkout (host, github egress)"
$PY "$DRIVER" --phase checkout --slice "$SLICE"

echo "[exp067] phase 2/3 — generate (containerized bodies via lab-dispatch → pueue)"
GEN_ID=$(~/scripts/lab-dispatch "$DRIVER" --phase generate --arms "$ARMS" --seeds "$SEEDS" --slice "$SLICE" \
          | grep -oE '^[0-9]+$' | tail -1)
echo "[exp067] generate dispatched as pueue task ${GEN_ID:-?}"

echo "[exp067] phase 3/3 — grade (host docker), queued after generate"
# Grade runs no agent (shells out to the swebench venv over host docker), so it
# runs on the host, gated to start after the generate task succeeds.
pueue add --after "${GEN_ID}" -- \
  "cd /data/lab/code && $PY $DRIVER --phase grade --arms $ARMS --seeds $SEEDS --slice $SLICE"

echo "[exp067] launched. Watch: pueue status | labjobs. Result: analysis/exp-067/official/results.json"
