"""RM-1: prove the report path wires in the TASK-clustered CI and BH-FDR
multiplicity correction (ADR-004 2026-06-17 amendment), instead of only the
i.i.d. per-cell bootstrap it used before.

These functions were implemented + tested in `lab.analyze.stats` but never
called by any analysis script. The tests below drive both the focused helpers
and the full `make_report` markdown path (with the DB queries monkeypatched to
synthetic data) to confirm the clustered CI and BH q-values now appear.
"""

from __future__ import annotations

from typing import Any

import lab.analyze.report as report
from lab.analyze.report import (
    cell_multiplicity_report,
    make_report,
    per_model_clustered_ci,
)


def _multi_seed_cells() -> list[dict[str, Any]]:
    """2 models x 6 tasks x 8 seeds = 12 (model, task) cells (> threshold 10)."""
    cells: list[dict[str, Any]] = []
    for mi, model in enumerate(("A", "B")):
        for ti in range(6):
            # Vary pass counts so p-values span the threshold: model A strong,
            # model B middling. 8 seeds each.
            n_pass = 8 if mi == 0 else 4 + (ti % 2)
            for s in range(8):
                cells.append({"model": model, "task": f"t{ti}", "passed": s < n_pass})
    return cells


def test_per_model_clustered_ci_uses_task_as_cluster_unit() -> None:
    cells = _multi_seed_cells()
    rows = per_model_clustered_ci(cells)
    assert [r["model"] for r in rows] == ["A", "B"]
    row_a = rows[0]
    # effective_n = distinct TASKS (6), NOT the 48 seed-rows — the honest N.
    assert row_a["effective_n_tasks"] == 6
    assert row_a["n_obs"] == 48
    assert row_a["pass_rate"] == 1.0
    assert row_a["ci_95_clustered"].startswith("[")


def test_cell_multiplicity_report_applies_bh_above_threshold() -> None:
    cells = _multi_seed_cells()
    rep = cell_multiplicity_report(cells)
    # 12 comparisons > MULTIPLICITY_THRESHOLD (10) => BH correction ON.
    assert rep.n_comparisons == 12
    assert rep.corrected is True
    assert rep.method == "benjamini-hochberg"
    assert rep.adjusted_p is not None
    assert len(rep.adjusted_p) == 12
    # BH q-values are always >= the raw p-values (step-up inflation).
    assert all(q >= p - 1e-9 for p, q in zip(rep.raw_p, rep.adjusted_p, strict=True))
    assert rep.labels is not None
    assert rep.labels[0].startswith("A / ")


def test_cell_multiplicity_report_no_correction_below_threshold() -> None:
    # 1 model x 3 tasks = 3 comparisons <= threshold: raw only, no BH.
    cells = [{"model": "A", "task": f"t{ti}", "passed": s < 5} for ti in range(3) for s in range(8)]
    rep = cell_multiplicity_report(cells)
    assert rep.n_comparisons == 3
    assert rep.corrected is False
    assert rep.adjusted_p is None


def test_make_report_path_emits_clustered_ci_and_bh(monkeypatch) -> None:
    """The full make_report path must now render the clustered-CI table and the
    BH multiplicity panel for a >10-comparison synthetic sweep."""
    cells = _multi_seed_cells()
    by_eval = [{"model": "A", "evaluator": "ev", "n": 48}]

    monkeypatch.setattr(report, "summary_by_model_simple", lambda slug: [])
    monkeypatch.setattr(report, "summary_by_model_config", lambda slug: [])
    monkeypatch.setattr(report, "summary_eval_by_model", lambda slug: by_eval)
    monkeypatch.setattr(report, "summary_bfcl_emission", lambda slug: [])
    monkeypatch.setattr(report, "summary_trust_levels", lambda slug: [])
    monkeypatch.setattr(report, "per_cell_results", lambda slug, ev: cells)

    md = make_report("synthetic-slug")
    # Clustered CI section (RM-1: cluster = task, not iid seeds).
    assert "TASK-clustered 95% CI" in md
    assert "effective_n_tasks" in md
    # BH-FDR multiplicity section (RM-1 / ADR-004).
    assert "Multiple-comparison correction (ADR-004)" in md
    assert "Benjamini-Hochberg FDR applied" in md
    assert "bh_q" in md
