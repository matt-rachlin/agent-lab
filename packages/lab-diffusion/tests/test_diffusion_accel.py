"""Acceleration policy-table tests (acceleration.md). Pure, CPU-only, no torch."""

from __future__ import annotations

from lab.diffusion.accel import (
    _TRANSFORMERS_SKIP_PATTERN,
    AccelPolicy,
    _apply_layerwise_fp8,
    accel_for,
    apply_accel,
    supports_teacache,
)


def test_sdxl_is_unet_no_teacache_offload_on() -> None:
    policy = accel_for("sdxl")
    assert policy.attention_backend == "sdpa"  # Ampere workhorse
    assert policy.teacache is False  # UNet, not DiT
    assert policy.offload == "model"
    assert policy.torch_compile is False  # opt-in only (process-per-job)


def test_dit_families_request_teacache() -> None:
    for family in ("flux", "sana", "z-image"):
        assert accel_for(family).teacache is True


def test_flux_uses_model_offload_without_fp8() -> None:
    # CHANGED 2026-07-15 (was: asserted offload == "group"). FLUX's largest
    # component is the T5-XXL tower at 9.52 GB, which fits the 11.63 GiB card, so
    # the component-level rung is reachable — measured 88.3 s -> 62.5 s with a
    # BIT-IDENTICAL artifact sha. No fp8: FLUX does not need it to fit, and its
    # GGUF transformer must never be cast on top of its own quantization.
    policy = accel_for("flux")
    assert policy.offload == "model"
    assert policy.layerwise_fp8 == ()


def test_sana_uses_model_offload() -> None:
    # Sana-Sprint is a small distilled DiT; plain model offload fits on 12 GB.
    assert accel_for("sana").offload == "model"


def test_zimage_uses_fp8_and_model_offload() -> None:
    # CHANGED 2026-07-15 (was: asserted group/leaf_level/use_stream — "BUG B").
    # BUG B's premise still holds: Z-Image's transformer is 12.31 GB at bf16 and
    # genuinely OOMs component-level offload (re-verified). But leaf-level group
    # offload fixed that by streaming weights every step — 49.3 s/img while using
    # only 4.9 GB of a 12 GB card. fp8 STORAGE casting attacks the real constraint
    # (transformer 12.31 -> ~6.2 GB), which makes the cheap rung fit: 26.3 s/img
    # @ 8.2 GB, VQAScore unchanged at 0.962. Both towers are cast because each
    # crosses PCIe once per generation under model offload.
    policy = accel_for("z-image")
    assert policy.offload == "model"
    assert policy.layerwise_fp8 == ("transformer", "text_encoder")


def test_zimage_fp8_cast_set_excludes_the_vae() -> None:
    # The VAE is precision-critical for decode and only ~0.17 GB: casting it buys
    # no headroom and risks artifacts.
    assert "vae" not in accel_for("z-image").layerwise_fp8


def test_sd3_keeps_the_conservative_group_rung() -> None:
    # CHANGED 2026-07-15 (was: test_sd3_maps_to_flux_dit_posture, asserting sd3
    # inherits flux's posture). Flux moved to the model rung on the strength of a
    # measurement of *Flux's* components; sd3 has no arm in EXP-080 and nothing
    # has measured it here, so it keeps the conservative rung rather than
    # inheriting a posture that was justified by another family's numbers.
    policy = accel_for("sd3")
    assert isinstance(policy, AccelPolicy)
    assert policy.teacache is True
    assert policy.offload == "group"
    assert policy.layerwise_fp8 == ()


def test_truly_unknown_family_defaults_to_model_offload() -> None:
    # A family absent from the table gets the conservative model-offload default,
    # and crucially NO fp8: an unmeasured family must not inherit a cast set that
    # was justified by another model's component sizes.
    policy = accel_for("totally-new-model")
    assert isinstance(policy, AccelPolicy)
    assert policy.offload == "model"
    assert policy.layerwise_fp8 == ()


def test_supports_teacache_false_without_hook() -> None:
    # diffusers 0.39 (and the torch-less gate) ship no first-party TeaCache hook.
    assert supports_teacache() is False


class _FakePipe:
    """Records which enable_* methods apply_accel invoked."""

    def __init__(self, *, has_group: bool = False) -> None:
        self.calls: list[str] = []
        self._has_group = has_group
        self.group_kwargs: dict[str, object] = {}
        self.moved_to: str | None = None

    def to(self, device: str) -> None:
        self.moved_to = device
        self.calls.append(f"to:{device}")

    def enable_vae_slicing(self) -> None:
        self.calls.append("vae_slicing")

    def enable_vae_tiling(self) -> None:
        self.calls.append("vae_tiling")

    def enable_model_cpu_offload(self) -> None:
        self.calls.append("cpu_offload")

    def enable_group_offload(
        self,
        onload_device: str = "cuda",
        offload_type: str = "block_level",
        use_stream: bool = False,
        num_blocks_per_group: int | None = None,
        offload_to_disk_path: str | None = None,
    ) -> None:
        if not self._has_group:
            raise RuntimeError("group offload unsupported for this module layout")
        # Record the resolved posture so tests can assert leaf-level + stream.
        self.group_kwargs = {
            "onload_device": onload_device,
            "offload_type": offload_type,
            "use_stream": use_stream,
        }
        self.calls.append("group_offload")


def test_apply_accel_sdxl_uses_cpu_offload() -> None:
    pipe = _FakePipe()
    applied = apply_accel(pipe, accel_for("sdxl"))
    assert "vae_tiling" in applied
    assert "vae_slicing" in applied
    assert "cpu_offload" in applied
    assert "group_offload" not in applied


def test_apply_accel_group_offload_falls_back_when_unsupported() -> None:
    # CHANGED 2026-07-15: vehicle moved flux -> sd3, because flux no longer
    # requests the group rung. The fallback behaviour under test is unchanged.
    pipe = _FakePipe(has_group=False)
    applied = apply_accel(pipe, accel_for("sd3"))
    assert "cpu_offload" in applied
    assert "group_offload" not in applied


def test_apply_accel_group_offload_used_when_supported() -> None:
    # CHANGED 2026-07-15: vehicle moved flux -> sd3 (see above).
    pipe = _FakePipe(has_group=True)
    applied = apply_accel(pipe, accel_for("sd3"))
    assert "group_offload" in applied
    assert "cpu_offload" not in applied


def test_apply_accel_group_offload_leaf_stream_kwargs() -> None:
    # CHANGED 2026-07-15: vehicle moved z-image -> sd3. The group rung is still
    # the fallback for a family that needs it, and must still reach the pipe as
    # leaf-level + streamed — block_level is deliberately never requested (it
    # measured both slower and hungrier than leaf_level on this card).
    pipe = _FakePipe(has_group=True)
    applied = apply_accel(pipe, accel_for("sd3"))
    assert "group_offload" in applied
    assert pipe.group_kwargs["offload_type"] == "leaf_level"
    assert pipe.group_kwargs["use_stream"] is True
    assert pipe.group_kwargs["onload_device"] == "cuda"


def test_apply_accel_offload_none_makes_pipe_resident() -> None:
    # The "none" rung must move the pipeline onto the card itself: the backend
    # never calls .to("cuda"), so without this the pipeline would silently sample
    # on the CPU (correct output, catastrophic latency).
    pipe = _FakePipe()
    applied = apply_accel(pipe, AccelPolicy(family="x", offload="none"))
    assert "resident_cuda" in applied
    assert pipe.moved_to == "cuda"
    assert "cpu_offload" not in applied


def test_apply_accel_no_residency_move_under_an_offload_posture() -> None:
    # .to("cuda") must NOT fight the accelerate hooks an offload posture installs.
    pipe = _FakePipe()
    apply_accel(pipe, AccelPolicy(family="x", offload="model"))
    assert pipe.moved_to is None


def test_apply_accel_skips_missing_methods() -> None:
    class _Bare:
        pass

    # A pipeline missing every enable_* method must not raise.
    assert apply_accel(_Bare(), accel_for("sdxl")) == []


# ── fp8 layerwise casting ────────────────────────────────────────────────────
# These stay torch-free (the gate venv has no torch): _apply_layerwise_fp8 imports
# torch lazily and returns [] when it is absent, so the cast is asserted at the
# policy level here and on the real path by the measured runs in the module docs.


def test_fp8_helper_is_a_noop_without_a_cast_set() -> None:
    # An empty layerwise_fp8 must short-circuit BEFORE importing torch — this is
    # what keeps accel.py importable in the torch-less gate venv.
    assert _apply_layerwise_fp8(_FakePipe(), AccelPolicy(family="x")) == []


def test_fp8_cast_set_is_per_family_and_explicit() -> None:
    # The cast set is a table decision, never inferred at the call site: a family
    # is cast only where a measurement showed it must shrink to reach a rung.
    assert accel_for("z-image").layerwise_fp8 == ("transformer", "text_encoder")
    assert accel_for("flux").layerwise_fp8 == ()
    assert accel_for("sdxl").layerwise_fp8 == ()
    assert accel_for("sana").layerwise_fp8 == ()


def test_transformers_skip_pattern_covers_t5_shared_embedding() -> None:
    # Regression: T5-XXL (FLUX text_encoder_2) names its embedding "shared", not
    # "embed_tokens". Casting an embedding to fp8 is fatal, not merely lossy —
    # the lookup returns fp8 and the first float op dies with "Promotion for
    # Float8 Types is not supported" (observed 2026-07-15).
    assert "shared" in _TRANSFORMERS_SKIP_PATTERN
    assert "embed_tokens" in _TRANSFORMERS_SKIP_PATTERN
    assert "norm" in _TRANSFORMERS_SKIP_PATTERN
