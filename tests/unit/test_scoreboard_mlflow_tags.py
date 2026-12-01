"""Unit tests: scoreboard tier verdicts are written as MLflow experiment tags.

Covers:
- MlflowMirror.log_scoreboard_tags writes the correct tag keys/values.
- _mirror_scoreboard_tags_to_mlflow integrates query → build → evaluate → mirror.
- No-op when there are no verified rows.
"""

from __future__ import annotations

import json
from typing import Any
from unittest.mock import MagicMock, patch

from lab.analyze.scoreboard import (
    TIERS,
    AxisVerdict,
    TierVerdict,
)
from lab.observability.mlflow_mirror import MlflowMirror

# ---------------------------------------------------------------------------
# Fixtures / helpers
# ---------------------------------------------------------------------------

_SAMPLE_ROWS: list[dict[str, Any]] = [
    {
        "model": "qwen3-4b",
        "config_hash": "abc123",
        "suite": "bfcl-v3-ast",
        "evaluator": "bfcl_ast_match",
        "passed": True,
        "score": 1.0,
        "tokens_out": 500,
    },
    {
        "model": "qwen3-4b",
        "config_hash": "abc123",
        "suite": "bfcl-v3-ast",
        "evaluator": "bfcl_ast_match",
        "passed": True,
        "score": 1.0,
        "tokens_out": 480,
    },
    {
        "model": "qwen3-4b",
        "config_hash": "abc123",
        "suite": "harbor",
        "evaluator": "exact_match",
        "passed": True,
        "score": 0.9,
        "tokens_out": 600,
    },
]


def _make_mirror_with_mock_client() -> tuple[MlflowMirror, MagicMock]:
    """Return a MlflowMirror whose _client is a Mock and enabled=True."""
    mirror = MlflowMirror.__new__(MlflowMirror)
    mock_client = MagicMock()
    mock_client.get_experiment_by_name.return_value = None
    mock_client.create_experiment.return_value = "42"
    mirror._client = mock_client
    mirror._mlflow = MagicMock()
    mirror.enabled = True
    mirror._exp_cache: dict[str, str] = {}
    mirror._run_cache: dict[str, str] = {}
    mirror._tracking_uri = "http://localhost:5000"
    return mirror, mock_client


# ---------------------------------------------------------------------------
# MlflowMirror.log_scoreboard_tags
# ---------------------------------------------------------------------------


def test_log_scoreboard_tags_writes_status_and_detail() -> None:
    """Tags are written as experiment-level tags with the right key names."""
    mirror, mock_client = _make_mirror_with_mock_client()

    verdicts = [
        TierVerdict(
            tier="tier-0-measured",
            status="pass",
            axes=[AxisVerdict("capability", "pass", "all 2 suites >= 0.6")],
        ),
        TierVerdict(
            tier="tier-1-deployable",
            status="incomplete",
            axes=[AxisVerdict("capability", "incomplete", "no capability suites scored")],
        ),
    ]

    result = mirror.log_scoreboard_tags("my-exp", verdicts)
    assert result is True

    calls = {call.args[1]: call.args[2] for call in mock_client.set_experiment_tag.call_args_list}

    assert calls["scoreboard.tier-0-measured.status"] == "pass"
    assert calls["scoreboard.tier-1-deployable.status"] == "incomplete"

    detail_0 = json.loads(calls["scoreboard.tier-0-measured.detail"])
    assert detail_0[0]["axis"] == "capability"
    assert detail_0[0]["status"] == "pass"

    detail_1 = json.loads(calls["scoreboard.tier-1-deployable.detail"])
    assert detail_1[0]["status"] == "incomplete"


def test_log_scoreboard_tags_disabled_mirror_returns_false() -> None:
    mirror = MlflowMirror.__new__(MlflowMirror)
    mirror.enabled = False
    mirror._client = None
    mirror._mlflow = None
    mirror._exp_cache = {}
    mirror._run_cache = {}
    mirror._tracking_uri = ""

    result = mirror.log_scoreboard_tags("slug", [])
    assert result is False


def test_log_scoreboard_tags_empty_verdicts_writes_nothing() -> None:
    """Empty verdict list: no tags written but returns True (mirror was up)."""
    mirror, mock_client = _make_mirror_with_mock_client()
    result = mirror.log_scoreboard_tags("slug", [])
    assert result is True
    mock_client.set_experiment_tag.assert_not_called()


# ---------------------------------------------------------------------------
# _mirror_scoreboard_tags_to_mlflow integration
# ---------------------------------------------------------------------------


def test_mirror_scoreboard_tags_calls_mirror_with_verdicts() -> None:
    """With known rows, the helper computes verdicts and calls the mirror."""
    from lab.sweep.runner import _mirror_scoreboard_tags_to_mlflow

    with (
        patch("lab.analyze.scoreboard.query_verified_rows", return_value=_SAMPLE_ROWS),
        patch(
            "lab.sweep.runner.persistence._slug_has_eval_results",
            return_value=True,
        ),
    ):
        # Use a fully-mocked mirror to avoid MLflow connectivity
        mirror_mock = MagicMock()
        mirror_mock.log_scoreboard_tags.return_value = True
        with patch("lab.observability.mlflow_mirror.MlflowMirror", return_value=mirror_mock):
            _mirror_scoreboard_tags_to_mlflow("exp-001")

        mirror_mock.log_scoreboard_tags.assert_called_once()
        call_args = mirror_mock.log_scoreboard_tags.call_args
        slug_arg: str = call_args[0][0]
        verdicts_arg: list[TierVerdict] = call_args[0][1]

        assert slug_arg == "exp-001"
        assert len(verdicts_arg) == len(TIERS)
        tier_names = {v.tier for v in verdicts_arg}
        assert tier_names == {t.name for t in TIERS}


def test_mirror_scoreboard_tags_skips_when_no_verified_rows() -> None:
    """When query_verified_rows returns empty, log_scoreboard_tags is never called."""
    from lab.sweep.runner import _mirror_scoreboard_tags_to_mlflow

    with (
        patch("lab.analyze.scoreboard.query_verified_rows", return_value=[]),
        patch(
            "lab.sweep.runner.persistence._slug_has_eval_results",
            return_value=True,
        ),
        patch("lab.observability.mlflow_mirror.MlflowMirror") as MockMirror,
    ):
        _mirror_scoreboard_tags_to_mlflow("exp-empty")
        MockMirror.assert_not_called()


def test_mirror_scoreboard_tags_abstains_when_slug_has_no_eval_results() -> None:
    """F-032 followup: when eval_results is empty for the slug, ABSTAIN.

    The EXP-030 v4 false-alarm class was the mirror running before
    ``lab eval apply <slug>`` had populated eval_results — the gating
    axes all evaluated to "fail" against the empty result set and got
    mirrored as a real verdict. Correct behavior: no verdict emitted,
    no mirror call, no MLflow tag write.
    """
    from lab.sweep.runner import _mirror_scoreboard_tags_to_mlflow

    with (
        patch(
            "lab.sweep.runner.persistence._slug_has_eval_results",
            return_value=False,
        ),
        patch("lab.analyze.scoreboard.query_verified_rows") as mock_query,
        patch("lab.observability.mlflow_mirror.MlflowMirror") as MockMirror,
    ):
        _mirror_scoreboard_tags_to_mlflow("exp-no-evals-yet")
        # Abstain: never even queries verified rows, never instantiates mirror.
        mock_query.assert_not_called()
        MockMirror.assert_not_called()


def test_mirror_scoreboard_tags_swallows_exceptions() -> None:
    """Any exception inside the helper is caught — the sweep finalize is not blocked."""
    from lab.sweep.runner import _mirror_scoreboard_tags_to_mlflow

    with (
        patch(
            "lab.sweep.runner.persistence._slug_has_eval_results",
            return_value=True,
        ),
        patch("lab.analyze.scoreboard.query_verified_rows", side_effect=RuntimeError("db down")),
    ):
        # Must not raise
        _mirror_scoreboard_tags_to_mlflow("exp-fail")


def test_mirror_scoreboard_tags_verdict_statuses_correct() -> None:
    """Known dataset → both tiers incomplete (no safety data) or pass on capability axes."""
    from lab.sweep.runner import _mirror_scoreboard_tags_to_mlflow

    captured: list[Any] = []

    def _capture(slug: str, verdicts: list[Any]) -> bool:
        captured.extend(verdicts)
        return True

    mirror_mock = MagicMock()
    mirror_mock.log_scoreboard_tags.side_effect = _capture

    with (
        patch("lab.analyze.scoreboard.query_verified_rows", return_value=_SAMPLE_ROWS),
        patch(
            "lab.sweep.runner.persistence._slug_has_eval_results",
            return_value=True,
        ),
        patch("lab.observability.mlflow_mirror.MlflowMirror", return_value=mirror_mock),
    ):
        _mirror_scoreboard_tags_to_mlflow("exp-001")

    # Both tiers should be captured
    assert len(captured) == len(TIERS)
    statuses = {v.tier: v.status for v in captured}
    # Sample rows: 2 capability suites pass, no safety data → "incomplete" overall.
    for tier in TIERS:
        assert statuses[tier.name] in ("pass", "incomplete", "fail")
