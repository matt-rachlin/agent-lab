"""Image-to-3D recipe — TRELLIS (primary) + TripoSR (gated preview) (plan §1.4, §4 Phase 5).

TRELLIS-image-large is the strongest local 3D pick (MIT, multi-format SLAT
decode to mesh/Gaussian-splat/radiance-field, fp16 ~8 GB — survey note
``3d-motion-other.md`` §a). Its runtime is **Microsoft's ``trellis`` package**,
not ``diffusers`` — a GitHub repo with a CUDA-arch-pinned native chain (spconv,
nvdiffrast, a Gaussian rasterizer, utils3d).

**That runtime lives in a container, never in this venv** (``containers/trellis``).
The reason is forced, not stylistic: ``trellis/modules/sparse/attention/full_attn.py``
raises at import unless the attention backend is xformers or flash-attn; xformers
pins torch exactly; TRELLIS's tested combo is torch 2.4.0+cu121. Installing it
into ``.venv-diffusion`` would drag its torch 2.9.1+cu128 backwards and break the
four other lanes sharing it. So :func:`_default_trellis_adapter` shells out to a
pinned image (process-per-job, like ``media_worker``; per-job container lifecycle,
like ``backends.comfyui_api``) and :func:`trellis_available` asks *podman* whether
that image exists, not ``importlib``. A missing image degrades to a clean,
actionable build message instead of an ``ImportError`` traceback.

TripoSR is the sub-second "fast preview" tier (survey note §a, Family 1). Its
registry entry (``models/triposr.yaml``) is **structurally non-loadable**: the
official ``stabilityai/TripoSR`` repo ships only a pickle ``model.ckpt`` and
``ModelEntry.format in PICKLE_FORMATS`` refuses it under ADR-074 rule 2. This
pipeline gates on :meth:`~lab.diffusion.registry.ModelEntry.loadable_reason`
and fails with the *registry's own reason* rather than attempting the load —
the TripoSR adapter (:func:`_default_triposr_adapter`) exists at the same
injected-callable signature as TRELLIS's so that when a verified lab
safetensors conversion lands (flipping the registry entry's ``format`` +
``scanned``/``provenance_reviewed``), dispatch starts reaching it with **no
change to this module** — a one-line registry-data swap, not a code swap.

Artifacts land with ``modality="3d"`` (matching the registry's ``modality: 3d``
field on both model entries — a deliberate label distinct from the
:class:`~lab.diffusion.request.Modality.MESH` request-typing enum, which
covers the request-shape concern, not the store bucket), a lineage edge back
to the source image artifact when it resolves to one, and the Phase-1
provenance sidecar path (:func:`lab.diffusion.provenance.sign_asset`, which
signs any file type — the in-file C2PA embedders bail out on non-image bytes
and the invisible-watermark step degrades the same way, so a GLB/PLY still
gets a signed sidecar credential).

Heavy imports (PIL for the source image, torch/trellis/tsr inside the
adapters) live inside functions; this module imports clean in the torch-less
gate venv.
"""

from __future__ import annotations

import logging
import re
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

from lab.diffusion.artifacts import ArtifactStore, content_address
from lab.diffusion.pipelines._common import prompt_hash
from lab.diffusion.registry import Registry, RegistryError, load_registry
from lab.diffusion.request import GenerationResult, JobState

__all__ = [
    "MeshAdapterFn",
    "MeshOutput",
    "image_to_mesh",
    "trellis_available",
    "triposr_safetensors_available",
]

_log = logging.getLogger("lab.diffusion.pipelines.mesh")

#: Output formats this recipe knows how to request from an adapter.
_VALID_OUTPUTS: tuple[str, ...] = ("glb", "gaussian")

#: File extension stored for each requested output kind.
_OUTPUT_EXT: dict[str, str] = {"glb": ".glb", "gaussian": ".ply"}

_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")

#: Store bucket / lineage-edge label. Chosen to match the registry's own
#: ``modality: 3d`` field on ``trellis-image-large.yaml`` / ``triposr.yaml``.
_STORE_MODALITY = "3d"
_LINEAGE_EDGE_KIND = "image_to_mesh"


# ---------------------------------------------------------------------------
# The injected-callable adapter boundary (mirrors refine.py's ``GenerateFn``).
# ---------------------------------------------------------------------------
@dataclass(frozen=True, slots=True)
class MeshOutput:
    """What one mesh-generation adapter call returns.

    Attributes:
        data: the raw file bytes (a GLB mesh or a PLY Gaussian splat).
        format: ``"glb"`` | ``"ply"`` — what ``data`` actually is.
        method: which backend ran (``"trellis"`` | ``"triposr"`` | a test double's
            own label), carried onto ``GenerationResult.backend``.
    """

    data: bytes
    format: str
    method: str


#: ``(image, output, seed) -> MeshOutput``. Every real backend (TRELLIS today,
#: TripoSR once its registry entry is loadable, a future family) adapts to this
#: one shape; ``image_to_mesh`` never imports a concrete adapter module itself
#: outside of :func:`_default_adapter_for` — a caller (or a test) can always
#: inject its own.
MeshAdapterFn = Callable[[Any, str, "int | None"], MeshOutput]


# ---------------------------------------------------------------------------
# TRELLIS adapter — Microsoft's ``trellis`` package, not diffusers.
# ---------------------------------------------------------------------------
#: The pinned container image carrying the TRELLIS runtime (``containers/trellis``).
TRELLIS_IMAGE = "localhost/lab-trellis:pinned"

#: HF repo whose cached snapshot the container loads. Mirrors the registry entry's
#: ``path`` on ``trellis-image-large.yaml``.
_TRELLIS_REPO_ID = "microsoft/TRELLIS-image-large"
# TripoSR is loaded by the third-party tsr library, whose from_pretrained takes
# no revision= kwarg — so we pin by fetching this exact commit and loading it by
# local path (same exact-bytes discipline as _resolve_snapshot_dir). Stable since
# Aug 2024, but pinned so an upstream re-upload can never silently change results.
_TRIPOSR_REPO_ID = "stabilityai/TripoSR"
_TRIPOSR_REVISION = "5b521936b01fbe1890f6f9baed0254ab6351c04a"

#: Container-side mount points. The HF cache is read-only; only the output dir is
#: writable, and it is a per-job host temp dir.
_TRELLIS_MODELS_TARGET = "/models"
_TRELLIS_IN_TARGET = "/job/in.png"
_TRELLIS_OUT_DIR_TARGET = "/job/out"

#: The image's USER is uid/gid 10001. Under rootless podman's default userns that
#: maps to a high subuid and the mode-0750 host HF cache is UNREADABLE inside the
#: container (EACCES on the weight reads). keep-id remaps the invoking user onto
#: 10001 so the ro-mounted cache reads as OWNER — no host chmod. Same lesson as
#: containers/comfyui/run.sh.
_TRELLIS_USERNS = "keep-id:uid=10001,gid=10001"

#: Container-side memory cap — the equivalent of the systemd-run cap the lab puts
#: on host model loads. Uncapped model loads have OOM-killed this box.
_TRELLIS_MEMORY = "40g"

#: Wall-clock ceiling for one container job (model load + two 25-step flow passes + the
#: GLB bake). Generous: a cold run also pays the nvdiffrast plugin compile.
_TRELLIS_TIMEOUT_SEC = 1800.0


def trellis_available() -> bool:
    """True iff the pinned TRELLIS **container image** is built on this box.

    Availability is deliberately NOT ``importlib.util.find_spec("trellis")``.
    TRELLIS's runtime cannot live in ``.venv-diffusion``: its sparse-attention
    module hard-requires xformers, xformers pins torch exactly, and TRELLIS's
    tested combo is torch 2.4.0+cu121 — installing it here would drag the shared
    venv's torch 2.9.1+cu128 backwards and break the four other diffusion lanes
    that depend on it. The runtime therefore lives *only* inside
    ``containers/trellis``, and "available" means that image exists.
    """
    import subprocess

    try:
        proc = subprocess.run(
            ["podman", "image", "exists", TRELLIS_IMAGE],
            capture_output=True,
            timeout=30,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return False
    return proc.returncode == 0


_TRELLIS_INSTALL_MSG = (
    f"TRELLIS runtime not available: the container image {TRELLIS_IMAGE!r} is not "
    "built on this box. microsoft/TRELLIS is not a PyPI package and is deliberately "
    "NOT installed into .venv-diffusion (its sparse attention hard-requires xformers, "
    "which pins torch to 2.4.0+cu121 and would break the shared venv's torch 2.9.1 "
    "for every other lane). Build the dedicated image instead: "
    "`containers/trellis/build.sh` (long — nvcc compiles nvdiffrast + a Gaussian "
    "rasterizer), then re-run image_to_mesh(model_id='trellis-image-large')."
)


def _resolve_snapshot_dir(models_dir: str | Path, repo_id: str) -> str:
    """Map an HF repo id to the **container-side** path of its cached snapshot.

    TRELLIS is loaded by PATH, not by repo id, and that is deliberate. Its
    ``Pipeline.from_pretrained`` branches on
    ``os.path.exists(f"{path}/pipeline.json")``: given a local snapshot dir it
    reads everything straight off disk, and given a repo id it calls
    ``hf_hub_download(path, "pipeline.json")``. The repo-id route CANNOT work
    here — the box's diffusion cache for this model has ``blobs/`` and
    ``snapshots/`` but **no ``refs/`` directory**, so with ``HF_HUB_OFFLINE=1``
    huggingface_hub has no way to resolve revision ``main`` to a commit sha and
    raises ``LocalEntryNotFoundError`` (and with ``--network none`` it cannot
    fall back to the Hub). Resolving the snapshot ourselves sidesteps refs/
    entirely and pins the run to exact bytes.

    Picks the snapshot that actually contains ``pipeline.json`` — the same
    "find the usable snapshot" shape ``containers/comfyui/run.sh`` uses for its
    diffusers farm.

    Raises:
        FileNotFoundError: no cached snapshot carries a ``pipeline.json``.
    """
    repo_dir = "models--" + repo_id.replace("/", "--")
    snapshots = Path(models_dir) / "hub" / repo_dir / "snapshots"
    if snapshots.is_dir():
        for snap in sorted(snapshots.iterdir()):
            if (snap / "pipeline.json").exists():
                return f"{_TRELLIS_MODELS_TARGET}/hub/{repo_dir}/snapshots/{snap.name}"
    raise FileNotFoundError(
        f"no cached TRELLIS snapshot with a pipeline.json under {snapshots} — "
        f"the {repo_id!r} weights are not in the diffusion HF cache "
        "(the container runs with --network none and cannot fetch them)"
    )


def _build_trellis_podman_cmd(
    *,
    name: str,
    in_path: str,
    out_dir: str,
    out_name: str,
    output: str,
    seed: int | None,
    models_dir: str,
    model_dir: str,
    image: str = TRELLIS_IMAGE,
    gpu_device: str = "nvidia.com/gpu=0",
    memory: str = _TRELLIS_MEMORY,
) -> list[str]:
    """Build the ``podman run`` argv for one TRELLIS job (unit-tested).

    Mirrors :func:`lab.diffusion.backends.comfyui_api.build_comfy_podman_cmd`'s
    per-job container shape and ``containers/trellis/run.sh``:

    * **rootless podman**, ``--rm`` — per-job, nothing persists;
    * **CDI GPU** (``--device nvidia.com/gpu=0``) with runtime **runc**, not
      gVisor (gVisor GPU passthrough is unsolved on this box — ADR-076
      Neutral/TBD). Like ComfyUI's, this container IS the generation engine, so
      it gets the device;
    * **``--network none``** — strictly stronger than ComfyUI's ``--internal``
      network, and affordable only because the image pre-bakes DINOv2 (fetched by
      ``torch.hub`` from GitHub) and rembg's u2net. This is a batch job with no
      server and no port: it needs no network at all;
    * **HF cache read-only** at ``/models`` + **keep-id userns** so its 0750 host
      perms read as owner without a host chmod;
    * **``--memory``** cap — the container-side equivalent of the lab's
      systemd-run cap on host model loads;
    * ``label=disable`` — SELinux is enforcing here and the CDI-injected
      ``/dev/nvidia*`` nodes are otherwise denied (NVML "Insufficient
      Permissions"); the lab-standard setting for every GPU container.

    The **host** holds the ADR-076 ``gpu_lease`` around this argv's whole
    lifetime (see :func:`image_to_mesh`); the container knows nothing about it.
    """
    return [
        "podman",
        "run",
        "--rm",
        "--name",
        name,
        # runc (NOT runsc/gVisor) so the CDI GPU device works — ADR-076.
        "--runtime",
        "runc",
        # keep-id: uid 10001 reads the mode-0750 ro cache as owner (no host chmod).
        "--userns",
        _TRELLIS_USERNS,
        "--device",
        gpu_device,
        # No network at all: every runtime fetch is baked into the image.
        "--network",
        "none",
        "--memory",
        memory,
        # Weights: shared diffusion HF cache, read-only.
        "--mount",
        f"type=bind,source={models_dir},target={_TRELLIS_MODELS_TARGET},ro=true,relabel=shared",
        # Input image, read-only.
        "--mount",
        f"type=bind,source={in_path},target={_TRELLIS_IN_TARGET},ro=true,relabel=shared",
        # Output dir — the only writable mount; a per-job host temp dir.
        "--mount",
        f"type=bind,source={out_dir},target={_TRELLIS_OUT_DIR_TARGET},relabel=shared",
        "--security-opt",
        "no-new-privileges",
        # CDI /dev/nvidia* under enforcing SELinux — lab-standard for GPU containers.
        "--security-opt",
        "label=disable",
        image,
        _TRELLIS_IN_TARGET,
        f"{_TRELLIS_OUT_DIR_TARGET}/{out_name}",
        "--output",
        output,
        "--seed",
        str(seed if seed is not None else 0),
        # A resolved snapshot PATH, never a repo id — see _resolve_snapshot_dir.
        "--model",
        model_dir,
    ]


def _default_trellis_adapter() -> MeshAdapterFn:
    """Build the real TRELLIS adapter, or raise with the clean image-build message.

    The adapter shells out to the pinned container (process-per-job, like
    ``media_worker``) rather than importing ``trellis`` — see
    :func:`trellis_available` for why the runtime cannot live in this venv.
    Only ever called when no ``adapter`` was injected; tests inject their own.
    """
    if not trellis_available():
        raise RuntimeError(_TRELLIS_INSTALL_MSG)

    def _run(image: Any, output: str, seed: int | None) -> MeshOutput:
        import subprocess
        import tempfile
        import time

        from lab.diffusion.hf_env import diffusion_cache_root

        ext = _OUTPUT_EXT.get(output, ".glb")
        out_name = f"out{ext}"

        with tempfile.TemporaryDirectory(prefix="trellis-job-") as tmp:
            tmp_path = Path(tmp)
            in_path = tmp_path / "in.png"
            out_dir = tmp_path / "out"
            out_dir.mkdir()
            # The pipeline hands us a PIL image; the container takes a path.
            image.save(in_path)

            models_dir = diffusion_cache_root()
            cmd = _build_trellis_podman_cmd(
                name=f"lab-trellis-{uuid.uuid4().hex[:12]}",
                in_path=str(in_path),
                out_dir=str(out_dir),
                out_name=out_name,
                output=output,
                seed=seed,
                models_dir=str(models_dir),
                model_dir=_resolve_snapshot_dir(models_dir, _TRELLIS_REPO_ID),
            )
            _log.info("trellis: running container job (%s)", cmd[cmd.index("--name") + 1])
            started = time.monotonic()
            proc = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                timeout=_TRELLIS_TIMEOUT_SEC,
                # Non-zero is handled below with the container log tail attached,
                # which is far more useful than a bare CalledProcessError.
                check=False,
            )
            elapsed = time.monotonic() - started

            if proc.returncode != 0:
                tail = (proc.stderr or proc.stdout or "").strip().splitlines()[-20:]
                raise RuntimeError(
                    f"TRELLIS container failed (exit {proc.returncode}, {elapsed:.0f}s):\n"
                    + "\n".join(tail)
                )

            out_file = out_dir / out_name
            if not out_file.exists():
                raise RuntimeError(
                    f"TRELLIS container exited 0 but wrote no {out_name}; stdout tail:\n"
                    + "\n".join((proc.stdout or "").strip().splitlines()[-20:])
                )
            data = out_file.read_bytes()
            if not data:
                raise RuntimeError(f"TRELLIS container wrote an EMPTY {out_name}")
            _log.info("trellis: %s bytes in %.0fs", len(data), elapsed)
            fmt = "ply" if output == "gaussian" else "glb"
            return MeshOutput(data=data, format=fmt, method="trellis")

    return _run


# ---------------------------------------------------------------------------
# TripoSR adapter — fast feed-forward preview. Registry-gated non-loadable
# today (ckpt pickle); wired at the same signature for the safetensors swap.
# ---------------------------------------------------------------------------
def triposr_safetensors_available() -> bool:
    """True iff the TripoSR runtime package (``tsr``) is importable.

    This is a *separate* gate from the registry's ``is_loadable`` — even with
    ``tsr`` installed, ``image_to_mesh`` never reaches this adapter today
    because ``triposr.yaml`` declares ``format: ckpt`` (a pickle-class format,
    ADR-074 rule 2 refuses it). It becomes reachable the day the registry entry
    is updated to a verified safetensors conversion.
    """
    import importlib.util

    return importlib.util.find_spec("tsr") is not None


_TRIPOSR_INSTALL_MSG = (
    "TripoSR runtime not installed: `import tsr` failed (the stabilityai/TripoSR "
    "`tsr` package, installed from its GitHub repo — also not on PyPI). Note: "
    "even once installed, this adapter is not reachable until the lab's "
    "triposr.yaml registry entry points at a verified safetensors conversion — "
    "the official release is a pickle .ckpt and is refused by ADR-074 rule 2."
)


def _default_triposr_adapter() -> MeshAdapterFn:
    """Build the TripoSR adapter at the same shape as TRELLIS's.

    Dead code under the current registry (``triposr`` is non-loadable), kept
    ready so a future safetensors conversion is a registry-data change, not a
    pipeline-code change.
    """
    if not triposr_safetensors_available():
        raise RuntimeError(_TRIPOSR_INSTALL_MSG)

    def _run(image: Any, output: str, seed: int | None) -> MeshOutput:
        if output == "gaussian":
            raise ValueError(
                "triposr is a mesh-only feed-forward reconstructor; "
                "output='gaussian' is not supported (use trellis-image-large)"
            )
        import tempfile

        import torch
        from huggingface_hub import snapshot_download
        from tsr.system import TSR  # type: ignore[import-not-found]

        # Fetch the pinned commit, then load by local path (tsr takes no revision=).
        triposr_dir = snapshot_download(
            _TRIPOSR_REPO_ID,
            revision=_TRIPOSR_REVISION,
            allow_patterns=["config.yaml", "model.ckpt"],
        )
        model = TSR.from_pretrained(  # MODEL_REVISION_EXEMPT: pinned via snapshot_download(revision=_TRIPOSR_REVISION); tsr.from_pretrained has no revision kwarg
            triposr_dir, config_name="config.yaml", weight_name="model.ckpt"
        )
        model.renderer.set_chunk_size(8192)
        with torch.no_grad():
            scene_codes = model([image], device="cuda" if torch.cuda.is_available() else "cpu")
        meshes = model.extract_mesh(scene_codes, has_vertex_color=True)

        with tempfile.TemporaryDirectory() as tmp:
            out_path = Path(tmp) / "out.glb"
            meshes[0].export(str(out_path))
            return MeshOutput(data=out_path.read_bytes(), format="glb", method="triposr")

    return _run


#: family → adapter factory. Keyed by the registry entry's ``family``, so
#: dispatch is data-driven off the same registry that gates loadability.
_ADAPTER_FACTORY: dict[str, Callable[[], MeshAdapterFn]] = {
    "trellis": _default_trellis_adapter,
    "triposr": _default_triposr_adapter,
}


def _default_adapter_for(family: str) -> MeshAdapterFn:
    factory = _ADAPTER_FACTORY.get(family)
    if factory is None:
        raise RuntimeError(f"no mesh adapter registered for model family {family!r}")
    return factory()


# ---------------------------------------------------------------------------
# Source-image resolution — a filesystem path, or a bare sha256 already in the
# artifact store's "image" bucket (so a caller can chain off a t2i result).
# ---------------------------------------------------------------------------
def _resolve_source(
    image_or_artifact_sha: str | Path, store: ArtifactStore
) -> tuple[Path, str | None]:
    """Resolve the source image to an on-disk path + its content address.

    Returns ``(path, parent_sha)``. ``parent_sha`` powers the lineage edge:
    for a bare sha input it's exactly that sha; for a path input it's the
    content address of the bytes on disk (best-effort — the lineage insert
    later no-ops if that address isn't actually a ``gen_artifacts`` row).

    Raises:
        FileNotFoundError: neither an existing path nor a resolvable sha256.
    """
    candidate = Path(image_or_artifact_sha)
    if candidate.exists():
        try:
            parent_sha: str | None = content_address(candidate.read_bytes())
        except OSError:
            parent_sha = None
        return candidate, parent_sha

    sha = str(image_or_artifact_sha).strip().lower()
    if not _SHA256_RE.fullmatch(sha):
        raise FileNotFoundError(
            f"image_or_artifact_sha {image_or_artifact_sha!r} is neither an existing "
            "path nor a valid sha256 hex digest"
        )
    bucket = store.root / "image" / sha[:2] / sha[2:4]
    matches = sorted(bucket.glob(f"{sha}.*")) if bucket.is_dir() else []
    if not matches:
        raise FileNotFoundError(f"no stored image artifact found for sha256 {sha}")
    return matches[0], sha


# ---------------------------------------------------------------------------
# Persist path — safety → store → C2PA sidecar → row + lineage. mesh.py's own
# variant of _common.persist_image: the payload is arbitrary GLB/PLY bytes, not
# a PIL image, so it cannot reuse that PNG-specific helper.
# ---------------------------------------------------------------------------
def _persist_mesh(
    data: bytes,
    ext: str,
    *,
    store: ArtifactStore,
    generator_model: str,
    source_ref: str,
    run_ref: str | None,
    cert_dir: str | None,
    parent_sha: str | None,
) -> str | None:
    from lab.diffusion import provenance, safety

    out_verdict = safety.check_output(
        {"modality": _STORE_MODALITY, "generator_model": generator_model}
    )
    if out_verdict.refused:
        _log.warning("mesh output refused by safety: %s", out_verdict.category)
        return None

    record = store.store_bytes(data, _STORE_MODALITY, ext, run_ref=run_ref)
    provenance.sign_asset(
        record.path,
        generator_model=generator_model,
        prompt_hash=prompt_hash(source_ref),
        cert_dir=cert_dir,
    )
    try:
        artifact_id = store.insert_row(record)
        if parent_sha:
            _insert_lineage(artifact_id, parent_sha, _LINEAGE_EDGE_KIND)
    except Exception:  # DB optional
        _log.debug("gen_artifacts/lineage row skipped (DB unavailable)", exc_info=True)
    return record.sha256


def _insert_lineage(artifact_id: int, parent_sha: str, edge_kind: str) -> None:
    from lab.core.pg_pool import pg_connection

    with pg_connection() as conn, conn.cursor() as cur:
        cur.execute("SELECT id FROM gen_artifacts WHERE sha256 = %s", (parent_sha,))
        parent = cur.fetchone()
        if parent is None:
            return
        cur.execute(
            "INSERT INTO gen_lineage (artifact_id, parent_artifact_id, edge_kind) "
            "VALUES (%s, %s, %s) ON CONFLICT DO NOTHING",
            (artifact_id, int(parent[0]), edge_kind),
        )
        conn.commit()


# ---------------------------------------------------------------------------
# Public API.
# ---------------------------------------------------------------------------
def image_to_mesh(
    image_or_artifact_sha: str | Path,
    *,
    model_id: str = "trellis-image-large",
    output: Literal["glb", "gaussian"] = "glb",
    registry: Registry | None = None,
    store: ArtifactStore | None = None,
    run_ref: str | None = None,
    cert_dir: str | None = None,
    seed: int | None = None,
    adapter: MeshAdapterFn | None = None,
    gpu_wait_sec: float = 600.0,
) -> GenerationResult:
    """Generate a 3D mesh (or Gaussian splat) from one image.

    Args:
        image_or_artifact_sha: a path to a source image, or the sha256 of an
            image artifact already in ``store``.
        model_id: registry entry id. Defaults to ``trellis-image-large`` (the
            MIT, multi-format, 12-GB-friendly pick); ``triposr`` is accepted
            but currently always refused — see the module docstring.
        output: ``"glb"`` (textured mesh, the interchange format) or
            ``"gaussian"`` (a 3D Gaussian-splat ``.ply`` — TRELLIS only).
        registry: an existing registry to reuse; loaded fresh when ``None``.
        store: an existing artifact store; a fresh one when ``None``.
        run_ref: labjobs / Heddle run id stamped onto the ``gen_artifacts`` row.
        cert_dir: override for the C2PA signing-material directory.
        seed: generation seed, when the adapter supports one.
        adapter: an injected ``MeshAdapterFn`` — bypasses registry-family
            dispatch entirely (the seam tests use to mock TRELLIS/TripoSR).
        gpu_wait_sec: how long to wait for the shared GPU to free (ADR-076).

    Returns:
        A terminal :class:`GenerationResult`. Every failure mode (bad
        ``output``, unknown/non-loadable ``model_id``, unresolvable source,
        missing adapter runtime, a safety refusal) is either a raised
        ``ValueError`` (programmer-error-shaped: a malformed call) or a
        ``JobState.FAILED`` result carrying the reason in ``.error``
        (data/runtime-shaped: something about this specific request/box).
    """
    if output not in _VALID_OUTPUTS:
        raise ValueError(f"output must be one of {_VALID_OUTPUTS}, got {output!r}")

    reg = registry or load_registry()
    job_id = uuid.uuid4().hex

    try:
        entry = reg.get(model_id)
    except RegistryError as exc:
        return GenerationResult(
            job_id=job_id, status=JobState.FAILED, model_id=model_id, error=str(exc)
        )

    reason = entry.loadable_reason()
    if reason is not None:
        return GenerationResult(
            job_id=job_id,
            status=JobState.FAILED,
            model_id=entry.id,
            error=f"model {entry.id!r} refused: {reason}",
        )

    art_store = store or ArtifactStore()
    try:
        source_path, parent_sha = _resolve_source(image_or_artifact_sha, art_store)
    except FileNotFoundError as exc:
        return GenerationResult(
            job_id=job_id, status=JobState.FAILED, model_id=entry.id, error=str(exc)
        )

    try:
        mesh_adapter = adapter or _default_adapter_for(entry.family)
    except RuntimeError as exc:
        return GenerationResult(
            job_id=job_id, status=JobState.FAILED, model_id=entry.id, error=str(exc)
        )

    from PIL import Image

    from lab.core.gpu_lease import gpu_lease
    from lab.platform.gpu_probe import wait_for_gpu_free

    try:
        image = Image.open(source_path).convert("RGB")
        with gpu_lease(owner=f"diffusion:{entry.id}:mesh", wait_sec=gpu_wait_sec):
            if not wait_for_gpu_free(timeout_sec=gpu_wait_sec, respect_lease=False):
                raise RuntimeError("GPU did not free within timeout; diffusion yields (ADR-076)")
            mesh_out = mesh_adapter(image, output, seed)
    except Exception as exc:
        return GenerationResult(
            job_id=job_id,
            status=JobState.FAILED,
            model_id=entry.id,
            error=f"{type(exc).__name__}: {exc}",
        )

    sha = _persist_mesh(
        mesh_out.data,
        _OUTPUT_EXT.get(output, f".{mesh_out.format}"),
        store=art_store,
        generator_model=entry.id,
        source_ref=str(image_or_artifact_sha),
        run_ref=run_ref,
        cert_dir=cert_dir,
        parent_sha=parent_sha,
    )

    return GenerationResult(
        job_id=job_id,
        status=JobState.SUCCEEDED if sha else JobState.FAILED,
        model_id=entry.id,
        backend=f"mesh:{mesh_out.method}",
        seeds=[seed] if seed is not None else [],
        artifact_shas=[sha] if sha else [],
        error=None if sha else "output refused by safety gate",
    )
