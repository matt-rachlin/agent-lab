#!/usr/bin/env bash
# Build the TRELLIS image-to-3D image (plan §Phase-5).
#
#   containers/trellis/build.sh
#   TRELLIS_REF=<sha> containers/trellis/build.sh
#
# LONG BUILD (~15-40 min): torch cu121 + open3d are large downloads and
# nvdiffrast + diff-gaussian-rasterization are nvcc compiles. Run it detached and
# logged; do not sit on it in the foreground.
#
# No GPU is required to BUILD (TORCH_CUDA_ARCH_LIST=8.6 is baked, so nothing needs
# to interrogate a live device to pick an arch). The GPU is a run.sh concern.
set -euo pipefail

IMAGE="${IMAGE:-localhost/lab-trellis:pinned}"
TRELLIS_REF="${TRELLIS_REF:-442aa1e1afb9014e80681d3bf604e8d728a86ee7}"
TORCH_CUDA_ARCH_LIST="${TORCH_CUDA_ARCH_LIST:-8.6}"

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"

echo ">> building ${IMAGE} (TRELLIS ${TRELLIS_REF}, arch ${TORCH_CUDA_ARCH_LIST})" >&2
podman build \
    -f "${ROOT}/containers/trellis/Containerfile" \
    --build-arg "TRELLIS_REF=${TRELLIS_REF}" \
    --build-arg "TORCH_CUDA_ARCH_LIST=${TORCH_CUDA_ARCH_LIST}" \
    -t "${IMAGE}" \
    "${ROOT}/containers/trellis"

echo ">> built ${IMAGE}" >&2
podman images --format '{{.Repository}}:{{.Tag}}  {{.Size}}' | grep lab-trellis || true
