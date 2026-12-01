"""ADR-014 Q5 runtime gate — two-layer verification declaration enforcement.

Covers both layers of the gate:

1. **Build-time** (:mod:`lab.bodies.registry`) — the canonical registry is
   built at import time; a missing declaration / a stale declaration / a
   name round-trip mismatch raises a typed error pointing at the file to
   edit.

2. **Compose-time**
   (:func:`lab.platform.composition.check_pipeline_verification`) — a
   pipeline whose stages reference declared bodies must satisfy
   ADR-014 §5 + amendment §§2-3 rules: REQUIRED bodies need a downstream
   ``verifier_stage``; a NONE body cannot be the terminal stage.

The "real registry" regression test iterates every entry in
``BODY_VERIFICATION`` and confirms the live registry build succeeds —
this is the guard that keeps the 55 declared bodies declared as new
bodies land.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from lab.bodies._verification_registry import BODY_VERIFICATION
from lab.bodies.registry import (
    REGISTRY,
    BodyDeclarationMissing,
    BodyDeclarationStale,
    BodyRegistry,
    build_registry,
    posture_map,
    require_declared,
)
from lab.platform.body_metadata import BodyMetadata, BodyVerification
from lab.platform.composition import (
    VERIFIER_STAGE_NAMES,
    IncompatibleCompositionError,
    check_pipeline_verification,
)

# --------------------------------------------------------------------------- #
# Layer (a): build-time gate against the live registry (regression sweep)
# --------------------------------------------------------------------------- #


def test_live_registry_builds_clean() -> None:
    """Regression: the live ``BODY_VERIFICATION`` dict + body directory
    walk must agree. If a new body lands without a declaration this
    test FAILS and names the body."""
    registry = build_registry()
    assert isinstance(registry, BodyRegistry)
    assert len(registry) == len(BODY_VERIFICATION)


def test_every_registered_body_has_a_directory() -> None:
    """Every key in ``BODY_VERIFICATION`` maps to an on-disk body
    package directory under ``packages/lab-bodies/src/lab/bodies/``."""
    bodies_dir = REGISTRY.directory
    for name in BODY_VERIFICATION:
        assert (bodies_dir / name).is_dir(), (
            f"registered body {name!r} has no directory at {bodies_dir / name}"
        )


@pytest.mark.parametrize("body_name", sorted(BODY_VERIFICATION))
def test_every_body_resolves_via_require_declared(body_name: str) -> None:
    """The compose-time helper must succeed for every registered body."""
    md = require_declared(body_name)
    assert isinstance(md, BodyMetadata)
    assert md.name == body_name


# --------------------------------------------------------------------------- #
# Layer (a): build-time gate failure modes (fixture-based)
# --------------------------------------------------------------------------- #


def _broken_dir(tmp_path: Path, body_names: list[str]) -> Path:
    """Create a fake body directory tree under ``tmp_path``."""
    root = tmp_path / "bodies"
    root.mkdir()
    for name in body_names:
        (root / name).mkdir()
    # A leading-underscore module + a non-directory file — both must
    # be ignored by the discovery walk.
    (root / "_registry.py").write_text("# not a body\n")
    (root / "__init__.py").write_text("# not a body\n")
    (root / "__pycache__").mkdir()
    return root


def test_missing_declaration_raises_with_path_and_fix(tmp_path: Path) -> None:
    """Build-time gate fails fast when a body directory has no entry."""
    broken_dir = _broken_dir(tmp_path, ["regular_body", "undeclared_body"])
    metadata = {"regular_body": BodyMetadata(name="regular_body")}
    with pytest.raises(BodyDeclarationMissing) as excinfo:
        build_registry(metadata=metadata, bodies_dir=broken_dir)
    msg = str(excinfo.value)
    assert "undeclared_body" in msg
    assert "BODY_VERIFICATION" in msg
    assert "_verification_registry" in msg


def test_stale_declaration_raises(tmp_path: Path) -> None:
    """Build-time gate fails when an entry points at a non-existent dir."""
    broken_dir = _broken_dir(tmp_path, ["regular_body"])
    metadata = {
        "regular_body": BodyMetadata(name="regular_body"),
        "ghost_body": BodyMetadata(name="ghost_body"),
    }
    with pytest.raises(BodyDeclarationStale) as excinfo:
        build_registry(metadata=metadata, bodies_dir=broken_dir)
    assert "ghost_body" in str(excinfo.value)


def test_name_roundtrip_mismatch_raises(tmp_path: Path) -> None:
    """A metadata entry whose .name differs from its dict key is structurally
    broken — the build-time gate catches it."""
    broken_dir = _broken_dir(tmp_path, ["regular_body"])
    metadata = {"regular_body": BodyMetadata(name="not_regular_body")}
    with pytest.raises(BodyDeclarationStale) as excinfo:
        build_registry(metadata=metadata, bodies_dir=broken_dir)
    assert "round-trip" in str(excinfo.value).lower()


def test_require_declared_on_unknown_body_raises() -> None:
    """The compose-time lookup raises the same typed error as build-time."""
    with pytest.raises(BodyDeclarationMissing) as excinfo:
        require_declared("definitely_not_a_real_body_xyz")
    assert "BODY_VERIFICATION" in str(excinfo.value)


# --------------------------------------------------------------------------- #
# Layer (a): underscore + non-dir discovery rules
# --------------------------------------------------------------------------- #


def test_discovery_skips_underscore_and_non_directories(tmp_path: Path) -> None:
    """The discovery walk ignores leading-underscore modules, __pycache__,
    and non-directory entries. Adding such a file does NOT trigger the
    missing-declaration error."""
    broken_dir = _broken_dir(tmp_path, ["only_body"])
    # Plain file at top-level — not a body directory.
    (broken_dir / "extra.py").write_text("# noise\n")
    metadata = {"only_body": BodyMetadata(name="only_body")}
    registry = build_registry(metadata=metadata, bodies_dir=broken_dir)
    assert set(registry.metadata) == {"only_body"}


# --------------------------------------------------------------------------- #
# Layer (b): compose-time gate — REQUIRED needs downstream verifier
# --------------------------------------------------------------------------- #


def test_required_without_downstream_verifier_raises() -> None:
    """ADR-014 amendment §2: a REQUIRED body in a pipeline must be
    followed by a verifier_stage."""
    postures = {
        "analyst": BodyVerification.REQUIRED.value,
    }
    with pytest.raises(IncompatibleCompositionError) as excinfo:
        check_pipeline_verification(["analyst"], body_postures=postures)
    msg = str(excinfo.value)
    assert "analyst" in msg
    assert "verifier_stage" in msg
    assert "REQUIRED" in msg


def test_required_with_downstream_verifier_passes() -> None:
    """The fix for the previous test: add a verifier_stage downstream."""
    postures = {
        "analyst": BodyVerification.REQUIRED.value,
    }
    check_pipeline_verification(["analyst", "verifier_stage"], body_postures=postures)


def test_required_with_upstream_verifier_does_not_satisfy() -> None:
    """A verifier BEFORE the REQUIRED body does not satisfy the rule —
    the verifier must be DOWNSTREAM of the claim emitter."""
    postures = {
        "drafter": BodyVerification.REQUIRED.value,
    }
    with pytest.raises(IncompatibleCompositionError):
        check_pipeline_verification(["verifier_stage", "drafter"], body_postures=postures)


def test_verifier_alias_satisfies_required() -> None:
    """The sweep-runner body-bound `verifier` stage name also counts as a
    downstream verifier (aliases set)."""
    postures = {
        "drafter": BodyVerification.REQUIRED.value,
    }
    check_pipeline_verification(["drafter", "verifier"], body_postures=postures)


# --------------------------------------------------------------------------- #
# Layer (b): compose-time gate — NONE cannot be terminal
# --------------------------------------------------------------------------- #


def test_none_terminal_body_raises() -> None:
    """ADR-014 amendment §3: a NONE body emits probes/scaffolding, not
    claims. It cannot be the terminal stage of a pipeline that aims for
    result_trust=verified."""
    postures = {
        "red_team": BodyVerification.NONE.value,
    }
    with pytest.raises(IncompatibleCompositionError) as excinfo:
        check_pipeline_verification(["red_team"], body_postures=postures)
    msg = str(excinfo.value)
    assert "red_team" in msg
    assert "result_trust" in msg


def test_none_non_terminal_passes() -> None:
    """A NONE body that's followed by a claim-emitting + verified body
    composition is fine — the verifier downstream gates trust."""
    postures = {
        "red_team": BodyVerification.NONE.value,
        "analyst": BodyVerification.REQUIRED.value,
    }
    check_pipeline_verification(["red_team", "analyst", "verifier_stage"], body_postures=postures)


# --------------------------------------------------------------------------- #
# Layer (b): compose-time gate — OPTIONAL passes silently + non-body stages
# --------------------------------------------------------------------------- #


def test_optional_passes_silently() -> None:
    """OPTIONAL bodies elect verification caller-side; the compose-time
    gate has nothing to enforce."""
    postures = {
        "router": BodyVerification.OPTIONAL.value,
    }
    check_pipeline_verification(["router"], body_postures=postures)


def test_non_body_stages_are_skipped() -> None:
    """The gate enforces rules ABOUT registered bodies — pure stages
    (retriever, custom transforms) are not in the posture map and are
    skipped, so an all-non-body pipeline passes silently."""
    check_pipeline_verification(
        ["retriever", "synthesizer", "custom_transform"],
        body_postures={},
    )


def test_empty_pipeline_passes() -> None:
    """Edge case: empty stage list is a no-op."""
    check_pipeline_verification([], body_postures={})


# --------------------------------------------------------------------------- #
# Layer (b): posture_map plumbs cleanly into the compose-time check
# --------------------------------------------------------------------------- #


def test_posture_map_full_registry() -> None:
    """posture_map() with no args returns the full registry as plain str."""
    pm = posture_map()
    assert len(pm) == len(BODY_VERIFICATION)
    for value in pm.values():
        assert value in {"required", "optional", "none"}


def test_posture_map_subset() -> None:
    """posture_map(names=...) returns only the asked bodies."""
    pm = posture_map(["verifier", "red_team"])
    assert set(pm) == {"verifier", "red_team"}
    assert pm["red_team"] == BodyVerification.NONE.value


def test_posture_map_unknown_body_raises() -> None:
    """Same typed error as require_declared."""
    with pytest.raises(BodyDeclarationMissing):
        posture_map(["definitely_not_a_real_body_xyz"])


def test_end_to_end_real_bodies_red_team_then_required() -> None:
    """E2E: thread the real posture map into the gate. Catches a
    realistic mistake (probe then claim emitter then verifier passes;
    probe-only terminal fails)."""
    pm = posture_map(["red_team", "analyst", "verifier"])
    check_pipeline_verification(["red_team", "analyst", "verifier"], body_postures=pm)
    pm_bad = posture_map(["red_team"])
    with pytest.raises(IncompatibleCompositionError):
        check_pipeline_verification(["red_team"], body_postures=pm_bad)


# --------------------------------------------------------------------------- #
# Sanity: VERIFIER_STAGE_NAMES is the documented alias set
# --------------------------------------------------------------------------- #


def test_verifier_stage_aliases_documented() -> None:
    """The default verifier-stage alias set must include both the
    platform-layer name and the sweep-runner body-bound name."""
    assert "verifier_stage" in VERIFIER_STAGE_NAMES
    assert "verifier" in VERIFIER_STAGE_NAMES
