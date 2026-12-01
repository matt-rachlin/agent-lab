"""The `contamination` gate in scripts/lint_lab_gates.py.

docs/protocols/contamination-check.md §6 mandates a
``metadata.contamination_check`` block in every task-suite YAML under
``tasks/``. This gate refuses a task YAML that lacks it. The tests also
differentially verify the four pre-existing AST gates still behave — the new
YAML gate must not change how a Python file is linted.
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[3]
_SPEC = importlib.util.spec_from_file_location(
    "lint_lab_gates", REPO_ROOT / "scripts" / "lint_lab_gates.py"
)
assert _SPEC is not None
assert _SPEC.loader is not None
lint = importlib.util.module_from_spec(_SPEC)
# Register before exec so @dataclass in the module can resolve its __module__.
sys.modules[_SPEC.name] = lint
_SPEC.loader.exec_module(lint)


_GOOD_YAML = """\
suite: test-suite
metadata:
  contamination_check:
    status: not_run
    method: none
    result: unknown
    notes: backfilled placeholder
tasks:
  - slug: t1
    input: "hello"
"""

_MISSING_META = """\
suite: test-suite
tasks:
  - slug: t1
    input: "hello"
"""

_META_NO_BLOCK = """\
suite: test-suite
metadata:
  held_out: true
tasks:
  - slug: t1
    input: "hello"
"""


def _lint_yaml(tmp_path: Path, text: str, name: str = "s.yaml") -> lint.FileReport:
    p = tmp_path / name
    p.write_text(text)
    return lint.lint_file(p, ["contamination"])


def test_gate_passes_with_block(tmp_path: Path) -> None:
    report = _lint_yaml(tmp_path, _GOOD_YAML)
    assert report.passed, [g.errors for g in report.gates]


def test_gate_fails_without_metadata(tmp_path: Path) -> None:
    report = _lint_yaml(tmp_path, _MISSING_META)
    assert not report.passed
    errs = report.gates[0].errors
    assert any("contamination_check" in e for e in errs)


def test_gate_fails_with_metadata_but_no_block(tmp_path: Path) -> None:
    report = _lint_yaml(tmp_path, _META_NO_BLOCK)
    assert not report.passed


def test_gate_exemptable(tmp_path: Path) -> None:
    text = "# LAB_GATES: exempt=contamination reason=not a real suite\n" + _MISSING_META
    report = _lint_yaml(tmp_path, text)
    assert report.passed
    assert report.gates[0].exempt


def test_contamination_applies_to_tasks_yaml_only() -> None:
    # Auto-resolution: a tasks/*.yaml gets the contamination gate...
    y = lint._resolve_gates(REPO_ROOT / "tasks" / "smoke" / "smoke.yaml", [])
    assert y == ["contamination"]
    # ...and a package .py never does (it gets completion, not contamination).
    py = lint._resolve_gates(
        REPO_ROOT / "packages" / "lab-sweep" / "src" / "lab" / "analyze" / "stats.py", []
    )
    assert "contamination" not in py
    assert "completion" in py


def test_all_backfilled_task_yamls_pass() -> None:
    """Regression: every committed task YAML carries the block after backfill."""
    task_files = sorted(p for ext in ("*.yaml", "*.yml") for p in (REPO_ROOT / "tasks").rglob(ext))
    assert task_files, "expected task YAMLs under tasks/"
    failures = []
    for p in task_files:
        report = lint.lint_file(p, ["contamination"])
        if not report.passed:
            failures.append((p.relative_to(REPO_ROOT).as_posix(), report.gates[0].errors))
    assert not failures, failures


# ---------------------------------------------------------------------------
# Differential: the four AST gates are unchanged by the new YAML gate.
# ---------------------------------------------------------------------------


def test_labjobs_gate_still_flags_missing_wiring(tmp_path: Path) -> None:
    p = tmp_path / "exp999_thing.py"
    p.write_text("def main():\n    for i in range(3):\n        print(i)\n")
    report = lint.lint_file(p, ["labjobs"])
    assert not report.passed
    assert any("labjobs" in e or "Job" in e for e in report.gates[0].errors)


def test_labjobs_gate_still_passes_wired_script(tmp_path: Path) -> None:
    p = tmp_path / "exp999_ok.py"
    p.write_text(
        "from lab.platform.labjobs import Job\n"
        "def main():\n"
        "    with Job('x') as j:\n"
        "        bar = j.bar('b', total=3)\n"
        "        for i in range(3):\n"
        "            bar.update(1)\n"
    )
    report = lint.lint_file(p, ["labjobs"])
    assert report.passed, [g.errors for g in report.gates]


def test_completion_gate_still_flags_raw_post(tmp_path: Path) -> None:
    p = tmp_path / "mod.py"
    p.write_text("import httpx\nhttpx.post('http://x/v1/chat/completions', json={})\n")
    report = lint.lint_file(p, ["completion"])
    assert not report.passed
