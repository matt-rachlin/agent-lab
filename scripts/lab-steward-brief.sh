#!/usr/bin/env bash
#
# lab-steward-brief.sh — run the lab steward and pipe its brief into sticky.
#
# Drives the EXP-024 deployable body. Read-only by construction (no write tool
# registered). The systemd timer at ~/.config/systemd/user/lab-steward.timer
# fires this daily at 07:55 local; the operator can also run it on demand.
#
# Output: stdout = brief markdown; sticky window updated with same text.

set -euo pipefail

CODE_ROOT="/data/lab/code"
cd "$CODE_ROOT"

# `lab steward report --push-sticky` calls the body, prints the markdown, and
# pushes to the sticky window. The body itself reads stdin: false, so this
# script just orchestrates env + invocation.
exec /data/lab/code/.venv/bin/lab steward report \
    --model gemma4-12b \
    --timeout 120 \
    --push-sticky
