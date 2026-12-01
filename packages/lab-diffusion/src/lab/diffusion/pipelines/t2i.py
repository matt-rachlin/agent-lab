"""Text-to-image recipe — the base generation path (plan §2.2, §6).

Thin, typed wrapper over :class:`DiffusersLocalBackend`: resolve a backend, submit
the request, return the terminal :class:`GenerationResult`. This is the single
code path the CLI (``lab diffusion generate``), the UDS service, and a Phase-4
agent tool all funnel through, so safety + provenance + the ``gen_jobs`` lifecycle
are wired exactly once.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from lab.diffusion.request import GenerationRequest, GenerationResult

if TYPE_CHECKING:  # pragma: no cover
    from lab.diffusion.backends.diffusers_local import DiffusersLocalBackend

__all__ = ["text_to_image"]


def text_to_image(
    request: GenerationRequest,
    *,
    backend: DiffusersLocalBackend | None = None,
    run_ref: str | None = None,
    gpu_wait_sec: float = 600.0,
) -> GenerationResult:
    """Generate image(s) for ``request`` through the local diffusers backend.

    Args:
        request: the fully-specified generation request (validated at construction).
        backend: an existing backend to reuse; a fresh one is created when None.
        run_ref: labjobs / Heddle run id stamped onto every ``gen_artifacts`` row.
        gpu_wait_sec: how long to wait for the shared GPU to free before giving up
            (ADR-076 yielding tenant — pass a short value to avoid camping).

    Returns:
        The terminal :class:`GenerationResult` (``status`` succeeded or failed).
    """
    if backend is None:
        from lab.diffusion.backends.diffusers_local import DiffusersLocalBackend

        backend = DiffusersLocalBackend(run_ref=run_ref, gpu_wait_sec=gpu_wait_sec)
    handle = backend.submit(request)
    return backend.fetch(handle)
