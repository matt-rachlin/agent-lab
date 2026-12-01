# Model: https://huggingface.co/usyd-community/vitpose-plus-base
# Revision: 92be54d7a29e42fad47b6e2ca01dd9e685a61e0d
# Weight license: Apache-2.0
"""ViTPose+ Base top-down COCO-17 keypoint loader.

Top-down pose: it estimates keypoints for person boxes supplied by an upstream
detector (RT-DETR). ViTPose+ is a mixture-of-experts head; ``dataset_index=0``
selects the COCO-17 expert.
"""

from __future__ import annotations

from typing import Any, cast

from lab.vision.loaders.base import Device, ModelLoadError, ModelSpec
from lab.vision.tasks import Box, Keypoint, Person, PoseRequest, PoseResult

from lab.platform.hf_env import pin_hf_cache

SPEC = ModelSpec(
    key="vitpose-plus-base",
    model_id="usyd-community/vitpose-plus-base",
    revision="92be54d7a29e42fad47b6e2ca01dd9e685a61e0d",
    checkpoint="model.safetensors",
    license_id="apache-2.0",
)

COCO17_KEYPOINTS: tuple[str, ...] = (
    "nose",
    "left_eye",
    "right_eye",
    "left_ear",
    "right_ear",
    "left_shoulder",
    "right_shoulder",
    "left_elbow",
    "right_elbow",
    "left_wrist",
    "right_wrist",
    "left_hip",
    "right_hip",
    "left_knee",
    "right_knee",
    "left_ankle",
    "right_ankle",
)


class VitPoseLoader:
    """Pinned ViTPose+ loader implementing the frozen ABI (top-down COCO-17)."""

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
        from transformers import AutoProcessor, VitPoseForPoseEstimation

        try:
            processor = cast(Any, AutoProcessor).from_pretrained(
                self.spec.model_id,
                revision=self.spec.revision,
            )
            model = VitPoseForPoseEstimation.from_pretrained(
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

    def infer(self, request: PoseRequest) -> PoseResult:
        model, processor = self._require_loaded()
        if not request.person_boxes:
            return PoseResult(people=(), model=self.spec.model_id)

        import torch

        zeros = torch.zeros  # pyright: ignore[reportPrivateImportUsage]
        int64 = torch.int64  # pyright: ignore[reportPrivateImportUsage]
        rgb = request.image.convert("RGB")
        coco_boxes = [_to_xywh(box) for box in request.person_boxes]
        inputs = processor(rgb, boxes=[coco_boxes], return_tensors="pt")
        moved: dict[str, Any] = {
            key: value.to(self._device) if hasattr(value, "to") else value
            for key, value in inputs.items()
        }
        # ViTPose+ is a mixture-of-experts model; dataset 0 is the COCO-17 head.
        moved["dataset_index"] = zeros(len(coco_boxes), dtype=int64, device=self._device)
        with torch.inference_mode():
            outputs = model(**moved)
        pose = processor.post_process_pose_estimation(outputs, boxes=[coco_boxes])[0]
        people: list[Person] = []
        for box, person in zip(request.person_boxes, pose, strict=True):
            people.append(
                Person(
                    box=box,
                    keypoints=tuple(_keypoints(person)),
                    score=float(person.get("scores", zeros(1)).mean().item()),
                )
            )
        del inputs, moved, outputs, pose
        return PoseResult(people=tuple(people), model=self.spec.model_id)

    def _require_loaded(self) -> tuple[Any, Any]:
        if self._model is None or self._processor is None:
            raise ModelLoadError("ViTPose loader is not loaded")
        return self._model, self._processor


def _to_xywh(box: Box) -> list[float]:
    return [box.x_min, box.y_min, box.x_max - box.x_min, box.y_max - box.y_min]


def _keypoints(person: dict[str, Any]) -> list[Keypoint]:
    coordinates = person["keypoints"].detach().cpu().tolist()
    scores = person["scores"].detach().cpu().tolist()
    labels = person.get("labels")
    label_ids = labels.detach().cpu().tolist() if labels is not None else range(len(coordinates))
    result: list[Keypoint] = []
    for point, score, label_id in zip(coordinates, scores, label_ids, strict=True):
        index = int(label_id)
        name = COCO17_KEYPOINTS[index] if 0 <= index < len(COCO17_KEYPOINTS) else str(index)
        result.append(Keypoint(x=float(point[0]), y=float(point[1]), score=float(score), name=name))
    return result
