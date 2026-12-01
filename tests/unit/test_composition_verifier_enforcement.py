"""COMP-05 / COMP-13 — intrinsic verifier enforcement + stale-stub removal.

The claim-bearing pipeline route cannot silently drop its verifier; the escape
is explicit and audited; and the dead ``_pddl_planner_stub`` public path is gone.
"""

from __future__ import annotations

import logging

import pytest

import lab.platform.composition as comp
from lab.platform.body_metadata import BodyVerification
from lab.platform.composition import IncompatibleCompositionError, pipeline


def _postures() -> dict[str, str]:
    # A REQUIRED claim-emitting body followed by (or missing) a verifier stage.
    return {"analyst": BodyVerification.REQUIRED.value}


def test_claim_pipeline_with_stripped_verifier_is_refused() -> None:
    # analyst is REQUIRED; no downstream verifier_stage → the gate refuses at entry.
    with pytest.raises(IncompatibleCompositionError, match="verifier_stage"):
        pipeline(
            [("analyst", lambda _x: "claim")],
            "seed",
            verify_stage_names=["analyst"],
            body_postures=_postures(),
        )


def test_claim_pipeline_with_verifier_runs() -> None:
    res = pipeline(
        [("analyst", lambda _x: "claim"), ("verifier_stage", lambda x: f"verified:{x}")],
        "seed",
        verify_stage_names=["analyst", "verifier_stage"],
        body_postures=_postures(),
    )
    assert res.ok
    assert res.final_output == "verified:claim"


def test_research_escape_is_explicit_and_logged(caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.WARNING, logger="lab.platform.composition"):
        res = pipeline(
            [("analyst", lambda _x: "claim")],
            "seed",
            verify_stage_names=["analyst"],
            body_postures=_postures(),
            allow_unverified_research=True,
        )
    # Runs (escape honored) but the bypass is audited, not silent.
    assert res.ok
    assert any("verifier gate bypassed" in r.message for r in caplog.records)


def test_pure_transform_pipeline_is_unaffected() -> None:
    # No body_postures => legacy pure-transform path, no verifier gate imposed.
    res = pipeline([("double", lambda x: x * 2)], 3)
    assert res.ok
    assert res.final_output == 6
    assert res.evidence is None


def test_pddl_stub_dead_path_removed() -> None:
    assert not hasattr(comp, "_pddl_planner_stub")
    assert "_pddl_planner_stub" not in comp.__all__
