#!/usr/bin/env bash
# wt-commit.sh — commit from a linked git worktree without hitting the two
# recurring worktree gotchas:
#
#   1. Empty per-worktree hooks dir. The shared flock hook wrapper execs
#      "$(git rev-parse --git-dir)/hooks/<hook>.real"; for a linked worktree
#      that dir starts empty, so commits fail with "no such file
#      .../hooks/pre-commit.real". We ensure those .real symlinks exist first
#      (create them, pointing at the canonical ones in the common hooks dir).
#   2. uv-run-breaks-the-mypy-hook. A worktree's `uv run` can spin up a fresh
#      minimal venv missing pydantic/etc, breaking the mypy pre-commit hook.
#      Exporting UV_NO_SYNC=1 + UV_PROJECT_ENVIRONMENT=/data/lab/code/.venv
#      pins hooks to the real, fully-synced lab venv.
#
# Usage:
#   scripts/wt-commit.sh <worktree-dir> <git-commit-args...>
# Example:
#   scripts/wt-commit.sh /data/lab/code/.worktrees/lab-hardening -m "msg"
set -euo pipefail

if [[ $# -lt 2 ]]; then
  echo "usage: wt-commit.sh <worktree-dir> <git-commit-args...>" >&2
  exit 2
fi

wt_dir="$1"
shift

if [[ ! -d "$wt_dir" ]]; then
  echo "wt-commit: worktree dir does not exist: $wt_dir" >&2
  exit 2
fi

# Resolve this worktree's git-dir + the shared common hooks dir.
wt_gitdir="$(git -C "$wt_dir" rev-parse --path-format=absolute --git-dir)"
common_dir="$(git -C "$wt_dir" rev-parse --path-format=absolute --git-common-dir)"
common_hooks="$common_dir/hooks"

# Ensure the per-worktree <hook>.real symlinks exist (gotcha #1). Skip if this
# IS the main worktree (git-dir == common dir; .real already lives in hooks/).
if [[ "$wt_gitdir" != "$common_dir" ]]; then
  mkdir -p "$wt_gitdir/hooks"
  for h in pre-commit pre-push; do
    real="$common_hooks/$h.real"
    link="$wt_gitdir/hooks/$h.real"
    if [[ -f "$real" && ! -e "$link" ]]; then
      ln -sfn "$real" "$link"
      echo "wt-commit: provisioned missing $link -> $real" >&2
    fi
  done
fi

# Commit with the venv pinned so the mypy hook uses the real lab venv (gotcha #2).
exec env \
  UV_NO_SYNC=1 \
  UV_PROJECT_ENVIRONMENT=/data/lab/code/.venv \
  git -C "$wt_dir" commit "$@"
