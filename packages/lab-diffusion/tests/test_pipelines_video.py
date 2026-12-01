"""Video pipeline recipe tests (t2v / i2v / video_post) — CPU-only, fully mocked.

Covers exactly the torch-less surface: request→pipeline-kwargs mapping per
model family, the mp4-vs-frames encode fallback, post-chain skip flags, and
lineage edge creation. No torch/diffusers import is exercised — matching
``test_diffusion_pipelines.py``'s style for the other pipeline recipes, and the
reality that this gate runs against the torch-less ``.venv`` (diffusers/torch
live only in ``.venv-diffusion``).
"""

from __future__ import annotations

import contextlib
from pathlib import Path
from typing import Any

import pytest
from lab.diffusion.artifacts import ArtifactStore
from lab.diffusion.pipelines import i2v as i2v_mod
from lab.diffusion.pipelines import t2v, video_post
from lab.diffusion.request import GenerationRequest, Modality
from lab.diffusion.schedulers import scheduler_for


# ── frame-count snapping (Wan/LTX temporal-downsample constraint) ────────────
def test_frames_for_duration_snaps_to_wan_downsample() -> None:
    # Wan: k * 4 + 1. 5s @ 16fps = 80 frames -> nearest k*4+1 is 81 (k=20).
    assert t2v.frames_for_duration(5.0, 16, temporal_downsample=4) == 81


def test_frames_for_duration_snaps_to_ltx_downsample() -> None:
    # LTX: k * 8 + 1. 5s @ 16fps = 80 frames -> nearest k*8+1 is 81 (k=10).
    assert t2v.frames_for_duration(5.0, 16, temporal_downsample=8) == 81


def test_frames_for_duration_never_below_one_step() -> None:
    assert t2v.frames_for_duration(0.01, 1, temporal_downsample=4) == 5


# ── request → pipeline-kwargs mapping per model family ───────────────────────
def test_request_to_video_kwargs_ltx_uses_8step_policy() -> None:
    req = GenerationRequest(prompt="a dog running", modality=Modality.VIDEO)
    kwargs = t2v.request_to_video_kwargs(
        req, scheduler_for("ltx"), width=704, height=512, num_frames=81, model_id="ltx-video-2b"
    )
    # 8 steps is the distill's recipe, and now comes from schedulers.py's `ltx`
    # family policy rather than a per-model override table in t2v.
    assert kwargs["num_inference_steps"] == 8
    assert kwargs["width"] == 704
    assert kwargs["height"] == 512
    assert kwargs["num_frames"] == 81
    assert "negative_prompt" not in kwargs


def test_request_to_video_kwargs_wan_uses_policy_default_steps() -> None:
    req = GenerationRequest(prompt="a cat surfing", modality=Modality.VIDEO)
    policy = scheduler_for("wan")
    kwargs = t2v.request_to_video_kwargs(
        req, policy, width=832, height=480, num_frames=81, model_id="wan22-ti2v-5b"
    )
    assert kwargs["num_inference_steps"] == policy.default_steps == 20
    # Guidance is the Wan policy's own 5.0, NOT the generic _FLOW_EULER 3.5 (an
    # image-model number): Wan's own examples run CFG 5.0 at 480p.
    assert kwargs["guidance_scale"] == policy.default_guidance == 5.0


def test_request_to_video_kwargs_ltx_distill_is_cfg_free() -> None:
    # The distilled LTX is trained for CFG-free sampling; any CFG > 1 both doubles
    # cost (uncond pass) and degrades the output.
    req = GenerationRequest(prompt="a dog running", modality=Modality.VIDEO)
    kwargs = t2v.request_to_video_kwargs(
        req, scheduler_for("ltx"), width=704, height=512, num_frames=41, model_id="ltx-video-2b"
    )
    assert kwargs["guidance_scale"] == 1.0


def test_request_to_video_kwargs_requests_pil_output() -> None:
    # The pipelines default to a float32 ndarray in [0,1]; PIL is what the persist
    # path + video_post's frame-dimension probe actually contract for.
    req = GenerationRequest(prompt="a boat", modality=Modality.VIDEO)
    kwargs = t2v.request_to_video_kwargs(
        req, scheduler_for("wan"), width=832, height=480, num_frames=81, model_id="wan21-1.3b"
    )
    assert kwargs["output_type"] == "pil"


def test_unknown_family_guidance_falls_back_to_policy_default() -> None:
    req = GenerationRequest(prompt="a boat", modality=Modality.VIDEO)
    policy = scheduler_for("wan")
    kwargs = t2v.request_to_video_kwargs(
        req, policy, width=832, height=480, num_frames=81, model_id="some-future-model"
    )
    assert kwargs["guidance_scale"] == policy.default_guidance


def test_request_to_video_kwargs_respects_request_overrides() -> None:
    req = GenerationRequest(
        prompt="a boat",
        modality=Modality.VIDEO,
        negative_prompt="blurry",
        steps=12,
    )
    kwargs = t2v.request_to_video_kwargs(
        req, scheduler_for("wan"), width=832, height=480, num_frames=81, model_id="wan21-1.3b"
    )
    assert kwargs["num_inference_steps"] == 12
    assert kwargs["negative_prompt"] == "blurry"


def test_request_to_i2v_kwargs_uses_policy_defaults() -> None:
    req = GenerationRequest(prompt="animate this still", modality=Modality.VIDEO)
    policy = scheduler_for("wan")
    kwargs = i2v_mod.request_to_i2v_kwargs(req, policy, width=832, height=480, num_frames=81)
    assert kwargs["num_inference_steps"] == policy.default_steps
    assert kwargs["prompt"] == "animate this still"
    assert "image" not in kwargs  # image is passed separately by the caller


def test_text_to_video_requires_video_modality() -> None:
    req = GenerationRequest(prompt="a red cube")  # default modality is IMAGE
    with pytest.raises(ValueError, match="modality"):
        t2v.text_to_video(req)


def test_text_to_video_rejects_unknown_model_id() -> None:
    req = GenerationRequest(prompt="a red cube", modality=Modality.VIDEO, model_id="sdxl-base")
    with pytest.raises(ValueError, match="not a text_to_video model"):
        t2v.text_to_video(req)


def test_image_to_video_requires_video_modality() -> None:
    req = GenerationRequest(prompt="animate")  # default modality is IMAGE
    with pytest.raises(ValueError, match="modality"):
        i2v_mod.image_to_video(req, "some-sha-or-path")


# ── mp4-vs-frames encode fallback ─────────────────────────────────────────────
def _tiny_frames(n: int = 3) -> list[Any]:
    from PIL import Image

    return [Image.new("RGB", (4, 4), (10 * i, 20, 30)) for i in range(n)]


def test_frames_to_media_falls_back_to_png_zip_when_mp4_unavailable(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(t2v, "mp4_export_available", lambda: False)
    data, ext, method = t2v.frames_to_media(_tiny_frames(), fps=16)
    assert method == "png-frames-zip"
    assert ext == "zip"
    # A real zip: PK magic header.
    assert data[:2] == b"PK"


def test_frames_to_media_takes_mp4_path_when_available(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(t2v, "mp4_export_available", lambda: True)
    monkeypatch.setattr(t2v, "_export_mp4", lambda frames, fps: (b"fake-mp4-bytes", "mp4", "mp4"))
    data, ext, method = t2v.frames_to_media(_tiny_frames(), fps=16)
    assert method == "mp4"
    assert ext == "mp4"
    assert data == b"fake-mp4-bytes"


def test_mp4_export_available_is_bool() -> None:
    assert isinstance(t2v.mp4_export_available(), bool)


# ── offload posture / scheduler policy for the video families ────────────────
def test_video_families_take_the_group_offload_rung() -> None:
    # The binding constraint is the TEXT ENCODER, not the transformer: umt5-xxl is
    # 5.68B / 10.58 GiB at bf16 vs an 11.63 GiB card, so accel.py's default
    # offload="model" rung OOMs inside the text encoder for BOTH Wan tiers. fp8 —
    # the lever that would drop it a rung — is structurally unavailable on the
    # transformers T5/UMT5 tower (its DenseGatedActDense casts activations to the
    # weight's *storage* dtype). Hence the group rung.
    from lab.diffusion.accel import accel_for

    for family in ("wan", "ltx"):
        policy = accel_for(family)
        assert policy.offload == "group"
        assert policy.group_offload_type == "leaf_level"
        assert policy.group_use_stream is True


def test_video_families_never_take_the_fp8_rung() -> None:
    """fp8 is STRUCTURALLY unavailable on the T5/UMT5 text towers these families use.

    transformers' T5/UMT5 ``DenseGatedActDense.forward`` casts activations to the
    weight's *storage* dtype (fp8) while the casting hook upcasts the weight to
    bf16 — ``F.linear(fp8, bf16)`` then dies on a dtype mismatch. So naming a text
    tower in ``layerwise_fp8`` here would CRASH the load, not merely slow it: this
    is a correctness guard, not a tuning preference.
    """
    from lab.diffusion.accel import accel_for

    for family in ("wan", "ltx"):
        assert accel_for(family).layerwise_fp8 == ()


def test_wan_and_ltx_keep_their_native_scheduler() -> None:
    # Without a wan/ltx entry, scheduler_for() falls back to _FLOW_EULER, which
    # would swap Wan's UniPC (flow_shift=5.0) for a generic FlowMatchEuler and
    # silently drop the shift — Wan's most quality-critical knob. The
    # scheduler_class=None sentinel is what keeps the pipeline's own scheduler.
    for family in ("wan", "ltx"):
        assert scheduler_for(family).scheduler_class is None


def test_wan_and_ltx_carry_their_native_decode_surface() -> None:
    assert scheduler_for("wan").default_guidance == 5.0
    assert scheduler_for("wan").default_steps == 20
    # The LTX distill is CFG-free: any CFG > 1 doubles cost and degrades output.
    assert scheduler_for("ltx").default_guidance == 1.0
    assert scheduler_for("ltx").default_steps == 8


# ── VAE memory savers must reach the COMPONENT (video pipes lack the shim) ────
class _FakeVae:
    def __init__(self) -> None:
        self.tiling = False
        self.slicing = False

    def enable_tiling(self) -> None:
        self.tiling = True

    def enable_slicing(self) -> None:
        self.slicing = True


class _FakeVideoPipe:
    """A video pipeline: has a VAE, but NO pipeline-level enable_vae_* shim —
    exactly like WanPipeline / LTXPipeline on diffusers 0.39."""

    def __init__(self) -> None:
        self.vae = _FakeVae()


def test_apply_accel_reaches_the_vae_component_when_the_shim_is_absent() -> None:
    """The OOM-after-sampling fix: video pipes have no pipeline-level enable_vae_*.

    Guarding on ``hasattr(pipe, "enable_vae_tiling")`` silently skipped tiling for
    every video model, and the untiled temporal decode then tried 7.71 GiB in one
    block — failing AFTER sampling had already succeeded.
    """
    from lab.diffusion.accel import accel_for, apply_accel

    pipe = _FakeVideoPipe()
    assert not hasattr(pipe, "enable_vae_tiling")  # the gap this fallback covers
    applied = apply_accel(pipe, accel_for("wan"))

    assert pipe.vae.tiling is True
    assert pipe.vae.slicing is True
    assert "vae_component:tiling" in applied
    assert "vae_component:slicing" in applied


def test_apply_accel_prefers_the_pipeline_shim_when_present() -> None:
    """An image pipeline keeps the pipeline-level route (no behaviour change)."""
    from lab.diffusion.accel import accel_for, apply_accel

    class _ImagePipe:
        def __init__(self) -> None:
            self.vae = _FakeVae()
            self.calls: list[str] = []

        def enable_vae_tiling(self) -> None:
            self.calls.append("tiling")

        def enable_vae_slicing(self) -> None:
            self.calls.append("slicing")

    pipe = _ImagePipe()
    applied = apply_accel(pipe, accel_for("sdxl"))

    assert pipe.calls == ["slicing", "tiling"]
    assert "vae_tiling" in applied
    assert "vae_slicing" in applied
    # The component fallback must NOT also fire — one route only.
    assert pipe.vae.tiling is False
    assert not any(step.startswith("vae_component:") for step in applied)


def test_apply_accel_vae_savers_are_a_noop_without_a_vae() -> None:
    from lab.diffusion.accel import AccelPolicy, apply_accel

    class _NoVae:
        vae = None

    applied = apply_accel(_NoVae(), AccelPolicy(family="mystery", offload="none"))
    assert not any("vae" in step for step in applied)


# ── frame normalization (pipelines emit float32 ndarray, not PIL) ────────────
def test_frames_to_media_zip_fallback_accepts_numpy_float_frames(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # The real pipelines default to output_type="np" -> float32 [0,1] ndarray.
    # Before normalization this crashed the zip fallback with AttributeError.
    np = pytest.importorskip("numpy")
    monkeypatch.setattr(t2v, "mp4_export_available", lambda: False)
    frames = [np.zeros((4, 4, 3), dtype=np.float32) + 0.5 for _ in range(3)]
    data, ext, method = t2v.frames_to_media(frames, fps=16)
    assert method == "png-frames-zip"
    assert ext == "zip"
    assert data[:2] == b"PK"


def test_normalize_frames_scales_float_to_uint8_and_passes_pil_through() -> None:
    np = pytest.importorskip("numpy")
    from PIL import Image

    out = t2v._normalize_frames([np.ones((2, 2, 3), dtype=np.float32)])
    assert out[0].getpixel((0, 0)) == (255, 255, 255)  # 1.0 -> 255, not 1

    pil = Image.new("RGB", (2, 2), (7, 8, 9))
    assert t2v._normalize_frames([pil])[0] is pil  # already PIL: untouched


# ── i2v source resolution (path vs stored sha) ───────────────────────────────
def test_resolve_source_image_from_path(tmp_path: Path) -> None:
    from PIL import Image

    src = tmp_path / "still.png"
    Image.new("RGB", (8, 8), (1, 2, 3)).save(src)

    store = ArtifactStore(root=tmp_path / "store")
    image, parent_sha = i2v_mod.resolve_source_image(str(src), store=store)
    assert image.size == (8, 8)
    assert parent_sha is None  # a bare path has no gen_artifacts row to link


def test_resolve_source_image_from_stored_sha(tmp_path: Path) -> None:
    from PIL import Image

    store = ArtifactStore(root=tmp_path / "store")
    data = b"not-really-a-png-but-unique-bytes-1"
    record = store.store_bytes(data, "image", "png", width=4, height=4)
    # Write real PNG bytes at the content-addressed path so PIL can open it.
    Image.new("RGB", (4, 4), (0, 0, 0)).save(record.path)

    image, parent_sha = i2v_mod.resolve_source_image(record.sha256, store=store)
    assert image.size == (4, 4)
    assert parent_sha == record.sha256


def test_resolve_source_image_raises_when_not_found(tmp_path: Path) -> None:
    store = ArtifactStore(root=tmp_path / "store")
    with pytest.raises(FileNotFoundError):
        i2v_mod.resolve_source_image("not-a-path-or-sha", store=store)


# ── post-chain skip flags (RIFE + upscale absent) ────────────────────────────
def test_post_chain_flags_both_stages_skipped_when_deps_absent(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(video_post, "rife_available", lambda: False)
    monkeypatch.setattr(video_post, "realesrgan_video_available", lambda: False)
    monkeypatch.setattr(t2v, "mp4_export_available", lambda: False)  # deterministic zip fallback

    store = ArtifactStore(root=tmp_path / "store")
    result = video_post.run_post_chain(
        _tiny_frames(), fps=16, width=4, height=4, store=store, cert_dir=str(tmp_path / "cert")
    )

    interpolate_step = next(s for s in result.steps if s.step == "interpolate")
    upscale_step = next(s for s in result.steps if s.step == "upscale")
    assert interpolate_step.method == "skipped"
    assert not interpolate_step.ran
    assert "RIFE" in interpolate_step.detail
    assert upscale_step.method == "skipped"
    assert not upscale_step.ran
    assert "RealESRGAN" in upscale_step.detail
    # The chain still persists the (unmodified) frames — never a silent drop.
    assert result.sha256 is not None
    assert result.fps == 16  # unchanged: no successful interpolation to double it


def test_post_chain_honours_disabled_stages_without_probing_deps(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    # If either probe were called and returned True, the chain would try to run
    # the (unavailable) heavy path and blow up — assert neither probe fires.
    def _boom() -> bool:
        raise AssertionError("dependency probe must not run when the stage is disabled")

    monkeypatch.setattr(video_post, "rife_available", _boom)
    monkeypatch.setattr(video_post, "realesrgan_video_available", _boom)
    monkeypatch.setattr(t2v, "mp4_export_available", lambda: False)

    store = ArtifactStore(root=tmp_path / "store")
    result = video_post.run_post_chain(
        _tiny_frames(),
        fps=16,
        width=4,
        height=4,
        store=store,
        cert_dir=str(tmp_path / "cert"),
        interpolate=False,
        upscale=False,
    )
    assert [s.detail for s in result.steps] == ["interpolate=False", "upscale=False"]
    assert result.sha256 is not None


def test_rife_available_is_bool() -> None:
    assert isinstance(video_post.rife_available(), bool)


def test_post_chain_degrades_when_rife_is_importable_but_unusable(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """An installed-but-broken RIFE must skip, not crash the whole chain.

    Not hypothetical: rife-ncnn-vulkan-python 1.2.1 builds and imports on this box
    (with swig 4.3.1 present) but its SWIG binding rejects its own documented
    ``Rife(gpuid=0)`` ctor. ``rife_available()`` is a find_spec probe, so it
    returns True — and the whole post-process would die inside an optional stage,
    after sampling has already been paid for.
    """

    def _broken(_frames: list[Any]) -> list[Any]:
        raise TypeError("in method 'new_RifeWrapped', argument 4 of type 'bool'")

    monkeypatch.setattr(video_post, "rife_available", lambda: True)
    monkeypatch.setattr(video_post, "_rife_interpolate", _broken)

    frames = _tiny_frames()
    out_frames, out_fps, step = video_post._run_rife(frames, 16)

    assert out_frames == frames  # untouched — the clip survives
    assert out_fps == 16  # not doubled: no interpolation happened
    assert step.ran is False
    assert step.method == "skipped"
    assert "unusable" in step.detail
    assert "new_RifeWrapped" in step.detail  # the real cause, not "not installed"


def test_realesrgan_video_available_is_bool() -> None:
    assert isinstance(video_post.realesrgan_video_available(), bool)


def test_seedvr2_available_is_bool_and_false_today() -> None:
    # No PyPI wheel exists for seedvr2 (verified 2026-07-15); this is a real,
    # not mocked, assertion about the current environment.
    assert video_post.seedvr2_available() is False


# ── lineage edge creation (persist_video → gen_lineage insert) ───────────────
class _FakeCursor:
    def __init__(self, calls: list[tuple[str, tuple[Any, ...]]], parent_id: int) -> None:
        self._calls = calls
        self._parent_id = parent_id

    def execute(self, sql: str, args: tuple[Any, ...] = ()) -> None:
        self._calls.append((sql, args))

    def fetchone(self) -> tuple[int]:
        return (self._parent_id,)

    def __enter__(self) -> _FakeCursor:
        return self

    def __exit__(self, *exc: object) -> None:
        return None


class _FakeConn:
    def __init__(self, calls: list[tuple[str, tuple[Any, ...]]], parent_id: int) -> None:
        self._calls = calls
        self._parent_id = parent_id

    def cursor(self) -> _FakeCursor:
        return _FakeCursor(self._calls, self._parent_id)

    def commit(self) -> None:
        pass

    def __enter__(self) -> _FakeConn:
        return self

    def __exit__(self, *exc: object) -> None:
        return None


def _install_fake_pg(
    monkeypatch: pytest.MonkeyPatch, calls: list[tuple[str, tuple[Any, ...]]], parent_id: int = 7
) -> None:
    import lab.core.pg_pool as pg_pool

    @contextlib.contextmanager
    def _fake_pg_connection() -> Any:
        yield _FakeConn(calls, parent_id)

    monkeypatch.setattr(pg_pool, "pg_connection", _fake_pg_connection)


def test_persist_video_records_lineage_edge_when_parent_given(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    store = ArtifactStore(root=tmp_path / "store")
    monkeypatch.setattr(store, "insert_row", lambda record: 42)

    calls: list[tuple[str, tuple[Any, ...]]] = []
    _install_fake_pg(monkeypatch, calls, parent_id=7)

    sha = t2v.persist_video(
        b"fake-mp4-bytes",
        "mp4",
        store=store,
        generator_model="wan22-ti2v-5b:i2v:mp4",
        prompt="a cat surfing",
        width=832,
        height=480,
        duration_sec=5.0,
        cert_dir=str(tmp_path / "cert"),
        edge_kind="i2v",
        parent_sha="deadbeef" * 8,
    )
    assert sha is not None
    select_calls = [c for c in calls if c[0].startswith("SELECT id FROM gen_artifacts")]
    insert_calls = [c for c in calls if "INSERT INTO gen_lineage" in c[0]]
    assert len(select_calls) == 1
    assert select_calls[0][1] == ("deadbeef" * 8,)
    assert len(insert_calls) == 1
    assert insert_calls[0][1] == (42, 7, "i2v")


def test_persist_video_skips_lineage_when_no_parent(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    store = ArtifactStore(root=tmp_path / "store")
    monkeypatch.setattr(store, "insert_row", lambda record: 42)

    calls: list[tuple[str, tuple[Any, ...]]] = []
    _install_fake_pg(monkeypatch, calls)

    sha = t2v.persist_video(
        b"fake-mp4-bytes-2",
        "mp4",
        store=store,
        generator_model="wan22-ti2v-5b:t2v:mp4",
        prompt="a cat surfing",
        width=832,
        height=480,
        duration_sec=5.0,
        cert_dir=str(tmp_path / "cert"),
    )
    assert sha is not None
    assert calls == []  # no parent_sha -> no lineage query/insert attempted


def test_persist_video_skips_lineage_when_parent_not_found(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    store = ArtifactStore(root=tmp_path / "store")
    monkeypatch.setattr(store, "insert_row", lambda record: 99)

    calls: list[tuple[str, tuple[Any, ...]]] = []

    import lab.core.pg_pool as pg_pool

    class _NoRowCursor(_FakeCursor):
        def fetchone(self) -> None:  # type: ignore[override]
            return None

    class _NoRowConn(_FakeConn):
        def cursor(self) -> _NoRowCursor:
            return _NoRowCursor(self._calls, 0)

    @contextlib.contextmanager
    def _fake_pg_connection() -> Any:
        yield _NoRowConn(calls, 0)

    monkeypatch.setattr(pg_pool, "pg_connection", _fake_pg_connection)

    sha = t2v.persist_video(
        b"fake-mp4-bytes-3",
        "mp4",
        store=store,
        generator_model="wan22-ti2v-5b:t2v:mp4",
        prompt="a cat surfing",
        width=832,
        height=480,
        duration_sec=5.0,
        cert_dir=str(tmp_path / "cert"),
        edge_kind="upscale",
        parent_sha="unknown-parent-sha",
    )
    assert sha is not None  # the artifact still persists
    insert_calls = [c for c in calls if "INSERT INTO gen_lineage" in c[0]]
    assert insert_calls == []  # no parent row found -> no lineage edge written
