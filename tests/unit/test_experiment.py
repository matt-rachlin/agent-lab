"""Experiment plan validation tests (no DB)."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from lab.core.experiment import _section_headings, _slug_from_text, register_plan, validate_plan

GOOD_PLAN = """# EXP-042: example experiment

Date: 2026-05-25
Status: planned

## Hypothesis
foo

## Method
bar

## Success / failure criteria (defined before running)
baz

## Kill criteria
qux
"""


MISSING_SECTIONS = """# EXP-099: incomplete

## Hypothesis
foo

## Method
bar
"""


def test_section_headings_tolerates_parentheticals() -> None:
    headings = _section_headings(GOOD_PLAN)
    assert "success / failure criteria" in headings
    assert "hypothesis" in headings


def test_section_headings_tolerates_em_dash_subtitle() -> None:
    text = "## Method — what we'll do\n\nbody\n"
    headings = _section_headings(text)
    assert "method" in headings


def test_slug_from_h1() -> None:
    assert _slug_from_text("EXP-042: foo", "x.md") == "EXP-042"


def test_slug_from_filename_fallback() -> None:
    assert _slug_from_text(None, "EXP-123-something.md") == "EXP-123"


def test_validate_plan_good(tmp_path: Path) -> None:
    p = tmp_path / "EXP-042-x.md"
    p.write_text(GOOD_PLAN, encoding="utf-8")
    v = validate_plan(p)
    assert v.slug == "EXP-042"
    assert not v.missing_sections


def test_validate_plan_missing_sections(tmp_path: Path) -> None:
    p = tmp_path / "EXP-099-x.md"
    p.write_text(MISSING_SECTIONS, encoding="utf-8")
    v = validate_plan(p)
    assert set(v.missing_sections) == {"success / failure criteria", "kill criteria"}
    assert not v.ok


# ---------------------------------------------------------------------------
# slug_override / --slug tests (no live DB — psycopg.connect mocked)
# ---------------------------------------------------------------------------


def _make_db_mock() -> MagicMock:
    """Minimal psycopg connect mock that satisfies register_plan's cursor calls."""
    cur = MagicMock()
    cur.fetchone.return_value = None
    cur.__enter__ = MagicMock(return_value=cur)
    cur.__exit__ = MagicMock(return_value=False)
    conn = MagicMock()
    conn.__enter__ = MagicMock(return_value=conn)
    conn.__exit__ = MagicMock(return_value=False)
    conn.cursor.return_value = cur
    return conn


def _make_committed_plan(tmp_path: Path, *, text: str, name: str) -> Path:
    """Write the plan, fake git log returning a SHA and no dirty status."""
    p = tmp_path / name
    p.write_text(text, encoding="utf-8")
    return p


def _register_with_mocked_db(
    plan_path: Path,
    *,
    slug_override: str | None = None,
    allow_dirty: bool = True,
) -> tuple[str, list[tuple[object, ...]]]:
    """Run register_plan with DB and git state mocked out.

    Returns (effective_slug, list_of_execute_call_args).
    """
    import lab.core.experiment as exp_module

    conn_mock = _make_db_mock()

    with (
        patch.object(exp_module, "_git_state", return_value=("abc123def456", False)),
        patch.object(exp_module, "_fill_sha_placeholder", return_value=None),
        patch("psycopg.connect", return_value=conn_mock),
        # suppress MLflow mirror
        patch.dict("sys.modules", {"lab.observability.mlflow_mirror": MagicMock()}),
    ):
        v = register_plan(plan_path, allow_dirty=allow_dirty, slug_override=slug_override)

    return v.slug, conn_mock.cursor.return_value.execute.call_args_list


def test_slug_override_writes_correct_slug_to_db(tmp_path: Path) -> None:
    """--slug overrides the doc-derived key in the DB INSERT."""
    p = _make_committed_plan(tmp_path, text=GOOD_PLAN, name="EXP-016c-x.md")

    effective_slug, calls = _register_with_mocked_db(p, slug_override="CONSTRAINT-GATE-001-C")

    assert effective_slug == "CONSTRAINT-GATE-001-C"
    # The INSERT call's first positional arg tuple must contain the override slug.
    insert_args = calls[0][0][1]  # positional args passed to cursor.execute(sql, params)
    assert insert_args[0] == "CONSTRAINT-GATE-001-C", (
        f"DB INSERT keyed under {insert_args[0]!r}, expected 'CONSTRAINT-GATE-001-C'"
    )


def test_no_slug_override_uses_doc_derived_slug(tmp_path: Path) -> None:
    """Without --slug the doc-derived slug (EXP-042) is still used."""
    p = _make_committed_plan(tmp_path, text=GOOD_PLAN, name="EXP-042-x.md")

    effective_slug, calls = _register_with_mocked_db(p, slug_override=None)

    assert effective_slug == "EXP-042"
    insert_args = calls[0][0][1]
    assert insert_args[0] == "EXP-042"


def test_slug_override_invalid_pattern_raises(tmp_path: Path) -> None:
    """A slug that doesn't match SLUG_RE raises ValueError before touching the DB."""
    p = _make_committed_plan(tmp_path, text=GOOD_PLAN, name="EXP-042-x.md")

    with pytest.raises(ValueError, match="does not match required pattern"):
        register_plan(p, allow_dirty=True, slug_override="invalid slug!")


def test_slug_override_reflected_in_return_value(tmp_path: Path) -> None:
    """PlanValidation.slug == slug_override so CLI output shows the right slug."""
    p = _make_committed_plan(tmp_path, text=GOOD_PLAN, name="EXP-016b-x.md")

    effective_slug, _ = _register_with_mocked_db(p, slug_override="CONSTRAINT-GATE-001-N16")

    assert effective_slug == "CONSTRAINT-GATE-001-N16"


# ---------------------------------------------------------------------------
# Pre-registration numeric checks (audit reliability-rec-1 / P1-13).
# ---------------------------------------------------------------------------

# A new-era (created >= 2026-07-15) plan that PASSES all three numeric checks.
NEW_GOOD_PLAN = """---
doc_id: exp-200
title: 'EXP-200: numeric-check exemplar'
kind: exp
created: '2026-07-15'
tags: [lab, exp]
---
# EXP-200: numeric-check exemplar

## Hypothesis
H1: the body wins. H2: the anchor holds.

## Method
Greedy decoding, N=8 seeds per cell, on the held-out suite.

## Success / failure criteria (defined before running)
baz

## Kill criteria
qux
"""


def _new_plan(**overrides: str) -> str:
    """Build a created>=effective-date plan, overriding named sections."""
    sections = {
        "frontmatter": "created: '2026-07-15'\ntags: [lab, exp]",
        "hypothesis": "H1: the body wins.",
        "method": "Greedy decoding, N=8 seeds per cell, on the held-out suite.",
    }
    sections.update(overrides)
    return (
        "---\n"
        "doc_id: exp-200\n"
        "kind: exp\n"
        f"{sections['frontmatter']}\n"
        "---\n"
        "# EXP-200: exemplar\n\n"
        f"## Hypothesis\n{sections['hypothesis']}\n\n"
        f"## Method\n{sections['method']}\n\n"
        "## Success / failure criteria (defined before running)\nbaz\n\n"
        "## Kill criteria\nqux\n"
    )


def test_numeric_new_doc_passing(tmp_path: Path) -> None:
    """A new-era plan declaring N=8 + held-out passes all numeric checks."""
    p = tmp_path / "EXP-200-x.md"
    p.write_text(NEW_GOOD_PLAN, encoding="utf-8")
    v = validate_plan(p)
    assert v.numeric_checks_enforced
    assert v.numeric_issues == []
    assert v.seed_issue is None
    assert v.contamination_issue is None
    assert v.fdr_issue is None


def test_numeric_new_doc_fails_seed_check(tmp_path: Path) -> None:
    """N below 8 with no written justification fails the seed check."""
    p = tmp_path / "EXP-201-x.md"
    p.write_text(_new_plan(method="Single-seed pass, seeds: [1]."), encoding="utf-8")
    v = validate_plan(p)
    assert v.seed_issue is not None
    assert "N=1" in v.seed_issue
    assert not v.ok


def test_numeric_seed_check_rescued_by_justification(tmp_path: Path) -> None:
    """A written single-seed justification rescues an N<8 declaration."""
    p = tmp_path / "EXP-201b-x.md"
    p.write_text(
        _new_plan(method="seeds: [1] — written justification: reproducible retrieval."),
        encoding="utf-8",
    )
    v = validate_plan(p)
    assert v.seed_issue is None


def test_numeric_seed_check_no_declaration_fails(tmp_path: Path) -> None:
    """No seed-count declaration at all fails the seed check."""
    p = tmp_path / "EXP-201c-x.md"
    p.write_text(_new_plan(method="We run the sweep at greedy decoding."), encoding="utf-8")
    v = validate_plan(p)
    assert v.seed_issue is not None
    assert "no seed-count declaration" in v.seed_issue


def test_numeric_new_doc_fails_contamination_check(tmp_path: Path) -> None:
    """FT-mix-adjacent doc with no contamination criterion fails."""
    p = tmp_path / "EXP-202-x.md"
    p.write_text(
        _new_plan(
            method="QLoRA fine-tune on the training mix, N=8 seeds, then eval on the same suite."
        ),
        encoding="utf-8",
    )
    v = validate_plan(p)
    assert v.contamination_issue is not None
    assert not v.ok


def test_numeric_contamination_satisfied_by_probe_mention(tmp_path: Path) -> None:
    """A contamination/held-out mention satisfies the FT-adjacent requirement."""
    p = tmp_path / "EXP-202b-x.md"
    p.write_text(
        _new_plan(
            method=(
                "QLoRA fine-tune, N=8 seeds. Contamination: paired perturbed-twin "
                "probe (PaCoST) at n=100, graded on a held-out suite."
            )
        ),
        encoding="utf-8",
    )
    v = validate_plan(p)
    assert v.contamination_issue is None


def test_numeric_contamination_na_when_not_ft(tmp_path: Path) -> None:
    """A non-FT doc never triggers the contamination check."""
    p = tmp_path / "EXP-202c-x.md"
    p.write_text(NEW_GOOD_PLAN, encoding="utf-8")
    v = validate_plan(p)
    assert v.contamination_issue is None


def test_numeric_new_doc_fails_fdr_check(tmp_path: Path) -> None:
    """>10 hypotheses with no multiplicity control fails the FDR check."""
    many = " ".join(f"H{i}: claim {i}." for i in range(1, 13))
    p = tmp_path / "EXP-203-x.md"
    p.write_text(_new_plan(hypothesis=many), encoding="utf-8")
    v = validate_plan(p)
    assert v.fdr_issue is not None
    assert "12 hypotheses" in v.fdr_issue
    assert not v.ok


def test_numeric_fdr_satisfied_by_bh_mention(tmp_path: Path) -> None:
    """A Benjamini-Hochberg mention satisfies the >10-hypotheses requirement."""
    many = " ".join(f"H{i}: claim {i}." for i in range(1, 13))
    p = tmp_path / "EXP-203b-x.md"
    p.write_text(
        _new_plan(
            hypothesis=many,
            method="N=8 seeds; p-values corrected via Benjamini-Hochberg FDR at q=0.05.",
        ),
        encoding="utf-8",
    )
    v = validate_plan(p)
    assert v.fdr_issue is None


def test_numeric_fdr_na_at_ten_or_fewer(tmp_path: Path) -> None:
    """<=10 hypotheses never triggers the FDR check."""
    ten = " ".join(f"H{i}: claim {i}." for i in range(1, 11))
    p = tmp_path / "EXP-203c-x.md"
    p.write_text(_new_plan(hypothesis=ten), encoding="utf-8")
    v = validate_plan(p)
    assert v.fdr_issue is None


def test_numeric_legacy_doc_grandfathered(tmp_path: Path) -> None:
    """A pre-effective-date doc is grandfathered — none of the checks run."""
    legacy = _new_plan(
        frontmatter="created: '2026-07-14'\ntags: [lab, exp]",
        method="Single seed, seeds: [1], QLoRA fine-tune on the training mix.",
        hypothesis=" ".join(f"H{i}: claim {i}." for i in range(1, 13)),
    )
    p = tmp_path / "EXP-100-x.md"
    p.write_text(legacy, encoding="utf-8")
    v = validate_plan(p)
    assert not v.numeric_checks_enforced
    assert v.numeric_issues == []
    assert v.ok is (not v.missing_sections and v.git_sha is not None and not v.git_dirty)


def test_numeric_no_frontmatter_grandfathered(tmp_path: Path) -> None:
    """The legacy GOOD_PLAN (no frontmatter/created) is grandfathered."""
    p = tmp_path / "EXP-042-x.md"
    p.write_text(GOOD_PLAN, encoding="utf-8")
    v = validate_plan(p)
    assert not v.numeric_checks_enforced
    assert v.numeric_issues == []


def test_numeric_bare_exempt_marker_no_longer_disables(tmp_path: Path) -> None:
    """TS-11: a BARE exemption marker does NOT disable the checks and is itself
    a hard issue."""
    body = _new_plan(method="seeds: [1] only.\n\n# PRE_REG_NUMERIC_EXEMPT\n")
    p = tmp_path / "EXP-204-x.md"
    p.write_text(body, encoding="utf-8")
    v = validate_plan(p)
    # The malformed exemption is reported, and the seed check still runs.
    assert v.exemption_issue is not None
    assert "malformed" in v.exemption_issue
    assert v.numeric_checks_enforced
    assert v.seed_issue is not None
    assert not v.ok


def test_numeric_valid_exemption_disables_but_flags_noncertifiable(tmp_path: Path) -> None:
    """A reasoned, unexpired exemption disables the checks but stamps the plan
    non-certifiable."""
    body = _new_plan(
        method=(
            "seeds: [1] only.\n\n"
            '# PRE_REG_NUMERIC_EXEMPT reason="one-shot analyzer smoke" expires=2999-01-01\n'
        )
    )
    p = tmp_path / "EXP-204b-x.md"
    p.write_text(body, encoding="utf-8")
    v = validate_plan(p)
    assert not v.numeric_checks_enforced
    assert v.exemption_issue is None
    assert v.exempt_noncertifiable is True
    assert v.numeric_issues == []


def test_numeric_expired_exemption_is_hard_issue(tmp_path: Path) -> None:
    """An expired exemption is refused; the checks stay enforced."""
    body = _new_plan(
        method=(
            'seeds: [1] only.\n\n# PRE_REG_NUMERIC_EXEMPT reason="temporary" expires=2000-01-01\n'
        )
    )
    p = tmp_path / "EXP-204c-x.md"
    p.write_text(body, encoding="utf-8")
    v = validate_plan(p)
    assert v.exemption_issue is not None
    assert "expired" in v.exemption_issue
    assert v.numeric_checks_enforced
    assert not v.ok


def test_numeric_fdr_significance_claim_multi_hypothesis(tmp_path: Path) -> None:
    """TS-11: a significance claim across >1 hypothesis requires a multiplicity
    control even with <=10 H-labels."""
    p = tmp_path / "EXP-207-x.md"
    p.write_text(
        _new_plan(
            hypothesis="H1: body wins. H2: anchor holds.",
            method="N=8 seeds; we reject the null when p < 0.05 for each arm.",
        ),
        encoding="utf-8",
    )
    v = validate_plan(p)
    assert v.fdr_issue is not None
    assert "significance claim" in v.fdr_issue
    assert not v.ok


def test_numeric_fdr_significance_single_hypothesis_ok(tmp_path: Path) -> None:
    """A significance claim with a single hypothesis is not a multiplicity
    situation and passes."""
    p = tmp_path / "EXP-207b-x.md"
    p.write_text(
        _new_plan(
            hypothesis="H1: body wins.",
            method="N=8 seeds; we reject the null when p < 0.05.",
        ),
        encoding="utf-8",
    )
    v = validate_plan(p)
    assert v.fdr_issue is None


def test_numeric_seed_range_and_count_forms(tmp_path: Path) -> None:
    """`seeds: [1..16]` and `16 seeds` both parse as N>=8."""
    for method in ("Run with seeds: [1..16].", "We use 16 seeds per cell."):
        p = tmp_path / "EXP-205-x.md"
        p.write_text(_new_plan(method=method), encoding="utf-8")
        v = validate_plan(p)
        assert v.seed_issue is None, method


def test_register_blocks_new_doc_failing_numeric(tmp_path: Path) -> None:
    """register_plan raises when a new-era doc fails a numeric check."""
    p = _make_committed_plan(
        tmp_path, text=_new_plan(method="seeds: [1] only."), name="EXP-206-x.md"
    )
    import lab.core.experiment as exp_module

    with (
        patch.object(exp_module, "_git_state", return_value=("abc123def456", False)),
        patch.object(exp_module, "_fill_sha_placeholder", return_value=None),
        pytest.raises(ValueError, match="numeric checks"),
    ):
        register_plan(p, allow_dirty=True)
