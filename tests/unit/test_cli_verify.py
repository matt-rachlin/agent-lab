"""Tests for `lab verify` — the ADR-008 adversarial-verifier CLI.

``coverage`` is read-only and must never record a transition; ``run`` records
one and must gate the write behind confirmation unless ``--yes``. The battery
internals are exercised in ``lab.platform`` tests; here we pin the CLI wiring:
the read-only path, the no-coverage exit, and that ``run`` calls
``verify_candidate`` exactly once with ``--yes``.
"""

from __future__ import annotations

from unittest.mock import patch

from typer.testing import CliRunner

from lab.cli.verify import verify_app
from lab.platform.verifier import BatteryResult, Verdict


def test_coverage_reports_without_recording() -> None:
    br = BatteryResult(
        n_seeds=8,
        seed_effect_holds=False,
        n_prompt_variants=0,
        variant_effect_holds=False,
        n_regrade_paths=1,
        regraders_agree=False,
        anchors_per_class={"unclassified": 1},
        anchor_consistent=False,
    )
    with (
        patch(
            "lab.platform.verifier.read_battery_coverage", return_value=(8, 0, {"unclassified": 1})
        ),
        patch("lab.platform.verifier._live_battery_runner", return_value=br),
        patch("lab.platform.verifier.record_transition") as rec,
    ):
        result = CliRunner().invoke(verify_app, ["coverage", "run-1"])
    assert result.exit_code == 0, result.output
    assert "inconclusive" in result.output
    assert "8/16" in result.output
    rec.assert_not_called()


def test_coverage_handles_unknown_run() -> None:
    with patch("lab.platform.verifier.read_battery_coverage", return_value=(0, 0, {})):
        result = CliRunner().invoke(verify_app, ["coverage", "nope"])
    assert result.exit_code == 0, result.output
    assert "No coverage" in result.output


def test_run_records_transition_with_yes() -> None:
    with patch(
        "lab.platform.verifier.verify_candidate",
        return_value=Verdict("inconclusive", ["battery coverage below minimum; cannot certify"]),
    ) as vc:
        result = CliRunner().invoke(verify_app, ["run", "run-1", "--yes"])
    assert result.exit_code == 0, result.output
    vc.assert_called_once()
    assert "verification_attempted" in result.output
