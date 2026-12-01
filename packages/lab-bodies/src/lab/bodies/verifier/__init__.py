"""lab.bodies.verifier — composition Stage 2 verifier body (EXP-018, ADR-014).

Constrained read-only LAR caller that audits a researcher's
`{answer, citations, tool_results}` payload against the sources the
researcher actually fetched. Two tools: `quote` (substring against the
researcher's cached fetches; pure `read`) and `link_check`
(URL liveness; `external_read`). The verifier cannot run new searches —
that constraint is what makes EXP-018's H4 attribution well-posed.
"""

from lab.bodies.verifier.tools import (
    _quote_against,
    link_check,
    verification_tools,
)
from lab.bodies.verifier.verifier import verify

__all__ = [
    "_quote_against",
    "link_check",
    "verification_tools",
    "verify",
]
