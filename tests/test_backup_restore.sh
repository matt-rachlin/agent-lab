#!/usr/bin/env bash
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
TMP="$(mktemp -d)"
trap 'rm -rf "${TMP}"' EXIT

fail() {
    echo "FAIL: $*" >&2
    exit 1
}

assert_file() {
    [[ -f "$1" ]] || fail "missing file: $1"
}

assert_contains() {
    grep -Fq -- "$2" "$1" || fail "$1 does not contain: $2"
}

mkdir -p "${TMP}/home/scripts" "${TMP}/bin"
printf 'test-secret\n' > "${TMP}/minio-secret"

cat > "${TMP}/home/scripts/labjobs.sh" <<'EOF'
lj_submit() { :; }
lj_install_default_traps() { :; }
lj_bar_create() { :; }
lj_bar_update() { :; }
lj_bar_done() { :; }
lj_log() { :; }
EOF

cat > "${TMP}/bin/podman" <<'EOF'
#!/usr/bin/env bash
set -euo pipefail
mount_host=""
bucket=""
command=""
while (( $# > 0 )); do
    case "$1" in
        -v)
            mount_host="${2%%:*}"
            shift 2
            ;;
        -e)
            [[ "$2" == MC_BUCKET=* ]] && bucket="${2#MC_BUCKET=}"
            shift 2
            ;;
        -c)
            command="$2"
            shift 2
            ;;
        *) shift ;;
    esac
done
printf '%s|%s\n' "${bucket}" "${command}" >> "${FAKE_PODMAN_LOG}"
if [[ "${command}" == *'mc mirror --quiet --overwrite "lab/${MC_BUCKET}" "/backup/minio-${MC_BUCKET}"'* ]]; then
    mkdir -p "${mount_host}/minio-${bucket}/dir"
    printf abc > "${mount_host}/minio-${bucket}/dir/a.txt"
    printf 1234 > "${mount_host}/minio-${bucket}/z.bin"
elif [[ "${command}" == *'mc ls --recursive --json'* ]]; then
    printf '%s\n' \
        '{"key":"dir/a.txt","size":3,"type":"file"}' \
        "{\"key\":\"z.bin\",\"size\":$([[ "${FAKE_RESTORE_MISMATCH:-0}" == 1 && "${bucket}" == *-mismatch-test ]] && echo 5 || echo 4),\"type\":\"file\"}"
fi
EOF

cat > "${TMP}/bin/pg_dump" <<'EOF'
#!/usr/bin/env bash
printf 'fixture dump for %s\n' "${*: -1}"
EOF

cat > "${TMP}/bin/psql" <<'EOF'
#!/usr/bin/env bash
[[ "${1:-}" == "-V" ]] && printf 'psql (PostgreSQL) test\n'
EOF

cat > "${TMP}/bin/rsync" <<'EOF'
#!/usr/bin/env bash
dest="${*: -1}"
mkdir -p "${dest%/}"
printf fixture > "${dest%/}/fixture"
EOF

cat > "${TMP}/bin/git" <<'EOF'
#!/usr/bin/env bash
set -euo pipefail
for arg in "$@"; do
    if [[ "${arg}" == *.bundle ]]; then
        mkdir -p "$(dirname "${arg}")"
        printf bundle > "${arg}"
        exit 0
    fi
done
if [[ "$*" == *'rev-parse HEAD'* ]]; then
    printf '0123456789abcdef0123456789abcdef01234567\n'
fi
EOF
chmod +x "${TMP}/bin/"*

export HOME="${TMP}/home"
export PATH="${TMP}/bin:${PATH}"
export LAB_MINIO_SECRET_FILE="${TMP}/minio-secret"
export FAKE_PODMAN_LOG="${TMP}/podman.log"

# The normal nightly path must mirror all three buckets and persist exact metrics.
export LAB_BACKUP_ROOT="${TMP}/full"
if ! bash "${REPO_ROOT}/scripts/backup.sh" > "${TMP}/full.out" 2>&1; then
    sed 's/^/  /' "${TMP}/full.out" >&2
    fail "normal backup fixture run failed"
fi
full_snapshot="$(find "${LAB_BACKUP_ROOT}/daily" -mindepth 1 -maxdepth 1 -type d | head -1)"
for bucket in lab mlflow lab-corpora; do
    key="${bucket//-/_}"
    assert_file "${full_snapshot}/minio-${bucket}.objects.jsonl"
    assert_contains "${full_snapshot}/MANIFEST.txt" "minio_${key}_objects=2"
    assert_contains "${full_snapshot}/MANIFEST.txt" "minio_${key}_bytes=7"
done

# The scoped mode creates an isolated snapshot containing only lab-corpora.
export LAB_BACKUP_ROOT="${TMP}/scoped"
if ! bash "${REPO_ROOT}/scripts/backup.sh" --minio-only lab-corpora > "${TMP}/scoped.out" 2>&1; then
    sed 's/^/  /' "${TMP}/scoped.out" >&2
    fail "scoped backup fixture run failed"
fi
snapshot="$(find "${LAB_BACKUP_ROOT}/isolated" -mindepth 1 -maxdepth 1 -type d | head -1)"
assert_file "${snapshot}/minio-lab-corpora.objects.jsonl"
assert_contains "${snapshot}/MANIFEST.txt" 'backup_mode=minio-only'
[[ ! -e "${snapshot}/minio-lab" ]] || fail "scoped backup copied the lab bucket"

# Restore must use a namespaced bucket and match count, bytes, and key/size listing.
export LAB_RESTORE_BUCKET_NS="unit-test"
bash "${REPO_ROOT}/scripts/restore.sh" --minio-only "${snapshot}" > "${TMP}/restore.out"
assert_contains "${TMP}/restore.out" 'OK   minio lab-corpora-unit-test object count: 2'
assert_contains "${TMP}/restore.out" 'OK   minio lab-corpora-unit-test byte count: 7'
assert_contains "${TMP}/restore.out" 'OK   minio lab-corpora-unit-test key/size listing'
assert_contains "${TMP}/restore.out" 'RESULT: PASS'
assert_contains "${FAKE_PODMAN_LOG}" 'lab/lab-corpora-unit-test'
bash "${REPO_ROOT}/scripts/restore.sh" --cleanup > "${TMP}/cleanup.out"
assert_contains "${FAKE_PODMAN_LOG}" 'mc rb --force lab/lab-corpora-unit-test'

# A changed restored object size must make the drill fail, not merely warn.
export LAB_RESTORE_BUCKET_NS="mismatch-test"
export FAKE_RESTORE_MISMATCH=1
if bash "${REPO_ROOT}/scripts/restore.sh" --minio-only "${snapshot}" > "${TMP}/mismatch.out" 2>&1; then
    fail "restore accepted a key/size mismatch"
else
    rc=$?
    [[ "${rc}" -eq 2 ]] || fail "restore mismatch exited ${rc}, expected 2"
fi
assert_contains "${TMP}/mismatch.out" 'FAIL minio lab-corpora-mismatch-test byte count'
assert_contains "${TMP}/mismatch.out" 'FAIL minio lab-corpora-mismatch-test key/size listing mismatch'

if LAB_RESTORE_BUCKET_NS='unsafe;mc-rm' bash "${REPO_ROOT}/scripts/restore.sh" --cleanup > /dev/null 2>&1; then
    fail "restore accepted an unsafe namespace"
else
    rc=$?
    [[ "${rc}" -eq 64 ]] || fail "unsafe namespace exited ${rc}, expected 64"
fi

# Bucket selection is allow-listed so it cannot inject an mc command.
if bash "${REPO_ROOT}/scripts/backup.sh" --minio-only 'lab-corpora;mc rm' > /dev/null 2>&1; then
    fail "backup accepted an unsafe bucket name"
else
    rc=$?
    [[ "${rc}" -eq 64 ]] || fail "unsafe bucket exited ${rc}, expected 64"
fi

bash -n "${REPO_ROOT}/scripts/backup.sh" "${REPO_ROOT}/scripts/restore.sh"
echo "PASS: backup/restore shell tests"
