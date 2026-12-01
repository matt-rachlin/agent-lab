# Model: https://huggingface.co/openmmlab/upernet-convnext-tiny
# Revision: 876ffc56b819a829448f7e81e9f8606deef6fb65
# Weight license: MIT
"""UPerNet ConvNeXt-Tiny ADE20K-150 semantic segmentation loader.

Transformers-native (``UperNetForSemanticSegmentation``); the per-pixel class ids
are painted with the canonical ADE20K palette so the map drops straight into a
seg ControlNet (union index 5). SAM masks are class-agnostic and cannot fill that
slot — this loader is what does.
"""

from __future__ import annotations

from typing import Any, cast

from lab.vision.loaders.base import Device, ModelLoadError, ModelSpec
from lab.vision.ops.palette import colorize
from lab.vision.tasks import SemanticSegRequest, SemanticSegResult

from lab.platform.hf_env import pin_hf_cache

SPEC = ModelSpec(
    key="upernet-convnext-tiny",
    model_id="openmmlab/upernet-convnext-tiny",
    revision="876ffc56b819a829448f7e81e9f8606deef6fb65",
    checkpoint="model.safetensors",
    license_id="mit",
)


class UperNetLoader:
    """Pinned UPerNet ConvNeXt-Tiny loader implementing the frozen ABI."""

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
        from transformers import AutoImageProcessor, UperNetForSemanticSegmentation

        try:
            processor = cast(Any, AutoImageProcessor).from_pretrained(
                self.spec.model_id,
                revision=self.spec.revision,
            )
            model = UperNetForSemanticSegmentation.from_pretrained(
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

    def infer(self, request: SemanticSegRequest) -> SemanticSegResult:
        model, processor = self._require_loaded()

        import torch
        from PIL import Image

        rgb = request.image.convert("RGB")
        inputs = processor(images=rgb, return_tensors="pt").to(self._device)
        with torch.inference_mode():
            outputs = model(**inputs)
        seg = processor.post_process_semantic_segmentation(
            outputs, target_sizes=[(rgb.height, rgb.width)]
        )[0]
        labels = seg.detach().cpu().numpy()
        palette_map = Image.fromarray(colorize(labels), mode="RGB")
        id2label = model.config.id2label
        present = sorted({int(value) for value in labels.reshape(-1).tolist()})
        names = tuple(str(id2label.get(class_id, str(class_id))) for class_id in present)
        del inputs, outputs, seg
        return SemanticSegResult(
            palette_map=palette_map,
            labels=names,
            model=self.spec.model_id,
        )

    def _require_loaded(self) -> tuple[Any, Any]:
        if self._model is None or self._processor is None:
            raise ModelLoadError("UPerNet loader is not loaded")
        return self._model, self._processor
