# Model: https://huggingface.co/facebook/sam2.1-hiera-tiny
# Revision: de431c4043854a71d8101e17995dfe596bf101a5
# Weight license: Apache-2.0
"""SAM 2.1 Hiera Tiny point/box segmentation loader."""

from __future__ import annotations

from typing import Any, cast

from lab.vision.loaders.base import Device, ModelLoadError, ModelSpec
from lab.vision.tasks import Box, Mask, SegmentRequest, SegmentResult

from lab.platform.hf_env import pin_hf_cache

SPEC = ModelSpec(
    key="sam2.1-hiera-tiny",
    model_id="facebook/sam2.1-hiera-tiny",
    revision="de431c4043854a71d8101e17995dfe596bf101a5",
    checkpoint="model.safetensors",
    license_id="apache-2.0",
)


class Sam2Loader:
    """CPU-resident SAM loader implementing the frozen sidecar ABI."""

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
        from transformers import Sam2Model, Sam2Processor

        try:
            processor = Sam2Processor.from_pretrained(
                self.spec.model_id,
                revision=self.spec.revision,
            )
            model = Sam2Model.from_pretrained(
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

    def infer(self, request: SegmentRequest) -> SegmentResult:
        model, processor = self._require_loaded()
        if request.points and request.boxes:
            raise ValueError("SAM accepts points or boxes in one call, not both")
        if not request.points and not request.boxes:
            raise ValueError("SAM segmentation requires at least one point or box")

        import torch

        processor_args: dict[str, Any] = {
            "images": request.image,
            "return_tensors": "pt",
        }
        if request.boxes:
            processor_args["input_boxes"] = [
                [[box.x_min, box.y_min, box.x_max, box.y_max] for box in request.boxes]
            ]
        else:
            processor_args["input_points"] = [[[[point.x, point.y] for point in request.points]]]
            processor_args["input_labels"] = [
                [[1 if point.foreground else 0 for point in request.points]]
            ]

        inputs = processor(**processor_args).to(self._device)
        with torch.inference_mode():
            outputs = model(**inputs)

        processed = processor.post_process_masks(
            outputs.pred_masks.detach().cpu(),
            inputs["original_sizes"].detach().cpu(),
        )[0]
        scores = outputs.iou_scores.detach().cpu()[0]
        masks: list[Mask] = []
        for object_index in range(int(processed.shape[0])):
            best_index = int(scores[object_index].argmax().item())
            binary = processed[object_index, best_index].bool()
            coordinates = binary.nonzero(as_tuple=True)
            if int(coordinates[0].numel()) == 0:
                continue
            y_values, x_values = coordinates
            x_min = int(x_values.min().item())
            y_min = int(y_values.min().item())
            x_max = int(x_values.max().item()) + 1
            y_max = int(y_values.max().item()) + 1
            masks.append(
                Mask(
                    rle=_uncompressed_rle(binary),
                    size=(int(binary.shape[0]), int(binary.shape[1])),
                    area=int(binary.sum().item()),
                    box=Box(float(x_min), float(y_min), float(x_max), float(y_max)),
                    score=float(scores[object_index, best_index].item()),
                )
            )
        del inputs, outputs, processed, scores
        return SegmentResult(masks=tuple(masks), model=self.spec.model_id)

    def _require_loaded(self) -> tuple[Any, Any]:
        if self._model is None or self._processor is None:
            raise ModelLoadError("SAM loader is not loaded")
        return self._model, self._processor


def _uncompressed_rle(mask: Any) -> tuple[int, ...]:
    """Encode a boolean mask as COCO column-major uncompressed RLE."""
    values = mask.transpose(0, 1).reshape(-1).to(dtype=mask.new_zeros(()).byte().dtype).tolist()
    counts: list[int] = []
    previous = 0
    run_length = 0
    for raw_value in values:
        value = int(raw_value)
        if value == previous:
            run_length += 1
        else:
            counts.append(run_length)
            previous = value
            run_length = 1
    counts.append(run_length)
    return tuple(counts)
