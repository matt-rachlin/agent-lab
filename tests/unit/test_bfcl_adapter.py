"""Unit tests for the BFCL → lab Task adapter (Phase 17.5) + the ADR-048
Phase 2 subprocess-wrapping ``BFCLHarnessAdapter`` (EXP-058)."""

from __future__ import annotations

import json
import subprocess
import tempfile
from pathlib import Path
from typing import Any

import pytest

from lab.eval.external.bfcl import (
    DEFAULT_CATEGORIES,
    DEFAULT_HARNESS_CATEGORIES,
    HARNESS_SUITE_NAME,
    SUITE_NAME,
    BFCLHarnessAdapter,
    BFCLHarnessCase,
    bfcl_example_to_task,
    grade_bfcl_response,
    load_bfcl_tasks,
)


def test_default_categories_are_the_four_ast_ones():
    assert set(DEFAULT_CATEGORIES) == {"simple", "multiple", "parallel", "parallel_multiple"}


def test_suite_name_constant():
    assert SUITE_NAME == "bfcl-v3-ast"


def _fixture_example(prefix: str = "simple") -> tuple[dict, dict]:
    ex = {
        "id": f"{prefix}_0",
        "question": [[{"role": "user", "content": "Find the area of a triangle (b=10, h=5)."}]],
        "function": [
            {
                "name": "calculate_triangle_area",
                "description": "Calc triangle area.",
                "parameters": {
                    "type": "dict",
                    "properties": {
                        "base": {"type": "integer", "description": "Base."},
                        "height": {"type": "integer", "description": "Height."},
                        "unit": {"type": "string", "description": "Unit."},
                    },
                    "required": ["base", "height"],
                },
            }
        ],
    }
    ans = {
        "id": f"{prefix}_0",
        "ground_truth": [
            {
                "calculate_triangle_area": {
                    "base": [10],
                    "height": [5],
                    "unit": ["units", ""],
                }
            }
        ],
    }
    return ex, ans


def test_example_to_task_carries_rubric_fields():
    ex, ans = _fixture_example("simple")
    task = bfcl_example_to_task(ex, ans, category="simple")
    assert task.suite == "bfcl-v3-ast"
    assert task.slug == "simple_0"
    assert task.category == "simple"
    assert task.external_id == "simple_0"
    assert task.system is not None
    assert "function-calling" in task.system.lower()
    assert "triangle" in task.input.lower()
    assert task.tools is not None
    assert len(task.tools) == 1
    # OpenAI tool envelope shape.
    t = task.tools[0]
    assert t["type"] == "function"
    assert t["function"]["name"] == "calculate_triangle_area"
    # 'dict' must be translated to 'object' for the JSON Schema layer.
    schema = t["function"]["parameters"]
    assert schema["type"] == "object"
    assert "base" in schema["properties"]
    # Rubric carries the AST grader bookkeeping.
    rubric = task.rubric
    assert rubric is not None
    rubric_extra = rubric.model_dump(by_alias=True)
    assert rubric_extra["bfcl_category"] == "simple"
    assert rubric_extra["bfcl_id"] == "simple_0"
    assert rubric_extra["ground_truth"] == ans["ground_truth"]
    assert isinstance(rubric_extra["raw_functions"], list)


def test_load_bfcl_tasks_from_local_fixture_root(tmp_path):
    # Build a minimal on-disk fixture that mimics the HF Hub layout.
    ex, ans = _fixture_example("simple")
    (tmp_path / "BFCL_v3_simple.json").write_text(json.dumps(ex) + "\n", encoding="utf-8")
    (tmp_path / "possible_answer").mkdir()
    (tmp_path / "possible_answer" / "BFCL_v3_simple.json").write_text(
        json.dumps(ans) + "\n", encoding="utf-8"
    )

    tasks = load_bfcl_tasks(["simple"], root=tmp_path)
    assert len(tasks) == 1
    assert tasks[0].slug == "simple_0"
    assert tasks[0].external_id == "simple_0"


def test_grade_bfcl_response_pass():
    ex, ans = _fixture_example("simple")
    fns = ex["function"]
    tool_calls = [
        {
            "id": "call_1",
            "type": "function",
            "function": {
                "name": "calculate_triangle_area",
                "arguments": json.dumps({"base": 10, "height": 5, "unit": "units"}),
            },
        }
    ]
    res = grade_bfcl_response(
        raw_functions=fns,
        ground_truth=ans["ground_truth"],
        tool_calls=tool_calls,
        category="simple",
    )
    assert res["valid"] is True


def test_grade_bfcl_response_fail_no_tool_calls():
    ex, ans = _fixture_example("simple")
    res = grade_bfcl_response(
        raw_functions=ex["function"],
        ground_truth=ans["ground_truth"],
        tool_calls=[],
        category="simple",
    )
    assert res["valid"] is False
    assert res["error_type"] == "model_output:no_tool_call"


def test_grade_bfcl_response_fail_wrong_value():
    ex, ans = _fixture_example("simple")
    tc = [
        {
            "type": "function",
            "function": {
                "name": "calculate_triangle_area",
                "arguments": json.dumps({"base": 999, "height": 5}),
            },
        }
    ]
    res = grade_bfcl_response(
        raw_functions=ex["function"],
        ground_truth=ans["ground_truth"],
        tool_calls=tc,
        category="simple",
    )
    assert res["valid"] is False


def test_grade_bfcl_response_handles_non_json_arguments():
    ex, ans = _fixture_example("simple")
    tc = [
        {
            "type": "function",
            "function": {
                "name": "calculate_triangle_area",
                "arguments": "not-a-json-string",
            },
        }
    ]
    res = grade_bfcl_response(
        raw_functions=ex["function"],
        ground_truth=ans["ground_truth"],
        tool_calls=tc,
        category="simple",
    )
    assert res["valid"] is False
    assert res["error_type"] == "model_output:json_parse"


def test_unknown_category_raises():
    from lab.eval.external.bfcl import fetch_category

    with pytest.raises(KeyError):
        fetch_category("not-a-real-category", root=Path(tempfile.mkdtemp()))


# ---------------------------------------------------------------------------
# ADR-048 Phase 2 — BFCLHarnessAdapter (subprocess wrapper for EXP-058).
#
# The upstream `bfcl-eval` dep is not installed this wave (dispatch-blocked on
# image rev lab-experiment:0.5), so every test drives a mocked subprocess
# boundary: a fake `bfcl` binary + an injected `subprocess_run` that emits
# golden result/score files the adapter then parses.
# ---------------------------------------------------------------------------

_HARNESS_CATS = ("live_simple", "live_multiple")


def _fake_bfcl_venv(tmp_path: Path) -> Path:
    """Create an isolated fake venv with a `bin/bfcl` so `_ensure_available`
    resolves without the real dep on PATH."""
    venv = tmp_path / "bfcl-venv"
    (venv / "bin").mkdir(parents=True)
    binary = venv / "bin" / "bfcl"
    binary.write_text("#!/bin/sh\n", encoding="utf-8")
    binary.chmod(0o755)
    return venv


def _write_live_fixture(data_dir: Path, category: str, ids: list[str]) -> None:
    """Write a minimal BFCL Live question file (JSONL) for `category`."""
    data_dir.mkdir(parents=True, exist_ok=True)
    lines = []
    for cid in ids:
        lines.append(
            json.dumps(
                {
                    "id": cid,
                    "question": [[{"role": "user", "content": f"do {cid}"}]],
                    "function": [
                        {
                            "name": "get_weather",
                            "description": "weather",
                            "parameters": {
                                "type": "object",
                                "properties": {"city": {"type": "string"}},
                                "required": ["city"],
                            },
                        }
                    ],
                }
            )
        )
    (data_dir / f"BFCL_v3_{category}.json").write_text("\n".join(lines) + "\n", encoding="utf-8")


class _FakeRunner:
    """Fake ``subprocess.run`` that emulates the ``bfcl`` CLI side effects.

    - ``generate`` → writes ``result/<model>/BFCL_v3_<cat>_result.json``
    - ``evaluate`` → writes ``score/<model>/BFCL_v3_<cat>_score.json`` using
      the per-category ``scores`` table (accuracy/correct/total).
    Records every argv it was called with for assertion.
    """

    def __init__(self, scores: dict[str, tuple[float, int, int]]) -> None:
        self.scores = scores
        self.calls: list[list[str]] = []

    def __call__(self, argv: list[str], **kwargs: Any) -> subprocess.CompletedProcess[bytes]:
        self.calls.append(list(argv))
        sub = argv[1]  # argv[0] is the resolved binary path
        opts = argv[2:]

        def _opt(name: str) -> str:
            return opts[opts.index(name) + 1]

        model = _opt("--model")
        sanitized = model.replace("/", "_")
        if sub == "generate":
            cat = _opt("--test-category")
            out = Path(_opt("--result-dir")) / sanitized
            out.mkdir(parents=True, exist_ok=True)
            entry = {"id": f"{cat}_0", "result": [{"get_weather": {"city": "Paris"}}]}
            (out / f"BFCL_v3_{cat}_result.json").write_text(
                json.dumps(entry) + "\n", encoding="utf-8"
            )
        elif sub == "evaluate":
            cats = _opt("--test-category").split(",")
            out = Path(_opt("--score-dir")) / sanitized
            out.mkdir(parents=True, exist_ok=True)
            for cat in cats:
                acc, correct, total = self.scores[cat]
                summary = {"accuracy": acc, "correct_count": correct, "total_count": total}
                (out / f"BFCL_v3_{cat}_score.json").write_text(
                    json.dumps(summary) + '\n{"id": "x", "error": "detail"}\n',
                    encoding="utf-8",
                )
        return subprocess.CompletedProcess(argv, 0, stdout=b"ok\n", stderr=b"")


def _adapter(
    tmp_path: Path,
    runner: _FakeRunner | None = None,
    *,
    model_ids: list[str] | None = None,
    seeds: tuple[int, ...] = (1,),
) -> BFCLHarnessAdapter:
    return BFCLHarnessAdapter(
        litellm_base_url="http://lab-litellm:4000",
        model_ids=model_ids or ["deepseek-r1-7b"],
        categories=_HARNESS_CATS,
        seeds=seeds,
        result_root=tmp_path / "results",
        data_dir=tmp_path / "data",
        bfcl_venv=_fake_bfcl_venv(tmp_path),
        subprocess_run=runner,
    )


def test_harness_constants_shape():
    assert HARNESS_SUITE_NAME == "bfcl-v3-harness-live"
    assert "live_simple" in DEFAULT_HARNESS_CATEGORIES
    assert len(DEFAULT_HARNESS_CATEGORIES) == 6


def test_load_test_set_from_local_fixture(tmp_path):
    data_dir = tmp_path / "data"
    _write_live_fixture(data_dir, "live_simple", ["live_simple_1", "live_simple_0"])
    _write_live_fixture(data_dir, "live_multiple", ["live_multiple_0"])
    adapter = _adapter(tmp_path)
    cases = adapter.load_test_set()
    assert len(cases) == 3
    # Sorted by (category, case_id) — live_multiple sorts before live_simple.
    assert [c.case_id for c in cases] == ["live_multiple_0", "live_simple_0", "live_simple_1"]
    c0 = cases[1]
    assert isinstance(c0, BFCLHarnessCase)
    assert c0.category == "live_simple"
    assert c0.prompt == "do live_simple_0"
    assert c0.function_schemas[0]["name"] == "get_weather"
    # Cached on the instance.
    assert adapter._cases == cases


def test_load_test_set_unknown_category_raises(tmp_path):
    adapter = BFCLHarnessAdapter(
        litellm_base_url="http://x:4000",
        model_ids=["m"],
        categories=("not_a_live_cat",),
        data_dir=tmp_path / "data",
        bfcl_venv=_fake_bfcl_venv(tmp_path),
    )
    with pytest.raises(KeyError):
        adapter.load_test_set()


def test_run_case_memoises_generate_per_category(tmp_path):
    runner = _FakeRunner({"live_simple": (1.0, 1, 1), "live_multiple": (1.0, 1, 1)})
    adapter = _adapter(tmp_path, runner)
    case_a = BFCLHarnessCase("live_simple_0", "live_simple", "p", [])
    case_b = BFCLHarnessCase("live_simple_1", "live_simple", "p", [])
    case_c = BFCLHarnessCase("live_multiple_0", "live_multiple", "p", [])
    adapter.run_case(case_a, model="deepseek-r1-7b", seed=1)
    adapter.run_case(case_b, model="deepseek-r1-7b", seed=1)  # same category → cached
    adapter.run_case(case_c, model="deepseek-r1-7b", seed=1)
    generate_calls = [c for c in runner.calls if c[1] == "generate"]
    # One spawn per (model, seed, category), not per case.
    assert len(generate_calls) == 2
    cats_generated = {c[c.index("--test-category") + 1] for c in generate_calls}
    assert cats_generated == {"live_simple", "live_multiple"}
    # Command shape: skip-server-setup + temp 0.0 threaded through.
    assert "--skip-server-setup" in generate_calls[0]
    assert generate_calls[0][generate_calls[0].index("--temperature") + 1] == "0.0"


def test_evaluate_parses_score_files(tmp_path):
    runner = _FakeRunner({"live_simple": (0.8, 8, 10), "live_multiple": (0.5, 5, 10)})
    adapter = _adapter(tmp_path, runner)
    per_cat = adapter.evaluate("deepseek-r1-7b", seed=1)
    assert per_cat["live_simple"].accuracy == 0.8
    assert per_cat["live_simple"].correct_count == 8
    assert per_cat["live_multiple"].total_count == 10


def test_score_aggregates_across_seeds(tmp_path):
    # Two seeds, two categories; overall = total_correct / total_cases.
    scores = {"live_simple": (0.8, 8, 10), "live_multiple": (0.4, 4, 10)}
    runner = _FakeRunner(scores)
    adapter = _adapter(tmp_path, runner, seeds=(1, 2))
    result = adapter.score()
    assert len(result) == 1
    s = result[0]
    assert s.model_id == "deepseek-r1-7b"
    assert s.suite == HARNESS_SUITE_NAME
    # per-category mean across the 2 seeds (identical each seed here)
    assert s.per_category["live_simple"] == pytest.approx(0.8)
    assert s.per_category["live_multiple"] == pytest.approx(0.4)
    # overall = (8+4)*2 / (10+10)*2 = 24/40 = 0.6
    assert s.overall_accuracy == pytest.approx(0.6)
    assert s.n_cases == 40
    assert s.raw_summary_path is not None


def test_score_multiple_models(tmp_path):
    runner = _FakeRunner({"live_simple": (1.0, 10, 10), "live_multiple": (0.9, 9, 10)})
    adapter = _adapter(tmp_path, runner, model_ids=["m-a", "m-b/q4"])
    result = adapter.score()
    assert {s.model_id for s in result} == {"m-a", "m-b/q4"}


def test_load_generation_results_reshapes_for_vendored_grader(tmp_path):
    """The H1 seam: recovered outputs must be gradeable by grade_bfcl_response."""
    runner = _FakeRunner({"live_simple": (1.0, 1, 1), "live_multiple": (1.0, 1, 1)})
    adapter = _adapter(tmp_path, runner)
    # Generate populates the result files.
    for cat in _HARNESS_CATS:
        adapter.generate_category(cat, model="deepseek-r1-7b", seed=1)
    recovered = adapter.load_generation_results("deepseek-r1-7b", seed=1)
    assert set(recovered) == {"live_simple_0", "live_multiple_0"}
    tcs = recovered["live_simple_0"]
    assert tcs[0]["function"]["name"] == "get_weather"
    # And the reshaped tool_calls feed the vendored grader without error.
    verdict = grade_bfcl_response(
        raw_functions=[
            {
                "name": "get_weather",
                "parameters": {
                    "type": "object",
                    "properties": {"city": {"type": "string"}},
                    "required": ["city"],
                },
            }
        ],
        ground_truth=[{"get_weather": {"city": ["Paris"]}}],
        tool_calls=tcs,
        category="simple",
    )
    assert verdict["valid"] is True


def test_ensure_available_fails_loud_without_binary(tmp_path):
    adapter = BFCLHarnessAdapter(
        litellm_base_url="http://x:4000",
        model_ids=["m"],
        categories=_HARNESS_CATS,
        result_root=tmp_path / "r",
        data_dir=tmp_path / "d",
        bfcl_venv=tmp_path / "nonexistent-venv",
    )
    with pytest.raises(RuntimeError, match="bfcl-eval"):
        adapter.evaluate("m", seed=1)


def test_upstream_version_none_when_missing(tmp_path):
    adapter = _adapter(tmp_path)
    # `bfcl-eval` is not installed this wave.
    assert adapter.upstream_version() is None


def test_tool_schema_for_lab_surface_translates_lab_tools():
    """The lab-tools-on-BFCL path is now implemented (build/w1e-bfcl-schema).

    Full coverage lives in ``tests/unit/eval/test_bfcl_lab_surface_schema.py``;
    this pins the headline contract: a real lab tool round-trips to a valid
    BFCL function spec and the empty case is empty.
    """
    specs = BFCLHarnessAdapter._tool_schema_for_lab_surface({"fs_read": "lab.agent.tools.fs_read"})
    assert [s["name"] for s in specs] == ["fs_read"]
    assert specs[0]["parameters"]["type"] == "object"
    assert "path" in specs[0]["parameters"]["properties"]
    assert BFCLHarnessAdapter._tool_schema_for_lab_surface({}) == []


def test_result_to_tool_calls_shapes():
    from lab.eval.external.bfcl import _result_to_tool_calls

    # decoded-AST form
    a = _result_to_tool_calls([{"foo": {"x": 1}}])
    assert a[0]["function"]["name"] == "foo"
    assert json.loads(a[0]["function"]["arguments"]) == {"x": 1}
    # openai function-object form with string arguments
    b = _result_to_tool_calls([{"name": "bar", "arguments": '{"y": 2}'}])
    assert b[0]["function"]["name"] == "bar"
    assert b[0]["function"]["arguments"] == '{"y": 2}'
    # None / empty → no calls
    assert _result_to_tool_calls(None) == []
