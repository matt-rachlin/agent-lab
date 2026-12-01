"""Caller-injected structural-collapse gate for BFCL tool backends."""

from __future__ import annotations

import copy
import json
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

THRESHOLDS = {"emission_rate": 0.95, "parallel_adequacy": 0.80, "name_match_rate": 0.70}
MAX_INFRA_ERROR_RATE = 0.10

Verdict = Literal["PASS", "FLAGGED", "INCONCLUSIVE"]
CollapseClass = Literal["clean", "zero_emission", "parallel_undercount", "wrong_func_name"]
CompletionFn = Callable[[dict[str, Any]], Mapping[str, Any]]
BFCL_REPO_ID = "gorilla-llm/Berkeley-Function-Calling-Leaderboard"


class PreflightInfrastructureError(RuntimeError):
    pass


@dataclass(frozen=True)
class ProbeCaseResult:
    case_id: str
    emitted_call_count: int
    min_required_calls: int
    name_matched: bool
    collapse_class: CollapseClass


@dataclass(frozen=True)
class CollapsePreflightResult:
    backend: str
    tool_choice: str
    verdict: Verdict
    emission_rate: float
    parallel_adequacy: float
    name_match_rate: float
    infra_error_rate: float
    live_cases: int
    infra_errors: int
    failed_metrics: tuple[str, ...]

    def manifest_fields(self) -> dict[str, Any]:
        return {
            "tool_choice": self.tool_choice,
            "preflight": self.verdict,
            "probe_rates": {
                "emission_rate": self.emission_rate,
                "parallel_adequacy": self.parallel_adequacy,
                "name_match_rate": self.name_match_rate,
                "infra_error_rate": self.infra_error_rate,
            },
            "failed_metrics": list(self.failed_metrics),
        }


_INFRA_ERRORS = (OSError, TimeoutError, ConnectionError, PreflightInfrastructureError)


def _tool_calls(response: Mapping[str, Any]) -> list[dict[str, Any]]:
    choices = response.get("choices") or []
    message = choices[0].get("message", {}) if choices and isinstance(choices[0], dict) else {}
    calls = message.get("tool_calls", []) if isinstance(message, dict) else []
    return [call for call in calls if isinstance(call, dict)] if isinstance(calls, list) else []


def _ground_truth_names(case: Mapping[str, Any]) -> set[str]:
    names: set[str] = set()
    for item in case.get("ground_truth", []) or []:
        if isinstance(item, dict):
            names.update(str(name) for name in item)
    return names


def classify_probe_response(
    case: Mapping[str, Any], response: Mapping[str, Any]
) -> ProbeCaseResult:
    calls = _tool_calls(response)
    expected = case.get("expected") or {}
    required = int(expected.get("min_required_calls") or len(case.get("ground_truth", [])) or 1)
    called_names = {
        str(fn["name"])
        for call in calls
        if isinstance((fn := call.get("function")), dict) and isinstance(fn.get("name"), str)
    }
    name_matched = bool(called_names & _ground_truth_names(case))
    if not calls:
        collapse: CollapseClass = "zero_emission"
    elif required >= 2 and len(calls) < required:
        collapse = "parallel_undercount"
    elif not name_matched:
        collapse = "wrong_func_name"
    else:
        collapse = "clean"
    return ProbeCaseResult(
        case_id=str(case.get("bfcl_id", "unknown")),
        emitted_call_count=len(calls),
        min_required_calls=required,
        name_matched=name_matched,
        collapse_class=collapse,
    )


def probe_backend(
    *,
    backend: str,
    tool_choice: str,
    probe_cases: Sequence[Mapping[str, Any]],
    completion_fn: CompletionFn,
) -> CollapsePreflightResult:
    observations: list[ProbeCaseResult] = []
    infra_errors = 0
    for case in probe_cases:
        request = copy.deepcopy(dict(case.get("request") or {}))
        request.update({"model": backend, "tool_choice": tool_choice})
        for attempt in range(2):
            try:
                response = completion_fn(copy.deepcopy(request))
                observations.append(classify_probe_response(case, response))
                break
            except _INFRA_ERRORS:
                if attempt:
                    infra_errors += 1

    total = len(probe_cases)
    infra_rate = infra_errors / total if total else 1.0
    live = len(observations)
    emission = sum(row.emitted_call_count >= 1 for row in observations) / live if live else 0.0
    parallel = [row for row in observations if row.min_required_calls >= 2]
    parallel_adequacy = (
        sum(row.emitted_call_count >= row.min_required_calls for row in parallel) / len(parallel)
        if parallel
        else 1.0
    )
    name_match = sum(row.name_matched for row in observations) / live if live else 0.0
    failed = tuple(
        name
        for name, value, threshold in (
            ("emission_rate", emission, THRESHOLDS["emission_rate"]),
            ("parallel_adequacy", parallel_adequacy, THRESHOLDS["parallel_adequacy"]),
            ("name_match_rate", name_match, THRESHOLDS["name_match_rate"]),
        )
        if value < threshold
    )
    verdict: Verdict
    if infra_rate > MAX_INFRA_ERROR_RATE:
        verdict = "INCONCLUSIVE"
    else:
        verdict = "FLAGGED" if failed else "PASS"
    return CollapsePreflightResult(
        backend=backend,
        tool_choice=tool_choice,
        verdict=verdict,
        emission_rate=emission,
        parallel_adequacy=parallel_adequacy,
        name_match_rate=name_match,
        infra_error_rate=infra_rate,
        live_cases=live,
        infra_errors=infra_errors,
        failed_metrics=failed,
    )


def record_bfcl_run_manifest(
    analysis_dir: Path,
    *,
    run_fields: Mapping[str, Any],
    preflight_results: Mapping[str, CollapsePreflightResult] | None = None,
    required_passes: Sequence[str] = (),
) -> Path:
    from lab.rag._hf_pins import dataset_revision

    revision = dataset_revision(BFCL_REPO_ID)
    if revision is None:
        raise RuntimeError(f"BFCL dataset has no revision pin for {BFCL_REPO_ID}")
    analysis_dir.mkdir(parents=True, exist_ok=True)
    path = analysis_dir / "run-manifest.json"
    payload = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    existing_backends = payload.get("backends", {})
    payload.update(run_fields)
    for backend, fields in existing_backends.items():
        payload.setdefault("backends", {}).setdefault(backend, {}).update(fields)
    payload["bfcl_dataset_revision"] = revision
    if preflight_results is not None:
        payload["backends"] = {
            backend: result.manifest_fields() for backend, result in preflight_results.items()
        }
    not_passed = [
        name
        for name in required_passes
        if payload["backends"].get(name, {}).get("preflight") != "PASS"
    ]
    if not_passed:
        raise RuntimeError(f"BFCL cohort dispatch requires preflight PASS: {not_passed}")
    temp = path.with_suffix(".json.tmp")
    temp.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    temp.replace(path)
    return path
