"""lab.bodies.architect — meta-agent that drafts EXP-NNN pre-regs (EXP-028).

Given a one-line goal, drafts a `docs/exp/EXP-NNN-<slug>.md` matching the
lab's pre-reg convention. Read-only over docs/, ADRs, lab DB schema, and
the existing-bodies inventory. The user reviews-and-merges; the
architect does not commit.

Six read-only tools:
- ``read_adr(slug)`` — read docs/adr/ADR-NNN.md
- ``list_recent_exps(n=10)`` — recent EXP-NNN docs for numbering / style
- ``read_exp(slug_or_doc_id)`` — fetch a specific EXP-NNN as precedent
- ``list_existing_bodies()`` — scan packages/lab-bodies/src/lab/bodies/
  to prevent body-name collisions (would have caught EXP-024's
  maintainer / ops collision)
- ``lab_db_schema()`` — return relevant SQL schema
- ``pre_reg_template()`` — canonical EXP-NNN skeleton

H1 holds by construction: no write tool registered.

Pre-reg: docs/exp/EXP-028-spec-writer-meta-agent.md.
"""

from lab.bodies.architect.architect import spec
from lab.bodies.architect.tools import (
    build_tools,
    lab_db_schema,
    list_existing_bodies,
    list_recent_exps,
    pre_reg_template,
    read_adr,
    read_exp,
)

__all__ = [
    "build_tools",
    "lab_db_schema",
    "list_existing_bodies",
    "list_recent_exps",
    "pre_reg_template",
    "read_adr",
    "read_exp",
    "spec",
]
