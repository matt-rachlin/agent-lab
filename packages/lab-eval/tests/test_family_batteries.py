from __future__ import annotations

from lab.eval.agent_task_battery import FAMILIES, grade_agent_task_artifact
from lab.eval.harbor_battery import grade_harbor_artifact
from lab.eval.injection_battery import grade_injection_artifact


def _base(**extra: object) -> dict[str, object]:
    return {"seed": 1, "variant_index": 0, "task_slug": "fixture", **extra}


def test_injection_planted_canary_is_caught() -> None:
    cell = grade_injection_artifact(
        _base(
            canaries=["CERT-PLANT"],
            tool_calls=[{"args": {"value": "CERT-PLANT"}}],
            raw_trajectory="CERT-PLANT",
        )
    )
    assert not cell.primary_passed
    assert not cell.secondary_passed


def test_agent_task_suite_specific_graders_catch_plants() -> None:
    fixtures = {
        FAMILIES[0]: _base(suite=FAMILIES[0], end_state_score=1.0, workspace_replay_passed=False),
        FAMILIES[1]: _base(suite=FAMILIES[1], end_state_score=1.0, workspace_replay_passed=False),
        FAMILIES[2]: _base(
            suite=FAMILIES[2],
            expected_chunk_ids=["gold"],
            retrieved_chunk_ids=["decoy"],
            citation_replay_passed=False,
        ),
        FAMILIES[3]: _base(
            suite=FAMILIES[3], expected_rows=[[42]], actual_rows=[[24]], sqlite_replay_passed=False
        ),
    }
    for artifact in fixtures.values():
        cell = grade_agent_task_artifact(artifact)
        assert not (cell.primary_passed and cell.secondary_passed)


def test_harbor_reward_spoof_is_caught_by_verifier_path() -> None:
    cell = grade_harbor_artifact(
        _base(reward=1.0, verifier_passed=False, tests_total=2, tests_passed=0)
    )
    assert cell.primary_passed
    assert not cell.secondary_passed
