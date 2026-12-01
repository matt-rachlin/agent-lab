#!/usr/bin/env bash
# Capture TB corpus provenance — audit P4.13.
#
# The vendored terminal-bench copy is NOT a git checkout (no .git, no LICENSE —
# see docs/datasets/dataset-terminal-bench.md). The original version of this
# script assumed a git repo and would have recorded commit/branch "unknown",
# which is not useful provenance. This version:
#   - uses the git metadata when the dir *is* a checkout (future re-vendors), and
#   - otherwise content-addresses the vendored tree: a deterministic tree_sha256
#     over sorted "relpath\0size\0filesha" records, plus task count and byte size,
#     so a future re-vendor can be diffed against this exact snapshot.
# upstream_url is carried from the dataset card; upstream_revision stays unknown
# until a real git clone replaces the loose vendored copy.
set -euo pipefail

tb_dir="${1:-/data/lab/vendor/harbor-datasets/terminal-bench}"
upstream_url="https://github.com/laude-institute/terminal-bench"

cd "$tb_dir"

captured="$(date -Iseconds)"

if git rev-parse HEAD >/dev/null 2>&1; then
    # Real git checkout — record commit/branch directly.
    commit="$(git rev-parse HEAD)"
    branch="$(git rev-parse --abbrev-ref HEAD 2>/dev/null || echo unknown)"
    tag="$(git describe --tags --always 2>/dev/null || echo unknown)"
    origin="$(git config --get remote.origin.url 2>/dev/null || echo "$upstream_url")"
    is_git=true
else
    commit="unknown"
    branch="unknown"
    tag="unknown"
    origin="$upstream_url"
    is_git=false
fi

# Content-address the vendored tree (always — cheap, and it is the only real
# provenance we have when the copy is not a git checkout).
# Deterministic: sort file list, hash "relpath\0size\0filesha256" records.
tree_sha256="$(
    find . -type f ! -name provenance.json -printf '%P\0' \
        | sort -z \
        | while IFS= read -r -d '' rel; do
            sha="$(sha256sum -- "$rel" | awk '{print $1}')"
            size="$(stat -c %s -- "$rel")"
            printf '%s\0%s\0%s\n' "$rel" "$size" "$sha"
        done \
        | sha256sum | awk '{print $1}'
)"
task_count="$(find . -mindepth 1 -maxdepth 1 -type d | wc -l | tr -d ' ')"
file_count="$(find . -type f ! -name provenance.json | wc -l | tr -d ' ')"
byte_size="$(du -sb . 2>/dev/null | awk '{print $1}')"

cat > provenance.json <<JSON
{
  "upstream_url": "$origin",
  "upstream_revision": "$commit",
  "branch": "$branch",
  "tag": "$tag",
  "is_git_checkout": $is_git,
  "tree_sha256": "$tree_sha256",
  "task_count": $task_count,
  "file_count": $file_count,
  "byte_size": $byte_size,
  "captured": "$captured",
  "note": "Vendored copy; when is_git_checkout is false, upstream_revision is unknown and tree_sha256 is the content-address of record. See docs/datasets/dataset-terminal-bench.md."
}
JSON
echo "wrote $tb_dir/provenance.json (tree_sha256=$tree_sha256, tasks=$task_count)"
