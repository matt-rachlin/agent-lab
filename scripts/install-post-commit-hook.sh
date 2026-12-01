#!/bin/sh
# Install a git post-commit hook that refreshes README.md counter block
# after each commit. The hook does NOT amend or commit — just leaves the
# updated README in the working tree. The next commit picks it up.
#
# Added 2026-06-15 as the post-audit cosmetic fix: each commit shifts the
# commit count by one, so the previous commit's counters are always
# stale by exactly that delta. Self-healing keeps the window down to "as
# of the current HEAD" instead of forever drifting.
#
# Idempotent: install or reinstall freely.

set -eu

REPO="$(git rev-parse --show-toplevel)"
HOOK_PATH="$REPO/.git/hooks/post-commit"

cat > "$HOOK_PATH" <<'EOF'
#!/bin/sh
# Auto-installed by scripts/install-post-commit-hook.sh — refresh README
# counters after each commit; leave in WT for the next commit to pick up.
#
# Guard: skip if we're inside a rebase, merge, cherry-pick, or amend
# (where the post-commit hook may fire multiple times and produce dirty
# state mid-operation).
if [ -d "$(git rev-parse --git-dir)/rebase-merge" ] \
   || [ -d "$(git rev-parse --git-dir)/rebase-apply" ] \
   || [ -f "$(git rev-parse --git-dir)/MERGE_HEAD" ] \
   || [ -f "$(git rev-parse --git-dir)/CHERRY_PICK_HEAD" ]; then
    exit 0
fi

cd "$(git rev-parse --show-toplevel)"
if [ -x .venv/bin/python ] && [ -f scripts/readme-counters.py ]; then
    .venv/bin/python scripts/readme-counters.py --write >/dev/null 2>&1 || true
fi
EOF

chmod +x "$HOOK_PATH"
echo "Installed $HOOK_PATH"
