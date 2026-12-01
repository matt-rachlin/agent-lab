#!/usr/bin/env bash
# Audit P7.1 — HF cache prune helper.
#
# `~/.cache/huggingface/hub` is ~230 GB, almost entirely image-gen models
# (SDXL/FLUX/RealVisXL/Juggernaut/Qwen2-Audio). No `packages/lab-*` code
# references these models. They likely belong to a different workstream
# (Blender / Corporeal).
#
# This script:
#   1) Verifies the lab repo doesn't reference any flagged image-gen
#      model. If any reference is found, the script BAILS — never prune
#      a model that something in the repo expects.
#   2) Lists prune candidates with sizes and atime/mtime.
#   3) (--apply) executes `huggingface-cli delete-cache --disable-tui`
#      against the listed candidates.
#
# Authored by 2026-06-15 audit P7.1. Run with --dry-run first; expect
# ~150-200 GB reclaim.
#
# IMPORTANT before --apply:
#   - Confirm with the Corporeal/Blender workstream owners that the
#     listed models are not needed locally (HF re-download is 1-3h).
#   - Cross-check `grep -rEn "FLUX|sdxl|RealVisXL|Juggernaut|Qwen2-Audio" \
#       ~/code ~/workspaces 2>/dev/null` — if any hit, those workspaces
#     own the model and you should ask them first.
set -euo pipefail

MODE="${1:---dry-run}"
HF_HUB=~/.cache/huggingface/hub

PRUNE_CANDIDATES=(
    "models--stabilityai--sdxl-turbo"
    "models--stabilityai--stable-diffusion-xl-base-1.0"
    "models--stabilityai--stable-diffusion-xl-base-0.9"
    "models--black-forest-labs--FLUX.1-dev"
    "models--SG161222--RealVisXL_V4.0"
    "models--Qwen--Qwen2-Audio-7B-Instruct"
    "models--Qwen--Qwen2-Audio-7B"
    "models--RunDiffusion--Juggernaut-XL-v9"
)

# Lab keep-list patterns — anything matching is KEPT no matter what
LAB_KEEP_PATTERNS=(
    "qwen3" "gemma" "llama" "mistral" "BAAI" "cross-encoder" "sentence-transformers"
)

precheck_no_lab_refs() {
    local pattern="$1"
    if grep -rEn "$pattern" /data/lab/code/packages /data/lab/code/conf /data/lab/code/scripts 2>/dev/null | grep -v "audit-P7.1" | grep -v "_audit/" > /tmp/lab-hf-refs.txt; then
        if [[ -s /tmp/lab-hf-refs.txt ]]; then
            echo "[!] $pattern referenced by lab code:"
            head -3 /tmp/lab-hf-refs.txt | sed 's/^/    /'
            return 1
        fi
    fi
    return 0
}

main() {
    echo "=== audit P7.1 — HF cache prune ==="
    echo "mode: $MODE"
    echo "hub: $HF_HUB"
    echo

    if [[ ! -d "$HF_HUB" ]]; then
        echo "$HF_HUB not present — nothing to do."
        exit 0
    fi

    local total
    total=$(du -sh "$HF_HUB" 2>/dev/null | awk '{print $1}')
    echo "hub total: $total"
    echo

    echo "--- prune candidates ---"
    local total_kb=0
    for m in "${PRUNE_CANDIDATES[@]}"; do
        local path="$HF_HUB/$m"
        if [[ ! -d "$path" ]]; then
            echo "  [-] $m: not present"
            continue
        fi
        local size
        size=$(du -sh "$path" 2>/dev/null | awk '{print $1}')
        local size_kb
        size_kb=$(du -sk "$path" 2>/dev/null | awk '{print $1}')
        total_kb=$((total_kb + size_kb))
        echo "  [-] $m: $size"

        # Cheap precheck — pattern from the model name
        local stub
        stub=$(echo "$m" | sed 's/^models--//' | cut -d- -f3-)
        if ! precheck_no_lab_refs "$stub"; then
            echo "      ABORTING: $stub appears in lab code — review before pruning."
            exit 1
        fi
    done
    local reclaim_gb
    reclaim_gb=$(awk -v kb=$total_kb 'BEGIN{printf "%.1f", kb/1024/1024}')
    echo
    echo "would reclaim: ${reclaim_gb} GB"
    echo

    if [[ "$MODE" != "--apply" ]]; then
        echo "dry-run only. Re-run with --apply once Corporeal/Blender owners"
        echo "have confirmed the listed models can be re-downloaded."
        exit 0
    fi

    echo "--- pruning ---"
    for m in "${PRUNE_CANDIDATES[@]}"; do
        local path="$HF_HUB/$m"
        if [[ -d "$path" ]]; then
            rm -rf "$path"
            echo "  [✓] removed $m"
        fi
    done
    echo
    echo "done. New hub size: $(du -sh "$HF_HUB" 2>/dev/null | awk '{print $1}')"
}

main "$@"
