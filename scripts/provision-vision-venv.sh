#!/usr/bin/env bash
# Provision the lab-vision sidecar runtime venv reproducibly from the pinned lock.
#
# The zero-idle-VRAM sidecar (packages/lab-vision) runs its GPU child under a
# dedicated venv holding the CUDA 12.8 perception stack + lab-platform's runtime
# closure. It is intentionally SEPARATE from the workspace .venv (which is CPU/dev
# and lacks torchvision). lab.vision/lab.core/lab.platform are supplied at run time
# via PYTHONPATH (workspace srcs), so they are not installed into this venv.
#
# Usage:
#   scripts/provision-vision-venv.sh [VENV_DIR]      # default: .venv-vision
#   scripts/provision-vision-venv.sh --check         # resolve-only (no download)
#
# Recreating downloads ~5 GB (torch/torchvision cu128). Idempotent: recreates the
# venv from scratch so the result matches the lock exactly.
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
LOCK="$REPO_ROOT/packages/lab-vision/vision-runtime.lock"
PYTORCH_INDEX="https://download.pytorch.org/whl/cu128"
PYPI_INDEX="https://pypi.org/simple"

CHECK=0
VENV_DIR="$REPO_ROOT/.venv-vision"
for arg in "$@"; do
  case "$arg" in
    --check) CHECK=1 ;;
    -*) echo "unknown flag: $arg" >&2; exit 2 ;;
    *) VENV_DIR="$arg" ;;
  esac
done

[ -f "$LOCK" ] || { echo "lock not found: $LOCK" >&2; exit 1; }
command -v uv >/dev/null || { echo "uv not on PATH" >&2; exit 1; }

# torch/torchvision come from the PyTorch CUDA-12.8 index; everything else from
# PyPI. unsafe-best-match lets uv satisfy each pin from whichever index has it.
COMMON_ARGS=(
  --python "$VENV_DIR"
  --index-url "$PYTORCH_INDEX"
  --extra-index-url "$PYPI_INDEX"
  --index-strategy unsafe-best-match
  -r "$LOCK"
)

if [ "$CHECK" -eq 1 ]; then
  # Resolve-only against a throwaway env: proves the lock + indexes are internally
  # consistent and installable, without the multi-GB wheel download.
  TMP_VENV="$(mktemp -d)/venv-check"
  uv venv "$TMP_VENV" --python 3.12 >/dev/null 2>&1
  echo "resolving $LOCK against $PYTORCH_INDEX + PyPI (dry-run, no download)..."
  uv pip install --python "$TMP_VENV" --index-url "$PYTORCH_INDEX" \
    --extra-index-url "$PYPI_INDEX" --index-strategy unsafe-best-match \
    --dry-run -r "$LOCK"
  rm -rf "$(dirname "$TMP_VENV")"
  echo "CHECK OK — lock resolves cleanly."
  exit 0
fi

echo "provisioning vision runtime venv at: $VENV_DIR"
rm -rf "$VENV_DIR"
uv venv "$VENV_DIR" --python 3.12
uv pip install "${COMMON_ARGS[@]}"

echo
echo "provisioned. verify import:"
"$VENV_DIR/bin/python" - <<'PY'
import torch, torchvision, transformers, timm, redis
print("torch", torch.__version__, "| torchvision", torchvision.__version__,
      "| transformers", transformers.__version__, "| cuda", torch.cuda.is_available())
PY
echo
echo "Run the sidecar with this venv + workspace srcs on PYTHONPATH, e.g.:"
echo "  PYTHONPATH=packages/lab-vision/src:packages/lab-core/src:packages/lab-platform/src \\"
echo "  systemd-run --user --scope -p MemoryMax=12G -p MemorySwapMax=0 -- \\"
echo "    $VENV_DIR/bin/python -m lab.vision.sidecar_main"
