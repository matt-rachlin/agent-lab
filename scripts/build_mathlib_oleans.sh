#!/usr/bin/env bash
# Build Mathlib4 oleans on host so EXP-046 (and any other Lean experiment)
# can `import Mathlib.…` from inside the with-lean container.
#
# Discovered 2026-06-20: the with-lean container only bind-mounts elan;
# no Mathlib build exists on the box, so every `lean_check` fails at
# line 1 with "unknown module prefix 'Mathlib'". This script:
#
# 1. Installs the toolchain Mathlib pins (currently
#    leanprover/lean4:v4.32.0-rc1; the host has v4.31.0).
# 2. Fetches prebuilt oleans from the Mathlib4 cache CDN
#    (`lake exe cache get`) — ~15-30 min, much faster than building.
# 3. Falls through to `lake build` only if cache-get fails (so the run
#    succeeds even without the cache, just slower).
#
# Output lands at /data/lab/datasets/mathlib4/.lake/build/. The
# follow-up with-lean.yaml edit (separate task) needs to bind-mount
# that path and either set LEAN_PATH or switch lean_check to invoke
# `lake env lean`.

set -euo pipefail

# NOTE: this script is NOT exempt — it registers a labjobs card for visibility.
# (Avoid writing the exempt-marker token literally; the dispatcher's grep
# match is substring-based and would false-positive.)
# shellcheck source=/dev/null
source ~/scripts/labjobs.sh
lj_install_default_traps
lj_submit --title "build Mathlib4 oleans" --kind pipeline \
  --descr "Fetches the Mathlib4 olean cache and falls back to a full local build; heavy CPU + disk, gates Lean 4 proof verification (ADR-029)."

MATHLIB_DIR=/data/lab/datasets/mathlib4
TOOLCHAIN_FILE="$MATHLIB_DIR/lean-toolchain"

cd "$MATHLIB_DIR"

PINNED_TOOLCHAIN="$(cat "$TOOLCHAIN_FILE")"
lj_log "Mathlib lean-toolchain pin: $PINNED_TOOLCHAIN"

# Step 1: install the pinned toolchain if absent.
if ! elan toolchain list 2>/dev/null | grep -q "${PINNED_TOOLCHAIN//\//--}"; then
    lj_log "installing toolchain $PINNED_TOOLCHAIN"
    elan toolchain install "$PINNED_TOOLCHAIN"
else
    lj_log "toolchain $PINNED_TOOLCHAIN already installed"
fi

# Override the host's default so lake picks the pinned version.
export ELAN_DEFAULT_TOOLCHAIN="$PINNED_TOOLCHAIN"
LEAN_VER="$(lean --version 2>&1 || true)"
lj_log "lean version active: $LEAN_VER"

# Step 2: cache-get. This is the fast path. Output is verbose; tail-style
# logging via lj_log every minute.
lj_log "starting lake exe cache get (~15-30 min)"
if lake exe cache get 2>&1 | tee /tmp/mathlib-cache-get.log | grep --line-buffered -E "Downloaded|Decompressed|error|Error|FAILED" | while read -r line; do lj_log "$line"; done; then
    lj_log "cache-get phase complete"
else
    lj_log "cache-get exited non-zero; checking for partial oleans"
fi

# Step 3: verify or fall back to full build.
OLEAN_COUNT="$(find .lake/build/lib -name '*.olean' 2>/dev/null | wc -l)"
lj_log "olean count after cache-get: $OLEAN_COUNT"

if [[ "$OLEAN_COUNT" -lt 1000 ]]; then
    lj_log "cache-get incomplete (need >1000 oleans for Mathlib); falling back to lake build"
    lake build 2>&1 | tee /tmp/mathlib-lake-build.log | grep --line-buffered -E "Built|error|Error|warning" | while read -r line; do lj_log "$line"; done
    OLEAN_COUNT="$(find .lake/build/lib -name '*.olean' 2>/dev/null | wc -l)"
    lj_log "olean count after lake build: $OLEAN_COUNT"
fi

if [[ "$OLEAN_COUNT" -lt 1000 ]]; then
    lj_log "BUILD INCOMPLETE — only $OLEAN_COUNT oleans; investigate /tmp/mathlib-{cache-get,lake-build}.log"
    exit 1
fi

# Sanity: the top-level Mathlib.olean should exist (this is what `import Mathlib` resolves to).
if [[ ! -f .lake/build/lib/Mathlib.olean ]]; then
    lj_log "WARN Mathlib.olean missing; cache-get may have skipped the top-level umbrella"
fi

# Report key paths the with-lean.yaml edit will need.
lj_log "BUILD COMPLETE — oleans=$OLEAN_COUNT"
lj_log "olean root: $MATHLIB_DIR/.lake/build/lib"
lj_log "lean toolchain: $PINNED_TOOLCHAIN  (need to update with-lean.yaml elan source)"

echo "OK $OLEAN_COUNT oleans built at $MATHLIB_DIR/.lake/build/lib" >&2
