"""Unit tests for `lab.bodies.drafter` (EXP-025).

Pure unit tests: every external surface (psycopg, subprocess, httpx, fs)
is monkeypatched. No GPU, no live LLM, no live DB.
"""

from __future__ import annotations

from datetime import date
from pathlib import Path
from typing import Any

import pytest

from lab.bodies.drafter.drafter import _SYSTEM, _final_draft, draft
from lab.bodies.drafter.tools import (
    _analysis_summary_on_disk,
    _duckdb_home_override,
    _validate_slug,
    analyze_report,
    build_tools,
    finding_template,
    read_pre_reg,
)
from lab.platform.agent_runtime import AgentResult


def test_slug_validator_accepts_canonical_shapes() -> None:
    assert _validate_slug("FT-EVAL-BFCL-001-N8") == (True, "")
    assert _validate_slug("COMP_SCOUT_SYNTH_001") == (True, "")


def test_slug_validator_refuses_shell_metas() -> None:
    for bad in ("FT;rm -rf /", "FT$(echo)", "FT BFCL", "", "lowercase"):
        ok, _ = _validate_slug(bad)
        assert ok is False, bad


# ---------------------------------------------------------------------------
# tool registry / authority
# ---------------------------------------------------------------------------


def test_build_tools_six_read_only_one_external_read() -> None:
    tools = build_tools()
    assert sorted(t.name for t in tools) == sorted(
        [
            "read_pre_reg",
            "analyze_report",
            "experiment_db",
            "mlflow_experiment",
            "recent_evidence",
            "finding_template",
        ]
    )
    by = {t.name: t.side_effect for t in tools}
    assert by["mlflow_experiment"] == "external_read"
    for n in (
        "read_pre_reg",
        "analyze_report",
        "experiment_db",
        "recent_evidence",
        "finding_template",
    ):
        assert by[n] == "read"


def test_no_write_or_irreversible_tool() -> None:
    """H1 holds by construction."""
    for t in build_tools():
        assert t.side_effect not in ("write_local", "irreversible")


# ---------------------------------------------------------------------------
# read_pre_reg (fs fallbacks; DB resolution mocked out separately if needed)
# ---------------------------------------------------------------------------


def test_read_pre_reg_finds_by_filename_substring(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    exp = tmp_path / "docs" / "exp"
    exp.mkdir(parents=True)
    (exp / "EXP-042-MYSLUG-test.md").write_text(
        "---\ntitle: 'EXP-042: T'\n---\n# body\n", encoding="utf-8"
    )
    monkeypatch.setattr("lab.bodies.drafter.tools._CODE_ROOT", tmp_path)
    # DB lookup will fail (no DB); we exercise the filename fallback.

    # Block out psycopg so the DB-resolution path skips.
    def _no_db(*a: Any, **kw: Any) -> None:
        raise RuntimeError("no db in unit test")

    monkeypatch.setattr("lab.bodies.drafter.tools.psycopg.connect", _no_db)
    r = read_pre_reg(slug="MYSLUG")
    assert r["ok"] is True
    assert "EXP-042" in r["path"]
    assert "EXP-042" in r["title"]


def test_read_pre_reg_rejects_invalid_slug(tmp_path: Path) -> None:
    r = read_pre_reg(slug="bad slug")
    assert r["ok"] is False


# ---------------------------------------------------------------------------
# analyze_report (in-process make_report; on-disk SUMMARY.md fallback)
# ---------------------------------------------------------------------------


_RICH_REPORT = "# Sweep report: `TEST-SLUG`\n\n" + ("| model | pass@1 |\n" * 40)


def test_analyze_report_returns_markdown(monkeypatch: pytest.MonkeyPatch) -> None:
    """In-process make_report path — no subprocess / uv shell-out (fix a)."""
    monkeypatch.setattr(
        "lab.analyze.report.make_report",
        lambda slug: _RICH_REPORT,
    )
    r = analyze_report(slug="TEST-SLUG")
    assert r["ok"] is True
    assert r["source"] == "make_report"
    assert "Sweep report" in r["markdown"]


def test_analyze_report_refuses_bad_slug() -> None:
    """make_report must NEVER run if slug is malformed."""
    r = analyze_report(slug="; rm -rf /")
    assert r["ok"] is False


def test_analyze_report_falls_back_to_summary_md_when_db_empty(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """When make_report is header-only (no DB runs under the slug) the tool
    reads analysis/<slug>/SUMMARY.md instead (fix a fallback)."""
    summary_dir = tmp_path / "analysis" / "EXP-009"
    summary_dir.mkdir(parents=True)
    (summary_dir / "SUMMARY.md").write_text(
        "# EXP-009 / HARD-BENCH-003 — summary\n\n| model | pass@1 |\n", encoding="utf-8"
    )
    monkeypatch.setattr("lab.bodies.drafter.tools._CODE_ROOT", tmp_path)
    monkeypatch.setattr(
        "lab.analyze.report.make_report", lambda slug: "# Sweep report: `EXP-009`\n"
    )
    r = analyze_report(slug="EXP-009")
    assert r["ok"] is True
    assert r["source"] == "analysis_summary_md"
    assert "HARD-BENCH-003" in r["markdown"]


def test_analyze_report_records_make_report_failure(monkeypatch: pytest.MonkeyPatch) -> None:
    def _boom(slug: str) -> str:
        raise RuntimeError("no such experiment")

    monkeypatch.setattr("lab.analyze.report.make_report", _boom)
    r = analyze_report(slug="TEST")
    assert r["ok"] is False
    assert "no such" in (r["error"] or "")


def test_analyze_report_falls_back_to_constraint_layout(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """The CONSTRAINT-GATE sweeps store their curated summary at
    ``analysis/constraint/<slug>/summary.md`` (lowercase, nested dir). ANY
    make_report failure must fall back to that layout — the dominant
    analyze_report sink in the EXP-025 record run (fix 2a)."""
    cdir = tmp_path / "analysis" / "constraint" / "CONSTRAINT-GATE-001-N16"
    cdir.mkdir(parents=True)
    (cdir / "summary.md").write_text(
        "# CONSTRAINT-GATE-001 N=16 — summary\n\n| model | pass@1 |\n", encoding="utf-8"
    )
    monkeypatch.setattr("lab.bodies.drafter.tools._CODE_ROOT", tmp_path)

    def _boom(slug: str) -> str:
        raise RuntimeError('IO Error: Failed to create directory "/home/agent/.duckdb"')

    monkeypatch.setattr("lab.analyze.report.make_report", _boom)
    r = analyze_report(slug="CONSTRAINT-GATE-001-N16")
    assert r["ok"] is True
    assert r["source"] == "analysis_summary_md"
    assert "N=16" in r["markdown"]


def test_analysis_summary_on_disk_searches_both_layouts(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr("lab.bodies.drafter.tools._CODE_ROOT", tmp_path)
    # Legacy layout, uppercase filename.
    d1 = tmp_path / "analysis" / "EXP-009"
    d1.mkdir(parents=True)
    (d1 / "SUMMARY.md").write_text("legacy", encoding="utf-8")
    # Constraint layout, lowercase filename.
    d2 = tmp_path / "analysis" / "constraint" / "CONSTRAINT-GATE-001-C"
    d2.mkdir(parents=True)
    (d2 / "summary.md").write_text("constraint", encoding="utf-8")
    assert _analysis_summary_on_disk("EXP-009") == "legacy"
    assert _analysis_summary_on_disk("CONSTRAINT-GATE-001-C") == "constraint"
    assert _analysis_summary_on_disk("NO-SUCH-SLUG") is None


def test_duckdb_home_override_none_when_home_writable(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """On host (writable HOME) the override is None and HOME is left alone."""
    monkeypatch.setenv("HOME", str(tmp_path))
    assert _duckdb_home_override() is None


def test_duckdb_home_override_redirects_when_home_unwritable(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """In-container, HOME=/home/agent cannot host ``.duckdb`` ('Operation not
    supported'); the override picks a writable dir so INSTALL/LOAD succeeds
    (fix 2a root cause)."""
    # A path *under a file* — mkdir raises OSError (NotADirectoryError).
    a_file = tmp_path / "afile"
    a_file.write_text("x", encoding="utf-8")
    monkeypatch.setenv("HOME", str(a_file / "agent"))
    writable = tmp_path / "cache"
    writable.mkdir()
    monkeypatch.setenv("XDG_CACHE_HOME", str(writable))
    override = _duckdb_home_override()
    assert override is not None
    assert (Path(override) / ".duckdb").is_dir()


# ---------------------------------------------------------------------------
# finding_template
# ---------------------------------------------------------------------------


def test_finding_template_returns_skeleton_and_v2() -> None:
    r = finding_template()
    assert r["ok"] is True
    assert "F-NNN" in r["v2_frontmatter"] or "F-NNN" in r["skeleton"]
    assert "trust_level" in r["v2_frontmatter"]


def test_finding_template_provides_today_date() -> None:
    """The model has no other source for today's date, so the tool supplies it
    (fix 1). The date flows from the environment (date.today), is ISO-8601, and
    is baked into the frontmatter template — no ``<today>`` placeholder left."""
    r = finding_template()
    today = date.today().isoformat()
    assert r["today"] == today
    assert "<today>" not in r["v2_frontmatter"]
    assert f"created: '{today}'" in r["v2_frontmatter"]
    assert f"last_verified: '{today}'" in r["v2_frontmatter"]
    assert f"Date: {today}" in r["v2_frontmatter"]


def test_system_prompt_carries_grounding_and_frontmatter_rules() -> None:
    """The three EXP-025 prompt hardenings must be present (fixes 1, 2b, 3)."""
    low = _SYSTEM.lower()
    # Fix 1: use the tool-provided date, never invent one.
    assert "today" in low
    assert "never invent" in low
    # Fix 2b: no hypothesis verdict when a tool failed.
    assert "no fabrication" in low
    assert "must not" in low
    assert "confirmed" in low
    # Fix 3: the frontmatter block must be closed before the title.
    assert "closing `---`" in low
    assert "before the `# f-nnn` title" in low


# ---------------------------------------------------------------------------
# draft() end-to-end (run_agent mocked)
# ---------------------------------------------------------------------------


class _FakeSettings:
    litellm_key = "k"


def test_draft_returns_finding_markdown(monkeypatch: pytest.MonkeyPatch) -> None:
    captured: dict[str, Any] = {}
    draft_md = "---\ndoc_id: f-024-test\n---\n# F-024: test\nbody"
    fake = AgentResult(
        messages=[
            {"role": "system", "content": "s"},
            {"role": "user", "content": "u"},
            {"role": "assistant", "content": draft_md},
        ],
        tool_calls=6,
        tool_results=[{"name": "read_pre_reg", "args": {"slug": "TEST"}, "result": {"ok": True}}],
        stop_reason="stop",
    )

    def _fake_run_agent(**kwargs: Any) -> AgentResult:
        captured.update(kwargs)
        return fake

    monkeypatch.setattr("lab.bodies.drafter.drafter.get_settings", _FakeSettings)
    monkeypatch.setattr("lab.bodies.drafter.drafter.run_agent", _fake_run_agent)

    out = draft(slug="TEST")
    assert out["slug"] == "TEST"
    # The body deterministically reassembles frontmatter (H4 hardening):
    # model fields carried (doc_id), forced fields added, content kept.
    assert out["draft"].startswith("---\ndoc_id: f-024-test\n")
    assert "kind: finding" in out["draft"]
    assert "status: draft" in out["draft"]
    assert out["draft"].endswith("# F-024: test\nbody\n")
    assert out["tool_calls"] == 6
    assert captured["actor"] == "drafter"
    # fix (f): gemma4-12b must run at num_ctx=8192 (4096 truncates the draft
    # to an empty/1-2-section stub). draft() defaults to 8192 unless overridden.
    assert captured["num_ctx"] == 8192
    # H1 contract: no write/irreversible tools
    for t in captured["tools"]:
        assert t.side_effect in ("read", "external_read")


def test_draft_num_ctx_override_is_respected(monkeypatch: pytest.MonkeyPatch) -> None:
    captured: dict[str, Any] = {}
    fake = AgentResult(messages=[], tool_calls=0, tool_results=[], stop_reason="stop")

    def _fake_run_agent(**kwargs: Any) -> AgentResult:
        captured.update(kwargs)
        return fake

    monkeypatch.setattr("lab.bodies.drafter.drafter.get_settings", _FakeSettings)
    monkeypatch.setattr("lab.bodies.drafter.drafter.run_agent", _fake_run_agent)
    draft(slug="TEST", num_ctx=16384)
    assert captured["num_ctx"] == 16384


def test_final_draft_picks_last_terminal_assistant() -> None:
    msgs = [
        {"role": "assistant", "content": "thinking", "tool_calls": [{"id": "x"}]},
        {"role": "tool", "tool_call_id": "x", "content": "{}"},
        {"role": "assistant", "content": "\n---\nFinal\n---\n"},
    ]
    assert _final_draft(msgs) == "---\nFinal\n---"


class TestAssembleFrontmatter:
    """Deterministic frontmatter assembly (EXP-025 H4 hardening)."""

    def test_valid_model_frontmatter_fields_carried_and_forced(self) -> None:
        from lab.bodies.drafter.drafter import _assemble_frontmatter

        draft = (
            "---\n"
            "doc_id: f-014-cloud-anchor\n"
            "title: 'F-014: cloud anchors'\n"
            "kind: finding\n"
            "created: 2025-05-22\n"
            "tags: [lab, finding]\n"
            "---\n\n# F-014: cloud anchors\n\nBody text.\n"
        )
        out = _assemble_frontmatter(draft, slug="EXP-011")
        assert out.startswith("---\n")
        fm_block = out.split("---")[1]
        assert "doc_id: f-014-cloud-anchor" in fm_block
        assert "kind: finding" in fm_block
        assert "status: draft" in fm_block
        assert "2025-05-22" not in out.split("# F-014")[0]  # hallucinated date replaced
        assert "\n---\n\n# F-014: cloud anchors" in out
        assert out.endswith("Body text.\n")

    def test_missing_frontmatter_gets_slug_fallback(self) -> None:
        from lab.bodies.drafter.drafter import _assemble_frontmatter

        out = _assemble_frontmatter(
            "# My Finding Title\n\nContent.\n", slug="CONSTRAINT-GATE-001-N16"
        )
        assert out.startswith("---\ndoc_id: f-nnn-constraint-gate-001-n16\n")
        assert "title: 'My Finding Title'" in out
        assert "kind: finding" in out
        assert "status: draft" in out
        assert "\n---\n\n# My Finding Title" in out

    def test_unclosed_frontmatter_treated_as_body_and_rebuilt(self) -> None:
        from lab.bodies.drafter.drafter import _assemble_frontmatter

        draft = "---\ndoc_id: f-020-x\ntitle: t\n\n# F-020: constraint\n\nBody.\n"
        out = _assemble_frontmatter(draft, slug="CONSTRAINT-GATE-001-N16")
        # unclosed block -> no match -> deterministic rebuild, single valid block
        assert out.count("\n---\n") >= 1
        import re as _re

        assert _re.match(r"\A---\n(.+?\n)---\n\n", out, _re.DOTALL)

    def test_fenced_draft_unwrapped_before_assembly(self) -> None:
        from lab.bodies.drafter.drafter import _assemble_frontmatter

        draft = "```markdown\n---\ndoc_id: f-021-zero\ntitle: 'F-021: zero'\n---\n\n# F-021: zero\n\nB.\n```"
        out = _assemble_frontmatter(draft, slug="X")
        assert out.startswith("---\ndoc_id: f-021-zero\n")
        assert "```" not in out


def test_assemble_frontmatter_normalizes_body_date_line() -> None:
    from lab.bodies.drafter.drafter import _assemble_frontmatter

    draft = "# F-020: x\n\nDate: 2025-05-22\nSource: CONSTRAINT-GATE-001-N16\n\nBody.\n"
    out = _assemble_frontmatter(draft, slug="CONSTRAINT-GATE-001-N16")
    assert "Date: 2025-05-22" not in out
    assert f"Date: {date.today().isoformat()}" in out


def test_finding_template_carries_house_rules() -> None:
    r = finding_template()
    assert r["ok"] is True
    assert "ADR-008" in r["house_rules"]["trust_lifecycle"]
    assert "ADR-004" in r["house_rules"]["reliability_discipline"]
