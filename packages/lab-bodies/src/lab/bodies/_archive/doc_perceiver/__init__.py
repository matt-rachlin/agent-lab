"""lab.bodies.doc_perceiver — VLM-backed PDF/image perception body (skeleton).

Thin LAR caller that parses a PDF (or image) into structured text via a
vision-language model. Tools render PDF pages into PIL images; the body sends
them to a VLM via the runtime and returns ``{text, layout, figures, tables}``.

The VLM hookup is not yet wired (no ``lab.platform.vlm`` yet); the body raises
``NotImplementedError("ROAD: ...")`` in the un-implemented path rather than
silently passing. The skeleton (tools + entry + return shape + auth gate) is
real and unit-tested.
"""

from lab.bodies._archive.doc_perceiver.doc_perceiver import perceive, perception_tools
from lab.bodies._archive.doc_perceiver.tools import pdf_render

__all__ = [
    "pdf_render",
    "perceive",
    "perception_tools",
]
