# Model: https://huggingface.co/ustc-community/dfine-small-coco
# Revision: f79e65b5fbb33ceb9d3ebba042955d7410c608f8
# Weight license: Apache-2.0
"""D-FINE Small COCO closed-set detection and counting loader."""

from __future__ import annotations

from typing import Any, cast

from lab.vision.loaders.base import Device, ModelLoadError, ModelSpec
from lab.vision.tasks import Box, Detection, DetectRequest, DetectResult

from lab.platform.hf_env import pin_hf_cache

SPEC = ModelSpec(
    key="dfine-small-coco",
    model_id="ustc-community/dfine-small-coco",
    revision="f79e65b5fbb33ceb9d3ebba042955d7410c608f8",
    checkpoint="model.safetensors",
    license_id="apache-2.0",
)

COCO_LABELS: frozenset[str] = frozenset(
    {
        "person",
        "bicycle",
        "car",
        "motorcycle",
        "airplane",
        "bus",
        "train",
        "truck",
        "boat",
        "traffic light",
        "fire hydrant",
        "stop sign",
        "parking meter",
        "bench",
        "bird",
        "cat",
        "dog",
        "horse",
        "sheep",
        "cow",
        "elephant",
        "bear",
        "zebra",
        "giraffe",
        "backpack",
        "umbrella",
        "handbag",
        "tie",
        "suitcase",
        "frisbee",
        "skis",
        "snowboard",
        "sports ball",
        "kite",
        "baseball bat",
        "baseball glove",
        "skateboard",
        "surfboard",
        "tennis racket",
        "bottle",
        "wine glass",
        "cup",
        "fork",
        "knife",
        "spoon",
        "bowl",
        "banana",
        "apple",
        "sandwich",
        "orange",
        "broccoli",
        "carrot",
        "hot dog",
        "pizza",
        "donut",
        "cake",
        "chair",
        "couch",
        "potted plant",
        "bed",
        "dining table",
        "toilet",
        "tv",
        "laptop",
        "mouse",
        "remote",
        "keyboard",
        "cell phone",
        "microwave",
        "oven",
        "toaster",
        "sink",
        "refrigerator",
        "book",
        "clock",
        "vase",
        "scissors",
        "teddy bear",
        "hair drier",
        "toothbrush",
    }
)


def normalize_coco_query(query: str) -> str:
    normalized = query.strip().casefold().rstrip(".")
    if normalized not in COCO_LABELS and normalized.endswith("s"):
        singular = normalized[:-1]
        if singular in COCO_LABELS:
            return singular
    return normalized


class DFineLoader:
    """Pinned D-FINE loader used for auditable COCO instance counts."""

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
        from transformers import AutoImageProcessor, DFineForObjectDetection

        try:
            processor = cast(Any, AutoImageProcessor).from_pretrained(
                self.spec.model_id,
                revision=self.spec.revision,
            )
            model = DFineForObjectDetection.from_pretrained(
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
            objects.append(
                Detection(
                    label=label,
                    box=Box(*values),
                    score=float(score.item()),
                )
            )
        del inputs, outputs, processed
        return DetectResult(objects=tuple(objects), model=self.spec.model_id)

    def _require_loaded(self) -> tuple[Any, Any]:
        if self._model is None or self._processor is None:
            raise ModelLoadError("D-FINE loader is not loaded")
        return self._model, self._processor
