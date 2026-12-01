"""media_generator body — LLM-driven diffusion generation tool surface (Phase 4).

Public API: the :func:`media_generator` entrypoint + :func:`build_tools`. See
``body.py`` for the ADR-039 container-spec declaration and the tool loop.
"""

from __future__ import annotations

from lab.bodies.media_generator.body import MediaGenerationResult, media_generator
from lab.bodies.media_generator.tools import build_tools

__all__ = ["MediaGenerationResult", "build_tools", "media_generator"]
