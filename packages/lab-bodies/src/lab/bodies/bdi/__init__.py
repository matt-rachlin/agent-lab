"""lab.bodies.bdi — Belief/Desire/Intention body.

Two surfaces live here:

- **v1** (skeleton, LLM-driven): one-step ``update_beliefs → revise_desires →
  commit_intention → act`` via :func:`step`. Tools mutate an in-memory state
  dict threaded through the run. Useful for cases where the model itself
  curates the world model.
- **v2** (genuine BDI, symbolic): :class:`PlanLibrary` + :class:`IntentionStack`
  + intention reconsideration per Rao/Georgeff (1995). Driven by
  :func:`bdi_v2_step`. No LLM is invoked.

v2 is additive — v1 callers keep working.
"""

from lab.bodies.bdi.bdi import bdi_tools, step
from lab.bodies.bdi.tools import (
    add_desire,
    commit_intention,
    update_belief,
)
from lab.bodies.bdi.v2 import (
    Beliefs,
    Intention,
    IntentionStack,
    Plan,
    PlanLibrary,
    Precondition,
    bdi_v2_step,
)

__all__ = [
    "Beliefs",
    "Intention",
    "IntentionStack",
    "Plan",
    "PlanLibrary",
    "Precondition",
    "add_desire",
    "bdi_tools",
    "bdi_v2_step",
    "commit_intention",
    "step",
    "update_belief",
]
