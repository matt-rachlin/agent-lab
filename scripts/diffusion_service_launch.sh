#!/usr/bin/env bash
# Launch the lab-diffusion UDS service detached + memory-capped (ADR-076 rule 3).
#
# The service holds no model (it spawns a fresh worker per job, process-per-job),
# but it is the parent of every GPU-touching worker, so it runs under the same
# mem cap as any heavy load: a MemoryMax converts an OOM cascade into a single
# killed unit rather than taking Postgres/MLflow/the session down with it (the
# twice-seen box-crash this ADR exists to prevent).
#
# Runs in .venv-diffusion with the worktree/lab packages on PYTHONPATH. The socket
# defaults to $XDG_RUNTIME_DIR/lab-diffusion.sock.
#
#   bash scripts/diffusion_service_launch.sh [--socket /path/to.sock]
set -euo pipefail

VENV="${DIFFUSION_VENV:-/data/lab/code/.venv-diffusion}"
CODE_ROOT="${LAB_CODE_ROOT:-/data/lab/code}"
SOCKET="${LAB_DIFFUSION_SOCKET:-${XDG_RUNTIME_DIR:-/tmp}/lab-diffusion.sock}"
UNIT="lab-diffusion-service"
# Socket mode. Default owner-only; set 0666 to serve the CONTAINER path — the
# media_generator body runs as uid 10001 in a userns where the host owner shows
# up as uid 0, so it gets EACCES on an 0600 socket even though the bind mount
# lands. This does not widen host access: $XDG_RUNTIME_DIR is 0700, so no other
# host user can traverse to the socket regardless of its mode.
SOCKET_MODE="${LAB_DIFFUSION_SOCKET_MODE:-0600}"

# Allow an explicit --socket override.
if [[ "${1:-}" == "--socket" && -n "${2:-}" ]]; then
    SOCKET="$2"
fi

# Build PYTHONPATH from every workspace package's src dir so the torch venv
# resolves lab.* from THIS checkout (worktree-safe).
PYTHONPATH="$(printf '%s:' "${CODE_ROOT}"/packages/*/src)"
export PYTHONPATH="${PYTHONPATH%:}"

# The unit must see the lab env (authed-valkey LAB_REDIS_URL, PG creds).
# Without it the gpu_lease probe auth-fails and fails safe to "held" — workers
# then refuse every load (seen 2026-07-15: smoke timed out on a free card).
# systemd-run does NOT inherit shell exports, so pass the env file to the unit.
ENV_FILE_PROPS=()
if [[ -f "${CODE_ROOT}/.env" ]]; then
    ENV_FILE_PROPS=(-p "EnvironmentFile=${CODE_ROOT}/.env")
fi

echo "[diffusion-service] venv=${VENV}"
echo "[diffusion-service] socket=${SOCKET} (mode ${SOCKET_MODE})"
echo "[diffusion-service] unit=${UNIT} (MemoryMax=40G, MemorySwapMax=0)"

exec systemd-run --user \
    --unit "${UNIT}" \
    --collect \
    -p MemoryMax=40G \
    -p MemorySwapMax=0 \
    "${ENV_FILE_PROPS[@]}" \
    -E "PYTHONPATH=${PYTHONPATH}" \
    -E "LAB_DIFFUSION_VENV=${VENV}" \
    "${VENV}/bin/python" -m lab.diffusion.service \
    --socket "${SOCKET}" --socket-mode "${SOCKET_MODE}"
