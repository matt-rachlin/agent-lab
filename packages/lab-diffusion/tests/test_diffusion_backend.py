"""DiffusersLocalBackend tests, including one real same-seed LoRA comparison.

Covers the request→pipeline-kwargs mapping, the prompt-safety refusal short-circuit
(no GPU touched), single-model-resident residency, and a full submit happy path
with a fake pipeline + injected fake torch that still exercises the real
safety→store→provenance persist wiring (a real PNG + C2PA sidecar land on disk).
"""

from __future__ import annotations

import contextlib
import sys
import types
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from lab.diffusion.artifacts import ArtifactStore
from lab.diffusion.backends.diffusers_local import (
    _VARIANT_BY_FAMILY,
    DiffusersLocalBackend,
    LicenseError,
    request_to_pipe_kwargs,
)
from lab.diffusion.request import GenerationRequest, Intent, JobState, LoraSpec
from lab.diffusion.schedulers import scheduler_for


# ── request → pipeline kwargs ────────────────────────────────────────────────
def test_request_to_pipe_kwargs_uses_policy_defaults() -> None:
    req = GenerationRequest(prompt="a red cube")
    kwargs = request_to_pipe_kwargs(req, scheduler_for("sdxl"))
    assert kwargs["prompt"] == "a red cube"
    assert kwargs["num_inference_steps"] == scheduler_for("sdxl").default_steps
    assert "negative_prompt" not in kwargs  # not set on the request


def test_request_to_pipe_kwargs_respects_request_overrides() -> None:
    req = GenerationRequest(
        prompt="a cat", negative_prompt="blurry", steps=8, width=512, height=768
    )
    kwargs = request_to_pipe_kwargs(req, scheduler_for("z-image"))
    assert kwargs["num_inference_steps"] == 8
    assert kwargs["negative_prompt"] == "blurry"
    assert kwargs["width"] == 512
    assert kwargs["height"] == 768


# ── weights variant selection ────────────────────────────────────────────────
def test_sdxl_loads_fp16_variant() -> None:
    # SDXL's cache holds the fp16 variant (*.fp16.safetensors); the backend must
    # request variant="fp16" or from_pretrained looks for the absent fp32 files.
    assert _VARIANT_BY_FAMILY.get("sdxl") == "fp16"


def test_non_variant_families_default_to_none() -> None:
    # bf16-native DiT repos have no variant; from_pretrained gets variant=None.
    for family in ("z-image", "sana", "flux"):
        assert _VARIANT_BY_FAMILY.get(family) is None


# ── prompt-safety short-circuit (no GPU) ─────────────────────────────────────
def test_refused_prompt_fails_without_touching_gpu(monkeypatch: pytest.MonkeyPatch) -> None:
    from lab.diffusion import safety

    def _always_refuse(prompt: str, *, consent_real_person: bool) -> safety.SafetyVerdict:
        return safety.SafetyVerdict(safety.Decision.REFUSE, safety.CATEGORY_CSAM, "prompt", "test")

    monkeypatch.setattr(safety, "check_prompt", _always_refuse)
    # Fail loudly if the GPU lease is ever acquired on a refused prompt.
    import lab.core.gpu_lease as gl

    def _boom(*_a: Any, **_k: Any) -> Any:
        raise AssertionError("gpu_lease must not be acquired for a refused prompt")

    monkeypatch.setattr(gl, "gpu_lease", _boom)

    backend = DiffusersLocalBackend(registry=_registry())
    handle = backend.submit(GenerationRequest(prompt="anything"))
    result = backend.fetch(handle)
    assert result.status is JobState.FAILED
    assert "safety" in (result.error or "")


# ── single-model-resident LRU ────────────────────────────────────────────────
def test_single_model_resident_unloads_before_loading_new(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    backend = DiffusersLocalBackend(registry=_registry())
    loads: list[str] = []
    unloads: list[str] = []

    def _fake_load(entry: Any, policy: Any) -> Any:
        loads.append(entry.id)
        return object()

    real_unload = backend._unload

    def _tracking_unload() -> None:
        if backend._loaded is not None:
            unloads.append(backend._loaded.model_id)
        real_unload()

    monkeypatch.setattr(backend, "_load_pipeline", _fake_load)
    monkeypatch.setattr(backend, "_unload", _tracking_unload)

    reg = _registry()
    sdxl = reg.get("sdxl-base")
    zimg = reg.get("z-image-turbo")

    backend._ensure_pipeline(sdxl)
    backend._ensure_pipeline(sdxl)  # same id → cached, no reload
    assert loads == ["sdxl-base"]

    backend._ensure_pipeline(zimg)  # different id → unload then load
    assert loads == ["sdxl-base", "z-image-turbo"]
    assert unloads == ["sdxl-base"]


# ── full submit happy path (fake pipe + fake torch, real persist wiring) ─────
def test_submit_happy_path_persists_signed_artifact(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _install_fake_torch(monkeypatch)
    _stub_gpu(monkeypatch)

    store = ArtifactStore(root=tmp_path / "store")
    backend = DiffusersLocalBackend(
        registry=_registry(), store=store, cert_dir=str(tmp_path / "cert")
    )
    monkeypatch.setattr(backend, "_load_pipeline", lambda entry, policy: _FakePipe())

    req = GenerationRequest(prompt="a serene lake", model_id="sdxl-base", seeds=[7, 8])
    handle = backend.submit(req)
    result = backend.fetch(handle)

    assert result.status is JobState.SUCCEEDED, result.error
    assert result.model_id == "sdxl-base"
    assert len(result.artifact_shas) == 2  # one per seed
    assert result.gpu_lease_held_ms is not None

    # Real files landed, content-addressed, with a C2PA sidecar (embedding libs
    # absent → sidecar fallback, per provenance.py).
    for sha in result.artifact_shas:
        path = store.path_for(sha, "image", "png")
        assert path.exists()
        assert (path.parent / (path.name + ".c2pa.json")).exists()


# NOTE (2026-07-15): these two load REAL diffusers pipelines, so they are
# integration tests, not unit tests — the gate venv is deliberately torchless.
# Marked so `pytest -m 'not integration'` (the default addopts) skips them;
# run with `-m integration` under .venv-diffusion + a systemd memory cap.
@pytest.mark.integration
def test_internal_only_model_requires_internal_intent(monkeypatch: pytest.MonkeyPatch) -> None:
    # Build a registry with an internal_only entry and assert the intent gate bites.
    from lab.diffusion.registry import ModelEntry, ProvenanceSource, Registry

    entry = ModelEntry(
        id="secret-model",
        family="sdxl",
        params="3.5B",
        quant="fp16",
        path="org/secret",
        vram_class="12gb-native",
        license_id="research-only",
        commercial_ok=False,
        output_rights="internal",
        provenance_source=ProvenanceSource.HF_CANONICAL,
        format="safetensors",
        internal_only=True,
    )
    backend = DiffusersLocalBackend(registry=Registry([entry]))
    handle = backend.submit(
        GenerationRequest(prompt="x", model_id="secret-model", intent=Intent.COMMERCIAL)
    )
    result = backend.fetch(handle)
    assert result.status is JobState.FAILED
    assert "internal_only" in (result.error or "")


# ── LoRA composition + modality routing ─────────────────────────────────────
# NOTE (2026-07-15): these two load REAL diffusers pipelines, so they are
# integration tests, not unit tests — the gate venv is deliberately torchless.
# Marked so `pytest -m 'not integration'` (the default addopts) skips them;
# run with `-m integration` under .venv-diffusion + a systemd memory cap.
@pytest.mark.integration
def test_lora_image_changes(tmp_path: Path) -> None:
    """The real trained adapter must change decoded pixels for a fixed seed."""
    from PIL import Image

    store = ArtifactStore(root=tmp_path / "store")
    backend = DiffusersLocalBackend(registry=_registry(), store=store)
    common = {
        "prompt": "zt0nkclock, a clock on a plain studio background",
        "model_id": "sdxl-base",
        "seeds": [20260715],
        "steps": 2,
        "width": 256,
        "height": 256,
    }
    try:
        plain = backend.fetch(backend.submit(GenerationRequest(**common)))
        adapted = backend.fetch(
            backend.submit(
                GenerationRequest(
                    **common,
                    loras=[LoraSpec(registry_id="zt0nkclock-sdxl-lora", weight=1.0)],
                )
            )
        )
        assert plain.status is JobState.SUCCEEDED, plain.error
        assert adapted.status is JobState.SUCCEEDED, adapted.error
        plain_path = store.path_for(plain.artifact_shas[0], "image", "png")
        adapted_path = store.path_for(adapted.artifact_shas[0], "image", "png")
        with Image.open(plain_path) as image:
            plain_pixels = np.asarray(image.convert("RGB"), dtype=np.float32)
        with Image.open(adapted_path) as image:
            adapted_pixels = np.asarray(image.convert("RGB"), dtype=np.float32)
        mse = float(np.mean(np.square(plain_pixels - adapted_pixels)))
        assert mse > 0.0, f"LoRA produced an identical image (MSE={mse})"
        assert backend._loaded is not None
        assert backend._loaded.pipe.get_active_adapters() == []
    finally:
        backend.close()


def test_lora_commercial_refusal() -> None:
    from lab.diffusion.registry import ModelEntry, ProvenanceSource, Registry

    common = {
        "family": "flux",
        "modality": "image",
        "params": "12B",
        "quant": "bf16",
        "vram_class": "12gb-offload",
        "license_id": "FLUX-1-dev-non-commercial",
        "commercial_ok": False,
        "output_rights": "non-commercial",
        "provenance_source": ProvenanceSource.HF_CANONICAL,
        "format": "safetensors",
        "internal_only": True,
    }
    base = ModelEntry(id="flux-dev-base", path="org/flux-dev", **common)
    lora = ModelEntry(
        id="flux-dev-derived-lora",
        path="org/flux-dev-lora",
        base_model=base.id,
        scanned=True,
        provenance_reviewed=True,
        **common,
    )
    registry = Registry([base, lora])
    backend = DiffusersLocalBackend(registry=registry)
    request = GenerationRequest(
        prompt="product illustration",
        model_id=base.id,
        intent=Intent.COMMERCIAL,
        loras=[LoraSpec(registry_id=lora.id, weight=0.8)],
    )
    with pytest.raises(LicenseError, match=r"non-commercial.*commercial intent"):
        backend._resolve_lora_entries(request, base)


def test_modality_filter_rejects_audio() -> None:
    from lab.diffusion.registry import ModelEntry, ProvenanceSource, Registry

    audio = ModelEntry(
        id="audio-only",
        family="audio",
        modality="audio",
        params="1B",
        quant="fp16",
        path="org/audio-only",
        vram_class="12gb-native",
        license_id="apache-2.0",
        commercial_ok=True,
        output_rights="commercial",
        provenance_source=ProvenanceSource.HF_CANONICAL,
        format="safetensors",
    )
    backend = DiffusersLocalBackend(registry=Registry([audio]))
    with pytest.raises(RuntimeError, match="No image model available for this request"):
        backend._resolve_entry(GenerationRequest(prompt="an image"))


# ── helpers ──────────────────────────────────────────────────────────────────
def _registry() -> Any:
    from lab.diffusion.registry import load_registry

    return load_registry()


class _FakeImage:
    """A tiny real-ish PIL surrogate: a genuine 4x4 PNG via PIL so persist works."""

    def __init__(self) -> None:
        from PIL import Image

        self._img = Image.new("RGB", (4, 4), (10, 20, 30))
        self.width = 4
        self.height = 4

    def save(self, fp: Any, format: str | None = None) -> None:
        self._img.save(fp, format=format)


class _FakePipe:
    def __call__(
        self,
        prompt: str | None = None,
        num_inference_steps: int | None = None,
        guidance_scale: float | None = None,
        negative_prompt: str | None = None,
        width: int | None = None,
        height: int | None = None,
        generator: Any | None = None,
    ) -> Any:
        return types.SimpleNamespace(images=[_FakeImage()])


def _install_fake_torch(monkeypatch: pytest.MonkeyPatch) -> None:
    fake = types.ModuleType("torch")

    class _Generator:
        def __init__(self, device: str = "cpu") -> None:
            self.device = device

        def manual_seed(self, seed: int) -> _Generator:
            self.seed = seed
            return self

    fake.Generator = _Generator  # type: ignore[attr-defined]
    fake.cuda = types.SimpleNamespace(  # type: ignore[attr-defined]
        is_available=lambda: False, empty_cache=lambda: None
    )
    monkeypatch.setitem(sys.modules, "torch", fake)


def _stub_gpu(monkeypatch: pytest.MonkeyPatch) -> None:
    import lab.core.gpu_lease as gl
    import lab.platform.gpu_probe as gp

    @contextlib.contextmanager
    def _fake_lease(*_a: Any, **_k: Any) -> Any:
        yield "test-tag"

    monkeypatch.setattr(gl, "gpu_lease", _fake_lease)
    monkeypatch.setattr(gp, "wait_for_gpu_free", lambda **_k: True)
