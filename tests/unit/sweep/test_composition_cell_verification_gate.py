"""Unit tests for the dispatch-time verification gate wired into ``_build_stages``.

Covers the ADR-014 amendment 2026-06-18 §2-3 compose-time check threaded into
:func:`lab.sweep.runner.composition_cell._build_stages`. The gate translates
sweep stage names (``researcher`` / ``verifier`` / ``blackboard`` / etc.) to
body package names via :data:`STAGE_TO_BODY`, looks up postures from the live
:data:`lab.bodies._verification_registry.BODY_VERIFICATION`, and calls
:func:`lab.platform.composition.check_pipeline_verification`.

Fail-fast at dispatch time means the test exercises a real Cell-shaped object
against the real STAGE_REGISTRY + posture map. No LLM is invoked because the
gate runs before the stage callables — the factories are not even constructed
when the gate raises.
"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from lab.platform.composition import IncompatibleCompositionError
from lab.sweep.config import load_sweep
from lab.sweep.runner.composition_cell import (
    STAGE_TO_BODY,
    UnknownStageError,
    _build_stages,
)

CONF_SWEEP = Path(__file__).resolve().parents[3] / "conf" / "sweep"


def _cell(stages: list[str], *, slug: str = "exp-test") -> Any:
    """Minimal Cell-shaped namespace carrying the stage list under test."""
    config = SimpleNamespace(
        scaffold="composition_pipeline",
        extra={"stages": stages},
    )
    return SimpleNamespace(
        run_id="r1",
        experiment_slug=slug,
        model_litellm_id="dummy-model",
        seed=0,
        config=config,
        task_slug="t1",
        task_payload={"input": "ignored — gate runs before stage construction"},
    )


def test_stage_to_body_table_covers_every_registered_stage() -> None:
    """Every key in STAGE_REGISTRY must appear in STAGE_TO_BODY so the gate
    explicitly chooses to skip or check it — silent omission would let a new
    stage slip past the verification gate.
    """
    from lab.sweep.runner.composition_cell import STAGE_REGISTRY

    missing = sorted(set(STAGE_REGISTRY) - set(STAGE_TO_BODY))
    assert not missing, (
        f"stage(s) {missing!r} are in STAGE_REGISTRY but not in STAGE_TO_BODY. "
        "Add a mapping (body name or None) so the verification gate has an "
        "explicit decision."
    )


def test_researcher_then_verifier_passes_gate() -> None:
    """The canonical EXP-018 / EXP-030 pipeline (researcher → verifier) maps
    to (synthesizer, verifier). synthesizer is REQUIRED; verifier_stage alias
    'verifier' appears downstream, so the gate accepts.
    """
    stages = _build_stages(_cell(["researcher", "verifier"]), "dummy-key")
    assert [name for name, _ in stages] == ["researcher", "verifier"]


def test_real_exp030_v4_sweep_yaml_passes_gate() -> None:
    """Smoke test against the live conf/sweep/exp-030-cloud-winners-v4.yaml —
    its `arm-pipeline` config has stages ``["researcher", "verifier"]`` which
    must continue to pass after the gate landed.
    """
    spec = load_sweep(CONF_SWEEP / "exp-030-cloud-winners-v4.yaml")
    pipeline_arm = next(c for c in spec.configs if c.scaffold == "composition_pipeline")
    stage_names = pipeline_arm.extra["stages"]
    # _build_stages exercises both the registry lookup AND the gate.
    out = _build_stages(_cell(stage_names, slug=spec.experiment.slug), "dummy-key")
    assert [name for name, _ in out] == ["researcher", "verifier"]


def test_lone_researcher_raises_gate_with_offending_stage_and_sweep_locator() -> None:
    """Negative case: a pipeline of [researcher] alone — researcher maps to
    synthesizer (REQUIRED) with no downstream verifier — must raise
    IncompatibleCompositionError. The error message must name (a) the sweep
    slug (operator locator), (b) the body that triggered the rule, (c) the
    REQUIRED→downstream-verifier rule (so the fix is obvious).

    This is the gate's primary regression target: at least 3 conf/sweep/*.yaml
    files in tree today ship lone-researcher arms (exp-033-bb-vs-researcher-v1,
    exp-033-bb-vs-sup-v2, exp-033-smoke). After this gate lands those sweeps
    will refuse to dispatch — see the parent agent report for the noted bug
    follow-up.
    """
    with pytest.raises(IncompatibleCompositionError) as excinfo:
        _build_stages(_cell(["researcher"], slug="exp-033-smoke"), "dummy-key")
    msg = str(excinfo.value)
    assert "exp-033-smoke" in msg  # sweep locator
    assert "synthesizer" in msg  # body that triggered rule
    assert "verifier_stage" in msg or "verifier" in msg  # the fix


def test_pipeline_of_only_non_body_stages_skipped_silently() -> None:
    """A pipeline whose stages all map to None (the deprecation stubs / pure
    orchestration entries) is body-empty after filtering. The gate has
    nothing to enforce; _build_stages must reach the factory loop, where the
    deprecation stub raises NotImplementedError at *invoke* time (NOT at
    build time). So this call must NOT raise IncompatibleCompositionError.

    Uses the ``synthesizer`` deprecation stub (mapped to None in STAGE_TO_BODY)
    as a single-stage pipeline.
    """
    # Sanity: the stage maps to None.
    assert STAGE_TO_BODY["synthesizer"] is None
    # Build succeeds (gate is a no-op for None-mapped stages); the stage's
    # callable is constructed but not invoked here.
    stages = _build_stages(_cell(["synthesizer"]), "dummy-key")
    assert [name for name, _ in stages] == ["synthesizer"]


def test_unknown_stage_still_raises_unknown_stage_error_before_gate() -> None:
    """The verification gate must run AFTER stage-name validation so a typo
    (`reesearcher`) gets the targeted UnknownStageError with the candidate
    list, not a confusing IncompatibleCompositionError about a body name the
    operator never wrote.
    """
    with pytest.raises(UnknownStageError, match="unknown stage 'reesearcher'"):
        _build_stages(_cell(["reesearcher", "verifier"]), "dummy-key")


def test_blackboard_alone_raises_gate() -> None:
    """The ``blackboard`` stage maps to ``blackboard_researcher`` (REQUIRED).
    A pipeline of [blackboard] alone has no downstream verifier — gate raises.
    This is the second class of in-tree sweep yaml the gate will start
    rejecting (exp-033 arms B).
    """
    with pytest.raises(IncompatibleCompositionError) as excinfo:
        _build_stages(_cell(["blackboard"], slug="exp-033-bb"), "dummy-key")
    assert "blackboard_researcher" in str(excinfo.value)


def test_blackboard_then_verifier_passes_gate() -> None:
    """Adding a verifier downstream of a blackboard satisfies the gate. This
    is the canonical fix recipe for the exp-033 arms once they're updated.
    """
    stages = _build_stages(_cell(["blackboard", "verifier"]), "dummy-key")
    assert [name for name, _ in stages] == ["blackboard", "verifier"]
