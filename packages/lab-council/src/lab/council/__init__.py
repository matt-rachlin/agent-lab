"""lab.council — model council: registry, consult engine, bus, ledger (R1-R26).

Phase 1 public surface. The SDK (``Consultation``/``agent_run``), the
Claude-Code hook, and the executor contract land in later phases.

Imports are **lazy** (PEP 562 ``__getattr__``): merely importing
``lab.council`` — or any submodule such as ``lab.council.hook`` — must not
pull in pydantic / ``lab.platform`` / the consult engine. The hook is a
<10 ms hot path (R28) and importing ``lab.council.hook`` necessarily runs
this package ``__init__``; keeping it free of eager heavy imports is what
lets the hook stay stdlib+redis-only. Public symbols resolve on first
access and are then cached in ``globals()``.
"""

from __future__ import annotations

import importlib
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    # Redundant-alias re-exports (``X as X``) so type checkers see the public
    # symbols without ruff flagging them unused; runtime resolution is lazy
    # via ``__getattr__`` below.
    from lab.council.bus import Bus as Bus
    from lab.council.bus import emit_event as emit_event
    from lab.council.engine import ConsultResult as ConsultResult
    from lab.council.engine import MemberResult as MemberResult
    from lab.council.engine import consult as consult
    from lab.council.registry import ModelCard as ModelCard
    from lab.council.registry import Registry as Registry
    from lab.council.registry import RegistryError as RegistryError
    from lab.council.registry import ResolveFilters as ResolveFilters
    from lab.council.registry import Strength as Strength
    from lab.council.registry import load_registry as load_registry
    from lab.council.registry import resolve as resolve
    from lab.council.schema import SCHEMA_VERSION as SCHEMA_VERSION
    from lab.council.schema import ConsultEndPayload as ConsultEndPayload
    from lab.council.schema import ConsultStartPayload as ConsultStartPayload
    from lab.council.schema import Event as Event
    from lab.council.sdk import AgentRun as AgentRun
    from lab.council.sdk import Consultation as Consultation
    from lab.council.sdk import ConsultationError as ConsultationError
    from lab.council.sdk import agent_run as agent_run

# symbol -> defining submodule (resolved lazily on first attribute access)
_EXPORTS: dict[str, str] = {
    "SCHEMA_VERSION": "lab.council.schema",
    "ConsultEndPayload": "lab.council.schema",
    "ConsultStartPayload": "lab.council.schema",
    "Event": "lab.council.schema",
    "Bus": "lab.council.bus",
    "emit_event": "lab.council.bus",
    "ConsultResult": "lab.council.engine",
    "MemberResult": "lab.council.engine",
    "consult": "lab.council.engine",
    "ModelCard": "lab.council.registry",
    "Registry": "lab.council.registry",
    "RegistryError": "lab.council.registry",
    "ResolveFilters": "lab.council.registry",
    "Strength": "lab.council.registry",
    "load_registry": "lab.council.registry",
    "resolve": "lab.council.registry",
    "AgentRun": "lab.council.sdk",
    "Consultation": "lab.council.sdk",
    "ConsultationError": "lab.council.sdk",
    "agent_run": "lab.council.sdk",
}

__all__ = [
    "SCHEMA_VERSION",
    "AgentRun",
    "Bus",
    "ConsultEndPayload",
    "ConsultResult",
    "ConsultStartPayload",
    "Consultation",
    "ConsultationError",
    "Event",
    "MemberResult",
    "ModelCard",
    "Registry",
    "RegistryError",
    "ResolveFilters",
    "Strength",
    "agent_run",
    "consult",
    "emit_event",
    "load_registry",
    "resolve",
]


def __getattr__(name: str) -> Any:
    module = _EXPORTS.get(name)
    if module is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    obj = getattr(importlib.import_module(module), name)
    globals()[name] = obj  # cache so subsequent access skips __getattr__
    return obj


def __dir__() -> list[str]:
    return list(__all__)
