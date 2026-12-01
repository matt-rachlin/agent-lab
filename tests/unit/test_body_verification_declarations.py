"""Walk every body and assert each has an ADR-014 amendment 2026-06-18
verification declaration.

Single registry under ``lab.bodies._verification_registry`` is the
source-of-truth (least-invasive shape). This test enforces:

1. Every package directory under ``packages/lab-bodies/src/lab/bodies/``
   has an entry in :data:`BODY_VERIFICATION`.
2. No stale registry entries (every key maps to a real directory).
3. Every non-``REQUIRED`` body ships a non-empty
   ``verification_rationale`` (amendment §2 — "one-line Why").
4. Names round-trip (entry's ``.name`` matches its dict key).

Metadata-only — runtime ``verifier_stage`` gating is a follow-up.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from lab.bodies._verification_registry import BODY_VERIFICATION
from lab.platform.body_metadata import BodyMetadata, BodyVerification


def _bodies_dir() -> Path:
    # repo root → packages/lab-bodies/src/lab/bodies/
    here = Path(__file__).resolve()
    for parent in here.parents:
        candidate = parent / "packages" / "lab-bodies" / "src" / "lab" / "bodies"
        if candidate.is_dir():
            return candidate
    msg = "could not locate packages/lab-bodies/src/lab/bodies/ from test"
    raise RuntimeError(msg)


def _discovered_body_names() -> set[str]:
    bodies = _bodies_dir()
    names: set[str] = set()
    for child in bodies.iterdir():
        if not child.is_dir():
            continue
        if child.name.startswith("_"):
            continue
        if child.name == "__pycache__":
            continue
        names.add(child.name)
    return names


def test_every_body_has_a_verification_declaration() -> None:
    """No body may exist without a registry entry — amendment forces a
    classification, not a default-by-omission."""
    discovered = _discovered_body_names()
    registered = set(BODY_VERIFICATION.keys())
    missing = discovered - registered
    assert not missing, (
        f"bodies without a verification declaration: {sorted(missing)} — "
        f"add an entry to lab.bodies._verification_registry.BODY_VERIFICATION"
    )


def test_no_stale_registry_entries() -> None:
    """Every registry key must map to a real body directory."""
    discovered = _discovered_body_names()
    registered = set(BODY_VERIFICATION.keys())
    stale = registered - discovered
    assert not stale, f"registry references non-existent body directories: {sorted(stale)}"


@pytest.mark.parametrize("body_name", sorted(BODY_VERIFICATION))
def test_entry_name_matches_key(body_name: str) -> None:
    entry = BODY_VERIFICATION[body_name]
    assert isinstance(entry, BodyMetadata)
    assert entry.name == body_name, (
        f"registry key {body_name!r} does not match entry.name {entry.name!r}"
    )


@pytest.mark.parametrize("body_name", sorted(BODY_VERIFICATION))
def test_non_required_has_rationale(body_name: str) -> None:
    """Amendment §2: non-REQUIRED bodies must carry a one-line Why."""
    entry = BODY_VERIFICATION[body_name]
    if entry.verification is BodyVerification.REQUIRED:
        return
    assert entry.verification_rationale, (
        f"body {body_name!r} is declared "
        f"{entry.verification.value!r} without a verification_rationale — "
        f"ADR-014 amendment §2 requires a one-line Why."
    )
    assert entry.verification_rationale.strip(), (
        f"body {body_name!r}: verification_rationale must be non-blank"
    )


def test_counts_match_audit_report() -> None:
    """Floor-only drift guard: counts must never go *below* the most-recent
    audit-report numbers. Going *above* is allowed without a same-commit
    audit-report bump — new bodies are common, audit refreshes batch. The
    strict invariant ("every body declares a posture") lives in
    :func:`test_every_body_has_a_verification_declaration`."""
    required = sum(
        1 for m in BODY_VERIFICATION.values() if m.verification is BodyVerification.REQUIRED
    )
    optional = sum(
        1 for m in BODY_VERIFICATION.values() if m.verification is BodyVerification.OPTIONAL
    )
    none = sum(1 for m in BODY_VERIFICATION.values() if m.verification is BodyVerification.NONE)
    total = len(BODY_VERIFICATION)

    assert required >= 31, (
        f"required count regressed: {required} (audit floor 31 post-2026-07-04-portfolio-archival) — "
        f"refresh analysis/body-verification-audit-2026-06-18.md"
    )
    assert optional >= 3, (
        f"optional count regressed: {optional} (audit floor 3) — "
        f"refresh analysis/body-verification-audit-2026-06-18.md"
    )
    assert none >= 6, (
        f"none count regressed: {none} (audit floor 6 post-merge+dspy_compile_target) — "
        f"refresh analysis/body-verification-audit-2026-06-18.md"
    )
    assert total >= 40, (
        f"total bodies regressed: {total} (audit floor 40 post-2026-07-04-portfolio-archival) — "
        f"refresh analysis/body-verification-audit-2026-06-18.md"
    )


def test_every_importable_body_has_declaration() -> None:
    """Strict invariant: every body actually importable from ``lab.bodies``
    must have a ``BODY_VERIFICATION`` entry. This catches bodies that the
    filesystem-walk in :func:`test_every_body_has_a_verification_declaration`
    might miss (e.g. re-exported submodules, packages with non-standard
    layouts) by going through the import surface instead of the directory
    tree.

    The count-floor test above is the proxy that's allowed to lag; THIS is
    the strict invariant that cannot lag — a body without a declaration
    cannot ship at all per ADR-014 amendment §2.
    """
    import importlib
    import pkgutil

    import lab.bodies as bodies_pkg

    importable: set[str] = set()
    for module_info in pkgutil.iter_modules(bodies_pkg.__path__):
        name = module_info.name
        if name.startswith("_"):
            continue
        # Only count subpackages (body directories), not loose modules.
        if not module_info.ispkg:
            continue
        # Round-trip importability — if it can't import, it can't ship.
        try:
            importlib.import_module(f"lab.bodies.{name}")
        except Exception:
            # Broad on purpose: import failure means the body can't ship anyway,
            # which is a separate problem from "did it register a posture?".
            continue
        importable.add(name)

    registered = set(BODY_VERIFICATION.keys())
    missing = importable - registered
    assert not missing, (
        f"importable bodies without a verification declaration: {sorted(missing)} — "
        f"every body in lab.bodies.* must register in BODY_VERIFICATION "
        f"(ADR-014 amendment §2)"
    )
