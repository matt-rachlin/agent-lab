"""coder v2 (ADR-056) — whitespace-tolerant propose_patch matching.

Additive fork of :mod:`lab.bodies.coder`; v1 stays the default export of the
parent package. Import as ``from lab.bodies.coder.v2 import code``.
"""

from lab.bodies._archive.coder.v2.coder import CoderResult, code

__all__ = ["CoderResult", "code"]
