# Model: https://huggingface.co/florence-community/Florence-2-large-ft
# Revision: 26b734a54fdfbf9c398351eedfabb7f27fc470b7
# Weight license: MIT
"""Florence-2 large caption and scene-text OCR loader.

``florence-community`` re-hosts Florence-2 as a native Transformers model, so it
loads with ``use_safetensors=True`` and no ``trust_remote_code`` — unlike the
``microsoft/Florence-2-*`` originals, whose Hub-hosted modeling file no longer
imports on Transformers 5.x.
"""

from __future__ import annotations

from typing import Any, cast

from lab.vision.loaders.base import Device, ModelLoadError, ModelSpec
from lab.vision.tasks import Box, FlorenceRequest, FlorenceResult, TextRegion

from lab.platform.hf_env import pin_hf_cache

SPEC = ModelSpec(
    key="florence-2-large-ft",
    model_id="florence-community/Florence-2-large-ft",
    revision="26b734a54fdfbf9c398351eedfabb7f27fc470b7",
    checkpoint="model.safetensors",
    license_id="mit",
)

CAPTION_BRIEF = "<CAPTION>"
CAPTION_DETAILED = "<DETAILED_CAPTION>"
CAPTION_MORE_DETAILED = "<MORE_DETAILED_CAPTION>"
OCR = "<OCR>"
OCR_WITH_REGION = "<OCR_WITH_REGION>"

_TEXT_TASKS: frozenset[str] = frozenset(
    {CAPTION_BRIEF, CAPTION_DETAILED, CAPTION_MORE_DETAILED, OCR}
)
_REGION_TASKS: frozenset[str] = frozenset({OCR_WITH_REGION})
_ALL_TASKS: frozenset[str] = _TEXT_TASKS | _REGION_TASKS


class Florence2Loader:
    """Pinned fp32 Florence-2 loader for caption / detailed-caption / OCR."""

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
        from transformers import AutoProcessor, Florence2ForConditionalGeneration

        try:
            processor = cast(Any, AutoProcessor).from_pretrained(
                self.spec.model_id,
                revision=self.spec.revision,
            )
            model = Florence2ForConditionalGeneration.from_pretrained(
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

    def infer(self, request: FlorenceRequest) -> FlorenceResult:
        model, processor = self._require_loaded()
        task = request.task
        if task not in _ALL_TASKS:
            raise ValueError(f"{task!r} is not a supported Florence-2 task token")

        import torch

        rgb = request.image.convert("RGB")
        batch = processor(text=task, images=rgb, return_tensors="pt")
        dtype = next(model.parameters()).dtype
        inputs: dict[str, Any] = {}
        for name, value in batch.items():
            if hasattr(value, "is_floating_point") and value.is_floating_point():
                inputs[name] = value.to(device=self._device, dtype=dtype)
            else:
                inputs[name] = value.to(device=self._device)
        with torch.inference_mode():
            generated = model.generate(
                input_ids=inputs["input_ids"],
                pixel_values=inputs["pixel_values"],
                max_new_tokens=request.max_new_tokens,
                num_beams=3,
                do_sample=False,
            )
        decoded = processor.batch_decode(generated.detach().cpu(), skip_special_tokens=False)[0]
        parsed = processor.post_process_generation(decoded, task=task, image_size=rgb.size)
        result = self._to_result(task, parsed.get(task, parsed))
        del batch, inputs, generated
        return result

    def _to_result(self, task: str, parsed: Any) -> FlorenceResult:
        if task in _REGION_TASKS:
            return FlorenceResult(
                text="",
                regions=tuple(_regions_from_ocr(parsed)),
                task=task,
                model=self.spec.model_id,
            )
        return FlorenceResult(
            text=_as_text(parsed),
            regions=(),
            task=task,
            model=self.spec.model_id,
        )

    def _require_loaded(self) -> tuple[Any, Any]:
        if self._model is None or self._processor is None:
            raise ModelLoadError("Florence-2 loader is not loaded")
        return self._model, self._processor


def _as_text(parsed: Any) -> str:
    if isinstance(parsed, str):
        return parsed.strip()
    if isinstance(parsed, dict):
        labels = parsed.get("labels")
        if isinstance(labels, list):
            return " ".join(str(item).strip() for item in labels).strip()
    return str(parsed).strip()


def _regions_from_ocr(parsed: Any) -> list[TextRegion]:
    if not isinstance(parsed, dict):
        return []
    quads = parsed.get("quad_boxes", [])
    labels = parsed.get("labels", [])
    regions: list[TextRegion] = []
    for quad, label in zip(quads, labels, strict=False):
        box = _box_from_quad(quad)
        if box is None:
            continue
        regions.append(TextRegion(text=str(label).strip(), box=box))
    return regions


def _box_from_quad(quad: Any) -> Box | None:
    values = [float(value) for value in quad]
    if len(values) != 8:
        return None
    xs = values[0::2]
    ys = values[1::2]
    x_min, x_max = min(xs), max(xs)
    y_min, y_max = min(ys), max(ys)
    if x_min >= x_max or y_min >= y_max:
        return None
    return Box(x_min, y_min, x_max, y_max)
