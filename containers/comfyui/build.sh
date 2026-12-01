#!/usr/bin/env bash
# Build the hardened, sandboxed ComfyUI image (ADR-073 Invariant; plan §Phase-4).
#
#   containers/comfyui/build.sh                 # build localhost/lab-comfyui:pinned
#   COMFYUI_REF=v0.3.40 containers/comfyui/build.sh
#
# NOTE (build deferred): the torch cu128 + ComfyUI requirements layers are large
# and this build exceeds the 10-minute deliver-vs-defer threshold, so the Phase-4
# task ships these files and DOES NOT build the image. Run this on the GPU host
# when onboarding the ComfyUI backend for real (it is inert until run.sh gives it
# the GPU + internal network).
set -euo pipefail

IMAGE="${IMAGE:-localhost/lab-comfyui:pinned}"
COMFYUI_REF="${COMFYUI_REF:-v0.3.40}"
TORCH_INDEX_URL="${TORCH_INDEX_URL:-https://download.pytorch.org/whl/cu128}"

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"

echo ">> building ${IMAGE} (ComfyUI ${COMFYUI_REF}, no ComfyUI-Manager, empty node set)" >&2
podman build \
    -f "${ROOT}/containers/comfyui/Containerfile" \
    --build-arg "COMFYUI_REF=${COMFYUI_REF}" \
    --build-arg "TORCH_INDEX_URL=${TORCH_INDEX_URL}" \
    -t "${IMAGE}" \
    "${ROOT}/containers/comfyui"

echo ">> built ${IMAGE}" >&2
podman images --format '{{.Repository}}:{{.Tag}}  {{.Size}}' | grep lab-comfyui || true
