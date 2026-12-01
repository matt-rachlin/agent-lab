#!/usr/bin/env bash
# Migrate kbs/bash/{index,chunks} from DVC-tracked to MinIO-tracked.
#
# Background: ADR-024 removes DVC. The bash KB was the only DVC-tracked
# artifact. This script does a one-time migration: upload the corpus to
# s3://lab-corpora/bash/ via mc, then write a manifest at
# kbs/bash/manifest.json with source paths, sizes, sha256, and S3 URLs.
#
# Idempotent: re-running uploads only changed files (mc cp overwrites)
# and rewrites the manifest from scratch.
#
# Prereqs: mc configured against the local MinIO instance with alias 'lab'
# (or override via MC_ALIAS env var). Bucket lab-corpora must exist
# (`mc mb lab/lab-corpora` if not).

set -euo pipefail

MC_ALIAS="${MC_ALIAS:-lab}"
BUCKET="lab-corpora"
PREFIX="bash"
REPO_ROOT="$(cd "$(dirname "$0")/.." && pwd)"
KB_DIR="${REPO_ROOT}/kbs/bash"
MANIFEST="${KB_DIR}/manifest.json"

if ! command -v mc >/dev/null 2>&1; then
    echo "error: mc (MinIO client) not found on PATH" >&2
    exit 1
fi

if ! mc alias list "${MC_ALIAS}" >/dev/null 2>&1; then
    echo "error: mc alias '${MC_ALIAS}' not configured. Run:" >&2
    echo "  mc alias set ${MC_ALIAS} http://localhost:9000 <ACCESS_KEY> <SECRET_KEY>" >&2
    exit 1
fi

# Ensure bucket exists (idempotent).
mc mb --ignore-existing "${MC_ALIAS}/${BUCKET}" >/dev/null

# Read MD5 from the legacy .dvc pointer if present (informational only).
read_dvc_md5() {
    local dvc_file="$1"
    if [[ -f "${dvc_file}" ]]; then
        awk '/^- md5:/ {print $3; exit}' "${dvc_file}"
    else
        echo ""
    fi
}

INDEX_DVC_MD5="$(read_dvc_md5 "${KB_DIR}/index.dvc")"
CHUNKS_DVC_MD5="$(read_dvc_md5 "${KB_DIR}/chunks.dvc")"

# Build a manifest entry for one file: relative path, size, sha256, s3 url.
manifest_entry() {
    local file="$1"
    local rel="${file#${KB_DIR}/}"
    local size sha
    size=$(stat -c %s "${file}")
    sha=$(sha256sum "${file}" | awk '{print $1}')
    local s3url="s3://${BUCKET}/${PREFIX}/${rel}"
    printf '    {"path": "%s", "size": %s, "sha256": "%s", "s3_url": "%s"}' \
        "${rel}" "${size}" "${sha}" "${s3url}"
}

# Upload one tree (index/ or chunks/) to MinIO under s3://lab-corpora/bash/<sub>/.
upload_tree() {
    local sub="$1"
    local src="${KB_DIR}/${sub}"
    if [[ ! -d "${src}" ]]; then
        echo "warn: ${src} not present, skipping" >&2
        return
    fi
    echo "==> uploading ${sub}/ → ${MC_ALIAS}/${BUCKET}/${PREFIX}/${sub}/"
    mc cp --recursive "${src}/" "${MC_ALIAS}/${BUCKET}/${PREFIX}/${sub}/"
}

# Collect files for manifest (only regular files, sorted for determinism).
list_files() {
    local sub="$1"
    if [[ -d "${KB_DIR}/${sub}" ]]; then
        find "${KB_DIR}/${sub}" -type f | sort
    fi
}

upload_tree "index"
upload_tree "chunks"

# Write manifest.
echo "==> writing ${MANIFEST}"
{
    echo "{"
    echo "  \"kb\": \"bash\","
    echo "  \"bucket\": \"${BUCKET}\","
    echo "  \"prefix\": \"${PREFIX}\","
    echo "  \"migrated_at\": \"$(date -u +%Y-%m-%dT%H:%M:%SZ)\","
    echo "  \"legacy_dvc_md5\": {"
    echo "    \"index\": \"${INDEX_DVC_MD5}\","
    echo "    \"chunks\": \"${CHUNKS_DVC_MD5}\""
    echo "  },"
    echo "  \"files\": ["
    first=1
    for sub in index chunks; do
        while IFS= read -r f; do
            [[ -z "${f}" ]] && continue
            if [[ ${first} -eq 1 ]]; then
                first=0
            else
                echo ","
            fi
            manifest_entry "${f}"
        done < <(list_files "${sub}")
    done
    echo ""
    echo "  ]"
    echo "}"
} > "${MANIFEST}"

echo ""
echo "Migration complete."
echo "  - Manifest: ${MANIFEST}"
echo "  - S3 prefix: s3://${BUCKET}/${PREFIX}/"
echo ""
echo "Next steps:"
echo "  1. Verify objects: mc ls --recursive ${MC_ALIAS}/${BUCKET}/${PREFIX}/"
echo "  2. Spot-check a sha256 matches manifest entries."
echo "  3. Commit kbs/bash/manifest.json once verified."
echo "  4. Future rebuilds: rerun this script after rebuilding kbs/bash/{index,chunks}/."
