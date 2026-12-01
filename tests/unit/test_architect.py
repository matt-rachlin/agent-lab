"""Unit tests for `lab.bodies.architect` (EXP-028)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from lab.bodies.architect.architect import _final_draft, spec
from lab.bodies.architect.tools import (
    _validate_id,
    build_tools,
    list_existing_bodies,
    list_recent_exps,
    pre_reg_template,
    read_adr,
    read_exp,
)
from lab.platform.agent_runtime import AgentResult


def test_validate_id_accepts_canonical_shapes() -> None:
    for s in ("EXP-018", "ADR-014-composition", "exp-018-comp-scout-synth-research"):
        ok, _ = _validate_id(s)
        assert ok, s


def test_validate_id_refuses_metas() -> None:
    for bad in ("", " ", "foo/bar", "foo;rm -rf /", "foo$(echo)"):
        ok, _ = _validate_id(bad)
        assert not ok, bad


def test_build_tools_six_read_only() -> None:
    tools = build_tools()
    assert sorted(t.name for t in tools) == sorted(
        [
            "read_adr",
            "list_recent_exps",
            "read_exp",
            "list_existing_bodies",
            "lab_db_schema",
            "pre_reg_template",
        ]
    )
    for t in tools:
        assert t.side_effect == "read"


def test_no_write_or_irreversible_tool() -> None:
    for t in build_tools():
        assert t.side_effect not in ("write_local", "irreversible")


# ---------------------------------------------------------------------------
# list_recent_exps / list_existing_bodies / read_adr / read_exp — tmp tree
# ---------------------------------------------------------------------------


def _seed_tree(root: Path) -> None:
    (root / "docs" / "exp").mkdir(parents=True)
    (root / "docs" / "exp" / "EXP-042-foo.md").write_text(
        "---\ntitle: 'EXP-042: Foo'\nstatus: planned\n---\n",
        encoding="utf-8",
    )
    (root / "docs" / "exp" / "EXP-043-bar.md").write_text(
        "---\ntitle: 'EXP-043: Bar'\nstatus: planned\n---\n",
        encoding="utf-8",
    )
    (root / "docs" / "adr").mkdir(parents=True)
    (root / "docs" / "adr" / "ADR-099-test.md").write_text(
        "---\ntitle: 'ADR-099: Test'\n---\n# Body\n", encoding="utf-8"
    )
    bodies_dir = root / "packages" / "lab-bodies" / "src" / "lab" / "bodies"
    for name in ("scout", "synthesizer"):
        (bodies_dir / name).mkdir(parents=True)
        (bodies_dir / name / "__init__.py").write_text(
            f'"""lab.bodies.{name} — summary line for {name}.\n\nMore details."""\n',
            encoding="utf-8",
        )


def test_list_recent_exps_returns_titles(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    _seed_tree(tmp_path)
    monkeypatch.setattr("lab.bodies.architect.tools._CODE_ROOT", tmp_path)
    r = list_recent_exps(n=5)
    assert r["ok"] is True
    slugs = {e["slug"] for e in r["experiments"]}
    assert {"EXP-042-foo", "EXP-043-bar"}.issubset(slugs)


def test_list_existing_bodies_includes_summary(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _seed_tree(tmp_path)
    monkeypatch.setattr("lab.bodies.architect.tools._CODE_ROOT", tmp_path)
    r = list_existing_bodies()
    assert r["ok"] is True
    names = {b["name"] for b in r["bodies"]}
    assert {"scout", "synthesizer"}.issubset(names)
    for b in r["bodies"]:
        if b["name"] == "scout":
            assert "summary line" in b["summary"]


def test_read_adr_matches_substring(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    _seed_tree(tmp_path)
    monkeypatch.setattr("lab.bodies.architect.tools._CODE_ROOT", tmp_path)
    r = read_adr(slug="ADR-099")
    assert r["ok"] is True
    assert "ADR-099" in r["title"]


def test_read_exp_matches_substring(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    _seed_tree(tmp_path)
    monkeypatch.setattr("lab.bodies.architect.tools._CODE_ROOT", tmp_path)
    r = read_exp(slug_or_doc_id="EXP-042")
    assert r["ok"] is True
    assert "EXP-042" in r["title"]


def test_read_exp_rejects_invalid_id() -> None:
    r = read_exp(slug_or_doc_id="; rm /")
    assert r["ok"] is False


# ---------------------------------------------------------------------------
# pre_reg_template
# ---------------------------------------------------------------------------


def test_pre_reg_template_has_required_sections() -> None:
    r = pre_reg_template()
    assert r["ok"] is True
    for section in ("## Background", "## Hypothesis", "## Method", "## Success / failure criteria"):
        assert section in r["template"]


# ---------------------------------------------------------------------------
# spec() end-to-end (run_agent mocked)
# ---------------------------------------------------------------------------


class _FakeSettings:
    litellm_key = "k"


def test_spec_returns_draft_and_tool_results(monkeypatch: pytest.MonkeyPatch) -> None:
    captured: dict[str, Any] = {}
    draft_md = "---\ndoc_id: exp-099-test\n---\n# EXP-099: T\n## Background\n..."
    fake = AgentResult(
        messages=[
            {"role": "system", "content": "s"},
            {"role": "user", "content": "u"},
            {"role": "assistant", "content": draft_md},
        ],
        tool_calls=4,
        tool_results=[{"name": "list_recent_exps", "args": {"n": 5}, "result": {"ok": True}}],
        stop_reason="stop",
    )

    def _fake_run_agent(**kwargs: Any) -> AgentResult:
        captured.update(kwargs)
        return fake

    monkeypatch.setattr("lab.bodies.architect.architect.get_settings", _FakeSettings)
    monkeypatch.setattr("lab.bodies.architect.architect.run_agent", _fake_run_agent)

    out = spec(goal="Test goal")
    assert out["goal"] == "Test goal"
    assert out["draft"] == draft_md
    assert out["tool_calls"] == 4
    assert captured["actor"] == "architect"
    # H1: no write/irreversible tools
    for t in captured["tools"]:
        assert t.side_effect in ("read", "external_read")


def test_spec_retries_once_on_empty_draft(monkeypatch: pytest.MonkeyPatch) -> None:
    """EXP-065e/2026-07-05: the model occasionally ends stop_reason="stop"
    with no non-empty assistant message anywhere in the conversation (not
    an extraction bug — _final_draft's fallback already covers that). One
    bounded retry recovers the draft when the second attempt succeeds."""
    empty_first = AgentResult(
        messages=[{"role": "assistant", "content": ""}],
        tool_calls=4,
        tool_results=[],
        stop_reason="stop",
    )
    draft_md = "---\ndoc_id: exp-099-test\n---\n# EXP-099: T\n## Background\n..."
    full_second = AgentResult(
        messages=[{"role": "assistant", "content": draft_md}],
        tool_calls=5,
        tool_results=[{"name": "list_recent_exps", "args": {"n": 5}, "result": {"ok": True}}],
        stop_reason="stop",
    )
    calls = {"n": 0}

    def _fake_run_agent(**kwargs: Any) -> AgentResult:
        calls["n"] += 1
        return empty_first if calls["n"] == 1 else full_second

    monkeypatch.setattr("lab.bodies.architect.architect.get_settings", _FakeSettings)
    monkeypatch.setattr("lab.bodies.architect.architect.run_agent", _fake_run_agent)

    out = spec(goal="Test goal")
    assert calls["n"] == 2
    assert out["draft"] == draft_md
    assert out["tool_calls"] == 5


def test_spec_does_not_retry_when_first_draft_is_non_empty(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls = {"n": 0}
    draft_md = "# EXP-099: T\n## Background\n..."
    fake = AgentResult(
        messages=[{"role": "assistant", "content": draft_md}],
        tool_calls=5,
        tool_results=[],
        stop_reason="stop",
    )

    def _fake_run_agent(**kwargs: Any) -> AgentResult:
        calls["n"] += 1
        return fake

    monkeypatch.setattr("lab.bodies.architect.architect.get_settings", _FakeSettings)
    monkeypatch.setattr("lab.bodies.architect.architect.run_agent", _fake_run_agent)

    spec(goal="Test goal")
    assert calls["n"] == 1


def test_spec_returns_empty_draft_when_both_attempts_empty(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls = {"n": 0}
    empty = AgentResult(
        messages=[{"role": "assistant", "content": ""}],
        tool_calls=4,
        tool_results=[],
        stop_reason="stop",
    )

    def _fake_run_agent(**kwargs: Any) -> AgentResult:
        calls["n"] += 1
        return empty

    monkeypatch.setattr("lab.bodies.architect.architect.get_settings", _FakeSettings)
    monkeypatch.setattr("lab.bodies.architect.architect.run_agent", _fake_run_agent)

    out = spec(goal="Test goal")
    assert calls["n"] == 2
    assert out["draft"] == ""


def test_final_draft_picks_last_terminal_assistant() -> None:
    msgs = [
        {"role": "assistant", "content": "thinking", "tool_calls": [{"id": "x"}]},
        {"role": "tool", "tool_call_id": "x", "content": "{}"},
        {"role": "assistant", "content": "\nfinal\n"},
    ]
    assert _final_draft(msgs) == "final"
