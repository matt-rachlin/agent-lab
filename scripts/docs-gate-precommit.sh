#!/usr/bin/env bash
# Pre-commit wrapper for `m docs gate` — the doc-contracts birth gate.
#
# G1: a NEW (git-added) in-scope doc must carry valid DocMeta frontmatter.
# G2: every staged doc's depends_on targets must resolve.
# See ~/docs/specs/2026-07-15-doc-contracts-spec.md.
#
# Pre-commit passes the staged markdown filenames as positional args; we
# mark the subset that is newly added (--diff-filter=A) so the gate can
# apply G1 to new docs only (modified frontmatter-less docs stay
# tolerated during the Phase 14.5 backfill).

set -uo pipefail

if [[ $# -eq 0 ]]; then
    exit 0
fi

declare -A added=()
while IFS= read -r f; do
    [[ -n "$f" ]] && added["$f"]=1
done < <(git diff --cached --name-only --diff-filter=A)

args=()
for f in "$@"; do
    abs="$f"
    [[ "$f" == /* ]] || abs="$PWD/$f"
    args+=("--path" "$abs")
    if [[ -n "${added[$f]:-}" ]]; then
        args+=("--new" "$abs")
    fi
done

if command -v m >/dev/null 2>&1; then
    if m docs gate --help >/dev/null 2>&1; then
        exec m docs gate "${args[@]}"
    fi
fi

MCLI_ROOT="${MCLI_ROOT:-$HOME/code/staging/m}"
if [[ -d "$MCLI_ROOT" ]]; then
    exec uv --directory "$MCLI_ROOT" run m docs gate "${args[@]}"
fi

echo "docs-gate: cannot find \`m docs gate\` or m-cli repo at $MCLI_ROOT" >&2
exit 2
