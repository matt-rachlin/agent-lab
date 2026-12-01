#!/usr/bin/env bash
# Run ONE TRELLIS image-to-3D job (ADR-076; mirrors containers/comfyui/run.sh).
#
#   containers/trellis/run.sh <image-in> <out-file> [--output glb|gaussian] [--seed N]
#
# This is the reference that the Python adapter (lab.diffusion.pipelines.mesh,
# _build_trellis_podman_cmd) mirrors. It encodes the containment:
#
#   * rootless podman, --rm (per-job, nothing persists);
#   * CDI GPU (--device nvidia.com/gpu=0) with runtime runc, NOT gVisor — gVisor
#     GPU passthrough is unsolved on this box (ADR-076 Neutral/TBD). Like the
#     ComfyUI container and unlike the body container, this one DOES get the GPU:
#     it is the generation engine;
#   * --network none. Stronger than ComfyUI's --internal network and available to
#     us only because the image pre-bakes DINOv2 + u2net (see Containerfile) — this
#     is a batch job with no server and no port, so it needs no network at all;
#   * the diffusion HF cache mounted READ-ONLY, --userns keep-id so its 0750
#     perms read as owner WITHOUT chmod'ing the host cache;
#   * --memory cap: the container-side equivalent of the systemd-run cap the lab
#     puts on host model loads. The box has been OOM-killed by uncapped model
#     loads; do not remove this.
#
# The HOST still holds the ADR-076 gpu_lease around this container's whole
# lifetime — the lease is a host-side cooperative lock and the container knows
# nothing about it. mesh.py takes it; a manual run.sh smoke should respect it too.
set -euo pipefail

if [ "$#" -lt 2 ]; then
    echo "usage: run.sh <image-in> <out-file> [--output glb|gaussian] [--seed N]" >&2
    exit 2
fi

IMAGE_IN="$1"; shift
OUT_FILE="$1"; shift

IMAGE="${IMAGE:-localhost/lab-trellis:pinned}"
NAME="${NAME:-lab-trellis-$(date +%s)-$$}"
GPU_DEVICE="${GPU_DEVICE:-nvidia.com/gpu=0}"
MEMORY="${MEMORY:-40g}"
# Read-only model store — the diffusion HF cache on /home (never /data RAID0).
MODELS_DIR="${MODELS_DIR:-$HOME/.cache/huggingface-diffusion}"
# Image USER is uid/gid 10001; keep-id remaps the invoking user onto it so the
# ro-mounted 0750 cache reads as owner (see comfyui/run.sh for the same lesson).
USERNS="${USERNS:-keep-id:uid=10001,gid=10001}"

IN_ABS="$(readlink -f "${IMAGE_IN}")"
OUT_ABS="$(readlink -f "${OUT_FILE}")"
OUT_DIR="$(dirname "${OUT_ABS}")"
OUT_BASE="$(basename "${OUT_ABS}")"
mkdir -p "${OUT_DIR}"

[ -r "${IN_ABS}" ] || { echo "!! input image not readable: ${IN_ABS}" >&2; exit 1; }

# Load TRELLIS by SNAPSHOT PATH, never by repo id. This box's diffusion cache for
# microsoft/TRELLIS-image-large has blobs/ + snapshots/ but NO refs/ dir, so with
# HF_HUB_OFFLINE=1 huggingface_hub cannot resolve revision "main" to a commit and
# hf_hub_download raises LocalEntryNotFoundError (and --network none means no
# fallback). TRELLIS's Pipeline.from_pretrained takes a local dir happily — it
# branches on `os.path.exists(f"{path}/pipeline.json")`. lab.diffusion.pipelines.mesh
# (_resolve_snapshot_dir) does exactly this; keep the two in step.
REPO_DIR="models--microsoft--TRELLIS-image-large"
SNAP=""
for d in "${MODELS_DIR}/hub/${REPO_DIR}/snapshots"/*/; do
    [ -e "${d}/pipeline.json" ] && SNAP="$(basename "${d}")" && break
done
[ -n "${SNAP}" ] || {
    echo "!! no cached TRELLIS snapshot with pipeline.json under ${MODELS_DIR}/hub/${REPO_DIR}/snapshots" >&2
    exit 1
}
MODEL_DIR="/models/hub/${REPO_DIR}/snapshots/${SNAP}"

echo ">> TRELLIS job ${NAME}: ${IN_ABS} -> ${OUT_ABS} (GPU ${GPU_DEVICE}, no network, mem ${MEMORY})" >&2
exec podman run --rm \
    --name "${NAME}" \
    --runtime runc \
    --userns "${USERNS}" \
    --device "${GPU_DEVICE}" \
    --network none \
    --memory "${MEMORY}" \
    --mount "type=bind,source=${MODELS_DIR},target=/models,ro=true,relabel=shared" \
    --mount "type=bind,source=${IN_ABS},target=/job/in.png,ro=true,relabel=shared" \
    --mount "type=bind,source=${OUT_DIR},target=/job/out,relabel=shared" \
    --security-opt no-new-privileges \
    --security-opt label=disable \
    "${IMAGE}" \
    "/job/in.png" "/job/out/${OUT_BASE}" --model "${MODEL_DIR}" "$@"
