# Model: https://huggingface.co/PekingU/rtdetr_r50vd_coco_o365
# Revision: 457857cec8ac28ddede40ecee9eed2beca321af8
# Weight license: Apache-2.0
"""RT-DETR R50 (COCO + Objects365) closed-set detection loader.

A second Apache COCO-80 detector: an A/B partner for D-FINE and the person
detector that seeds the ViTPose pose stage. Its Objects365 pretraining gives
steadier long-tail recall than a COCO-only head.
"""

from __future__ import annotations

from typing import Any, cast

from lab.vision.loaders.base import Device, ModelLoadError, ModelSpec
from lab.vision.loaders.dfine import COCO_LABELS, normalize_coco_query
from lab.vision.tasks import Box, Detection, DetectRequest, DetectResult

from lab.platform.hf_env import pin_hf_cache

SPEC = ModelSpec(
    key="rtdetr-r50vd-coco-o365",
    model_id="PekingU/rtdetr_r50vd_coco_o365",
    revision="457857cec8ac28ddede40ecee9eed2beca321af8",
    checkpoint="model.safetensors",
    license_id="apache-2.0",
)


class RtDetrLoader:
    """Pinned RT-DETR loader implementing the frozen ABI for COCO counting."""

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
        from transformers import AutoImageProcessor, RTDetrForObjectDetection

        try:
            processor = cast(Any, AutoImageProcessor).from_pretrained(
                self.spec.model_id,
                revision=self.spec.revision,
            )
            model = RTDetrForObjectDetection.from_pretrained(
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

    def infer(self, request: DetectRequest) -> DetectResult:
        model, processor = self._require_loaded()
        query = normalize_coco_query(request.query)
        if query not in COCO_LABELS:
            raise ValueError(f"{request.query!r} is not a COCO-80 label")

        import torch

        inputs = processor(images=request.image, return_tensors="pt").to(self._device)
        with torch.inference_mode():
            outputs = model(**inputs)
        processed = processor.post_process_object_detection(
            outputs,
            threshold=request.threshold,
            target_sizes=[(request.image.height, request.image.width)],
        )[0]
        objects: list[Detection] = []
        for score, label_id, box_tensor in zip(
            processed["scores"],
            processed["labels"],
            processed["boxes"],
            strict=True,
        ):
            label = str(model.config.id2label[int(label_id.item())]).strip().casefold()
            if label != query:
                continue
            values = [float(value) for value in box_tensor.detach().cpu().tolist()]
            if len(values) != 4:
                raise ValueError(f"detector emitted a box with {len(values)} coordinates")
            objects.append(Detection(label=label, box=Box(*values), score=float(score.item())))
        del inputs, outputs, processed
        return DetectResult(objects=tuple(objects), model=self.spec.model_id)

    def _require_loaded(self) -> tuple[Any, Any]:
        if self._model is None or self._processor is None:
            raise ModelLoadError("RT-DETR loader is not loaded")
        return self._model, self._processor
