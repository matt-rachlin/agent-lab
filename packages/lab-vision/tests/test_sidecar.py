"""Foundation tests for the frozen loader ABI and zero-idle-VRAM boundary."""

from __future__ import annotations

import contextlib
from collections.abc import Iterator
from dataclasses import dataclass

import pytest
from fastapi.testclient import TestClient
from lab.vision.loaders.base import Device, InvalidModelSpec, Loader, ModelSpec
from lab.vision.loaders.dfine import SPEC as DFINE_SPEC
from lab.vision.loaders.dfine import DFineLoader
from lab.vision.loaders.gdino import SPEC as GDINO_SPEC
from lab.vision.loaders.gdino import GroundingDinoLoader
from lab.vision.loaders.sam2 import SPEC as SAM2_SPEC
from lab.vision.loaders.sam2 import Sam2Loader
from lab.vision.service import IdleVramViolation, ModelPool, VisionService, create_app
from lab.vision.tasks import (
    DetectionPayload,
    DetectPayload,
    DetectResponse,
    MetricsPayload,
    SegmentPayload,
    SegmentResponse,
)


class FakeCuda:
    def __init__(self, *, sticky_cache: bool = False) -> None:
        self.allocated = 0
        self.reserved = 0
        self.peak = 0
        self.sticky_cache = sticky_cache

    def is_available(self) -> bool:
        return True

    def synchronize(self) -> None:
        return None

    def reset_peak_memory_stats(self) -> None:
        self.peak = self.allocated

    def max_memory_allocated(self) -> int:
        return self.peak

    def memory_allocated(self) -> int:
        return self.allocated

    def memory_reserved(self) -> int:
        return self.reserved

    def empty_cache(self) -> None:
        if not self.sticky_cache:
            self.allocated = 0
            self.reserved = 0

    def allocate(self, amount: int) -> None:
        self.allocated = amount
        self.reserved = amount * 2
        self.peak = max(self.peak, amount)


@dataclass
class FakeLoader:
    spec: ModelSpec
    cuda: FakeCuda
    allocation: int
    fail: bool = False
    load_calls: int = 0
    device: Device = "cpu"

    @property
    def loaded(self) -> bool:
        return self.load_calls > 0

    def load(self) -> None:
        if not self.loaded:
            self.load_calls += 1

    def to_device(self, device: Device) -> None:
        self.device = device
        if device == "cuda":
            self.cuda.allocate(self.allocation)

    def infer(self, request: str) -> str:
        if self.fail:
            raise RuntimeError("synthetic inference failure")
        return f"{self.spec.key}:{request}"

    def to_cpu(self) -> None:
        self.device = "cpu"


@contextlib.contextmanager
def fake_lease(owner: str) -> Iterator[str]:
    assert owner.startswith("vision:")
    yield f"leased:{owner}"


@pytest.mark.parametrize(
    ("loader", "spec"),
    [
        (Sam2Loader(), SAM2_SPEC),
        (GroundingDinoLoader(), GDINO_SPEC),
        (DFineLoader(), DFINE_SPEC),
    ],
)
def test_three_foundation_loaders_implement_frozen_abi(
    loader: Loader[object, object],
    spec: ModelSpec,
) -> None:
    assert isinstance(loader, Loader)
    assert loader.spec == spec
    assert spec.format == "safetensors"
    assert spec.checkpoint == "model.safetensors"
    assert len(spec.revision) == 40
    assert loader.loaded is False


def test_model_spec_refuses_unpinned_or_pickle_weights() -> None:
    with pytest.raises(InvalidModelSpec, match="40-character"):
        ModelSpec("bad", "org/model", "main", "model.safetensors", "apache-2.0")
    with pytest.raises(InvalidModelSpec, match="safetensors"):
        ModelSpec("bad", "org/model", "0" * 40, "model.bin", "apache-2.0")


def test_pool_returns_to_zero_vram_for_all_three_loader_identities() -> None:
    cuda = FakeCuda()
    pool = ModelPool(cuda=cuda, lease_factory=fake_lease)
    for index, spec in enumerate((SAM2_SPEC, GDINO_SPEC, DFINE_SPEC), start=1):
        loader = FakeLoader(spec=spec, cuda=cuda, allocation=index * 1024)
        first = pool.infer(loader, "first")
        second = pool.infer(loader, "second")
        assert first.metrics.peak_vram_bytes == index * 1024
        assert second.metrics.idle_allocated_bytes == 0
        assert second.metrics.idle_reserved_bytes == 0
        assert loader.load_calls == 1
        assert loader.device == "cpu"


def test_pool_cleans_up_when_inference_raises() -> None:
    cuda = FakeCuda()
    loader = FakeLoader(spec=SAM2_SPEC, cuda=cuda, allocation=4096, fail=True)
    pool = ModelPool(cuda=cuda, lease_factory=fake_lease)
    with pytest.raises(RuntimeError, match="synthetic"):
        pool.infer(loader, "boom")
    assert loader.device == "cpu"
    assert cuda.memory_allocated() == 0
    assert cuda.memory_reserved() == 0


def test_pool_fails_closed_when_cuda_cache_is_not_empty() -> None:
    # A 32 MiB residual is an order of magnitude above the named framework floor
    # (4 MiB alloc / 16 MiB reserved), so it must trip the model-retention guard.
    cuda = FakeCuda(sticky_cache=True)
    loader = FakeLoader(spec=SAM2_SPEC, cuda=cuda, allocation=32 * 1024 * 1024)
    pool = ModelPool(cuda=cuda, lease_factory=fake_lease)
    with pytest.raises(IdleVramViolation, match="retained CUDA model memory"):
        pool.infer(loader, "leak")


def test_pool_tolerates_framework_floor_residual() -> None:
    # A sub-floor residual (1 MiB alloc / 2 MiB reserved) stands in for the
    # irreducible torch framework floor after cleanup and must NOT trip the guard.
    cuda = FakeCuda(sticky_cache=True)
    loader = FakeLoader(spec=SAM2_SPEC, cuda=cuda, allocation=1024 * 1024)
    pool = ModelPool(cuda=cuda, lease_factory=fake_lease)
    output = pool.infer(loader, "floor")
    assert output.metrics.idle_allocated_bytes == 1024 * 1024
    assert output.metrics.idle_reserved_bytes == 2 * 1024 * 1024


ZERO_METRICS = MetricsPayload(
    model="fake",
    lease_ms=1.0,
    inference_ms=0.5,
    peak_vram_bytes=1024,
    idle_allocated_bytes=0,
    idle_reserved_bytes=0,
)


class StubVisionService(VisionService):
    def __init__(self) -> None:
        pass

    def detect(self, payload: DetectPayload) -> DetectResponse:
        return DetectResponse(
            objects=[DetectionPayload(label=payload.query, bbox=(1, 2, 3, 4), score=0.9)],
            count=1,
            model="fake-detect",
            metrics=ZERO_METRICS,
        )

    def segment(self, payload: SegmentPayload) -> SegmentResponse:
        method = "grounded-sam2.1" if payload.query else "sam2.1-hiera-tiny"
        return SegmentResponse(masks=[], method=method, metrics=[ZERO_METRICS])


@pytest.mark.parametrize(
    ("route", "payload", "field", "expected"),
    [
        ("/detect", {"image_base64": "eA==", "query": "apple"}, "count", 1),
        (
            "/segment",
            {"image_base64": "eA==", "query": "apple"},
            "method",
            "grounded-sam2.1",
        ),
    ],
)
def test_foundation_routes(
    route: str,
    payload: dict[str, object],
    field: str,
    expected: str | int,
) -> None:
    client = TestClient(create_app(StubVisionService()))
    response = client.post(route, json=payload)
    assert response.status_code == 200
    assert response.json()[field] == expected
