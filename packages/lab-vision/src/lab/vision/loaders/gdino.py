# Model: https://huggingface.co/IDEA-Research/grounding-dino-tiny
# Revision: a2bb814dd30d776dcf7e30523b00659f4f141c71
# Weight license: Apache-2.0
"""Grounding DINO Tiny open-vocabulary detection loader."""

from __future__ import annotations

from typing import Any, cast

from lab.vision.loaders.base import Device, ModelLoadError, ModelSpec
from lab.vision.tasks import Box, Detection, DetectRequest, DetectResult

from lab.platform.hf_env import pin_hf_cache

SPEC = ModelSpec(
    key="grounding-dino-tiny",
    model_id="IDEA-Research/grounding-dino-tiny",
    revision="a2bb814dd30d776dcf7e30523b00659f4f141c71",
    checkpoint="model.safetensors",
    license_id="apache-2.0",
)


class GroundingDinoLoader:
    """Pinned fp32 Grounding DINO loader.

    fp16 is intentionally not used: the model's mixed float/half matmul path is
    broken in Transformers. Its small fp32 footprint fits the sidecar budget.
    """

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
        from transformers import GroundingDinoForObjectDetection, GroundingDinoProcessor

        try:
            processor = GroundingDinoProcessor.from_pretrained(
                self.spec.model_id,
                revision=self.spec.revision,
            )
            model = GroundingDinoForObjectDetection.from_pretrained(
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
        query = request.query.strip().lower()
        if not query:
            raise ValueError("open-vocabulary detection requires a query")
        prompt = query if query.endswith(".") else f"{query}."

        import torch

        inputs = processor(
            images=request.image,
            text=prompt,
            return_tensors="pt",
        ).to(self._device)
        with torch.inference_mode():
            outputs = model(**inputs)
        processed = processor.post_process_grounded_object_detection(
            outputs,
            inputs["input_ids"],
            threshold=request.threshold,
            text_threshold=request.threshold,
            target_sizes=[(request.image.height, request.image.width)],
        )[0]
        raw_labels = processed.get("text_labels", processed.get("labels", ()))
        candidates = [
            Detection(
                label=str(label).strip().rstrip("."),
                box=_box_from_tensor(box),
                score=float(score.item()),
            )
            for score, label, box in zip(
                processed["scores"],
                raw_labels,
                processed["boxes"],
                strict=True,
            )
        ]
        del inputs, outputs, processed
        return DetectResult(
            objects=tuple(_non_max_suppression(candidates)), model=self.spec.model_id
        )

    def _require_loaded(self) -> tuple[Any, Any]:
        if self._model is None or self._processor is None:
            raise ModelLoadError("Grounding DINO loader is not loaded")
        return self._model, self._processor


def _box_from_tensor(tensor: Any) -> Box:
    values = [float(value) for value in tensor.detach().cpu().tolist()]
    if len(values) != 4:
        raise ValueError(f"detector emitted a box with {len(values)} coordinates")
    return Box(*values)


def _non_max_suppression(
    candidates: list[Detection],
    *,
    iou_threshold: float = 0.45,
) -> list[Detection]:
    kept: list[Detection] = []
    for candidate in sorted(candidates, key=lambda item: item.score, reverse=True):
        duplicate = any(
            candidate.label.casefold() == existing.label.casefold()
            and _intersection_over_union(candidate.box, existing.box) > iou_threshold
            for existing in kept
        )
        if not duplicate:
            kept.append(candidate)
    return kept


def _intersection_over_union(left: Box, right: Box) -> float:
    x_min = max(left.x_min, right.x_min)
    y_min = max(left.y_min, right.y_min)
    x_max = min(left.x_max, right.x_max)
    y_max = min(left.y_max, right.y_max)
    intersection = max(0.0, x_max - x_min) * max(0.0, y_max - y_min)
    left_area = (left.x_max - left.x_min) * (left.y_max - left.y_min)
    right_area = (right.x_max - right.x_min) * (right.y_max - right.y_min)
    union = left_area + right_area - intersection
    return 0.0 if union <= 0.0 else intersection / union
