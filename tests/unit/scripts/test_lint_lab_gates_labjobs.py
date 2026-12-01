"""The `labjobs` gate in scripts/lint_lab_gates.py under ADR-077 v2.

Since v2, ``ExpRun(...)`` owns a labjobs ``Job`` (it adopts the dispatch-registered
job or submits an ``experiment`` one and drives a ``cells`` bar), so a sweep that
wires ``ExpRun`` satisfies the labjobs-visibility invariant without hand-wiring
``Job`` + ``bar`` + ``bar.update(...)``. The gate must accept *either* form.
"""

from __future__ import annotations

import ast
import importlib.util
import json
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Literal, cast

import pytest

REPO_ROOT = Path(__file__).resolve().parents[3]
_SPEC = importlib.util.spec_from_file_location(
    "lint_lab_gates", REPO_ROOT / "scripts" / "lint_lab_gates.py"
)
assert _SPEC is not None
assert _SPEC.loader is not None
lint = importlib.util.module_from_spec(_SPEC)
sys.modules[_SPEC.name] = lint
_SPEC.loader.exec_module(lint)


def _labjobs_errors(src: str) -> list[str]:
    tree = ast.parse(src)
    return cast(list[str], lint._check_labjobs(tree, src, Path("scripts/exp099_x.py")))


_EXPRUN_SWEEP = (
    "from lab.platform.exp_persistence import ExpRun\n"
    "from pathlib import Path\n"
    "with ExpRun(exp_slug='EXP-099', out_dir=Path('a'), run_label='r', total_cells=3) as run:\n"
    "    for cell in cells:\n"
    "        run.record_cell({'task_slug': cell})\n"
)

_HANDWIRED = (
    "from lab.platform.labjobs import Job\n"
    "job = Job('x')\n"
    "bar = job.bar('cells', total=3)\n"
    "for i in range(3):\n"
    "    bar.update(i)\n"
)


def test_exprun_alone_satisfies_labjobs_gate() -> None:
    """ADR-077: ExpRun implies a labjobs Job — no hand-wired Job/bar needed."""
    assert _labjobs_errors(_EXPRUN_SWEEP) == []


def test_handwired_job_bar_still_passes() -> None:
    """The v1 explicit form remains accepted."""
    assert _labjobs_errors(_HANDWIRED) == []


def test_neither_form_fails_with_both_options_named() -> None:
    """A script with neither ExpRun nor Job+bar fails, and the message names
    both accepted forms (ADR-077 v2)."""
    errs = _labjobs_errors("print('nothing observable')\n")
    assert errs
    joined = " ".join(errs)
    assert "ExpRun" in joined
    assert "Job" in joined


class _FakeBar:
    def __init__(self) -> None:
        self.updates: list[tuple[int | None, str | None]] = []

    def update(self, current: int | None = None, message: str | None = None) -> None:
        self.updates.append((current, message))

    def advance(self, n: int = 1, message: str | None = None) -> None:
        self.updates.append((n, message))


class _FakeJob:
    def __init__(self) -> None:
        self.bar_calls: list[tuple[str, int]] = []
        self.bar_obj = _FakeBar()
        self.logs: list[str] = []
        self.exit_args: tuple[object, object, object] | None = None

    def __enter__(self) -> _FakeJob:
        return self

    def __exit__(self, et: object, ev: object, tb: object) -> Literal[False]:
        self.exit_args = (et, ev, tb)
        return False

    def bar(self, name: str, total: int) -> _FakeBar:
        self.bar_calls.append((name, total))
        return self.bar_obj

    def log(self, line: str) -> None:
        self.logs.append(line)

    def set_link(self, key: str, value: object) -> None:
        _ = (key, value)


def _install_one_card(
    monkeypatch: pytest.MonkeyPatch,
) -> tuple[_FakeJob, list[dict[str, Any]]]:
    """Replace the durable backend with one counting card for a driver run."""
    from lab.platform.exp_persistence import ExpRun
    from lab.platform.labjobs import Job

    card = _FakeJob()
    registrations: list[dict[str, Any]] = []

    def submit(**kwargs: Any) -> _FakeJob:
        registrations.append(kwargs)
        return card

    monkeypatch.delenv("LAB_OFFLINE_TESTS", raising=False)
    monkeypatch.delenv("LABJOBS_JOB_ID", raising=False)
    monkeypatch.delenv("JOBS_STATUS_JOB_ID", raising=False)
    monkeypatch.setattr(Job, "submit", staticmethod(submit))
    monkeypatch.setattr(
        Job,
        "adopt",
        staticmethod(lambda: pytest.fail("an undispatched unit run must submit, not adopt")),
    )
    monkeypatch.setattr(ExpRun, "_start_mlflow", lambda self: None)
    return card, registrations


def _load_driver(filename: str) -> Any:
    name = f"batch_c_{Path(filename).stem}"
    sys.modules.pop(name, None)
    spec = importlib.util.spec_from_file_location(name, REPO_ROOT / "scripts" / filename)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def _assert_one_card_and_persistence(
    out_dir: Path,
    card: _FakeJob,
    registrations: list[dict[str, Any]],
    *,
    bar_name: str,
    n_cells: int,
    n_bar_updates: int | None = None,
) -> None:
    """Assert ExpRun registered once and the driver used that card's bar."""
    assert len(registrations) == 1
    assert registrations[0]["kind"] == "experiment"
    assert card.bar_calls == [(bar_name, n_cells)]
    assert len(card.bar_obj.updates) == (n_bar_updates if n_bar_updates is not None else n_cells)
    assert card.exit_args is not None
    assert card.exit_args[0] is None

    trace = next(out_dir.glob("trace-*.jsonl"))
    records = [json.loads(line) for line in trace.read_text().splitlines()]
    cells = [record for record in records if "_event" not in record]
    assert len(cells) == n_cells
    checkpoint = json.loads(next(out_dir.glob("checkpoint-*.json")).read_text())
    assert checkpoint["n_cells"] == n_cells


def test_exp057_uses_exprun_card_for_validate_cells(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    one_card = _install_one_card(monkeypatch)
    driver = _load_driver("exp057_query_rewriting.py")
    out_dir = tmp_path / "exp057"
    out_dir.mkdir()
    monkeypatch.setattr(driver.tempfile, "mkdtemp", lambda **kwargs: str(out_dir))

    assert (
        driver.main(
            ["--validate", "--arms", "a", "--seeds", "1", "--n-queries", "1", "--n-boot", "10"]
        )
        == 0
    )
    _assert_one_card_and_persistence(out_dir, *one_card, bar_name="cells", n_cells=1)


def test_exp051_uses_exprun_card_for_query_cell(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    one_card = _install_one_card(monkeypatch)
    driver = _load_driver("exp051_contextual_retrieval.py")
    kb = tmp_path / "kb"
    (kb / "index").mkdir(parents=True)
    suite_yaml = tmp_path / "suite.yaml"
    suite_yaml.write_text(
        "tasks:\n  - slug: q1\n    input: query\n    rubric:\n"
        "      expected_doc_path: [gold.md]\n      query_type: unit\n"
    )
    suite = driver.SuiteSpec("unit", suite_yaml, kb, kb, "embed", "docs://lab/")
    monkeypatch.setattr(driver, "SUITES", {"unit": suite})
    monkeypatch.setattr(driver, "patch_lancedb_full_scan", lambda: False)
    monkeypatch.setattr(driver, "suite_ready", lambda *args: (True, []))
    monkeypatch.setattr(driver, "select_reranker", lambda hf_id: None)
    monkeypatch.setattr(
        driver,
        "retrieve",
        lambda *args, **kwargs: [SimpleNamespace(source_url="docs://lab/gold.md")],
    )
    out_dir = tmp_path / "exp051"

    assert (
        driver.main(
            [
                "--suite",
                "unit",
                "--arms",
                "raw_hybrid",
                "--seeds",
                "1",
                "--n",
                "1",
                "--out",
                str(out_dir),
            ]
        )
        == 0
    )
    _assert_one_card_and_persistence(out_dir, *one_card, bar_name="query-cells", n_cells=1)


def test_exp060_uses_exprun_card_for_all_smoke_cells(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    one_card = _install_one_card(monkeypatch)
    driver = _load_driver("exp060_low_bit.py")
    corpus = tmp_path / "corpus.jsonl"
    corpus.write_text(
        json.dumps(
            {
                "task_slug": "t1",
                "category": "algebra",
                "orig": {"formal_statement": "theorem t : True"},
                "perturbed": {"paraphrase_informal": {"formal_statement": "theorem t : True"}},
            }
        )
        + "\n"
    )
    monkeypatch.setenv("LAB_LITELLM_KEY", "unit-key")
    monkeypatch.setattr(driver, "_retrieve_mathlib_context", lambda *args, **kwargs: [])

    def run_cell(**kwargs: Any) -> Any:
        task = kwargs["task"]
        return driver.CellResult(
            row_id=kwargs["row_id"],
            task_slug=task.slug,
            seed=kwargs["seed"],
            category=task.category,
            system=kwargs["system_model"],
            arm=kwargs["arm"],
            verified=True,
            status="ok",
            elapsed_ms=1,
        )

    monkeypatch.setattr(driver, "_run_cell", run_cell)
    out_path = tmp_path / "exp060" / "result.json"
    assert (
        driver.main(
            [
                "--corpus",
                str(corpus),
                "--out",
                str(out_path),
                "--systems",
                driver.SYSTEM_S1_BITNET,
                "--smoke",
                "--parallelism",
                "1",
                "--bootstrap-B",
                "10",
            ]
        )
        == 0
    )
    _assert_one_card_and_persistence(
        out_path.parent, *one_card, bar_name="cells", n_cells=4, n_bar_updates=1
    )


def test_judge_calibration_uses_exprun_card_and_records_pair(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    one_card = _install_one_card(monkeypatch)
    driver = _load_driver("judge_calibration.py")
    episode = driver.Episode(
        run_id="run-1",
        experiment="HARD-BENCH-001",
        model="subject",
        task="task-1",
        category="unit",
        seed=0,
        score=1.0,
        trace_path="s3://lab/trace.jsonl",
        task_input="do it",
    )
    judgment = driver.Judgment(
        run_id="run-1",
        judge="judge-1",
        verdict="pass",
        confidence=90,
        rationale="done",
        attempts=1,
        raw_response="{}",
        latency_ms=5,
        prompt_tokens=10,
        completion_tokens=2,
    )
    monkeypatch.setattr(driver, "get_settings", lambda: SimpleNamespace(litellm_key="unit-key"))
    monkeypatch.setattr(driver, "load_population", lambda: [episode])
    monkeypatch.setattr(driver, "make_minio_client", object)
    monkeypatch.setattr(
        driver, "fetch_messages", lambda *args: [{"role": "assistant", "content": "done"}]
    )
    monkeypatch.setattr(driver, "load_cache", lambda path: {})
    monkeypatch.setattr(driver, "judge_episode", lambda *args: judgment)
    out_dir = tmp_path / "judge"
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "judge_calibration.py",
            "--judges",
            "judge-1",
            "--max-episodes",
            "1",
            "--out",
            str(out_dir),
        ],
    )

    with pytest.raises(SystemExit) as exc_info:
        driver.main()
    assert exc_info.value.code == 0
    _assert_one_card_and_persistence(out_dir, *one_card, bar_name="judgments", n_cells=1)
