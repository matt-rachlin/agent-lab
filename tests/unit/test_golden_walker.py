"""Walk the committed ``evals/golden/**`` fixtures and self-compare each.

The stated purpose of :mod:`lab.eval.golden` is that "regression tests use
``compare_to_golden`` to detect harness changes" — but until now nothing
iterated the *committed* goldens; ``compare_to_golden`` was only exercised
against synthetic fixtures (``test_golden.py`` / ``test_sync_golden_outputs``).

This walker closes that gap. For every ``<suite>/<task>/<model>.json`` under
``evals/golden/``:

* the file must load through :func:`load_golden` (loader/format drift — a
  renamed key, a non-float scorer value, a corrupted JSON — fails loudly here);
* comparing the golden *to itself* (replay / self-consistency) must be an exact
  match. If a future change to the comparator's normalization (tool-call
  flattening, scorer-drift union, response equality) makes a golden stop
  matching its own capture, that is a silent-regression bug this test catches.

Pure I/O + parsing — no model, no network.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from lab.eval.golden import compare_to_golden, load_golden

# Repo-root-anchored golden tree: tests/unit/<file> -> parents[2] == repo root.
_GOLDEN_ROOT = Path(__file__).resolve().parents[2] / "evals" / "golden"


def _discover_goldens() -> list[Path]:
    """Every committed golden JSON (README excluded)."""
    return sorted(p for p in _GOLDEN_ROOT.rglob("*.json"))


def _golden_id(path: Path) -> str:
    """Stable, readable test id: ``<suite>/<task>/<model>``."""
    return "/".join(path.relative_to(_GOLDEN_ROOT).with_suffix("").parts)


def test_golden_root_exists_and_is_populated() -> None:
    """Guard against the walker silently collecting zero fixtures (which would
    make every drift regression invisible)."""
    assert _GOLDEN_ROOT.is_dir(), f"golden root missing: {_GOLDEN_ROOT}"
    assert _discover_goldens(), "no committed golden fixtures found to walk"


@pytest.mark.parametrize("golden_path", _discover_goldens(), ids=_golden_id)
def test_committed_golden_self_consistent(golden_path: Path) -> None:
    """Each committed golden loads and replays exactly against itself."""
    rel = golden_path.relative_to(_GOLDEN_ROOT)
    suite = rel.parts[0]
    task_slug = rel.parts[1]
    model = golden_path.stem

    golden = load_golden(task_slug, model, suite=suite, root=_GOLDEN_ROOT)
    assert golden is not None, f"load_golden returned None for {rel} (loader/format drift?)"

    # The on-disk path must agree with the parsed identity — a moved/renamed
    # fixture whose inner fields drifted from its location is itself a bug.
    assert golden.suite == suite
    assert golden.task_slug == task_slug
    assert golden.model == model

    # Replay / self-consistency: feed the golden's own captured trajectory back
    # in as the "actual". A faithful comparator must call this an exact match.
    actual = {
        "response_text": golden.response_text,
        "tool_calls": golden.tool_calls,
        "scorer_outcomes": golden.scorer_outcomes,
    }
    cmp = compare_to_golden(task_slug, model, actual, suite=suite, root=_GOLDEN_ROOT)
    assert cmp.found, f"golden not found on replay for {rel}"
    assert cmp.same_response, f"response drift on self-compare for {rel}: {cmp.response_diff}"
    assert cmp.same_tool_calls, f"tool-call drift on self-compare for {rel}: {cmp.tool_call_diff}"
    assert not cmp.scorer_drift, f"scorer drift on self-compare for {rel}: {cmp.scorer_drift}"
    assert cmp.is_match, f"golden does not match itself: {rel}"
