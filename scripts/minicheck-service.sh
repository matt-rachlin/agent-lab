#!/usr/bin/env bash
# Launcher for the MiniCheck verification sidecar (see scripts/minicheck_service.py).
# Binds 0.0.0.0:8765 so runsc containers reach it via the host tailnet IP.
set -euo pipefail

export CUDA_VISIBLE_DEVICES=""  # CPU-pin: 0.8B is sub-second on CPU and the lab GPU is contended
exec /data/lab/code/.venv-interp/bin/python -m uvicorn \
    --app-dir /data/lab/code/scripts \
    minicheck_service:app \
    --host 0.0.0.0 --port 8765
