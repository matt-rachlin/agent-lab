from __future__ import annotations

import hashlib
import inspect
import json
from collections import Counter
from pathlib import Path
from typing import Any

import pytest

from lab.core.data_normalize import to_litellm_tool_spec
from lab.eval.bfcl_collapse_preflight import (
    classify_probe_response,
    probe_backend,
    record_bfcl_run_manifest,
)
from lab.eval.external.bfcl import grade_bfcl_response

ROOT = Path(__file__).resolve().parents[3]
FIXTURES = ROOT / "tests" / "fixtures" / "bfcl"
PIN = "61fc0608cfd831fcfbbaa676ebdfef0ed963eeda"
GOLDENS = sorted(FIXTURES.glob("*/*/*.json"))
GRADE_BYTES = {
    "simple_0": b'{"error":[],"error_type":null,"valid":true}',
    "parallel_3": b'{"error":["Wrong number of functions."],"error_type":"parallel_function_checker_no_order:wrong_count","valid":false}',
    "simple_11": b'{"error":["Function name \'calculate_area_circle\' not found in model output."],"error_type":"simple_function_checker:wrong_func_name","valid":false}',
}


def _load(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def _grade(fixture: dict[str, Any]) -> dict[str, Any]:
    return grade_bfcl_response(
        raw_functions=[tool["function"] for tool in fixture["request"]["tools"]],
        ground_truth=fixture["ground_truth"],
        tool_calls=fixture["response"]["choices"][0]["message"]["tool_calls"],
        category=fixture["category"],
    )


@pytest.mark.parametrize("path", GOLDENS, ids=lambda path: path.stem)
def test_golden_fixture_schema_grading_and_collapse(path: Path) -> None:
    fixture = _load(path)
    required = "bfcl_id category dataset_revision backend tool_choice request response ground_truth expected"
    assert set(fixture) == set(required.split())
    assert fixture["dataset_revision"] == PIN
    request = fixture["request"]
    assert request["model"] == fixture["backend"]
    assert request["tool_choice"] == fixture["tool_choice"]
    assert (request["temperature"], request["max_tokens"], request["seed"]) == (0.0, 2048, 1)
    for tool in request["tools"]:
        assert tool == to_litellm_tool_spec(tool["function"])
    assert _grade(fixture)["valid"] is fixture["expected"]["vendored_valid"]
    observed = classify_probe_response(fixture, fixture["response"])
    assert observed.collapse_class == fixture["expected"]["collapse_class"]


def _probe(fixture: dict[str, Any], response: dict[str, Any] | None = None) -> Any:
    result = probe_backend(
        backend=fixture["backend"],
        tool_choice=fixture["tool_choice"],
        probe_cases=[fixture] * 20,
        completion_fn=lambda _request: response or fixture["response"],
    )
    return result


def test_healthy_backend_passes() -> None:
    result = _probe(_load(GOLDENS[0]))
    assert result.verdict == "PASS"
    assert (result.emission_rate, result.parallel_adequacy, result.name_match_rate) == (1, 1, 1)


def test_zero_emission_is_flagged() -> None:
    fixture = _load(GOLDENS[0])
    result = _probe(fixture, {"choices": [{"message": {"tool_calls": []}}]})
    assert result.verdict == "FLAGGED"
    assert {"emission_rate", "name_match_rate"}.issubset(result.failed_metrics)


@pytest.mark.parametrize(
    ("case_id", "metric"),
    [("parallel_3", "parallel_adequacy"), ("simple_11", "name_match_rate")],
)
def test_structural_collapse_is_flagged(case_id: str, metric: str) -> None:
    fixture = next(_load(path) for path in GOLDENS if path.stem == case_id)
    result = _probe(fixture)
    assert result.verdict == "FLAGGED"
    assert result.failed_metrics == (metric,)


def test_probe_set_is_frozen_balanced_twenty() -> None:
    probe = _load(FIXTURES / "probe_set.json")
    assert probe["dataset_revision"] == PIN
    ids = probe["case_ids"]
    assert len(ids) == len(set(ids)) == 20
    categories = [
        "parallel_multiple"
        if case_id.startswith("parallel_multiple_")
        else case_id.split("_", 1)[0]
        for case_id in ids
    ]
    names = ("simple", "multiple", "parallel", "parallel_multiple")
    assert Counter(categories) == Counter(dict.fromkeys(names, 5))


def test_run_manifest_records_revision_and_preflight(tmp_path: Path) -> None:
    fixture = _load(GOLDENS[0])
    result = _probe(fixture)
    path = record_bfcl_run_manifest(
        tmp_path,
        run_fields={"pinned_commit": "abc"},
        preflight_results={"healthy": result},
        required_passes=("healthy",),
    )
    manifest = _load(path)
    assert manifest["bfcl_dataset_revision"] == PIN
    assert manifest["backends"]["healthy"]["preflight"] == "PASS"
    assert manifest["backends"]["healthy"]["probe_rates"]["emission_rate"] == 1.0


def test_ac5_grader_source_and_outputs_are_byte_stable() -> None:
    assert hashlib.sha256(inspect.getsource(grade_bfcl_response).encode()).hexdigest() == (
        "48a9d20f620d12feeccbad0caf2b5b1ad3a843b92c1119601a7f8b2ce510cc99"
    )
    for path in GOLDENS:
        fixture = _load(path)
        actual = json.dumps(_grade(fixture), sort_keys=True, separators=(",", ":")).encode()
        assert actual == GRADE_BYTES[fixture["bfcl_id"]]
