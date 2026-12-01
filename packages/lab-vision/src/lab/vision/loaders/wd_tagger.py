# Model: https://huggingface.co/SmilingWolf/wd-eva02-large-tagger-v3
# Revision: b25b82a03f7282e41aa2f257a52c7583b710bd1c
# Weight license: Apache-2.0
"""WD EVA02-large tagger v3 loader (timm architecture, safetensors weights).

Emits calibrated per-tag Danbooru probabilities — the distribution-matching
signal a tag-conditioned LoRA trainer needs and a VLM structurally cannot give.
The architecture is a stock timm EVA02; only the pinned safetensors state dict
and the pinned label CSV are downloaded. Danbooru cutoff: 2024-02-28.
"""

from __future__ import annotations

import csv
from dataclasses import dataclass
from pathlib import Path
from typing import Any, cast

from lab.vision.loaders.base import Device, ModelLoadError, ModelSpec
from lab.vision.tasks import Tag, TagRequest, TagResult

from lab.platform.hf_env import pin_hf_cache

SPEC = ModelSpec(
    key="wd-eva02-large-tagger-v3",
    model_id="SmilingWolf/wd-eva02-large-tagger-v3",
    revision="b25b82a03f7282e41aa2f257a52c7583b710bd1c",
    checkpoint="model.safetensors",
    license_id="apache-2.0",
)

_NUM_CLASSES = 10861
_CATEGORY_NAMES: dict[int, str] = {0: "general", 4: "character", 9: "rating"}


@dataclass(frozen=True, slots=True)
class _Label:
    name: str
    category: int


class WdTaggerLoader:
    """Pinned WD EVA02 tagger loader implementing the frozen ABI."""

    spec = SPEC

    def __init__(self) -> None:
        self._model: Any | None = None
        self._labels: tuple[_Label, ...] = ()
        self._device: Device = "cpu"

    @property
    def loaded(self) -> bool:
        return self._model is not None

    def load(self) -> None:
        if self.loaded:
            return
        pin_hf_cache()
        import timm  # pyright: ignore[reportMissingImports]
        from huggingface_hub import hf_hub_download
        from safetensors.torch import load_file

        try:
            weights = hf_hub_download(
                self.spec.model_id, self.spec.checkpoint, revision=self.spec.revision
            )
            labels_path = hf_hub_download(
                self.spec.model_id, "selected_tags.csv", revision=self.spec.revision
            )
            model = cast(Any, timm).create_model(
                "eva02_large_patch14_448",
                pretrained=False,
                num_classes=_NUM_CLASSES,
                img_size=448,
                ref_feat_shape=(32, 32),
            )
            model.load_state_dict(load_file(weights, device="cpu"), strict=True)
        except (OSError, ValueError, RuntimeError, KeyError) as exc:
            raise ModelLoadError(
                f"cannot load {self.spec.model_id}@{self.spec.revision} from "
                f"{self.spec.checkpoint}; pickle fallbacks are forbidden"
            ) from exc
        labels = _read_labels(labels_path)
        if len(labels) != _NUM_CLASSES:
            raise ModelLoadError(f"WD vocabulary has {len(labels)} rows; expected {_NUM_CLASSES}")
        dynamic_model = cast(Any, model)
        dynamic_model.eval()
        dynamic_model.requires_grad_(False)
        dynamic_model.to("cpu")
        self._model = dynamic_model
        self._labels = labels
        self._device = "cpu"

    def to_device(self, device: Device) -> None:
        model = self._require_loaded()
        model.to(device)
        self._device = device

    def to_cpu(self) -> None:
        if self._model is not None:
            self._model.to("cpu")
        self._device = "cpu"

    def infer(self, request: TagRequest) -> TagResult:
        model = self._require_loaded()

        import numpy as np
        import torch
        from PIL import Image

        source = request.image.convert("RGBA")
        white = Image.new("RGBA", source.size, (255, 255, 255, 255))
        white.alpha_composite(source)
        rgb = white.convert("RGB")
        side = max(rgb.size)
        square = Image.new("RGB", (side, side), (255, 255, 255))
        square.paste(rgb, ((side - rgb.width) // 2, (side - rgb.height) // 2))
        square = square.resize((448, 448), Image.Resampling.BICUBIC)
        array = np.asarray(square, dtype=np.float32) / 127.5 - 1.0
        # The published timm example converts RGB to BGR before the network.
        array = array[..., ::-1].copy()
        tensor = (
            torch.from_numpy(array)  # pyright: ignore[reportPrivateImportUsage]
            .permute(2, 0, 1)
            .unsqueeze(0)
            .to(self._device)
        )
        with torch.inference_mode():
            probabilities = model(tensor).sigmoid()[0].float().detach().cpu().tolist()

        tags: list[Tag] = []
        for label, probability in zip(self._labels, probabilities, strict=True):
            category = _CATEGORY_NAMES.get(label.category, str(label.category))
            keep = label.category == 9 or (
                label.category in (0, 4) and probability >= request.threshold
            )
            if keep:
                tags.append(Tag(name=label.name, prob=float(probability), category=category))
        tags.sort(key=lambda item: item.prob, reverse=True)
        del tensor
        return TagResult(tags=tuple(tags), model=self.spec.model_id)

    def _require_loaded(self) -> Any:
        if self._model is None:
            raise ModelLoadError("WD tagger loader is not loaded")
        return self._model


def _read_labels(path: str) -> tuple[_Label, ...]:
    with Path(path).open(newline="", encoding="utf-8") as handle:
        rows = csv.DictReader(handle)
        return tuple(_Label(row["name"], int(row["category"])) for row in rows)
