"""Backcompat shim — `lab.finding` was moved to `lab.core.finding` by the
2026-06-15 audit P2.2 (breaks the lab-sweep <-> lab-cli cycle).

New code MUST import from `lab.core.finding`.

TODO(2026-07-01): remove this shim after apps/ migrate and any external
consumer is updated.
"""

from lab.core.finding import *  # noqa: F403
