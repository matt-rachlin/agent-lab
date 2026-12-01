"""Composed generation recipes (plan §2.2).

Each module exposes module-level, typed functions — the ComfyMind SWI lesson: a
module API beats raw graphs. Every function takes a :class:`GenerationRequest`
(or a small typed params object) and returns a :class:`GenerationResult`, so the
CLI, the service, and an agent tool surface all call the same code path.

Heavy imports (torch / diffusers / rembg / realesrgan) live inside the functions,
so importing ``lab.diffusion.pipelines`` is safe in the torch-less gate venv.
"""

from __future__ import annotations

from lab.diffusion.pipelines import controlled_t2i, cutout, t2i, upscale

__all__ = ["controlled_t2i", "cutout", "t2i", "upscale"]
