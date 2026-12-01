# Model: https://huggingface.co/ZhengPeng7/BiRefNet_dynamic
# Revision: 280306042f57b7a33854319da62fd86aaa89ec4c
# Weight license: MIT
"""Pinned, pickle-free, remote-code-free BiRefNet_dynamic cutout loader.

BiRefNet is the background-removal / dichotomous-segmentation backbone (Swin-v1-L
encoder + ASPP-deformable decoder). The Hub repo carries the ``custom_code`` tag,
so ``AutoModelForImageSegmentation.from_pretrained(..., trust_remote_code=True)``
would execute ``birefnet.py`` fetched from the Hub at load. Instead the modeling
code is vendored verbatim at the pinned revision in ``_birefnet_arch`` and only the
pinned ``model.safetensors`` (fp16) is downloaded and ``load_file``-d — no remote
code, no ``.pth``, no pickle. See ``docs/plans/vision-toolbox-2026-07-15.md``.

Output: a single-channel alpha matte at the input image's native resolution,
composited onto the original RGB to yield an RGBA cutout. The forward runs in
fp16 on CUDA (the official inference default) to stay inside the 12 GB budget.
"""

from __future__ import annotations

from typing import Any, cast

from lab.vision.loaders.base import Device, ModelLoadError, ModelSpec
from lab.vision.tasks import RemoveBackgroundRequest, RemoveBackgroundResult

from lab.platform.hf_env import pin_hf_cache

SPEC = ModelSpec(
    key="birefnet-dynamic",
    model_id="ZhengPeng7/BiRefNet_dynamic",
    revision="280306042f57b7a33854319da62fd86aaa89ec4c",
    checkpoint="model.safetensors",
    license_id="mit",
)

METHOD = "birefnet-dynamic"
# ImageNet normalization — matches the repo's ImagePreprocessor exactly.
_MEAN = (0.485, 0.456, 0.406)
_STD = (0.229, 0.224, 0.225)
_STRIDE = 32  # BiRefNet requires each input side to be a multiple of 32.


def _work_size(width: int, height: int, max_side: int) -> tuple[int, int]:
    """Scale so the longest side is <= ``max_side``, then floor each side to /32.

    BiRefNet_dynamic accepts arbitrary resolutions (each a multiple of 32). Native
    size maximizes matte detail but scales VRAM with pixel count, so the working
    resolution is capped for the 12 GB card; the alpha is resized back to native.
    """
    longest = max(width, height)
    scale = min(1.0, max_side / longest) if longest > 0 else 1.0

    def _floor32(value: float) -> int:
        return max(_STRIDE, (round(value * scale) // _STRIDE) * _STRIDE)

    return _floor32(width), _floor32(height)


def _build_network() -> Any:
    """Construct the vendored BiRefNet (Swin-L backbone, no pretrained download)."""
    from lab.vision.loaders._birefnet_arch import BiRefNet

    # BiRefNet is vendored/untyped (see _birefnet_arch); the constructed object is
    # handled as Any throughout the loader, exactly like esrgan's inline RRDBNet.
    build = cast(Any, BiRefNet)
    return build(bb_pretrained=False)


class BiRefNetLoader:
    """Pinned BiRefNet_dynamic cutout loader implementing the frozen ABI."""

    spec = SPEC

    def __init__(self) -> None:
        self._model: Any | None = None
        self._device: Device = "cpu"

    @property
    def loaded(self) -> bool:
        return self._model is not None

    def load(self) -> None:
        if self.loaded:
            return
        pin_hf_cache()
        from huggingface_hub import hf_hub_download
        from safetensors.torch import load_file

        try:
            path = hf_hub_download(
                self.spec.model_id,
                self.spec.checkpoint,
                revision=self.spec.revision,
            )
            model = _build_network()
            model.load_state_dict(load_file(path, device="cpu"), strict=True)
        except (OSError, ValueError, RuntimeError) as exc:
            raise ModelLoadError(
                f"cannot load {self.spec.model_id}@{self.spec.revision} from "
                f"{self.spec.checkpoint}; pickle/remote-code fallbacks are forbidden"
            ) from exc
        dynamic_model = cast(Any, model)
        dynamic_model.eval()
        dynamic_model.requires_grad_(False)
        # fp16 halves the ~440 MB weight footprint and the activation cost; int64
        # index buffers (swin relative_position_index) are left untouched by half().
        dynamic_model.half()
        dynamic_model.to("cpu")
        self._model = dynamic_model
        self._device = "cpu"

    def to_device(self, device: Device) -> None:
        model = self._require_loaded()
        model.to(device)
        self._device = device

    def to_cpu(self) -> None:
        if self._model is not None:
            self._model.to("cpu")
        self._device = "cpu"

    def infer(self, request: RemoveBackgroundRequest) -> RemoveBackgroundResult:
        model = self._require_loaded()

        import numpy as np
        import torch
        from PIL import Image

        image = request.image.convert("RGB")
        width, height = image.size
        work_w, work_h = _work_size(width, height, request.resolution)
        resized = image.resize((work_w, work_h), Image.Resampling.BILINEAR)

        array = np.asarray(resized, dtype=np.float32) / 255.0
        tensor = (
            torch.from_numpy(array)  # pyright: ignore[reportPrivateImportUsage]
            .permute(2, 0, 1)
            .unsqueeze(0)
        )
        mean = torch.tensor(_MEAN, dtype=torch.float32).view(1, 3, 1, 1)  # pyright: ignore[reportPrivateImportUsage]
        std = torch.tensor(_STD, dtype=torch.float32).view(1, 3, 1, 1)  # pyright: ignore[reportPrivateImportUsage]
        tensor = ((tensor - mean) / std).to(self._device).half()

        with torch.inference_mode():
            logits = model(tensor)[-1]
            probs = logits.sigmoid()
        matte = probs[0, 0].float().clamp(0.0, 1.0).detach().cpu().numpy()
        del tensor, logits, probs

        alpha_small = Image.fromarray(
            (matte * 255.0).round().clip(0, 255).astype(np.uint8), mode="L"
        )
        alpha = alpha_small.resize((width, height), Image.Resampling.BILINEAR)
        alpha_mean = float(np.asarray(alpha, dtype=np.float32).mean() / 255.0)

        cutout = image.copy()
        cutout.putalpha(alpha)
        return RemoveBackgroundResult(
            image=cutout,
            alpha_mean=alpha_mean,
            method=METHOD,
            model=self.spec.model_id,
        )

    def _require_loaded(self) -> Any:
        if self._model is None:
            raise ModelLoadError("BiRefNet loader is not loaded")
        return self._model
