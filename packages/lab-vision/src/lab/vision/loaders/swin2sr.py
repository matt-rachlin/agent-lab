# Model: https://huggingface.co/caidas/swin2SR-classical-sr-x4-64
# Revision: c69ef3e2d2ac5777ff4a9f2f5afcd86d20604b7e
# Weight license: Apache-2.0
"""Swin2SR classical x4 super-resolution loader (transformers-native)."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, cast

from lab.vision.loaders._tiling import tiled_upscale
from lab.vision.loaders.base import Device, ModelLoadError, ModelSpec
from lab.vision.tasks import UpscaleRequest, UpscaleResult

from lab.platform.hf_env import pin_hf_cache

if TYPE_CHECKING:
    from PIL.Image import Image as PILImage

SPEC = ModelSpec(
    key="swin2sr-classical-x4-64",
    model_id="caidas/swin2SR-classical-sr-x4-64",
    revision="c69ef3e2d2ac5777ff4a9f2f5afcd86d20604b7e",
    checkpoint="model.safetensors",
    license_id="apache-2.0",
)

SCALE = 4
METHOD = "swin2sr-classical-x4"


class Swin2SRLoader:
    """Pinned Swin2SR x4 loader implementing the frozen ABI."""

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
        from transformers import AutoImageProcessor, Swin2SRForImageSuperResolution

        try:
            processor = cast(Any, AutoImageProcessor).from_pretrained(
                self.spec.model_id,
                revision=self.spec.revision,
            )
            model = Swin2SRForImageSuperResolution.from_pretrained(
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

    def infer(self, request: UpscaleRequest) -> UpscaleResult:
        self._require_loaded()
        image = request.image.convert("RGB")
        enlarged = tiled_upscale(
            image,
            self._upscale_tile,
            scale=SCALE,
            tile=request.tile,
            overlap=request.overlap,
        )
        return UpscaleResult(image=enlarged, scale=SCALE, method=METHOD, model=self.spec.model_id)

    def _upscale_tile(self, tile: PILImage) -> PILImage:
        model, processor = self._require_loaded()

        import numpy as np
        import torch
        from PIL import Image

        inputs = processor(images=tile, return_tensors="pt").to(self._device)
        with torch.inference_mode():
            reconstruction = model(pixel_values=inputs["pixel_values"]).reconstruction
        # The processor pads to a window multiple; drop the padding after x4.
        reconstruction = reconstruction[..., : tile.height * SCALE, : tile.width * SCALE]
        pixels = (
            (
                reconstruction[0].float().clamp(0.0, 1.0).permute(1, 2, 0).detach().cpu().numpy()
                * 255.0
            )
            .round()
            .astype(np.uint8)
        )
        del inputs, reconstruction
        return Image.fromarray(pixels, mode="RGB")

    def _require_loaded(self) -> tuple[Any, Any]:
        if self._model is None or self._processor is None:
            raise ModelLoadError("Swin2SR loader is not loaded")
        return self._model, self._processor
