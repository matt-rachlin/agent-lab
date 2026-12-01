"""Sandboxed ComfyUI second backend (ADR-073 Invariant; plan §2.3, §Phase-4).

ComfyUI is the lab's OPTIONAL, never-trusted second backend. Its custom-node
surface is a documented in-the-wild RCE vector (ADR-073 §Consequences), so it runs
ONLY as a rootless-podman, egress-denied, per-job container that this client
drives over localhost HTTP. Agents submit **parameterized API-format workflow
JSON** — never raw graphs, never node installs.

This module implements the :class:`~lab.diffusion.backends.base.Backend` protocol
(submit / poll / fetch) against that container, with a full per-job lifecycle:
**spin up → POST /prompt → poll /history → fetch outputs via /view → persist →
tear down → release the GPU lease** (ADR-076 rule 1 + rule 4). The heavy work runs
inside ``submit`` (this process *is* the per-job driver, like
``DiffusersLocalBackend``); ``poll``/``fetch`` replay the stored terminal result.

Torch-less: no torch/diffusers import anywhere here — the GPU work happens inside
the ComfyUI container, not in this process. The workflow templating
(:func:`render_sdxl_workflow`) and the podman-argv builder
(:func:`build_comfy_podman_cmd`) are pure and unit-testable; the container
lifecycle is injected (:class:`ComfyContainer`) so the client is testable against a
fake local server with no podman and no GPU.
"""

from __future__ import annotations

import json
import logging
import os
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol, runtime_checkable

from lab.diffusion.artifacts import ArtifactStore
from lab.diffusion.backends.base import JobHandle
from lab.diffusion.registry import Registry, load_registry
from lab.diffusion.request import GenerationRequest, GenerationResult, JobState

__all__ = [
    "BACKEND_NAME",
    "ComfyContainer",
    "ComfyUIBackend",
    "PodmanComfyContainer",
    "build_comfy_podman_cmd",
    "render_sdxl_workflow",
]

_log = logging.getLogger("lab.diffusion.backends.comfyui_api")

BACKEND_NAME = "comfyui"

#: The one vetted workflow (plain SDXL t2i, all-core nodes). Data file next to
#: this module; agents submit only parameterized renders of it.
_WORKFLOW_DIR = Path(__file__).parent / "comfy_workflows"
SDXL_T2I_TEMPLATE = _WORKFLOW_DIR / "sdxl_t2i.json"

#: Hardened image + internal network (ADR-052 pattern: services_default does NOT
#: enforce egress-deny — a REAL --internal network does). Built by
#: containers/comfyui/build.sh.
DEFAULT_IMAGE = "localhost/lab-comfyui:pinned"
DEFAULT_INTERNAL_NETWORK = "lab-comfyui-internal"
DEFAULT_PORT = 8188
#: Container path the read-only diffusion model store is mounted at. ComfyUI keeps
#: its WRITABLE base dir container-local (/opt/comfyui); model *weights* come from
#: this ro mount via the baked extra_model_paths.yaml (never --base-directory,
#: which would demand writable custom_nodes/output/temp/user inside the ro store).
CONTAINER_MODELS_BASE = "/models"
#: The container runs as uid/gid 10001 (image USER comfy). Under rootless podman's
#: default userns that maps to a high subuid and cannot read the mode-0750 HF cache;
#: keep-id remaps the invoking user onto 10001 so the ro mount reads as owner —
#: without chmod'ing the host cache (ADR-073 model-store-read-only stays intact).
CONTAINER_USERNS = "keep-id:uid=10001,gid=10001"
#: Diffusers symlink-farm subdir under the model store. The HF cache stores SDXL as
#: a multi-folder diffusers snapshot (no single-file checkpoint), so ComfyUI's core
#: DiffusersLoader reads it through this farm (extra_model_paths.yaml -> diffusers).
DIFFUSERS_FARM_SUBDIR = "comfyui-diffusers"
#: Vetted diffusers-format models exposed to DiffusersLoader: farm name (the
#: DiffusersLoader ``model_path`` value) -> HF cache repo dir. Adding an entry is a
#: deliberate, reviewed change (mirrors the empty custom-node set).
_VETTED_DIFFUSERS_MODELS: dict[str, str] = {
    "sdxl-base": "models--stabilityai--stable-diffusion-xl-base-1.0",
}


def _ensure_diffusers_farm(models_dir: str | Path) -> None:
    """Build the ``comfyui-diffusers`` symlink farm inside the model store.

    Idempotent. For each vetted model, links ``<store>/comfyui-diffusers/<name>``
    to the newest diffusers snapshot of its HF repo using a **relative** target so
    it resolves inside the read-only ``/models`` mount the container sees. Missing
    repos are skipped (warn) rather than fatal.
    """
    models_root = Path(models_dir)
    farm = models_root / DIFFUSERS_FARM_SUBDIR
    for name, repo_dir in _VETTED_DIFFUSERS_MODELS.items():
        snaps = models_root / "hub" / repo_dir / "snapshots"
        if not snaps.is_dir():
            _log.warning("diffusers farm: %s absent; skipping %s", snaps, name)
            continue
        snapshot = next(
            (p for p in sorted(snaps.iterdir()) if (p / "model_index.json").exists()),
            None,
        )
        if snapshot is None:
            _log.warning("diffusers farm: no diffusers snapshot under %s; skipping %s", snaps, name)
            continue
        farm.mkdir(parents=True, exist_ok=True)
        link = farm / name
        target = Path("..") / "hub" / repo_dir / "snapshots" / snapshot.name
        if link.is_symlink() and os.readlink(link) == str(target):
            continue
        if link.is_symlink() or link.exists():
            link.unlink()
        link.symlink_to(target)
        _log.info("diffusers farm: %s -> %s", link, target)


# --------------------------------------------------------------------------- #
# Workflow templating (pure, torch-less, unit-testable)
# --------------------------------------------------------------------------- #
def render_sdxl_workflow(
    request: GenerationRequest,
    *,
    ckpt_name: str,
    seed: int,
    template_path: Path = SDXL_T2I_TEMPLATE,
) -> dict[str, Any]:
    """Render the vetted SDXL t2i workflow with a request's parameters.

    Patches only known node fields (checkpoint, prompt/negative text, size,
    sampler seed/steps/cfg) — never adds nodes, never touches wiring. Returns the
    API-format graph dict ready for ``POST /prompt``. Drops the ``_comment`` key.

    Node ``"4"`` is a core ``DiffusersLoader``: the diffusion HF cache stores SDXL
    as a multi-folder *diffusers* snapshot (no single-file checkpoint), so
    ``ckpt_name`` here is a **diffusers folder name** under ComfyUI's ``diffusers``
    search path (the ``/models/comfyui-diffusers`` symlink farm), not a
    ``.safetensors`` file for ``CheckpointLoaderSimple``.
    """
    graph: dict[str, Any] = json.loads(template_path.read_text(encoding="utf-8"))
    graph.pop("_comment", None)

    graph["4"]["inputs"]["model_path"] = ckpt_name
    graph["6"]["inputs"]["text"] = request.prompt
    graph["7"]["inputs"]["text"] = request.negative_prompt or ""
    graph["5"]["inputs"]["width"] = request.width or 1024
    graph["5"]["inputs"]["height"] = request.height or 1024
    ksampler = graph["3"]["inputs"]
    ksampler["seed"] = int(seed)
    if request.steps:
        ksampler["steps"] = int(request.steps)
    return graph


# --------------------------------------------------------------------------- #
# Container lifecycle (injected — real podman in prod, fake in tests)
# --------------------------------------------------------------------------- #
@runtime_checkable
class ComfyContainer(Protocol):
    """A per-job ComfyUI container the backend spins up, drives, and tears down."""

    @property
    def base_url(self) -> str:
        """``http://127.0.0.1:<port>`` the client talks to (localhost only)."""
        ...

    def start(self) -> None:
        """Launch the container (rootless podman, GPU, internal net)."""
        ...

    def stop(self) -> None:
        """Stop + remove the container (per-job teardown). Idempotent."""
        ...


def build_comfy_podman_cmd(
    *,
    name: str,
    image: str = DEFAULT_IMAGE,
    port: int = DEFAULT_PORT,
    internal_network: str = DEFAULT_INTERNAL_NETWORK,
    models_dir: str,
    gpu_device: str = "nvidia.com/gpu=0",
) -> list[str]:
    """Build the ``podman run`` argv for a hardened, per-job ComfyUI container.

    Encodes the ADR-073 Invariant + ADR-076 note as argv (unit-tested):

    * **rootless podman**, `--rm` (per-job, no persistence);
    * **CDI GPU in the run** (`--device nvidia.com/gpu=0`) — the ComfyUI
      container DOES get the GPU (it is the generation engine), runtime **runc**
      not gVisor (gVisor GPU passthrough is unsolved here, ADR-076 Neutral/TBD);
    * **real `--internal` network** — netavark gives it no route off-box, so a
      compromised custom node cannot phone home (services_default does NOT
      enforce this, ADR-052);
    * **model store mounted read-only** at ``/models`` (shared diffusion HF
      cache); ComfyUI reads weights via the baked ``extra_model_paths.yaml`` and
      keeps its writable base dir container-local (NO ``--base-directory /models``,
      which would demand writable custom_nodes/output/temp/user inside the ro store);
    * **keep-id userns** so the container's uid 10001 reads the mode-0750 host
      cache as owner — no host chmod (model store stays read-only);
    * **localhost-only port publish** (`127.0.0.1:<port>`), never a public IP;
    * **no ComfyUI-Manager** and no node installs (the pinned image ships none;
      `--disable-auto-launch` + no extra args keep it that way).
    """
    return [
        "podman",
        "run",
        "--rm",
        "--name",
        name,
        # runc (NOT runsc/gVisor) so the CDI GPU device works — ADR-076 Neutral/TBD.
        "--runtime",
        "runc",
        # keep-id: uid 10001 reads the mode-0750 ro cache as owner (no host chmod).
        "--userns",
        CONTAINER_USERNS,
        "--device",
        gpu_device,
        # Egress-denied: a REAL internal network, not services_default (ADR-052).
        "--network",
        internal_network,
        # Model store read-only (weights shared with the diffusers cache; surfaced
        # to DiffusersLoader via the baked extra_model_paths.yaml + symlink farm).
        "--mount",
        f"type=bind,source={models_dir},target={CONTAINER_MODELS_BASE},ro=true,relabel=shared",
        # Localhost-only publish — no inbound exposure off the box.
        "--publish",
        f"127.0.0.1:{port}:{port}",
        "--security-opt",
        "no-new-privileges",
        # SELinux is enforcing on this box; the CDI-injected /dev/nvidia* nodes are
        # otherwise denied (NVML "Insufficient Permissions"). label=disable is the
        # lab-standard GPU-container setting (every conf/agents/*.yaml GPU spec sets
        # it) — required for the CDI GPU invariant to actually function.
        "--security-opt",
        "label=disable",
        image,
        "python",
        "main.py",
        # Listen on 0.0.0.0 INSIDE the container: rootless podman/pasta forwards the
        # published port to the container's non-loopback interface, so a 127.0.0.1
        # in-container listen refuses the forwarded connection (reset). Off-box
        # exposure is still denied — the HOST publish is 127.0.0.1-only and the
        # network is --internal.
        "--listen",
        "0.0.0.0",  # noqa: S104 - in-container only; host publish is 127.0.0.1 + --internal net
        "--port",
        str(port),
        "--disable-auto-launch",
    ]


@dataclass(slots=True)
class PodmanComfyContainer:
    """Real per-job ComfyUI container via rootless podman.

    Never imported at gate time for I/O — ``start``/``stop`` shell out to podman
    only when a real ComfyUI job runs. The default image + network are built by
    ``containers/comfyui/{build,run}.sh``.
    """

    models_dir: str
    name: str = field(default_factory=lambda: f"lab-comfy-{uuid.uuid4().hex[:8]}")
    image: str = DEFAULT_IMAGE
    port: int = DEFAULT_PORT
    internal_network: str = DEFAULT_INTERNAL_NETWORK

    @property
    def base_url(self) -> str:
        return f"http://127.0.0.1:{self.port}"

    def start(self) -> None:
        import subprocess

        # Surface the diffusers-format weights to DiffusersLoader before launch
        # (idempotent symlink farm inside the ro-mounted model store).
        _ensure_diffusers_farm(self.models_dir)
        cmd = build_comfy_podman_cmd(
            name=self.name,
            image=self.image,
            port=self.port,
            internal_network=self.internal_network,
            models_dir=self.models_dir,
        )
        _log.info("starting ComfyUI container %s", self.name)
        # Detached: the container serves HTTP; the backend polls it.
        subprocess.Popen([*cmd[:2], "-d", *cmd[2:]])

    def stop(self) -> None:
        import subprocess

        for verb in ("stop", "rm"):
            subprocess.run(
                ["podman", verb, "-f", self.name]
                if verb == "rm"
                else ["podman", "stop", self.name],
                capture_output=True,
                check=False,
            )


# --------------------------------------------------------------------------- #
# The backend
# --------------------------------------------------------------------------- #
@dataclass(slots=True)
class _JobEntry:
    handle: JobHandle
    result: GenerationResult | None = None


class ComfyUIBackend:
    """ComfyUI backend — per-job sandboxed container, driven over localhost HTTP."""

    def __init__(
        self,
        *,
        registry: Registry | None = None,
        store: ArtifactStore | None = None,
        container_factory: Any | None = None,
        models_dir: str | None = None,
        gpu_wait_sec: float = 600.0,
        poll_interval_sec: float = 1.0,
        run_ref: str | None = None,
    ) -> None:
        self._registry = registry or load_registry()
        self._store = store or ArtifactStore()
        # container_factory() -> ComfyContainer. Default: a real podman container
        # rooted at the diffusion model cache. Injected in tests.
        self._container_factory = container_factory or (
            lambda: PodmanComfyContainer(models_dir=models_dir or _default_models_dir())
        )
        self._gpu_wait_sec = gpu_wait_sec
        self._poll_interval_sec = poll_interval_sec
        self._run_ref = run_ref
        self._jobs: dict[str, _JobEntry] = {}

    @property
    def name(self) -> str:
        return BACKEND_NAME

    # ── Backend protocol ─────────────────────────────────────────────────────
    def submit(self, request: GenerationRequest) -> JobHandle:
        """Run the full per-job container lifecycle inline; stash the result."""
        job_id = uuid.uuid4().hex
        handle = JobHandle(job_id=job_id, backend=BACKEND_NAME, status=JobState.QUEUED)
        self._jobs[job_id] = _JobEntry(handle=handle)
        try:
            result = self._run_job(request, job_id)
        except Exception as exc:
            _log.exception("comfyui job %s failed", job_id)
            result = GenerationResult(
                job_id=job_id,
                status=JobState.FAILED,
                backend=BACKEND_NAME,
                error=f"{type(exc).__name__}: {exc}",
            )
        handle.status = result.status
        self._jobs[job_id].result = result
        return handle

    def poll(self, handle: JobHandle) -> JobHandle:
        entry = self._jobs.get(handle.job_id)
        return entry.handle if entry is not None else handle

    def fetch(self, handle: JobHandle) -> GenerationResult:
        entry = self._jobs.get(handle.job_id)
        if entry is None or entry.result is None:
            raise RuntimeError(f"job {handle.job_id!r} is not terminal / unknown to this backend")
        return entry.result

    # ── the per-job lifecycle ────────────────────────────────────────────────
    def _run_job(self, request: GenerationRequest, job_id: str) -> GenerationResult:
        ckpt = self._resolve_ckpt(request)
        seed = request.seeds[0] if request.seeds else uuid.uuid4().int % (2**31)
        workflow = render_sdxl_workflow(request, ckpt_name=ckpt, seed=seed)

        container = self._container_factory()
        t0 = time.monotonic()
        # Lease-and-wait around the GPU-holding container (ADR-076 rule 1). Import
        # lazily so the module stays importable without the gpu primitives present.
        lease_cm, wait_free = _gpu_guards()
        with lease_cm(owner=f"diffusion:comfyui:{ckpt}", wait_sec=self._gpu_wait_sec):
            if not wait_free(timeout_sec=self._gpu_wait_sec):
                raise RuntimeError("GPU did not free within timeout; diffusion yields (ADR-076)")
            try:
                container.start()
                self._wait_health(container.base_url)
                prompt_id = self._post_prompt(container.base_url, workflow)
                self._wait_history(container.base_url, prompt_id)
                shas = self._collect_outputs(container.base_url, prompt_id)
            finally:
                # Per-job teardown — the container never outlives its job.
                container.stop()
        held_ms = int((time.monotonic() - t0) * 1000)
        return GenerationResult(
            job_id=job_id,
            status=JobState.SUCCEEDED,
            model_id=ckpt,
            backend=BACKEND_NAME,
            seeds=[seed],
            artifact_shas=shas,
            gpu_lease_held_ms=held_ms,
        )

    def _resolve_ckpt(self, request: GenerationRequest) -> str:
        """The ComfyUI DiffusersLoader ``model_path`` for the request's model.

        This is a **diffusers folder name** under the ``comfyui-diffusers`` symlink
        farm (the HF cache has no single-file checkpoint) — the registry entry's
        ``comfy_ckpt`` if present, else its id. The farm subdir of that name must
        exist under ``/models/comfyui-diffusers`` (built by ``_ensure_diffusers_farm``).
        """
        if request.model_id is not None:
            entry = self._registry.get(request.model_id)
            return str(getattr(entry, "comfy_ckpt", None) or entry.id)
        return "sdxl-base"

    # ── HTTP helpers (localhost only) ────────────────────────────────────────
    def _wait_health(self, base_url: str, timeout_sec: float = 300.0) -> None:
        deadline = time.monotonic() + timeout_sec
        while time.monotonic() < deadline:
            try:
                _http_get(f"{base_url}/system_stats")
                return
            except (urllib.error.URLError, OSError):
                time.sleep(self._poll_interval_sec)
        raise RuntimeError(f"ComfyUI at {base_url} did not become healthy in {timeout_sec}s")

    def _post_prompt(self, base_url: str, workflow: dict[str, Any]) -> str:
        body = json.dumps({"prompt": workflow, "client_id": uuid.uuid4().hex}).encode("utf-8")
        raw = _http_post(f"{base_url}/prompt", body)
        data = json.loads(raw)
        prompt_id = data.get("prompt_id")
        if not prompt_id:
            raise RuntimeError(f"ComfyUI /prompt returned no prompt_id: {data!r}")
        return str(prompt_id)

    def _wait_history(self, base_url: str, prompt_id: str, timeout_sec: float = 600.0) -> None:
        deadline = time.monotonic() + timeout_sec
        while time.monotonic() < deadline:
            raw = _http_get(f"{base_url}/history/{urllib.parse.quote(prompt_id)}")
            hist = json.loads(raw)
            if prompt_id in hist:  # ComfyUI writes the entry only once finished
                return
            time.sleep(self._poll_interval_sec)
        raise RuntimeError(f"ComfyUI job {prompt_id} did not finish in {timeout_sec}s")

    def _collect_outputs(self, base_url: str, prompt_id: str) -> list[str]:
        raw = _http_get(f"{base_url}/history/{urllib.parse.quote(prompt_id)}")
        hist = json.loads(raw)
        entry = hist.get(prompt_id, {})
        outputs = entry.get("outputs", {})
        shas: list[str] = []
        for node_out in outputs.values():
            for img in node_out.get("images", []) or []:
                params = urllib.parse.urlencode(
                    {
                        "filename": img.get("filename", ""),
                        "subfolder": img.get("subfolder", ""),
                        "type": img.get("type", "output"),
                    }
                )
                data = _http_get_bytes(f"{base_url}/view?{params}")
                rec = self._store.store_bytes(data, "image", ".png", run_ref=self._run_ref)
                try:  # gen_artifacts row is best-effort (DB optional)
                    self._store.insert_row(rec)
                except Exception:
                    _log.debug("gen_artifacts insert skipped (DB unavailable)", exc_info=True)
                shas.append(rec.sha256)
        return shas


def _default_models_dir() -> str:
    from lab.core.settings import get_settings

    return str(get_settings().diffusion_hf_cache.expanduser())


def _gpu_guards() -> tuple[Any, Any]:
    """Return ``(gpu_lease, wait_for_gpu_free)`` lazily (kept out of module scope)."""
    from lab.core.gpu_lease import gpu_lease
    from lab.platform.gpu_probe import wait_for_gpu_free

    return gpu_lease, wait_for_gpu_free


def _http_get(url: str, timeout: float = 30.0) -> bytes:
    with urllib.request.urlopen(url, timeout=timeout) as resp:  # noqa: S310 - localhost only
        return bytes(resp.read())


def _http_get_bytes(url: str, timeout: float = 60.0) -> bytes:
    return _http_get(url, timeout=timeout)


def _http_post(url: str, body: bytes, timeout: float = 30.0) -> bytes:
    req = urllib.request.Request(  # noqa: S310 - localhost only
        url, data=body, headers={"Content-Type": "application/json"}, method="POST"
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310 - localhost only
        return bytes(resp.read())
