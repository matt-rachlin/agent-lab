"""Commit-time pre-registration numeric gate (TS-11).

Exercises the real hook entrypoint (`scripts/lint_exp_prereg.py::main`) against
fixture EXP plans, proving it refuses noncompliant plans and accepts a compliant
one / a reasoned expiring exemption.
"""

from __future__ import annotations

import importlib.util
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[3]
_spec = importlib.util.spec_from_file_location(
    "lint_exp_prereg", REPO_ROOT / "scripts" / "lint_exp_prereg.py"
)
assert _spec is not None
assert _spec.loader is not None
lint_exp_prereg = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(lint_exp_prereg)


def _plan(method: str = "Greedy decoding, N=8 seeds per cell, on the held-out suite.") -> str:
    return (
        "---\n"
        "doc_id: exp-900\n"
        "kind: exp\n"
        "created: '2026-07-16'\n"
        "tags: [lab, exp]\n"
        "---\n"
        "# EXP-900: hook fixture\n\n"
        "## Hypothesis\nH1: the body wins.\n\n"
        f"## Method\n{method}\n\n"
        "## Success / failure criteria (defined before running)\nbaz\n\n"
        "## Kill criteria\nqux\n"
    )


def test_hook_passes_compliant_plan(tmp_path: Path) -> None:
    p = tmp_path / "EXP-900-ok.md"
    p.write_text(_plan(), encoding="utf-8")
    assert lint_exp_prereg.main([str(p)]) == 0


def test_hook_refuses_underseeded_plan(tmp_path: Path, capsys) -> None:  # type: ignore[no-untyped-def]
    p = tmp_path / "EXP-901-n7.md"
    p.write_text(_plan(method="Run with N=7 seeds per cell."), encoding="utf-8")
    assert lint_exp_prereg.main([str(p)]) == 1
    assert "N=7" in capsys.readouterr().out


def test_hook_refuses_bare_exemption(tmp_path: Path, capsys) -> None:  # type: ignore[no-untyped-def]
    p = tmp_path / "EXP-902-bare.md"
    p.write_text(_plan(method="seeds: [1] only.\n\n# PRE_REG_NUMERIC_EXEMPT\n"), encoding="utf-8")
    assert lint_exp_prereg.main([str(p)]) == 1
    assert "malformed" in capsys.readouterr().out


def test_hook_accepts_valid_exemption(tmp_path: Path) -> None:
    p = tmp_path / "EXP-903-exempt.md"
    p.write_text(
        _plan(
            method=(
                "seeds: [1] only.\n\n"
                '# PRE_REG_NUMERIC_EXEMPT reason="one-shot smoke" expires=2999-01-01\n'
            )
        ),
        encoding="utf-8",
    )
    assert lint_exp_prereg.main([str(p)]) == 0


def test_hook_refuses_ft_adjacent_without_contamination(tmp_path: Path) -> None:
    p = tmp_path / "EXP-904-ft.md"
    p.write_text(
        _plan(method="QLoRA fine-tune on the training mix, N=8 seeds, eval same suite."),
        encoding="utf-8",
    )
    assert lint_exp_prereg.main([str(p)]) == 1
