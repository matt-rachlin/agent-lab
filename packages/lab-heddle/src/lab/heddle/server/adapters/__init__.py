"""Source adapters — one module per lab state source (design §4.2).

Each adapter implements the :class:`lab.heddle.server.hub.Adapter` contract:
``start(emit)`` / ``stop()`` / ``freshness()``. Adapters degrade independently
(spec §3.7): a down source is a typed freshness verdict, never an exception on
the hub path, and never an empty-looking fleet.
"""

from lab.heddle.server.adapters.base import PollingAdapter

__all__ = ["PollingAdapter"]
