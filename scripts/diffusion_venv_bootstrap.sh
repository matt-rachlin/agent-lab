#!/usr/bin/env bash
# Bootstrap the dedicated .venv-diffusion runtime venv (ADR-073 §2).
#
# lab-diffusion's torch/diffusers stack NEVER grows the gate .venv or .venv-interp
# (the known mypy-gate landmine — see CLAUDE.md gotchas + the interp-extra memory
# note). This script creates a separate /data/lab/code/.venv-diffusion that carries
# torch + diffusers + accelerate and is the runtime every GPU job (worker.py,
# service.py) shells out to. The torch-less gate venv keeps importing
# lab.diffusion.* fine because every heavy import in the package is guarded.
#
# torch wheel: cu128 per ADR-073 §1. The on-box driver is 595.58.03 (CUDA 12.x/13
# capable); cu128 wheels run on a 3080 Ti (sm_86). If a future driver downgrade
# needs a different CUDA minor, change TORCH_INDEX below.
#
# Idempotent: re-running upgrades/repairs the existing venv rather than recreating.
# Additive (~5-8 GB into /data/lab/code/.venv-diffusion). Run from anywhere:
#     bash scripts/diffusion_venv_bootstrap.sh
set -euo pipefail

VENV="${DIFFUSION_VENV:-/data/lab/code/.venv-diffusion}"
PY_VERSION="3.12"
TORCH_INDEX="https://download.pytorch.org/whl/cu128"

echo "[diffusion-venv] target: ${VENV} (python ${PY_VERSION}, torch cu128)"

# 1. Create the venv (uv, pinned interpreter). uv venv is idempotent-friendly.
uv venv --python "${PY_VERSION}" "${VENV}"

VPY="${VENV}/bin/python"

# 2. torch first, from the CUDA-pinned index (cu128). Kept as its own step so a
#    torch resolution failure is obvious and does not drag the rest of the deps.
echo "[diffusion-venv] installing torch (cu128)..."
uv pip install --python "${VPY}" --index-url "${TORCH_INDEX}" \
    "torch>=2.7,<2.10" "torchvision"

# 3. The diffusers generation stack + I/O deps, from PyPI.
#    - sentencepiece + protobuf: T5/Gemma tokenizers (Flux, Sana, Z-Image).
#    - gguf: diffusers' GGUF single-file loader (Q4/Q5 12B-class path).
#    - accelerate: enable_model_cpu_offload / group offload primitives.
echo "[diffusion-venv] installing diffusers stack..."
uv pip install --python "${VPY}" \
    "diffusers>=0.32.0" \
    "transformers>=4.44.0" \
    "accelerate>=1.0.0" \
    "safetensors>=0.4.0" \
    "pillow>=10.4.0" \
    "sentencepiece>=0.2.0" \
    "protobuf>=4.25" \
    "huggingface_hub>=0.26.0" \
    "gguf>=0.10.0"

# 3b. lab runtime deps the worker/service need. The worker resolves lab.* from the
#     checkout via PYTHONPATH (process-per-job), but their third-party deps must
#     live in THIS venv: pydantic (settings/request/registry), pyyaml (registry),
#     redis (gpu_lease + labjobs), psycopg (gen_jobs/gen_artifacts rows),
#     cryptography (C2PA provenance signing).
echo "[diffusion-venv] installing lab runtime deps..."
uv pip install --python "${VPY}" \
    "pydantic>=2.9.0" \
    "pydantic-settings>=2.0" \
    "pyyaml>=6.0" \
    "redis>=5.0" \
    "psycopg[binary,pool]>=3.2.0" \
    "cryptography>=42.0"

# 4. nunchaku SVDQuant INT4 kernels (FLUX on sm_86). nunchaku is NOT on PyPI and
#    ships per-CUDA/per-torch prebuilt wheels from its GitHub releases. The wheel
#    tag must match (cp312 + the torch minor). Try the documented wheel; if it
#    does not resolve, leave FLUX-INT4 to the GGUF Q5 fallback (ADR-073 Neutral/TBD)
#    and continue — the rest of the image core does not depend on it.
echo "[diffusion-venv] attempting nunchaku wheel (FLUX INT4, sm_86)..."
# Per https://github.com/nunchaku-tech/nunchaku/releases — pick the wheel that
# matches this venv's torch minor + cp312. Example (uncomment/edit to the current
# release once the torch minor is known):
#   NUNCHAKU_WHL="https://github.com/nunchaku-tech/nunchaku/releases/download/v1.0.1/nunchaku-1.0.1+torch2.7-cp312-cp312-linux_x86_64.whl"
#   uv pip install --python "${VPY}" "${NUNCHAKU_WHL}"
NUNCHAKU_WHL="${NUNCHAKU_WHL:-}"
if [[ -n "${NUNCHAKU_WHL}" ]]; then
    if uv pip install --python "${VPY}" "${NUNCHAKU_WHL}"; then
        echo "[diffusion-venv] nunchaku installed."
    else
        echo "[diffusion-venv] WARN: nunchaku wheel failed; FLUX-INT4 falls back to GGUF Q5."
    fi
else
    echo "[diffusion-venv] SKIP: no NUNCHAKU_WHL set. FLUX-INT4 uses the GGUF Q5 fallback"
    echo "[diffusion-venv]       until a matching wheel is pinned (see comment above)."
fi

# 5. Verify torch + CUDA visibility. Does NOT load any model onto the GPU — that is
#    gated on the lab lease (ADR-076). Just proves the wheel imports and sees CUDA.
echo "[diffusion-venv] verifying torch import + CUDA visibility..."
"${VPY}" - <<'PYEOF'
import torch
print(f"torch        {torch.__version__}")
print(f"cuda build   {torch.version.cuda}")
print(f"cuda avail   {torch.cuda.is_available()}")
if torch.cuda.is_available():
    print(f"device       {torch.cuda.get_device_name(0)}")
    cap = torch.cuda.get_device_capability(0)
    print(f"capability   sm_{cap[0]}{cap[1]}")
import diffusers
print(f"diffusers    {diffusers.__version__}")
PYEOF

echo "[diffusion-venv] done: ${VENV}"
