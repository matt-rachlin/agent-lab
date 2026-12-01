#!/usr/bin/env bash
# Run the sandboxed ComfyUI container for ONE job (ADR-073 Invariant + ADR-076).
#
# This is the reference the Python client (lab.diffusion.backends.comfyui_api,
# build_comfy_podman_cmd) mirrors; it also stands alone for a manual smoke. It
# encodes the non-negotiable containment:
#
#   * rootless podman, --rm (per-job, no persistence);
#   * CDI GPU in the run (--device nvidia.com/gpu=0), runtime runc NOT gVisor
#     (gVisor GPU passthrough is unsolved here — ADR-076 Neutral/TBD). The ComfyUI
#     container DOES get the GPU; it is the generation engine (unlike the body
#     container, which gets the tool surface, not the GPU);
#   * a REAL --internal egress-denied network (services_default does NOT enforce
#     egress-deny — ADR-052); created here if absent;
#   * model store mounted READ-ONLY from the diffusion HF cache (--base-directory);
#   * localhost-only port publish (127.0.0.1 on the HOST) — never a public IP. The
#     server LISTENS on 0.0.0.0 inside the container (rootless pasta forwards the
#     published port to the container's non-loopback interface; a 127.0.0.1 listen
#     would refuse it). Off-box exposure is still denied: host bind is 127.0.0.1
#     and the network is --internal.
set -euo pipefail

IMAGE="${IMAGE:-localhost/lab-comfyui:pinned}"
NAME="${NAME:-lab-comfyui-$(date +%s)}"
PORT="${PORT:-8188}"
NETWORK="${NETWORK:-lab-comfyui-internal}"
GPU_DEVICE="${GPU_DEVICE:-nvidia.com/gpu=0}"
# Read-only model store — the diffusion HF cache on /home (never /data RAID0).
MODELS_DIR="${MODELS_DIR:-$HOME/.cache/huggingface-diffusion}"

# The container runs as uid/gid 10001 (image USER comfy). Under rootless podman's
# default userns that maps to a high subuid, so the HF cache (owned by the invoking
# user, mode 0750) is UNREADABLE inside the container -> the listdir/model reads
# EACCES. keep-id remaps the invoking user onto 10001 so the ro-mounted cache reads
# as owner, WITHOUT chmod'ing the host cache.
USERNS="${USERNS:-keep-id:uid=10001,gid=10001}"

# Create the internal (egress-denied) network if it does not exist. `--internal`
# is what actually denies egress — a plain user network would NOT.
if ! podman network exists "${NETWORK}"; then
    echo ">> creating internal egress-denied network ${NETWORK}" >&2
    podman network create --internal "${NETWORK}"
fi

# The HF cache stores SDXL as a multi-folder *diffusers* snapshot (unet/ vae/
# text_encoder*/), not a single-file checkpoint — so ComfyUI's CheckpointLoaderSimple
# cannot load it. Surface it to the core DiffusersLoader via a symlink farm under the
# mount: /models/comfyui-diffusers/<name> -> ../hub/<repo>/snapshots/<snap> (RELATIVE
# so it resolves inside the ro /models mount). extra_model_paths.yaml (baked into the
# image) points the `diffusers` search path at /models/comfyui-diffusers.
build_diffusers_farm() {
    local repo_dir="$1" name="$2"
    local snaps="${MODELS_DIR}/hub/${repo_dir}/snapshots"
    [ -d "${snaps}" ] || { echo ">> WARN: ${snaps} absent; skipping farm ${name}" >&2; return; }
    local snap
    snap="$(for d in "${snaps}"/*/; do [ -e "${d}/model_index.json" ] && basename "${d}" && break; done)"
    [ -n "${snap}" ] || { echo ">> WARN: no diffusers snapshot in ${snaps}; skipping ${name}" >&2; return; }
    mkdir -p "${MODELS_DIR}/comfyui-diffusers"
    ln -sfnT "../hub/${repo_dir}/snapshots/${snap}" "${MODELS_DIR}/comfyui-diffusers/${name}"
    echo ">> diffusers farm: comfyui-diffusers/${name} -> hub/${repo_dir}/snapshots/${snap}" >&2
}
build_diffusers_farm "models--stabilityai--stable-diffusion-xl-base-1.0" "sdxl-base"

echo ">> starting sandboxed ComfyUI ${NAME} (GPU ${GPU_DEVICE}, internal net, localhost:${PORT})" >&2
exec podman run --rm \
    --name "${NAME}" \
    --runtime runc \
    --userns "${USERNS}" \
    --device "${GPU_DEVICE}" \
    --network "${NETWORK}" \
    --mount "type=bind,source=${MODELS_DIR},target=/models,ro=true,relabel=shared" \
    --publish "127.0.0.1:${PORT}:${PORT}" \
    --security-opt no-new-privileges \
    --security-opt label=disable \
    "${IMAGE}" \
    python main.py --listen 0.0.0.0 --port "${PORT}" --disable-auto-launch
