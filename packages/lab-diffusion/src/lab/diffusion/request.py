"""Generation request/result types for the diffusion domain.

``GenerationRequest`` is the single typed input every backend (local diffusers,
sandboxed ComfyUI, cloud) consumes; ``GenerationResult`` is what they return.
The shape follows plan §2.2: modality, prompt, negatives, refs, control signals,
seed(s), steps, size, backend hint, and the two policy flags that gate the run —
``intent`` (ADR-074 intent gating: ``internal`` unlocks the non-commercial model
pool) and ``consent_real_person`` (ADR-075 consent gate for photoreal
identifiable people).

Pure data — no torch, no diffusers. Importing this module is safe in the
torch-less gate venv.
"""

from __future__ import annotations

import enum
from pathlib import Path

from pydantic import BaseModel, Field, field_validator, model_validator


class Modality(enum.StrEnum):
    """The generative output family a request targets."""

    IMAGE = "image"
    VIDEO = "video"
    AUDIO = "audio"
    MESH = "mesh"
    TEXT = "text"  # diffusion-LLM (dLLM) draft/infill


class Intent(enum.StrEnum):
    """Run intent — the license gate the registry filters model pools on.

    ``commercial`` restricts selectable models to ``commercial_ok`` entries
    (ADR-074 rule 4); ``internal`` unlocks the non-commercial research pool
    (Flux-dev, Sana, F5-TTS) and marks outputs internal-R&D only.
    """

    INTERNAL = "internal"
    COMMERCIAL = "commercial"


class ControlSignal(BaseModel):
    """One structural conditioning input (ControlNet / IP-Adapter / reference).

    ``kind`` names the conditioning type (e.g. ``canny``, ``depth``, ``pose``,
    ``ip-adapter``); ``path`` points at the control image/map; ``weight`` scales
    its influence.
    """

    kind: str
    path: Path
    weight: float = 1.0

    @field_validator("kind")
    @classmethod
    def _kind_nonempty(cls, v: str) -> str:
        if not v.strip():
            raise ValueError("control signal kind must be non-empty")
        return v

    @field_validator("weight")
    @classmethod
    def _weight_range(cls, v: float) -> float:
        if not 0.0 <= v <= 2.0:
            raise ValueError("control signal weight must be in [0.0, 2.0]")
        return v


class LoraSpec(BaseModel):
    """One registry-backed LoRA adapter and its inference weight."""

    registry_id: str
    weight: float = 1.0

    @field_validator("registry_id")
    @classmethod
    def _registry_id_nonempty(cls, v: str) -> str:
        if not v.strip():
            raise ValueError("LoRA registry_id must be non-empty")
        return v


class GenerationRequest(BaseModel):
    """A single, fully-specified generation request.

    Validated at construction so a malformed request never reaches a backend or
    the GPU. ``model_id`` is optional: when absent the router selects from the
    ``agent_selectable(intent)`` pool; when present it names a registry entry
    directly (still license-gated at load).
    """

    modality: Modality = Modality.IMAGE
    prompt: str
    negative_prompt: str | None = None
    refs: list[Path] = Field(default_factory=list)
    control_signals: list[ControlSignal] = Field(default_factory=list)
    loras: list[LoraSpec] = Field(default_factory=list)
    # seed(s): empty means backend-chosen/random; each seed yields one artifact.
    seeds: list[int] = Field(default_factory=list)
    steps: int | None = None
    width: int | None = None
    height: int | None = None
    # backend hint (e.g. "diffusers_local", "comfyui", "cloud") — advisory.
    backend: str | None = None
    model_id: str | None = None
    intent: Intent = Intent.INTERNAL
    # ADR-075 consent gate: True asserts consent to render a photoreal
    # identifiable real person. Safety enforcement lives in safety.py; this flag
    # is the request-side signal it reads.
    consent_real_person: bool = False

    @field_validator("prompt")
    @classmethod
    def _prompt_nonempty(cls, v: str) -> str:
        if not v.strip():
            raise ValueError("prompt must be non-empty")
        return v

    @field_validator("seeds")
    @classmethod
    def _seeds_nonneg(cls, v: list[int]) -> list[int]:
        if any(s < 0 for s in v):
            raise ValueError("seeds must be non-negative")
        return v

    @field_validator("steps")
    @classmethod
    def _steps_positive(cls, v: int | None) -> int | None:
        if v is not None and v <= 0:
            raise ValueError("steps must be positive")
        return v

    @model_validator(mode="after")
    def _size_positive(self) -> GenerationRequest:
        for name in ("width", "height"):
            val = getattr(self, name)
            if val is not None and val <= 0:
                raise ValueError(f"{name} must be positive")
        return self


class JobState(enum.StrEnum):
    """Terminal + non-terminal states shared by every backend job."""

    QUEUED = "queued"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"


class GenerationResult(BaseModel):
    """The outcome of a generation job.

    Carries the resolved run identity (backend, model, seeds), the content
    addresses of the produced artifacts (``artifact_shas`` — the store keys in
    ``artifacts.py`` / ``gen_artifacts``), timing, and any error. ``cost_usd`` is
    populated only for cloud jobs (ADR-073 §4).

    **Per-seed reporting** (``per_seed_shas`` / ``per_seed_seconds``) is what makes a
    multi-seed job attributable: ``artifact_shas`` is a *compacted* list (a seed whose
    image is refused by the safety gate contributes nothing), so its index cannot be
    mapped back onto ``seeds``. ``per_seed_shas`` is index-aligned with ``seeds`` and
    carries ``None`` for a seed that produced no artifact; ``per_seed_seconds`` is the
    generate+persist wall-clock of each seed, **excluding the one-time model load** —
    the load-excluded per-image cost a batched caller needs to report honestly against
    the amortized ``wall / N``. Both are optional: a backend that does not report them
    leaves them empty, and callers fall back to positional alignment.
    """

    job_id: str
    status: JobState
    model_id: str | None = None
    backend: str | None = None
    seeds: list[int] = Field(default_factory=list)
    artifact_shas: list[str] = Field(default_factory=list)
    #: Index-aligned with ``seeds``; ``None`` where a seed produced no artifact.
    per_seed_shas: list[str | None] = Field(default_factory=list)
    #: Index-aligned with ``seeds``; generate+persist seconds, model load EXCLUDED.
    per_seed_seconds: list[float] = Field(default_factory=list)
    gpu_lease_held_ms: int | None = None
    cost_usd: float | None = None
    error: str | None = None


__all__ = [
    "ControlSignal",
    "GenerationRequest",
    "GenerationResult",
    "Intent",
    "JobState",
    "LoraSpec",
    "Modality",
]
