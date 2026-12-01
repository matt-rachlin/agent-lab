"""Frozen loader ABI for every perception backend.

Loaders own CPU-resident model objects. The sidecar owns GPU coordination and
is the only component allowed to move a loader onto CUDA.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Literal, Protocol, TypeVar, runtime_checkable

Device = Literal["cpu", "cuda"]
RequestT = TypeVar("RequestT", contravariant=True)
ResultT = TypeVar("ResultT", covariant=True)

_COMMIT_SHA = re.compile(r"[0-9a-f]{40}\Z")


class InvalidModelSpec(ValueError):
    """A loader declared an unpinned or unsafe model artifact."""


class ModelLoadError(RuntimeError):
    """A pinned, safe model could not be loaded."""


@dataclass(frozen=True, slots=True)
class ModelSpec:
    """Immutable ADR-074 declaration attached to one loader.

    The type fixes the weight format to ``safetensors``; validation additionally
    requires a full Hub commit SHA and an exact ``.safetensors`` filename.
    """

    key: str
    model_id: str
    revision: str
    checkpoint: str
    license_id: str
    format: Literal["safetensors"] = "safetensors"
    commercial_ok: bool = True

    def __post_init__(self) -> None:
        if not self.key or not self.model_id:
            raise InvalidModelSpec("model key and model_id must be non-empty")
        if _COMMIT_SHA.fullmatch(self.revision) is None:
            raise InvalidModelSpec("revision must be a full 40-character lowercase commit SHA")
        if not self.checkpoint.endswith(".safetensors") or "/" in self.checkpoint:
            raise InvalidModelSpec("checkpoint must name one exact top-level .safetensors file")
        if not self.license_id or self.license_id in {"unknown", "unverified"}:
            raise InvalidModelSpec("model weights require a verified license")


@runtime_checkable
class Loader(Protocol[RequestT, ResultT]):
    """Stable ABI implemented by all current and future perception loaders.

    ``load`` is idempotent and CPU-only. ``infer`` may assume ``to_device`` was
    called by the sidecar. Results must contain CPU/Python data only so cleanup
    can release every CUDA allocation before the call returns.
    """

    spec: ModelSpec

    @property
    def loaded(self) -> bool:
        """Whether the CPU model object is resident."""
        ...

    def load(self) -> None:
        """Load the pinned safetensors checkpoint onto CPU, exactly once."""
        ...

    def to_device(self, device: Device) -> None:
        """Move every model-owned tensor to ``device``."""
        ...

    def infer(self, request: RequestT) -> ResultT:
        """Run one inference and return no CUDA-backed values."""
        ...

    def to_cpu(self) -> None:
        """Return every model-owned tensor to CPU; safe after partial failure."""
        ...
