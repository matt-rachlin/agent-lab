"""Unit tests for the deployed-agent runtime verification gate (audit X-1)."""

from __future__ import annotations

from lab.platform.runtime_gate import evaluate


def test_scaffold_leak_blocks() -> None:
    """The exact failure the audit found: today's brief leaked `thought\\n<channel|>`."""
    brief = (
        "# Lab morning brief\n\nthought\n<channel|>The morning brief is ready:\n\n## Services\nok"
    )
    r = evaluate(brief)
    assert not r.passed
    assert any(f.check == "scaffold_leak" and f.severity == "BLOCK" for f in r.blocks)


def test_various_scaffold_markers_block() -> None:
    for leak in ("<|channel|>", "<|start|>", "assistantfinal", "<start_of_turn>", "<|im_start|>"):
        r = evaluate(f"# brief\n\nreal content {leak} more\n")
        assert not r.passed, f"{leak!r} should block"


def test_empty_blocks() -> None:
    r = evaluate("   \n  ")
    assert not r.passed
    assert any(f.check == "nonempty" for f in r.blocks)


def test_tool_error_warns_not_blocks() -> None:
    """An unflagged tool error must surface (WARN) but not quarantine a clean brief."""
    brief = "# Lab morning brief\n\n## Findings\n0 findings authored (tool error)\n\n## Services\nall up"
    r = evaluate(brief)
    assert r.passed  # WARN only
    assert any(f.check == "tool_error_surfaced" and f.severity == "WARN" for f in r.warns)
    assert r.banner().startswith("> ⚠️")


def test_clean_brief_passes() -> None:
    brief = "# Lab morning brief — 2026-07-11\n\n## Services\nAll 12 endpoints healthy.\n\n## Pueue\n0 failed.\n"
    r = evaluate(brief)
    assert r.passed
    assert not r.findings
    assert r.banner() == ""


def test_tier1_grounding_warns_below_threshold() -> None:
    brief = "# brief\n\n42 experiments finalized.\n"

    def judge(_b: str, _t: list[dict[str, object]]) -> dict[str, object]:
        return {"grounded": 1, "total": 4, "ungrounded_examples": ["42 experiments"]}

    r = evaluate(brief, tool_results=[{"name": "recent_mlflow", "result": {}}], judge=judge)
    assert r.passed  # grounding is WARN, not BLOCK
    assert r.tier1_ran
    assert any(f.check == "grounding" for f in r.warns)


def test_tier1_skipped_when_tier0_blocks() -> None:
    called = False

    def judge(_b: str, _t: list[dict[str, object]]) -> dict[str, object]:
        nonlocal called
        called = True
        return {"grounded": 0, "total": 1}

    r = evaluate("bad <|channel|> brief", tool_results=[{"name": "x"}], judge=judge)
    assert not r.passed
    assert not called  # don't judge a scaffold-corrupted brief
    assert not r.tier1_ran


def test_tier1_judge_error_does_not_block() -> None:
    def judge(_b: str, _t: list[dict[str, object]]) -> dict[str, object]:
        raise RuntimeError("judge down")

    r = evaluate("clean brief", tool_results=[{"name": "x"}], judge=judge)
    assert r.passed  # a judge failure never blocks delivery
    assert any(f.check == "grounding" and f.severity == "WARN" for f in r.warns)
