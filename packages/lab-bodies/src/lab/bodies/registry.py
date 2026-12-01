"""Body registry runtime gate (ADR-014 amendment 2026-06-18 Q5 followup).

Two-layer runtime enforcement of the verification-declaration regime that
:mod:`lab.bodies._verification_registry` defines:

1. **Build-time gate** — :func:`build_registry` walks every body package
   directory under ``packages/lab-bodies/src/lab/bodies/`` and confirms every
   discovered body has an entry in :data:`BODY_VERIFICATION`. A missing
   entry, a stale entry, or an entry whose ``name`` does not round-trip
   raises :class:`BodyDeclarationMissing` / :class:`BodyDeclarationStale`
   with the offending body, its package directory path, and the line of
   :mod:`lab.bodies._verification_registry` to fix. The build runs once at
   import time and the result is cached on :data:`REGISTRY`.

2. **Compose-time gate** — :func:`require_declared` looks up a body name in
   the registry and raises :class:`BodyDeclarationMissing` when the lookup
   fails. Pair it with
   :func:`lab.platform.composition.check_pipeline_verification` to enforce
   ADR-014 §5 / amendment §3 compatibility rules at composition time. The
   platform-layer checker takes a posture map as input so that
   ``lab-platform`` does not depend on ``lab-bodies`` (workspace dep
   direction, ADR-017 + ADR-022); :func:`posture_map` produces that input.

Both gates fail FAST and LOUD: a misconfigured body must not silently
compose into a pipeline that then issues unverifiable claims. ADR-008's
result-trust ladder relies on every claim-emitting body being declared.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from lab.bodies._verification_registry import BODY_VERIFICATION
from lab.platform.body_metadata import BodyMetadata

__all__ = [
    "REGISTRY",
    "BodyDeclarationMissing",
    "BodyDeclarationStale",
    "BodyRegistry",
    "build_registry",
    "posture_map",
    "require_declared",
]


# --------------------------------------------------------------------------- #
# Errors
# --------------------------------------------------------------------------- #


class BodyDeclarationMissing(RuntimeError):
    """Raised when a body has no entry in :data:`BODY_VERIFICATION`.

    Carries the body's package name plus the package-directory path so the
    fix is one-line obvious: add an entry to
    ``packages/lab-bodies/src/lab/bodies/_verification_registry.py``.
    """


class BodyDeclarationStale(RuntimeError):
    """Raised when :data:`BODY_VERIFICATION` references a body directory
    that no longer exists (e.g. body was renamed or removed without
    updating the registry).
    """


# --------------------------------------------------------------------------- #
# Registry build
# --------------------------------------------------------------------------- #


def _bodies_dir() -> Path:
    """Path to ``packages/lab-bodies/src/lab/bodies/``.

    Anchored on this module's own file so it works from a checkout, a uv
    venv install, and an editable install equally well.
    """
    return Path(__file__).resolve().parent


def _discovered_body_names(bodies_dir: Path) -> set[str]:
    """Walk ``bodies_dir`` and return body package directory names.

    Skips dunder dirs and any leading-underscore module (those are
    registry / metadata internals, not bodies). Mirrors the discovery
    rule already used by
    :mod:`tests.unit.test_body_verification_declarations`.
    """
    names: set[str] = set()
    for child in bodies_dir.iterdir():
        if not child.is_dir():
            continue
        if child.name.startswith("_"):
            continue
        if child.name == "__pycache__":
            continue
        names.add(child.name)
    return names


@dataclass(frozen=True)
class BodyRegistry:
    """Immutable view of the canonical body registry built at import time.

    Pairs the per-body :class:`BodyMetadata` with the package directory
    path for diagnostics. Use :meth:`get` for compose-time lookup; the
    registry intentionally exposes only ``Mapping``-shaped access so
    accidental mutation cannot drift the runtime gate.
    """

    metadata: dict[str, BodyMetadata]
    directory: Path

    def get(self, name: str) -> BodyMetadata:
        """Return metadata for ``name``; raise :class:`BodyDeclarationMissing`
        when no declaration exists.

        The error message names the body and points at the registry file
        to fix — same shape as the build-time gate so the fix is
        invariant to how the gate triggered.
        """
        try:
            return self.metadata[name]
        except KeyError as exc:
            raise BodyDeclarationMissing(
                f"body {name!r}: no verification declaration. "
                f"Add an entry to packages/lab-bodies/src/lab/bodies/"
                f"_verification_registry.py BODY_VERIFICATION. "
                f"ADR-014 amendment 2026-06-18 §2 requires every "
                f"composition body to declare its verification posture."
            ) from exc

    def __contains__(self, name: object) -> bool:
        return isinstance(name, str) and name in self.metadata

    def __iter__(self):  # type: ignore[no-untyped-def]
        return iter(self.metadata)

    def __len__(self) -> int:
        return len(self.metadata)


def build_registry(
    metadata: dict[str, BodyMetadata] | None = None,
    bodies_dir: Path | None = None,
) -> BodyRegistry:
    """Build (and validate) the canonical body registry.

    Layer (a) of the Q5 runtime gate. Walks every body package directory
    and confirms each has an entry in ``metadata``; raises on any
    discrepancy:

    - **Missing declaration** — a body directory exists but has no entry.
      Raises :class:`BodyDeclarationMissing` naming the body, its path,
      and the registry file to edit.
    - **Stale declaration** — an entry references a body directory that
      no longer exists. Raises :class:`BodyDeclarationStale`.
    - **Round-trip mismatch** — an entry's ``BodyMetadata.name`` does not
      match its dict key. Raises :class:`BodyDeclarationStale` (it's a
      structurally broken entry).

    Default arguments build the production registry from the live
    ``BODY_VERIFICATION`` dict against the on-disk body directories. The
    arguments are exposed so the unit test can construct deliberate
    broken-fixture registries.
    """
    md = BODY_VERIFICATION if metadata is None else metadata
    bdir = _bodies_dir() if bodies_dir is None else bodies_dir
    discovered = _discovered_body_names(bdir)
    registered = set(md.keys())

    missing = sorted(discovered - registered)
    if missing:
        first = missing[0]
        raise BodyDeclarationMissing(
            f"{len(missing)} body/bodies have no verification declaration: "
            f"{missing}. First offender: {first!r} at "
            f"{bdir / first}. "
            f"Add an entry to packages/lab-bodies/src/lab/bodies/"
            f"_verification_registry.py BODY_VERIFICATION (ADR-014 "
            f"amendment 2026-06-18 §2)."
        )

    stale = sorted(registered - discovered)
    if stale:
        raise BodyDeclarationStale(
            f"{len(stale)} verification declaration(s) reference body "
            f"directories that no longer exist: {stale}. Remove the "
            f"entries from packages/lab-bodies/src/lab/bodies/"
            f"_verification_registry.py BODY_VERIFICATION."
        )

    for key, entry in md.items():
        if entry.name != key:
            raise BodyDeclarationStale(
                f"verification declaration round-trip failure: "
                f"BODY_VERIFICATION[{key!r}].name == {entry.name!r}. "
                f"Fix the entry so the dict key and BodyMetadata.name "
                f"agree."
            )

    return BodyRegistry(metadata=dict(md), directory=bdir)


#: Canonical body registry, built and validated at import time.
#:
#: Any import of :mod:`lab.bodies.registry` triggers
#: :func:`build_registry`. A misconfigured body therefore fails fast at
#: first import — well before a compose-time lookup or a sweep run.
REGISTRY: BodyRegistry = build_registry()


# --------------------------------------------------------------------------- #
# Compose-time helpers
# --------------------------------------------------------------------------- #


def require_declared(name: str) -> BodyMetadata:
    """Convenience: look up ``name`` in the canonical :data:`REGISTRY`.

    Raises :class:`BodyDeclarationMissing` with the same shape as the
    build-time error. Use at body-import boundaries (e.g. inside a
    :func:`compose` call) so a missing declaration surfaces at compose
    time rather than as a silent unverifiable claim downstream.
    """
    return REGISTRY.get(name)


def posture_map(
    names: list[str] | tuple[str, ...] | None = None,
) -> dict[str, str]:
    """Return ``{body_name -> posture_value}`` for the given names.

    Values are the string form of :class:`BodyVerification` (i.e.
    ``"required"`` / ``"optional"`` / ``"none"``) — that matches the
    input signature of
    :func:`lab.platform.composition.check_pipeline_verification` and
    avoids leaking the enum type across the workspace dep boundary
    (ADR-017 + ADR-022). When ``names`` is None, returns the full
    registry.
    """
    if names is None:
        return {n: m.verification.value for n, m in REGISTRY.metadata.items()}
    return {n: REGISTRY.get(n).verification.value for n in names}
