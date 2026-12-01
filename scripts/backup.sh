#!/usr/bin/env bash
# Nightly backup: lab DBs + MinIO buckets + unique on-array artifacts → /mnt/backup/lab/
#
# Off-array coverage (RAID0 → /dev/sda1, single-disk-loss protection):
#   - Postgres dumps: lab, mlflow, litellm            (DAY_DIR/*.dump.gz)
#   - MinIO buckets:  lab, mlflow, lab-corpora         (DAY_DIR/minio-*)
#   - Fine-tuned models: /data/lab/ft/out (~30 GB)     (DAY_DIR/ft-out, hardlink-deduped)
#   - KB indexes+chunks: /data/lab/code/kbs/*/{index,chunks}  (DAY_DIR/kbs)
#   - AWQ models: /data/lab/models/awq (~3.3 GB)       (DAY_DIR/awq  — off-array; MinIO copy also kept)
#   - Analysis traces: /data/lab/code/analysis         (DAY_DIR/analysis)
#   - Lab code git bundle (--all)                      (DAY_DIR/lab-code.bundle)
#
# Large dirs (ft-out, awq, kbs, analysis) are rsync'd into each daily snapshot with
# --link-dest against the previous snapshot, so unchanged files are hardlinked and cost
# ~0 extra bytes/night instead of duplicating 30 GB.
#
# Retention (tiered): daily snapshots kept 14 days; one snapshot/week promoted (via
# hardlink copy) to weekly/ and kept 8 weeks (56 days).
#
# Idempotent. Designed to run from cron OR `just backup`. labjobs-registered.
#
# A scoped mode exists for non-production backup/restore drills:
#   scripts/backup.sh --minio-only lab-corpora
# It writes under ${LAB_BACKUP_ROOT}/isolated/ and does not run retention.

set -euo pipefail

MODE="full"
MINIO_BUCKETS=(lab mlflow lab-corpora)
if [[ "${1:-}" == "--minio-only" ]]; then
    if [[ $# -ne 2 ]]; then
        echo "Usage: $0 --minio-only {lab|mlflow|lab-corpora}" >&2
        exit 64
    fi
    case "$2" in
        lab|mlflow|lab-corpora) MINIO_BUCKETS=("$2") ;;
        *)
            echo "ERROR: unsupported MinIO bucket: $2" >&2
            exit 64
            ;;
    esac
    MODE="minio-only"
elif [[ $# -ne 0 ]]; then
    echo "Usage: $0 [--minio-only {lab|mlflow|lab-corpora}]" >&2
    exit 64
fi

# shellcheck source=/dev/null
source ~/scripts/labjobs.sh
lj_submit --title "nightly backup $(date +%Y-%m-%d)" --kind service \
  --descr "Mirrors the RAID0 lab store (ft/out, _archive, exp030b, runs, gui, grounding) plus PG dumps to the external drive at /mnt/backup — the only copy of unique work off the no-redundancy array."
lj_install_default_traps

BACKUP_ROOT="${LAB_BACKUP_ROOT:-/mnt/backup/lab}"
TIMESTAMP="$(date +%Y-%m-%d_%H%M%S)"
if [[ "${MODE}" == "minio-only" ]]; then
    DAY_DIR="${BACKUP_ROOT}/isolated/${TIMESTAMP}"
else
    DAY_DIR="${BACKUP_ROOT}/daily/${TIMESTAMP}"
fi

# Previous daily snapshot (for rsync --link-dest hardlink dedup). Resolve BEFORE
# creating today's dir so it is never selected as its own base.
PREV_SNAP=""
if [[ "${MODE}" == "full" ]]; then
    mkdir -p "${BACKUP_ROOT}/daily"
    PREV_SNAP="$(find "${BACKUP_ROOT}/daily" -mindepth 1 -maxdepth 1 -type d 2>/dev/null | sort | tail -1)"
fi

mkdir -p "${DAY_DIR}"

echo "[$(date)] backup → ${DAY_DIR}"
[[ -n "${PREV_SNAP}" ]] && echo "  (link-dest base: ${PREV_SNAP})"

TOTAL_STAGES=10
[[ "${MODE}" == "minio-only" ]] && TOTAL_STAGES=1
lj_bar_create backup "${TOTAL_STAGES}" "backup stages"
STAGE=0
stage() { STAGE=$((STAGE + 1)); lj_bar_update backup "${STAGE}" "$1"; echo "  [stage ${STAGE}/${TOTAL_STAGES}] $1"; }

MINIO_MANIFEST_LINES=()

write_manifest() {
    {
        echo "backup_timestamp=${TIMESTAMP}"
        echo "backup_mode=${MODE}"
        echo "hostname=$(hostname)"
        echo "pg_version=$(psql -V | head -1)"
        echo "lab_git_sha=$(git -C /data/lab/code rev-parse HEAD 2>/dev/null || echo unknown)"
        echo "link_dest_base=${PREV_SNAP:-none}"
        printf '%s\n' "${MINIO_MANIFEST_LINES[@]}"
        du -sh "${DAY_DIR}"/* 2>/dev/null | awk '{print "size_"NR"="$0}'
    } > "${DAY_DIR}/MANIFEST.txt"
}

# Mirror one MinIO bucket and compare source object/byte totals to the local copy.
# The source is only read: every mutating mc operation targets /backup.
mirror_minio_bucket() {
    local bucket="$1" object_count byte_count key source_listing backup_listing dest
    echo "    mc mirror ${bucket}/..."
    lj_log "mc mirror lab/${bucket}"
    podman run --rm --network host --entrypoint /bin/sh \
        -v "${DAY_DIR}:/backup:Z" \
        -e MC_HOST_lab="http://labadmin:${SECRET}@localhost:9000" \
        -e MC_BUCKET="${bucket}" \
        docker.io/minio/mc:latest \
        -c 'mc mirror --quiet --overwrite "lab/${MC_BUCKET}" "/backup/minio-${MC_BUCKET}"'

    dest="${DAY_DIR}/minio-${bucket}"
    source_listing="${DAY_DIR}/minio-${bucket}.objects.jsonl"
    backup_listing="${DAY_DIR}/.minio-${bucket}.backup.objects.jsonl"
    podman run --rm --network host --entrypoint /bin/sh \
        -e MC_HOST_lab="http://labadmin:${SECRET}@localhost:9000" \
        -e MC_BUCKET="${bucket}" \
        docker.io/minio/mc:latest \
        -c 'mc ls --recursive --json "lab/${MC_BUCKET}"' \
        | jq -cS 'select(.type == "file") | {key, size}' | LC_ALL=C sort > "${source_listing}"
    find "${dest}" -type f -printf '%P\0%s\0' \
        | jq -cRs 'split("\u0000") as $parts
            | [range(0; ($parts | length) - 1; 2)
                | {key: $parts[.], size: ($parts[. + 1] | tonumber)}]
            | sort_by(.key)[]' > "${backup_listing}"
    if ! cmp -s "${source_listing}" "${backup_listing}"; then
        echo "ERROR: MinIO key/size listing mismatch for ${bucket}" >&2
        diff -u "${source_listing}" "${backup_listing}" >&2 || true
        rm -f "${backup_listing}"
        return 2
    fi
    rm -f "${backup_listing}"
    object_count="$(wc -l < "${source_listing}" | tr -d '[:space:]')"
    byte_count="$(jq -s 'map(.size) | add // 0' "${source_listing}")"
    key="${bucket//-/_}"
    MINIO_MANIFEST_LINES+=("minio_${key}_objects=${object_count}")
    MINIO_MANIFEST_LINES+=("minio_${key}_bytes=${byte_count}")
    echo "    ${bucket}: ${object_count} objects, ${byte_count} bytes (source == backup)"
}

# rsync, tolerating partial-transfer codes. 0=ok, 23=some files not transferred
# (e.g. container-owned 0600 checkpoints written by a live in-container experiment,
# unreadable by this user), 24=source files vanished mid-copy. These are transient
# and must NOT abort the whole backup (git bundle + retention still need to run).
# Any other non-zero code is a real failure and propagates (aborts under set -e).
rsync_tolerant() {
    local rc=0
    rsync "$@" || rc=$?
    if [[ ${rc} -ne 0 && ${rc} -ne 23 && ${rc} -ne 24 ]]; then
        return "${rc}"
    fi
    if [[ ${rc} -ne 0 ]]; then
        echo "    (rsync warning: exit ${rc} — some files skipped: unreadable/vanished)"
        lj_log "rsync warning exit ${rc} (some files skipped)"
    fi
    return 0
}

# rsync one dir into DAY_DIR/<name>, hardlinking unchanged files from PREV_SNAP.
mirror_dir() {
    local src="$1" name="$2"
    if [[ ! -d "${src}" ]]; then
        echo "    (skip ${name} — ${src} missing)"
        lj_log "skip ${name} (missing ${src})"
        return
    fi
    local dest="${DAY_DIR}/${name}"
    local link=()
    [[ -n "${PREV_SNAP}" && -d "${PREV_SNAP}/${name}" ]] && link=(--link-dest="${PREV_SNAP}/${name}")
    lj_log "rsync ${name}"
    rsync_tolerant -a --delete "${link[@]}" "${src}/" "${dest}/"
    echo "    ${name}: $(du -sh "${dest}" | awk '{print $1}')"
}

# ---- Stage 1: Postgres dumps (3 lab-related DBs) ----
if [[ "${MODE}" == "full" ]]; then
    stage "pg_dump lab mlflow litellm"
    for db in lab mlflow litellm; do
        echo "    pg_dump ${db}..."
        lj_log "pg_dump ${db}"
        pg_dump -Fc "${db}" > "${DAY_DIR}/${db}.dump"
        gzip "${DAY_DIR}/${db}.dump"
    done
fi

# ---- Stage 2: MinIO buckets via mc (uses host secret) ----
stage "mc mirror ${MINIO_BUCKETS[*]} buckets"
SECRET_FILE="${LAB_MINIO_SECRET_FILE:-/data/lab/services/minio-secret}"
if [[ -f "${SECRET_FILE}" ]]; then
    SECRET="$(cat "${SECRET_FILE}")"
    for bucket in "${MINIO_BUCKETS[@]}"; do
        mirror_minio_bucket "${bucket}"
    done
else
    echo "ERROR: MinIO sync requires secret file: ${SECRET_FILE}" >&2
    lj_log "MinIO sync failed (no secret file)"
    exit 1
fi

if [[ "${MODE}" == "minio-only" ]]; then
    write_manifest
    lj_bar_done backup
    echo "[$(date)] isolated MinIO backup done — ${DAY_DIR} ($(du -sh "${DAY_DIR}" | awk '{print $1}'))"
    exit 0
fi

# ---- Stage 3: Fine-tuned model outputs (~30 GB) — off-array, hardlink-deduped ----
stage "rsync ft/out (~30 GB, deduped)"
mirror_dir /data/lab/ft/out ft-out

# ---- Stage 4: KB indexes + chunks (index/ + chunks/ under kbs/*) ----
stage "rsync kbs/*/{index,chunks}"
if [[ -d /data/lab/code/kbs ]]; then
    kb_link=()
    [[ -n "${PREV_SNAP}" && -d "${PREV_SNAP}/kbs" ]] && kb_link=(--link-dest="${PREV_SNAP}/kbs")
    lj_log "rsync kbs indexes+chunks"
    rsync_tolerant -a --delete --prune-empty-dirs \
        --include='*/' --include='index/***' --include='chunks/***' --exclude='*' \
        "${kb_link[@]}" \
        /data/lab/code/kbs/ "${DAY_DIR}/kbs/"
    echo "    kbs: $(du -sh "${DAY_DIR}/kbs" 2>/dev/null | awk '{print $1}')"
else
    echo "    (skip kbs — /data/lab/code/kbs missing)"
fi

# ---- Stage 5: AWQ models (~3.3 GB) — off-array mirror (MinIO copy kept separately below) ----
stage "rsync models/awq (off-array)"
mirror_dir /data/lab/models/awq awq

# ---- Stage 6: Analysis traces (small, full copy) ----
stage "rsync analysis/"
mirror_dir /data/lab/code/analysis analysis

# ---- Stage 6a: Unversioned first-party eval projects (audit N-5, 2026-07-11) ----
# gui/ (browser-agent eval runner) + grounding/ (ScreenSpot eval) are load-bearing
# eval code with NO VCS and were in NO backup stage — a RAID0 failure would erase
# them. Mirror into the daily snapshot until they are folded into the monorepo.
stage "rsync gui + grounding"
[[ -d /data/lab/gui ]] && mirror_dir /data/lab/gui gui || echo "    (skip gui — missing)"
[[ -d /data/lab/grounding ]] && mirror_dir /data/lab/grounding grounding || echo "    (skip grounding — missing)"

# ---- Stage 6b: Unique on-array work — recurring (audit N-7, 2026-07-11) ----
# _archive / exp030b / runs were only in the one-shot unique-work-2026-07-08
# snapshot (already days stale; exp030b's re-run starts 07-13). Put them on the
# nightly timer. exp030b INCLUDES shadow/ (decision D12: backup rsync is not
# "decision input", so the Claude-read fence does not apply to backup tooling).
stage "rsync uniques (_archive, exp030b, runs)"
[[ -d /data/lab/_archive ]] && mirror_dir /data/lab/_archive _archive || echo "    (skip _archive — missing)"
[[ -d /data/lab/exp030b ]] && mirror_dir /data/lab/exp030b exp030b || echo "    (skip exp030b — missing)"
[[ -d /data/lab/runs ]] && mirror_dir /data/lab/runs runs || echo "    (skip runs — missing)"

# ---- Stage 6b: AWQ → MinIO bucket (kept for parity; RAID0→RAID0, weekly cadence) ----
# The authoritative off-array copy is DAY_DIR/awq above; this MinIO mirror is retained
# only so existing consumers of bucket `awq-models` keep working.
if [[ -d /data/lab/models/awq/qwen3-4b-awq ]] && [[ "$(date +%u)" == "7" || ! -f "${BACKUP_ROOT}/awq-last-sync" || $(( $(date +%s) - $(date -r "${BACKUP_ROOT}/awq-last-sync" +%s 2>/dev/null || echo 0) )) -gt 604800 ]]; then
    if [[ -f "${SECRET_FILE}" ]]; then
        echo "    mc mirror lab/awq-models..."
        lj_log "mc mirror awq-models"
        SECRET="$(cat "${SECRET_FILE}")"
        podman run --rm --network host --entrypoint /bin/sh \
            -v /data/lab/models/awq:/awq:ro,Z \
            -e MC_HOST_lab="http://labadmin:${SECRET}@localhost:9000" \
            docker.io/minio/mc:latest \
            -c 'mc mirror --quiet --overwrite /awq lab/awq-models'
        touch "${BACKUP_ROOT}/awq-last-sync"
    else
        echo "    (skipping AWQ MinIO mirror — no secret file)"
    fi
else
    echo "    (skipping AWQ MinIO mirror — not Sunday or already synced this week)"
fi

# ---- Stage 7: Lab code repo bundle (single git bundle — fully restorable) ----
stage "git bundle lab/code"
if [[ -d /data/lab/code/.git ]]; then
    echo "    git bundle lab/code..."
    lj_log "git bundle lab/code"
    git -C /data/lab/code bundle create "${DAY_DIR}/lab-code.bundle" --all 2>&1 | tail -1
fi

# Manifest
write_manifest

# ---- Stage 8: Tiered retention ----
stage "retention (daily-14, weekly-8)"

# Weekly promotion: on Sundays, or if no weekly snapshot is newer than 7 days, promote
# today's snapshot into weekly/ via a hardlink copy (cp -al — shares inodes, ~0 bytes).
mkdir -p "${BACKUP_ROOT}/weekly"
NEWEST_WEEKLY="$(find "${BACKUP_ROOT}/weekly" -mindepth 1 -maxdepth 1 -type d -mtime -7 2>/dev/null | head -1)"
if [[ "$(date +%u)" == "7" || -z "${NEWEST_WEEKLY}" ]]; then
    WEEKLY_DIR="${BACKUP_ROOT}/weekly/${TIMESTAMP}"
    if [[ ! -d "${WEEKLY_DIR}" ]]; then
        echo "    promoting ${TIMESTAMP} → weekly/"
        lj_log "promote weekly ${TIMESTAMP}"
        cp -al "${DAY_DIR}" "${WEEKLY_DIR}"
    fi
fi

# Prune dailies older than 14 days.
find "${BACKUP_ROOT}/daily" -mindepth 1 -maxdepth 1 -type d -mtime +14 -print0 |
    while IFS= read -r -d '' d; do
        echo "    pruning daily: ${d}"
        lj_log "prune daily $(basename "${d}")"
        rm -rf "${d}"
    done

# Prune weeklies older than 56 days (8 weeks).
find "${BACKUP_ROOT}/weekly" -mindepth 1 -maxdepth 1 -type d -mtime +56 -print0 |
    while IFS= read -r -d '' d; do
        echo "    pruning weekly: ${d}"
        lj_log "prune weekly $(basename "${d}")"
        rm -rf "${d}"
    done

lj_bar_done backup
echo "[$(date)] backup done — $(du -sh "${DAY_DIR}" | awk '{print $1}')"
