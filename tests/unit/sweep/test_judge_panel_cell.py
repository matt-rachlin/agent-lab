"""EXP-032 judge-panel cell type — n_eff / disagreement wiring.

The judge-panel scaffold grades a FIXED candidate answer with a whole panel and
records ``n_eff`` (distinct judge families in the panel) + ``n_disagreements``
(1 if not unanimous). These tests mock the judge calls so no LiteLLM traffic is
generated, and pin:

1. **n_eff for a same-family panel is 1** and for a family-diverse panel is 3,
   holding raw N=3 constant — the EXP-032 H2 measurement.
2. **A split vote** (2 pass / 1 fail) is recorded as ``n_disagreements=1`` with a
   ``pass`` consensus (majority), and n_eff still counts every distinct family.
3. **Candidate provenance precedence** (config per-task/seed > task rubric >
   config global) and the **no-candidate exclusion** (recorded as ``error``).
4. **The < 2-valid-votes skip** (two judges error → the cell is excluded).
5. **The matrix expands the real full config to 256 panel-task cells** (2 panels
   x 16 tasks x 8 seeds), NOT a per-judge bakeoff, with no DB / model calls.
6. **execute_cell routes the judge_panel scaffold** to the panel executor even
   though the task payload declares ``max_turns > 1`` (which would otherwise
   route to the agent lane).
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from lab.sweep.config import RunConfig, load_sweep
from lab.sweep.runner.judge_panel_cell import (
    _execute_judge_panel_cell,
    _resolve_candidate,
)
from lab.sweep.runner.schedule import JUDGE_PANEL_BACKEND, Cell, CellResult, expand_matrix

_SAME_FAMILY = ["kimi-k2.5-cloud", "kimi-k2.6-cloud", "kimi-k2.7-code-cloud"]
_DIVERSE = ["glm-5.1-cloud", "kimi-k2.6-cloud", "qwen3-coder-480b-cloud"]

_FULL_CONFIG = (
    Path(__file__).resolve().parents[3] / "conf" / "sweep" / "exp-032-judge-panel-full.yaml"
)


# ---------------------------------------------------------------------------
# Fixtures / helpers
# ---------------------------------------------------------------------------


@pytest.fixture(autouse=True)
def _mock_persistence(monkeypatch: pytest.MonkeyPatch) -> None:
    """Mute Postgres + MinIO writers so these tests stay pure."""
    monkeypatch.setattr("lab.sweep.runner.persistence._insert_run", lambda **kw: None)
    monkeypatch.setattr(
        "lab.sweep.runner.persistence._persist_trace",
        lambda **kw: "s3://lab/runs/test/trace.jsonl",
    )


def _mock_judges(monkeypatch: pytest.MonkeyPatch, scores: dict[str, Any]) -> None:
    """Patch ``lab.eval.judge.make_judge`` so each model yields a fixed score.

    ``scores`` maps a judge litellm id to either a float (the judge's score) or
    the string ``"error"`` (the judge raises, exercising the exclusion path).
    """

    def _fake_make_judge(*, model: str, timeout: int = 120, **_kw: Any) -> Any:
        spec = scores[model]

        def _judge(*, prompt: str, expected_format: str = "score_reasoning") -> tuple[float, str]:
            if spec == "error":
                raise RuntimeError(f"judge {model} timed out")
            return float(spec), f"{model}: {spec}"

        return _judge

    monkeypatch.setattr("lab.eval.judge.make_judge", _fake_make_judge)


def _panel_cell(*, panel: str, roster: list[str], task_slug: str = "t1", seed: int = 1) -> Cell:
    config = RunConfig(
        name="judge-panel",
        scaffold="judge_panel",
        max_tokens=1024,
        extra={"panels": {panel: roster}},
    )
    return Cell(
        run_id=f"run-{panel}-{task_slug}-{seed}",
        experiment_id=1,
        experiment_slug="JUDGE-PANEL-DIVERSE-001",
        model_id=1,
        model_litellm_id=panel,
        model_backend=JUDGE_PANEL_BACKEND,
        task_id=3,
        task_slug=task_slug,
        task_payload={
            "input": "Define pass^k.",
            "max_turns": 8,
            "tool_budget": 10,
            "rubric": {
                "type": "llm_judge",
                "answer_substrings": ["pass^k", "all k"],
                "required_citation_domains": ["arxiv.org"],
                "candidate_answer": "pass^k counts a task solved iff ALL k samples pass.",
            },
        },
        config=config,
        config_hash="h",
        seed=seed,
    )


def _run_panel(cell: Cell) -> dict[str, Any]:
    result = _execute_judge_panel_cell(cell=cell, litellm_key="k", timeout=10, manifest_sha="abc")
    assert result.status == "done", result.error
    assert result.raw_response is not None
    return result.raw_response["judge_panel"]


# ---------------------------------------------------------------------------
# n_eff / disagreement
# ---------------------------------------------------------------------------


def test_same_family_panel_n_eff_is_one(monkeypatch: pytest.MonkeyPatch) -> None:
    _mock_judges(monkeypatch, dict.fromkeys(_SAME_FAMILY, 0.9))
    record = _run_panel(_panel_cell(panel="same_family", roster=_SAME_FAMILY))
    assert record["n_judges"] == 3
    assert record["n_eff"] == 1  # three kimi checkpoints -> one family
    assert record["families"] == ["kimi"]
    assert record["unanimous"] is True
    assert record["n_disagreements"] == 0
    assert record["consensus_pass"] is True


def test_diverse_panel_n_eff_is_three(monkeypatch: pytest.MonkeyPatch) -> None:
    _mock_judges(monkeypatch, dict.fromkeys(_DIVERSE, 0.9))
    record = _run_panel(_panel_cell(panel="diverse", roster=_DIVERSE))
    assert record["n_judges"] == 3
    assert record["n_eff"] == 3  # glm / kimi / qwen -> three families
    assert sorted(record["families"]) == ["glm", "kimi", "qwen"]
    assert record["n_disagreements"] == 0


def test_split_vote_records_one_disagreement_majority_pass(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # glm + kimi pass, qwen fails -> majority pass, not unanimous.
    _mock_judges(
        monkeypatch,
        {"glm-5.1-cloud": 0.9, "kimi-k2.6-cloud": 0.8, "qwen3-coder-480b-cloud": 0.3},
    )
    record = _run_panel(_panel_cell(panel="diverse", roster=_DIVERSE))
    assert record["n_pass"] == 2
    assert record["n_fail"] == 1
    assert record["consensus_pass"] is True
    assert record["unanimous"] is False
    assert record["n_disagreements"] == 1
    assert record["n_eff"] == 3  # all three judges returned a valid vote


def test_per_judge_scores_recorded(monkeypatch: pytest.MonkeyPatch) -> None:
    _mock_judges(
        monkeypatch,
        {"glm-5.1-cloud": 0.9, "kimi-k2.6-cloud": 0.8, "qwen3-coder-480b-cloud": 0.3},
    )
    record = _run_panel(_panel_cell(panel="diverse", roster=_DIVERSE))
    by_id = {j["judge_id"]: j for j in record["judges"]}
    assert by_id["glm-5.1-cloud"]["passed"] is True
    assert by_id["qwen3-coder-480b-cloud"]["passed"] is False
    assert by_id["qwen3-coder-480b-cloud"]["score"] == pytest.approx(0.3)


# ---------------------------------------------------------------------------
# Exclusions
# ---------------------------------------------------------------------------


def test_two_judges_error_skips_cell(monkeypatch: pytest.MonkeyPatch) -> None:
    # Only one valid vote -> below the >=2 surviving-majority floor.
    _mock_judges(
        monkeypatch,
        {"glm-5.1-cloud": 0.9, "kimi-k2.6-cloud": "error", "qwen3-coder-480b-cloud": "error"},
    )
    result = _execute_judge_panel_cell(
        cell=_panel_cell(panel="diverse", roster=_DIVERSE),
        litellm_key="k",
        timeout=10,
        manifest_sha="abc",
    )
    assert result.status == "error"
    assert result.error is not None
    assert "valid judge vote" in result.error


def test_no_candidate_is_excluded(monkeypatch: pytest.MonkeyPatch) -> None:
    _mock_judges(monkeypatch, dict.fromkeys(_DIVERSE, 0.9))
    cell = _panel_cell(panel="diverse", roster=_DIVERSE)
    # Strip the candidate from the rubric and provide none elsewhere.
    cell.task_payload["rubric"].pop("candidate_answer")
    result = _execute_judge_panel_cell(cell=cell, litellm_key="k", timeout=10, manifest_sha="abc")
    assert result.status == "error"
    assert result.error is not None
    assert "no candidate answer" in result.error


# ---------------------------------------------------------------------------
# Candidate provenance precedence
# ---------------------------------------------------------------------------


def test_candidate_precedence() -> None:
    cell = _panel_cell(panel="diverse", roster=_DIVERSE, task_slug="t1", seed=2)
    # 3. config global (lowest) — with the task rubric candidate stripped.
    cell.task_payload["rubric"].pop("candidate_answer")
    cell.config.extra["candidate_answer"] = "GLOBAL"
    cand, src = _resolve_candidate(cell)
    assert (cand, src) == ("GLOBAL", "config.candidate_answer")

    # 2. task rubric candidate beats the global.
    cell.task_payload["rubric"]["candidate_answer"] = "RUBRIC"
    cand, src = _resolve_candidate(cell)
    assert (cand, src) == ("RUBRIC", "task.rubric.candidate_answer")

    # 1. per-(task, seed) injection beats everything.
    cell.config.extra["candidate_answers"] = {"t1": {2: "SEEDED"}}
    cand, src = _resolve_candidate(cell)
    assert (cand, src) == ("SEEDED", "config.candidate_answers[task][seed]")

    # Per-task string form (no seed nesting) also resolves.
    cell.config.extra["candidate_answers"] = {"t1": "PERTASK"}
    cand, src = _resolve_candidate(cell)
    assert (cand, src) == ("PERTASK", "config.candidate_answers[task]")


# ---------------------------------------------------------------------------
# Matrix expansion — the 256-cell dry validation
# ---------------------------------------------------------------------------


def test_full_config_expands_to_256_panel_cells(monkeypatch: pytest.MonkeyPatch) -> None:
    """Build the cell list for the real full config with NO DB / model calls.

    Mocks ``get_tasks`` (16 tasks) and hands ``expand_matrix`` a models lookup
    covering the 5 union judges; asserts 2 panels x 16 tasks x 8 seeds = 256
    judge-panel cells, evenly split across the two panels.
    """
    spec = load_sweep(_FULL_CONFIG)
    assert spec.configs[0].scaffold == "judge_panel"

    fake_tasks = [
        {"task_id": i, "slug": f"task-{i:02d}", "payload": {"input": f"q{i}", "rubric": {}}}
        for i in range(16)
    ]
    monkeypatch.setattr(
        "lab.sweep.runner.schedule.get_tasks",
        lambda _suite, _slugs: fake_tasks,
    )
    models = {m: (idx + 1, "ollama-cloud") for idx, m in enumerate(spec.models)}

    cells = expand_matrix(spec, experiment_id=1, models=models)

    assert len(cells) == 256
    assert all(c.model_backend == JUDGE_PANEL_BACKEND for c in cells)
    assert all(c.config.scaffold == "judge_panel" for c in cells)
    panels = {c.model_litellm_id for c in cells}
    assert panels == {"same_family", "diverse"}
    for panel in panels:
        assert sum(1 for c in cells if c.model_litellm_id == panel) == 128
    # run_ids are unique across the whole matrix (panel name disambiguates).
    assert len({c.run_id for c in cells}) == 256


def test_expand_rejects_unregistered_judge(monkeypatch: pytest.MonkeyPatch) -> None:
    spec = load_sweep(_FULL_CONFIG)
    monkeypatch.setattr(
        "lab.sweep.runner.schedule.get_tasks",
        lambda _suite, _slugs: [{"task_id": 1, "slug": "t", "payload": {"input": "q"}}],
    )
    # Drop one judge from the registry lookup — expansion must refuse.
    models = {m: (i + 1, "ollama-cloud") for i, m in enumerate(spec.models) if m != "glm-5.1-cloud"}
    with pytest.raises(ValueError, match=r"not in spec\.models"):
        expand_matrix(spec, experiment_id=1, models=models)


# ---------------------------------------------------------------------------
# execute_cell routing
# ---------------------------------------------------------------------------


def test_execute_cell_routes_judge_panel(monkeypatch: pytest.MonkeyPatch) -> None:
    """The scaffold wins over the task's ``max_turns > 1`` agent shape."""
    from lab.sweep import runner as runner_mod

    seen: list[Cell] = []

    def _spy(*, cell: Cell, **_kw: Any) -> CellResult:
        seen.append(cell)
        return CellResult(
            run_id=cell.run_id,
            status="done",
            tokens_in=None,
            tokens_out=None,
            latency_ms=1,
            cost_usd=None,
            error=None,
            response_text="ok",
            raw_response={"judge_panel": {}},
        )

    monkeypatch.setattr(runner_mod, "_execute_judge_panel_cell", _spy)
    monkeypatch.setattr(runner_mod, "capture_manifest", lambda **kw: type("M", (), {"sha": "s"})())

    cell = _panel_cell(panel="diverse", roster=_DIVERSE)
    result = runner_mod.execute_cell(cell, litellm_key="k", timeout=10)
    assert result.status == "done"
    assert len(seen) == 1
    assert seen[0].model_litellm_id == "diverse"
