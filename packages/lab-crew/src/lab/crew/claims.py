"""Claims — declare intent to write a resource, detect cross-session collisions.

This is crew's answer to the lab's #1 recurring friction: parallel writers on the
shared ``/data/lab/code`` tree (branch-switch rollbacks) and shared ``out_dir``
clobbers. A session ``claim``s a path/glob/EXP before writing; an overlapping
active **write** claim from another session is surfaced (warn, or hard-block).
Turns ``lab-parallel-orchestrator``'s advice into a mechanism.

``resources_overlap`` is pure (unit-tested without Postgres). It now *lives* in
``lab.crew.protocol`` — the PreToolUse claim gate has to reason about overlap on
the write hot path, where importing this module (and so psycopg) is out of
budget. It is re-exported here so the public API is unchanged.
"""

from __future__ import annotations

import contextlib

from lab.crew import protocol as P
from lab.crew import store
from lab.crew.bus import Bus
from lab.crew.identity import SelfIdentity
from lab.crew.protocol import has_glob as _has_glob
from lab.crew.protocol import normalize_resource as _normalize
from lab.crew.protocol import resources_overlap
from lab.crew.store import Claim

__all__ = [
    "Claim",
    "claim",
    "find_collisions",
    "refresh_claim_index",
    "release",
    "resources_overlap",
]

# Re-exported for callers that imported them from here; the definitions are in
# ``protocol`` so the hot path can use them stdlib-only.
_ = (_normalize, _has_glob)


def find_collisions(
    resource: str, *, mode: str = "write", exclude_session: str | None = None
) -> list[Claim]:
    """Active claims from *other* sessions that overlap ``resource``.

    Two read claims never collide; a collision requires at least one write side.
    """
    hits: list[Claim] = []
    for c in store.active_claims():
        if c.session_id == exclude_session:
            continue
        if mode != "write" and c.mode != "write":
            continue
        if resources_overlap(resource, c.resource):
            hits.append(c)
    return hits


def claim(
    ident: SelfIdentity,
    resource: str,
    *,
    kind: str = "path",
    mode: str = "write",
    note: str | None = None,
    bus: Bus | None = None,
) -> tuple[int, list[Claim]]:
    """Record a claim and return ``(claim_id, colliding_claims)``.

    The claim is always recorded (durable intent); the caller decides whether a
    non-empty collision list is a warning or a hard stop. A collision also emits
    a ``claim.collision`` event so the TUI/other sessions see it live.
    """
    # Store the canonical form. The claim board is compared against absolute
    # tool paths by the PreToolUse gate, so a relative resource as-typed would
    # simply never match and the claim would protect nothing.
    resource = P.canonicalize_resource(resource, ident.cwd)
    collisions = find_collisions(resource, mode=mode, exclude_session=ident.session_id)
    claim_id = store.add_claim(ident.session_id, resource, kind=kind, mode=mode, note=note)
    bus = bus or Bus()
    refresh_claim_index(bus=bus)
    bus.emit(P.EV_CLAIM, session_id=ident.session_id, resource=resource, mode=mode)
    if collisions:
        owners = sorted({c.owner_name or c.session_id for c in collisions})
        bus.emit(
            P.EV_CLAIM_COLLISION, session_id=ident.session_id, resource=resource, owners=owners
        )
        store.log_event(
            ident.session_id, P.EV_CLAIM_COLLISION, {"resource": resource, "owners": owners}
        )
    return claim_id, collisions


def release(ident: SelfIdentity, resource: str | None = None, bus: Bus | None = None) -> int:
    """Release this session's claim(s); returns the number released."""
    n = store.release_claims(ident.session_id, resource)
    if n:
        bus = bus or Bus()
        refresh_claim_index(bus=bus)
        bus.emit(P.EV_CLAIM_RELEASE, session_id=ident.session_id, resource=resource)
    return n


def refresh_claim_index(*, bus: Bus | None = None) -> None:
    """Republish the whole active-claim resource SET to Valkey (best-effort).

    A full rebuild rather than incremental SADD/SREM: mutations are rare (tens
    per day) and the set is tiny, so correctness-by-construction beats keeping
    two stores in sync — a drifted index would either hide a real collision or
    invent a phantom one. Callers that release claims *outside* this module
    (``store.mark_gone`` on SessionEnd/reap) should call this afterwards.
    """
    with contextlib.suppress(Exception):
        (bus or Bus()).set_claim_index([c.resource for c in store.active_claims()])
