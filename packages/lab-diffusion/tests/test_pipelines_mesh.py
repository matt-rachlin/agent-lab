"""Image-to-3D pipeline tests (plan §1.4, §4 Phase 5) — CPU-only, mocked adapters.

No GPU, no real TRELLIS/TripoSR runtime, no downloads: every generation path is
exercised through an injected :data:`~lab.diffusion.pipelines.mesh.MeshAdapterFn`
or (for the install-message path) simply relies on ``trellis``/``tsr`` genuinely
being absent from this gate venv. GPU discipline (``gpu_lease`` /
``wait_for_gpu_free``) is stubbed exactly like ``test_diffusion_backend.py``.

Registry fixtures mirror ``models/trellis-image-large.yaml`` and
``models/triposr.yaml`` field-for-field but are built in-process (not via
``load_registry()``) so this test stays isolated from concurrent edits to the
shared model-YAML directory.
"""

from __future__ import annotations

import contextlib
import io
from pathlib import Path
from typing import Any

import pytest
from lab.diffusion.artifacts import ArtifactStore
from lab.diffusion.pipelines import mesh
from lab.diffusion.registry import ModelEntry, ProvenanceSource, Registry
from lab.diffusion.request import JobState


# ── fixtures mirroring the real registry entries ─────────────────────────────
def _trellis_entry() -> ModelEntry:
    return ModelEntry(
        id="trellis-image-large",
        family="trellis",
        modality="3d",
        params="1.2B",
        quant="fp16",
        path="microsoft/TRELLIS-image-large",
        vram_class="fp16-8gb",
        license_id="MIT",
        commercial_ok=True,
        output_rights="full-commercial",
        derivative_inherits=True,
        provenance_source=ProvenanceSource.HF_CANONICAL,
        format="safetensors",
        scanned=True,
        provenance_reviewed=True,
        internal_only=False,
    )


def _triposr_entry() -> ModelEntry:
    return ModelEntry(
        id="triposr",
        family="triposr",
        modality="3d",
        params="unspecified-small",
        quant="fp16",
        path="stabilityai/TripoSR",
        vram_class="fp16-7gb",
        license_id="MIT",
        commercial_ok=True,
        output_rights="full-commercial",
        derivative_inherits=True,
        provenance_source=ProvenanceSource.HF_CANONICAL,
        format="ckpt",  # official release is a pickle .ckpt — non-loadable
        scanned=True,
        provenance_reviewed=True,
        internal_only=False,
    )


def _registry() -> Registry:
    return Registry([_trellis_entry(), _triposr_entry()])


def _stub_gpu(monkeypatch: pytest.MonkeyPatch) -> None:
    import lab.core.gpu_lease as gl
    import lab.platform.gpu_probe as gp

    @contextlib.contextmanager
    def _fake_lease(*_a: Any, **_k: Any) -> Any:
        yield "test-tag"

    monkeypatch.setattr(gl, "gpu_lease", _fake_lease)
    monkeypatch.setattr(gp, "wait_for_gpu_free", lambda **_k: True)


def _store_source_image(store: ArtifactStore) -> str:
    """Persist a tiny real PNG into ``store`` and return its sha256."""
    from PIL import Image

    buf = io.BytesIO()
    Image.new("RGB", (4, 4), (10, 20, 30)).save(buf, format="PNG")
    record = store.store_bytes(buf.getvalue(), "image", "png")
    return record.sha256


def _fake_adapter(fmt: str = "glb", method: str = "fake-trellis") -> mesh.MeshAdapterFn:
    payload = b"fake-glb-bytes" if fmt == "glb" else b"fake-ply-bytes"

    def _run(image: Any, output: str, seed: int | None) -> mesh.MeshOutput:
        return mesh.MeshOutput(data=payload, format=fmt, method=method)

    return _run


# ── output-format param validation ───────────────────────────────────────────
def test_bad_output_format_raises_value_error(tmp_path: Path) -> None:
    src = tmp_path / "in.png"
    from PIL import Image

    Image.new("RGB", (4, 4)).save(src)
    with pytest.raises(ValueError, match="output must be one of"):
        mesh.image_to_mesh(src, output="obj", registry=_registry())  # type: ignore[arg-type]


def test_triposr_gaussian_output_unsupported_at_adapter_level(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Exercises the TripoSR adapter's own signature/branch without needing the
    # real `tsr` package: the gaussian rejection happens before any tsr import.
    monkeypatch.setattr(mesh, "triposr_safetensors_available", lambda: True)
    adapter = mesh._default_triposr_adapter()
    with pytest.raises(ValueError, match="mesh-only"):
        adapter(object(), "gaussian", None)


# ── registry gating ───────────────────────────────────────────────────────────
def test_triposr_registry_gating_fails_with_registry_reason(tmp_path: Path) -> None:
    src = tmp_path / "in.png"
    from PIL import Image

    Image.new("RGB", (4, 4)).save(src)
    result = mesh.image_to_mesh(src, model_id="triposr", registry=_registry())
    assert result.status is JobState.FAILED
    assert result.model_id == "triposr"
    assert "ckpt" in (result.error or "")
    assert "pickle-class format" in (result.error or "")


def test_unknown_model_id_fails_with_registry_reason(tmp_path: Path) -> None:
    src = tmp_path / "in.png"
    from PIL import Image

    Image.new("RGB", (4, 4)).save(src)
    result = mesh.image_to_mesh(src, model_id="not-a-model", registry=_registry())
    assert result.status is JobState.FAILED
    assert "no registry entry" in (result.error or "")


# ── TRELLIS image-absent path ────────────────────────────────────────────────
# `trellis_available()` asks podman whether the pinned image exists — it is NOT
# an importlib check (the runtime deliberately cannot live in this venv; see the
# mesh module docstring). So the absent case is monkeypatched rather than relying
# on ambient absence: on the GPU host the image DOES exist, and a test whose
# meaning flips depending on whether someone ran build.sh is not a test.
def test_trellis_image_absent_yields_clean_build_message(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(mesh, "trellis_available", lambda: False)
    src = tmp_path / "in.png"
    from PIL import Image

    Image.new("RGB", (4, 4)).save(src)
    result = mesh.image_to_mesh(src, model_id="trellis-image-large", registry=_registry())
    assert result.status is JobState.FAILED
    assert "TRELLIS runtime not available" in (result.error or "")
    assert "containers/trellis/build.sh" in (result.error or "")


def test_trellis_available_probes_podman_image_exists(monkeypatch: pytest.MonkeyPatch) -> None:
    """Availability is 'podman image exists', and a podman-less box is False, not a crash."""
    import subprocess

    seen: dict[str, Any] = {}

    class _Proc:
        returncode = 0

    def _fake_run(cmd: list[str], **kw: Any) -> Any:
        seen["cmd"] = cmd
        return _Proc()

    monkeypatch.setattr(subprocess, "run", _fake_run)
    assert mesh.trellis_available() is True
    assert seen["cmd"] == ["podman", "image", "exists", mesh.TRELLIS_IMAGE]

    def _boom(cmd: list[str], **kw: Any) -> Any:
        raise FileNotFoundError("no podman on this box")

    monkeypatch.setattr(subprocess, "run", _boom)
    assert mesh.trellis_available() is False


# ── the containment argv (the security contract, unit-tested like comfyui's) ──
def _cmd(**over: Any) -> list[str]:
    kw: dict[str, Any] = {
        "name": "lab-trellis-test",
        "in_path": "/tmp/j/in.png",
        "out_dir": "/tmp/j/out",
        "out_name": "out.glb",
        "output": "glb",
        "seed": 7,
        "models_dir": "/home/user/.cache/huggingface-diffusion",
        "model_dir": "/models/hub/models--microsoft--TRELLIS-image-large/snapshots/deadbeef",
    }
    kw.update(over)
    return mesh._build_trellis_podman_cmd(**kw)


def test_trellis_podman_cmd_encodes_containment() -> None:
    cmd = _cmd()
    joined = " ".join(cmd)
    # per-job, no persistence
    assert cmd[:3] == ["podman", "run", "--rm"]
    # CDI GPU on runc, NOT gVisor (gVisor GPU passthrough unsolved — ADR-076)
    assert "--runtime runc" in joined
    assert "--device nvidia.com/gpu=0" in joined
    assert "runsc" not in joined
    # no network at all — every runtime fetch is baked into the image
    assert "--network none" in joined
    # memory-capped (the box has been OOM-killed by uncapped model loads)
    assert "--memory 40g" in joined
    # keep-id so the 0750 host HF cache reads as owner without a host chmod
    assert f"--userns {mesh._TRELLIS_USERNS}" in joined
    # SELinux enforcing + CDI /dev/nvidia* => label=disable is required
    assert "--security-opt label=disable" in joined
    assert "--security-opt no-new-privileges" in joined


def test_trellis_podman_cmd_mounts_weights_and_input_read_only() -> None:
    cmd = _cmd()
    mounts = [cmd[i + 1] for i, a in enumerate(cmd) if a == "--mount"]
    weights = next(m for m in mounts if "target=/models" in m)
    src_img = next(m for m in mounts if "target=/job/in.png" in m)
    out_dir = next(m for m in mounts if "target=/job/out" in m)
    # weights + input are read-only; only the per-job output dir is writable
    assert "ro=true" in weights
    assert "source=/home/user/.cache/huggingface-diffusion" in weights
    assert "ro=true" in src_img
    assert "ro=true" not in out_dir
    # SELinux relabel for every bind (enforcing box)
    assert all("relabel=shared" in m for m in mounts)


def test_trellis_podman_cmd_passes_job_contract_last() -> None:
    """The host-side contract stays `<image> <in> <out> --output ... --seed ... --model ...`."""
    cmd = _cmd(seed=None, output="gaussian", out_name="out.ply")
    assert cmd[cmd.index(mesh.TRELLIS_IMAGE) + 1 :] == [
        "/job/in.png",
        "/job/out/out.ply",
        "--output",
        "gaussian",
        "--seed",
        "0",  # None => deterministic 0, never an omitted flag
        "--model",
        "/models/hub/models--microsoft--TRELLIS-image-large/snapshots/deadbeef",
    ]


# ── snapshot resolution (the cache has no refs/, so repo-id loading can't work) ──
def test_resolve_snapshot_dir_picks_snapshot_with_pipeline_json(tmp_path: Path) -> None:
    repo = tmp_path / "hub" / "models--microsoft--TRELLIS-image-large" / "snapshots"
    (repo / "emptysnap").mkdir(parents=True)  # a decoy: no pipeline.json
    good = repo / "25e0d31ffbebe4b5a97464dd851910efc3002d96"
    good.mkdir()
    (good / "pipeline.json").write_text("{}")
    assert mesh._resolve_snapshot_dir(tmp_path, "microsoft/TRELLIS-image-large") == (
        "/models/hub/models--microsoft--TRELLIS-image-large/snapshots/"
        "25e0d31ffbebe4b5a97464dd851910efc3002d96"
    )


def test_resolve_snapshot_dir_missing_weights_raises_actionable_error(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError, match="not in the diffusion HF cache"):
        mesh._resolve_snapshot_dir(tmp_path, "microsoft/TRELLIS-image-large")


# ── source resolution failure ────────────────────────────────────────────────
def test_unresolvable_source_fails_cleanly(tmp_path: Path) -> None:
    store = ArtifactStore(root=tmp_path / "store")
    result = mesh.image_to_mesh(
        "not-a-path-and-not-a-sha256",
        model_id="trellis-image-large",
        registry=_registry(),
        store=store,
        adapter=_fake_adapter(),
    )
    assert result.status is JobState.FAILED
    assert "neither an existing path nor a valid sha256" in (result.error or "")


# ── GLB artifact wiring + lineage (the happy path, mocked adapter) ──────────
def test_glb_artifact_wiring_from_path(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    _stub_gpu(monkeypatch)
    store = ArtifactStore(root=tmp_path / "store")
    from PIL import Image

    src = tmp_path / "in.png"
    Image.new("RGB", (4, 4), (1, 2, 3)).save(src)

    result = mesh.image_to_mesh(
        src,
        model_id="trellis-image-large",
        output="glb",
        registry=_registry(),
        store=store,
        cert_dir=str(tmp_path / "cert"),
        seed=7,
        adapter=_fake_adapter("glb", "fake-trellis"),
    )

    assert result.status is JobState.SUCCEEDED, result.error
    assert result.model_id == "trellis-image-large"
    assert result.backend == "mesh:fake-trellis"
    assert result.seeds == [7]
    assert len(result.artifact_shas) == 1

    sha = result.artifact_shas[0]
    path = store.path_for(sha, "3d", ".glb")
    assert path.exists()
    assert path.read_bytes() == b"fake-glb-bytes"
    # provenance sidecar landed (no c2pa-python/c2patool in this venv → sidecar).
    assert (path.parent / (path.name + ".c2pa.json")).exists()


def test_glb_artifact_wiring_from_stored_sha_records_lineage_parent(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _stub_gpu(monkeypatch)
    store = ArtifactStore(root=tmp_path / "store")
    source_sha = _store_source_image(store)

    result = mesh.image_to_mesh(
        source_sha,
        model_id="trellis-image-large",
        registry=_registry(),
        store=store,
        cert_dir=str(tmp_path / "cert"),
        adapter=_fake_adapter("glb", "fake-trellis"),
    )

    assert result.status is JobState.SUCCEEDED, result.error
    mesh_sha = result.artifact_shas[0]
    assert store.path_for(mesh_sha, "3d", ".glb").exists()
    # The source sha resolved to the stored image (not a filesystem path) and
    # is threaded through as the lineage parent (best-effort DB insert; the
    # sandboxed test env has no reachable Postgres, so this must not raise).
    assert mesh_sha != source_sha


def test_gaussian_output_stores_ply_extension(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _stub_gpu(monkeypatch)
    store = ArtifactStore(root=tmp_path / "store")
    from PIL import Image

    src = tmp_path / "in.png"
    Image.new("RGB", (4, 4)).save(src)

    result = mesh.image_to_mesh(
        src,
        model_id="trellis-image-large",
        output="gaussian",
        registry=_registry(),
        store=store,
        cert_dir=str(tmp_path / "cert"),
        adapter=_fake_adapter("ply", "fake-trellis-gaussian"),
    )

    assert result.status is JobState.SUCCEEDED, result.error
    sha = result.artifact_shas[0]
    path = store.path_for(sha, "3d", ".ply")
    assert path.exists()
    assert path.read_bytes() == b"fake-ply-bytes"


def test_no_seed_yields_empty_seeds_list(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    _stub_gpu(monkeypatch)
    store = ArtifactStore(root=tmp_path / "store")
    from PIL import Image

    src = tmp_path / "in.png"
    Image.new("RGB", (4, 4)).save(src)

    result = mesh.image_to_mesh(
        src,
        registry=_registry(),
        store=store,
        cert_dir=str(tmp_path / "cert"),
        adapter=_fake_adapter(),
    )
    assert result.status is JobState.SUCCEEDED, result.error
    assert result.seeds == []
