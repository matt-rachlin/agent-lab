# Model: https://huggingface.co/depth-anything/Depth-Anything-V2-Small-hf
# Revision: 5426e4f0f36572d16453bbda7a8389317b1bef99
# Weight license: Apache-2.0
"""Depth Anything V2 Small relative-depth loader.

The Small checkpoint is the only Apache-licensed tier; the Base/Large/Giant
variants are CC-BY-NC. It emits *relative inverse depth* — higher values are
nearer. The convention is therefore min-max normalize with **no inversion** so
that near is white, matching what a depth ControlNet expects.
"""

from __future__ import annotations

from typing import Any, cast

from lab.vision.loaders.base import Device, ModelLoadError, ModelSpec
from lab.vision.tasks import DepthRequest, DepthResult

from lab.platform.hf_env import pin_hf_cache

SPEC = ModelSpec(
    key="depth-anything-v2-small",
    model_id="depth-anything/Depth-Anything-V2-Small-hf",
    revision="5426e4f0f36572d16453bbda7a8389317b1bef99",
    checkpoint="model.safetensors",
    license_id="apache-2.0",
)


class DepthAnythingLoader:
    """Pinned Depth Anything V2 Small loader implementing the frozen ABI."""

    spec = SPEC

    def __init__(self) -> None:
        self._model: Any | None = None
        self._processor: Any | None = None
        self._device: Device = "cpu"

    @property
    def loaded(self) -> bool:
        return self._model is not None

    def load(self) -> None:
        if self.loaded:
            return
        pin_hf_cache()
        from transformers import AutoImageProcessor, DepthAnythingForDepthEstimation

        try:
            processor = cast(Any, AutoImageProcessor).from_pretrained(
                self.spec.model_id,
                revision=self.spec.revision,
            )
            model = DepthAnythingForDepthEstimation.from_pretrained(
                self.spec.model_id,
                revision=self.spec.revision,
                use_safetensors=True,
                weights_only=True,
            )
        except (OSError, ValueError) as exc:
            raise ModelLoadError(
                f"cannot load {self.spec.model_id}@{self.spec.revision} from "
                f"{self.spec.checkpoint}; pickle fallbacks are forbidden"
            ) from exc
        dynamic_model = cast(Any, model)
        dynamic_model.eval()
        dynamic_model.to("cpu")
        self._model = dynamic_model
        self._processor = processor
        self._device = "cpu"

    def to_device(self, device: Device) -> None:
        model, _ = self._require_loaded()
        model.to(device)
        self._device = device

    def to_cpu(self) -> None:
        if self._model is not None:
            self._model.to("cpu")
        self._device = "cpu"

    def infer(self, request: DepthRequest) -> DepthResult:
        model, processor = self._require_loaded()

        import numpy as np
        import torch
        from PIL import Image

        zeros_like = torch.zeros_like  # pyright: ignore[reportPrivateImportUsage]
        rgb = request.image.convert("RGB")
        inputs = processor(images=rgb, return_tensors="pt").to(self._device)
        with torch.inference_mode():
            outputs = model(**inputs)
        predicted = outputs.predicted_depth
        prediction = torch.nn.functional.interpolate(
            predicted.unsqueeze(1),
            size=(rgb.height, rgb.width),
            mode="bicubic",
            align_corners=False,
        ).squeeze()
        depth = prediction.detach().float().cpu()
        raw_min = float(depth.min().item())
        raw_max = float(depth.max().item())
        raw_mean = float(depth.mean().item())
        span = raw_max - raw_min
        # Relative inverse depth: near is already the larger value, so a plain
        # min-max scale gives near=white with NO inversion (see module docstring).
        normalized = (depth - raw_min) / span if span > 1e-6 else zeros_like(depth)
        array = (normalized.clamp(0.0, 1.0).numpy() * 255.0).round().astype(np.uint8)
        depth_map = Image.fromarray(array, mode="L")
        del inputs, outputs, predicted, prediction, depth
        return DepthResult(
            depth_map=depth_map,
            near_is_white=True,
            min_value=raw_min,
            max_value=raw_max,
            mean_value=raw_mean,
            model=self.spec.model_id,
        )

    def _require_loaded(self) -> tuple[Any, Any]:
        if self._model is None or self._processor is None:
            raise ModelLoadError("Depth Anything loader is not loaded")
        return self._model, self._processor
