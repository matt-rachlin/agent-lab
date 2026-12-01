"""Backend protocol for the diffusion domain (ADR-073, plan §2.2).

Every execution backend — the default local ``diffusers`` substrate, the
sandboxed ComfyUI second backend, and the cloud adapters — implements the same
three-call, job-handle contract so local and cloud are interchangeable (plan
§2.2: "design local like the cloud MCPs"). ``submit`` returns immediately with a
:class:`JobHandle`; the caller ``poll``s it to observe progress and ``fetch``es
the :class:`GenerationResult` once terminal. This decoupled submit/poll/fetch
shape is the "async job handle" — it maps onto a blocking local generator and a
polled cloud endpoint alike without changing the caller.

This module is protocol-only for the structural phase: it declares the contract
that ``backends/diffusers_local.py`` (default) and the others will satisfy. No
torch, no diffusers imports — safe in the gate venv.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Protocol, runtime_checkable

from lab.diffusion.request import GenerationRequest, GenerationResult, JobState


@dataclass(slots=True)
class JobHandle:
    """An opaque, backend-agnostic reference to a submitted generation job.

    ``job_id`` is the lab-side id (also the ``gen_jobs`` row key); ``native_ref``
    is the backend's own handle (a cloud provider job id, a pueue task id, a
    local future key) that ``poll``/``fetch`` use to look the job up.
    """

    job_id: str
    backend: str
    status: JobState = JobState.QUEUED
    native_ref: str | None = None
    detail: dict[str, str] = field(default_factory=dict)


@runtime_checkable
class Backend(Protocol):
    """The contract every diffusion execution backend implements.

    Implementations acquire ``lab.core.gpu_lease`` around their load path, are
    single-model-resident, and are yielding tenants of the shared GPU (ADR-073) —
    but that discipline lives in the concrete backend, not this protocol.
    """

    @property
    def name(self) -> str:
        """Stable backend identifier (matches ``GenerationRequest.backend``)."""
        ...

    def submit(self, request: GenerationRequest) -> JobHandle:
        """Enqueue ``request`` and return a handle immediately (non-blocking)."""
        ...

    def poll(self, handle: JobHandle) -> JobHandle:
        """Return an updated handle reflecting the job's current state."""
        ...

    def fetch(self, handle: JobHandle) -> GenerationResult:
        """Return the terminal result; raises if the job is not yet terminal."""
        ...


__all__ = ["Backend", "JobHandle"]
