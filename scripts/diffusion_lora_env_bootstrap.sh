#!/usr/bin/env bash
# diffusion_lora_env_bootstrap.sh — set up the ai-toolkit LoRA training env (Phase 6).
#
# Clones ostris/ai-toolkit at a PINNED commit into the on-box third-party-tool dir
# (/data/lab/tools — the convention alongside fast-downward / garak / nemo-agent-
# toolkit, surfaced to the spine as ~/lab/store/tools) and builds ai-toolkit's OWN
# venv from its requirements. ai-toolkit is third-party training code: it is invoked
# via this venv as a subprocess (lab.diffusion.training.lora_run), NEVER imported
# into a lab venv — its torch/diffusers pins must not enter .venv / .venv-diffusion.
#
# NOT run as part of the Phase-6 build task. Run manually on the box (outside the
# Claude sandbox — it writes under /data and reaches the network):
#
#   scripts/diffusion_lora_env_bootstrap.sh --resolve   # print origin/main SHA to pin
#   AI_TOOLKIT_COMMIT=<sha> scripts/diffusion_lora_env_bootstrap.sh
#
# Fail-closed on an unpinned commit: audit X-6 "no unpinned loads" applies to the
# trainer too — a floating HEAD makes a LoRA irreproducible. Set AI_TOOLKIT_COMMIT
# to the exact SHA (use --resolve to read it) and the script records it for audit.
set -euo pipefail

# ── config ────────────────────────────────────────────────────────────────────
TOOLS_DIR="${TOOLS_DIR:-/data/lab/tools}"
AI_TOOLKIT_REPO="${AI_TOOLKIT_REPO:-https://github.com/ostris/ai-toolkit.git}"
AI_TOOLKIT_DIR="${AI_TOOLKIT_DIR:-${TOOLS_DIR}/ai-toolkit}"
AI_TOOLKIT_COMMIT="${AI_TOOLKIT_COMMIT:-}"        # REQUIRED (fail-closed below)
# ai-toolkit targets py3.10-3.12 and torch publishes no wheels for Fedora 43's
# system python (3.14), so PYTHON_BIN is *resolved* rather than assumed: an explicit
# PYTHON_BIN wins, else the first supported pythonX.Y on PATH, else a uv-managed
# interpreter (uv ships 3.12 on this box). Empty here; resolve_python() fills it.
PYTHON_BIN="${PYTHON_BIN:-}"
# Torch index for the 3080 Ti (Ampere sm_86, CUDA 12.x). Override if the box CUDA
# moves; ai-toolkit's requirements pull the rest.
TORCH_INDEX_URL="${TORCH_INDEX_URL:-https://download.pytorch.org/whl/cu124}"

log() { printf '[lora-bootstrap] %s\n' "$*" >&2; }

# ── --resolve: print the current origin/main SHA so the operator can pin it ───
# Handled BEFORE labjobs registration: --resolve is a sub-second read-only
# ls-remote, and a job card for it is noise the issuer then has to clear.
if [[ "${1:-}" == "--resolve" ]]; then
  log "resolving current HEAD of ${AI_TOOLKIT_REPO} ..."
  sha="$(git ls-remote "${AI_TOOLKIT_REPO}" HEAD | awk '{print $1}')"
  log "origin/HEAD = ${sha}"
  log "re-run as: AI_TOOLKIT_COMMIT=${sha} $0"
  exit 0
fi

# ── labjobs visibility (best-effort; silent no-op if the TUI is down) ─────────
if [[ -f "${HOME}/scripts/labjobs.sh" ]]; then
  # shellcheck source=/dev/null
  source "${HOME}/scripts/labjobs.sh"
  lj_submit --title "diffusion ai-toolkit bootstrap" --kind pipeline \
    --descr "Provisions the ai-toolkit LoRA training environment (venv + weights); long, network- and disk-heavy." || true
  if declare -f lj_install_default_traps >/dev/null; then lj_install_default_traps; fi
fi

# ── resolve a supported python (3.10-3.12) ───────────────────────────────────
# Fedora 43's /usr/bin/python3 is 3.14: ai-toolkit does not support it and torch
# publishes no cp314 wheels, so a bare `python3` fallback would fail deep inside
# pip with an unreadable resolver error. Prefer an explicit PYTHON_BIN, then a
# supported interpreter on PATH, then uv's managed pythons.
resolve_python() {
  if [[ -n "${PYTHON_BIN}" ]]; then
    command -v "${PYTHON_BIN}" >/dev/null || { log "ERROR: PYTHON_BIN=${PYTHON_BIN} not found"; exit 3; }
    printf '%s\n' "${PYTHON_BIN}"; return 0
  fi
  local cand
  for cand in python3.12 python3.11 python3.10; do
    if command -v "${cand}" >/dev/null; then printf '%s\n' "${cand}"; return 0; fi
  done
  # uv-managed interpreters. The glob expands lexicographically, so on this box
  # (uv has 3.11/3.12/3.13) it resolves to 3.11 — which is the interpreter this
  # env was validated on: ai-toolkit 741aeb9 trains SDXL on it. Any 3.10-3.12 is
  # supported; pin PYTHON_BIN to override.
  for cand in "${HOME}"/.local/share/uv/python/cpython-3.1[012]*-linux-x86_64-gnu/bin/python3.1[012]; do
    if [[ -x "${cand}" ]]; then printf '%s\n' "${cand}"; return 0; fi
  done
  log "ERROR: no supported python found (need 3.10-3.12; ai-toolkit does not"
  log "       support this box's system python 3.14, and torch has no cp314 wheels)."
  log "       Install one (e.g. 'uv python install 3.12') or set PYTHON_BIN."
  exit 3
}

# ── fail-closed on an unpinned commit ─────────────────────────────────────────
if [[ -z "${AI_TOOLKIT_COMMIT}" ]]; then
  log "ERROR: AI_TOOLKIT_COMMIT is unset. Pin the exact commit for reproducibility."
  log "       run '$0 --resolve' to read origin/HEAD, then re-run with it set."
  exit 2
fi

command -v git >/dev/null || { log "ERROR: git not found"; exit 3; }
PYTHON_BIN="$(resolve_python)"
log "python: ${PYTHON_BIN} ($("${PYTHON_BIN}" --version 2>&1))"

# ── clone (or reuse) + checkout the pinned commit ─────────────────────────────
mkdir -p "${TOOLS_DIR}"
if [[ ! -d "${AI_TOOLKIT_DIR}/.git" ]]; then
  log "cloning ai-toolkit into ${AI_TOOLKIT_DIR} ..."
  git clone --recurse-submodules "${AI_TOOLKIT_REPO}" "${AI_TOOLKIT_DIR}"
else
  log "ai-toolkit checkout exists; fetching ..."
  git -C "${AI_TOOLKIT_DIR}" fetch --all --tags --prune
fi
log "checking out pinned commit ${AI_TOOLKIT_COMMIT} ..."
git -C "${AI_TOOLKIT_DIR}" checkout --quiet "${AI_TOOLKIT_COMMIT}"
git -C "${AI_TOOLKIT_DIR}" submodule update --init --recursive
printf '%s\n' "${AI_TOOLKIT_COMMIT}" > "${AI_TOOLKIT_DIR}/.pinned-commit"
log "recorded pin → ${AI_TOOLKIT_DIR}/.pinned-commit"

# ── build ai-toolkit's OWN venv ───────────────────────────────────────────────
VENV="${AI_TOOLKIT_DIR}/.venv"
if [[ ! -x "${VENV}/bin/python" ]]; then
  log "creating venv ${VENV} ..."
  "${PYTHON_BIN}" -m venv "${VENV}"
fi
VPY="${VENV}/bin/python"
"${VPY}" -m pip install --upgrade pip wheel setuptools

# Torch first, from the CUDA wheel index (Ampere sm_86, no FP8 compute — bf16 path).
# torchaudio is NOT optional despite this being an image trainer: ai-toolkit's
# toolkit/config_modules.py imports it at module scope, so every run.py invocation
# dies with ModuleNotFoundError without it. It must come from the SAME CUDA index
# as torch/torchvision or pip pulls a CPU build that fights torch's pinned version.
log "installing torch (CUDA index ${TORCH_INDEX_URL}) ..."
"${VPY}" -m pip install --index-url "${TORCH_INDEX_URL}" torch torchvision torchaudio

# Then ai-toolkit's own requirements.
if [[ -f "${AI_TOOLKIT_DIR}/requirements.txt" ]]; then
  log "installing ai-toolkit requirements ..."
  "${VPY}" -m pip install -r "${AI_TOOLKIT_DIR}/requirements.txt"
else
  log "WARN: no requirements.txt at pinned commit; check ai-toolkit setup docs."
fi

# Container/uid readability guard: a later 'uv sync' or umask can drop o+r on the
# venv and silently break a subprocess run (memory: uv-sync venv-perms break).
chmod -R a+rX "${VENV}" 2>/dev/null || true

log "ai-toolkit ready:"
log "  dir:    ${AI_TOOLKIT_DIR}"
log "  commit: $(cat "${AI_TOOLKIT_DIR}/.pinned-commit")"
log "  python: ${VPY}"
log ""
log "Point lab.diffusion.training.lora_run at it via (defaults already match):"
log "  AI_TOOLKIT_DEFAULT_DIR    = ${AI_TOOLKIT_DIR}"
log "  AI_TOOLKIT_DEFAULT_PYTHON = ${VPY}"

# ── tranche-2 (optional): JoyCaption Beta One captioner ───────────────────────
# The default captioner (lab.diffusion.training.dataset_prep.LitellmVLMCaptioner)
# uses the local qwen2.5-vl-7b-local over the LiteLLM proxy and needs NOTHING here.
# JoyCaption Beta One (fpgaminer, ~8B CLIP+Llama-3.1) is the survey's default
# recommendation but a separate tranche-2 download. Uncomment to fetch it into the
# /home diffusion HF cache (NOT /data — weights live on /home per ADR-074 rule 6):
#
#   HF_HOME="${HF_HOME:-${HOME}/.cache/huggingface-diffusion}" \
#     "${VPY}" -m pip install huggingface_hub && \
#     "${VPY}" -c "from huggingface_hub import snapshot_download as d; \
#       d('fancyfeast/llama-joycaption-beta-one-hf-llava')"
#
log "done. (JoyCaption tranche-2 is optional — see the commented block at EOF.)"
