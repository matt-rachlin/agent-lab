#!/usr/bin/env bash
# lab-memcapped-load.sh — external-audit remediation REL-7.
#
# A FOREGROUND host model load can OOM-kill the whole box (it has taken down
# Postgres + MLflow + the session, twice). This wrapper runs any host-side model
# load / interp / training command DETACHED under a hard cgroup memory cap, so a
# runaway can only kill its own scope — never the box. Use this for EVERY host
# model load; never run one in the foreground.
#
#   lab-memcapped-load.sh <unit-name> [MemoryMaxGiB] -- <command...>
#
# e.g. lab-memcapped-load.sh exp074-grid 40 -- /data/lab/code/.venv-interp/bin/python \
#        /data/lab/code/scripts/exp074_toolcall_ft_mech_diff.py --n-pairs 8 --seeds 0
set -euo pipefail

unit="${1:?usage: lab-memcapped-load.sh <unit> [MemGiB] -- <cmd...>}"; shift
mem=40
if [[ "${1:-}" =~ ^[0-9]+$ ]]; then mem="$1"; shift; fi
[ "${1:-}" = "--" ] && shift
[ "$#" -gt 0 ] || { echo "no command given" >&2; exit 2; }

export XDG_RUNTIME_DIR="${XDG_RUNTIME_DIR:-/run/user/$(id -u)}"
high=$(( mem * 8 / 10 ))

exec systemd-run --user \
  -p MemoryMax="${mem}G" -p MemoryHigh="${high}G" -p MemorySwapMax=0 \
  --unit "$unit" --collect \
  "$@"
