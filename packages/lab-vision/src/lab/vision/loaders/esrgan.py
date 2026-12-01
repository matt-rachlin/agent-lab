# Model: https://huggingface.co/Comfy-Org/Real-ESRGAN_repackaged
# Revision: 612512cf5dfee6e3fda729e422318ebb373e04a1
# Weight license: BSD-3-Clause
"""Direct, pickle-free Real-ESRGAN x4plus loader.

The small RRDBNet here is the Real-ESRGAN x4plus inference architecture; only the
pinned ``RealESRGAN_x4plus.safetensors`` state dict is downloaded and loaded, so
there is no ``realesrgan`` / ``basicsr`` import (both hard-break on torch 2.9) and
no ``.pth`` fetch. This replaces the silent PIL-lanczos fallback outright.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, cast

from lab.vision.loaders._tiling import tiled_upscale
from lab.vision.loaders.base import Device, ModelLoadError, ModelSpec
from lab.vision.tasks import UpscaleRequest, UpscaleResult

from lab.platform.hf_env import pin_hf_cache

if TYPE_CHECKING:
    from PIL.Image import Image as PILImage

SPEC = ModelSpec(
    key="real-esrgan-x4plus",
    model_id="Comfy-Org/Real-ESRGAN_repackaged",
    revision="612512cf5dfee6e3fda729e422318ebb373e04a1",
    checkpoint="RealESRGAN_x4plus.safetensors",
    license_id="bsd-3-clause",
)

SCALE = 4
METHOD = "realesrgan-x4plus"


def _build_network() -> Any:
    """Construct the RRDBNet whose keys match the repackaged x4plus state dict."""
    import torch
    from torch import nn
    from torch.nn import functional as functional

    cat = torch.cat  # pyright: ignore[reportPrivateImportUsage]

    class ResidualDenseBlock(nn.Module):
        def __init__(self, channels: int = 64, growth: int = 32) -> None:
            super().__init__()
            self.conv1 = nn.Conv2d(channels, growth, 3, 1, 1)
            self.conv2 = nn.Conv2d(channels + growth, growth, 3, 1, 1)
            self.conv3 = nn.Conv2d(channels + growth * 2, growth, 3, 1, 1)
            self.conv4 = nn.Conv2d(channels + growth * 3, growth, 3, 1, 1)
            self.conv5 = nn.Conv2d(channels + growth * 4, channels, 3, 1, 1)
            self.activation = nn.LeakyReLU(negative_slope=0.2, inplace=True)

        def forward(self, value: Any) -> Any:
            x1 = self.activation(self.conv1(value))
            x2 = self.activation(self.conv2(cat((value, x1), dim=1)))
            x3 = self.activation(self.conv3(cat((value, x1, x2), dim=1)))
            x4 = self.activation(self.conv4(cat((value, x1, x2, x3), dim=1)))
            x5 = self.conv5(cat((value, x1, x2, x3, x4), dim=1))
            return value + x5 * 0.2

    class RRDB(nn.Module):
        def __init__(self) -> None:
            super().__init__()
            self.rdb1 = ResidualDenseBlock()
            self.rdb2 = ResidualDenseBlock()
            self.rdb3 = ResidualDenseBlock()

        def forward(self, value: Any) -> Any:
            return value + self.rdb3(self.rdb2(self.rdb1(value))) * 0.2

    class RRDBNet(nn.Module):
        def __init__(self) -> None:
            super().__init__()
            self.conv_first = nn.Conv2d(3, 64, 3, 1, 1)
            self.body = nn.Sequential(*(RRDB() for _ in range(23)))
            self.conv_body = nn.Conv2d(64, 64, 3, 1, 1)
            self.conv_up1 = nn.Conv2d(64, 64, 3, 1, 1)
            self.conv_up2 = nn.Conv2d(64, 64, 3, 1, 1)
            self.conv_hr = nn.Conv2d(64, 64, 3, 1, 1)
            self.conv_last = nn.Conv2d(64, 3, 3, 1, 1)
            self.activation = nn.LeakyReLU(negative_slope=0.2, inplace=True)

        def forward(self, value: Any) -> Any:
            features = self.conv_first(value)
            features = features + self.conv_body(self.body(features))
            features = self.activation(
                self.conv_up1(functional.interpolate(features, scale_factor=2, mode="nearest"))
            )
            features = self.activation(
                self.conv_up2(functional.interpolate(features, scale_factor=2, mode="nearest"))
            )
            return self.conv_last(self.activation(self.conv_hr(features)))

    return RRDBNet()


class RealEsrganLoader:
    """Pinned Real-ESRGAN x4plus loader implementing the frozen ABI."""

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
                f"{self.spec.checkpoint}; pickle fallbacks are forbidden"
            ) from exc
        dynamic_model = cast(Any, model)
        dynamic_model.eval()
        dynamic_model.requires_grad_(False)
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
        model = self._require_loaded()

        import numpy as np
        import torch
        from PIL import Image

        # Real-ESRGAN's reference RRDBNet consumes and emits OpenCV BGR order;
        # convert at this boundary so the PIL RGB contract is preserved.
        array = np.asarray(tile, dtype=np.float32)[..., ::-1].copy() / 255.0
        tensor = (
            torch.from_numpy(array)  # pyright: ignore[reportPrivateImportUsage]
            .permute(2, 0, 1)
            .unsqueeze(0)
            .to(self._device)
        )
        with torch.inference_mode():
            output = model(tensor).clamp_(0.0, 1.0)
        pixels = (
            (output[0].float().permute(1, 2, 0).detach().cpu().numpy()[..., ::-1] * 255.0)
            .round()
            .clip(0, 255)
            .astype(np.uint8)
        )
        del tensor, output
        return Image.fromarray(pixels, mode="RGB")

    def _require_loaded(self) -> Any:
        if self._model is None:
            raise ModelLoadError("Real-ESRGAN loader is not loaded")
        return self._model
