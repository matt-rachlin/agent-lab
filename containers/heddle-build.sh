#!/usr/bin/env bash
# Build the heddle runtime image + a per-pipeline image (ADR-065 §container).
# Self-contained (no venv needed) — the ergonomic twin of `heddle pipeline build`.
#
#   containers/build.sh                       # runtime + context-package-gen
#   containers/build.sh survey                # runtime + a different pipeline
#   PIPELINE=deep-research TAG=v1 containers/build.sh
#
# Run from the repo root (the build context must hold pyproject.toml/uv.lock/src).
set -euo pipefail

PIPELINE="${1:-${PIPELINE:-context-package-gen}}"
TAG="${TAG:-dev}"
RUNTIME_IMAGE="${RUNTIME_IMAGE:-heddle-runtime:dev}"
PIPELINE_IMAGE="heddle-pipeline-${PIPELINE}:${TAG}"

# Resolve the repo root from this script's location so it works from anywhere.
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

echo ">> building runtime image ${RUNTIME_IMAGE}" >&2
podman build -f containers/Containerfile.heddle-runtime -t "${RUNTIME_IMAGE}" .

echo ">> building pipeline image ${PIPELINE_IMAGE}" >&2
podman build -f containers/Containerfile.heddle-pipeline \
    --build-arg "HEDDLE_RUNTIME_IMAGE=${RUNTIME_IMAGE}" \
    --build-arg "HEDDLE_PIPELINE=${PIPELINE}" \
    -t "${PIPELINE_IMAGE}" .

echo ">> built ${RUNTIME_IMAGE} and ${PIPELINE_IMAGE}" >&2
podman images --format '{{.Repository}}:{{.Tag}}  {{.Size}}' \
    | grep -E "heddle-runtime|heddle-pipeline-${PIPELINE}" || true
