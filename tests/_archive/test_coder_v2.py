"""Unit tests for coder v2's whitespace-tolerant propose_patch (ADR-056).

The v2 fork exists because the small default model repeatedly failed v1's
EXACT ``old_text`` substring match (EXP-066: 14/16 propose_patch calls
errored ``old_text not found``, empty patch). These tests pin the matcher's
behavior directly — no LLM needed, since the fix is purely the matching logic.
"""

from __future__ import annotations

from pathlib import Path

from lab.bodies._archive.coder.v2.coder import _propose_patch_impl_v2, _tolerant_locate


def test_tolerant_locate_exact_returns_none_span_handled_by_caller() -> None:
    # Exact matches are handled by the caller's fast path; _tolerant_locate is
    # for the fallback. It should still locate an exactly-present block.
    cur = "def f():\n    return 1\n"
    span = _tolerant_locate(cur, "    return 1")
    assert span is not None
    s, e = span
    assert cur[s:e].strip() == "return 1"


def test_tolerant_locate_ignores_indentation_mismatch() -> None:
    cur = "class C:\n    def m(self):\n        x = 1\n        return x\n"
    # Model supplies the block with the WRONG indentation (no leading spaces).
    old = "def m(self):\nx = 1\nreturn x"
    span = _tolerant_locate(cur, old)
    assert span is not None
    s, e = span
    # Spans the three real lines, preserving the file's own indentation.
    assert "def m(self):" in cur[s:e]
    assert "return x" in cur[s:e]


def test_tolerant_locate_ignores_trailing_whitespace() -> None:
    cur = "a = 1\nb = 2\n"
    old = "a = 1   \nb = 2\t"
    assert _tolerant_locate(cur, old) is not None


def test_tolerant_locate_no_match_returns_none() -> None:
    assert _tolerant_locate("a = 1\n", "totally different") is None


def test_tolerant_locate_trims_blank_edge_lines() -> None:
    cur = "x = 1\ny = 2\n"
    old = "\n\nx = 1\ny = 2\n\n"
    assert _tolerant_locate(cur, old) is not None


def test_propose_patch_v2_applies_on_indentation_mismatch(tmp_path: Path) -> None:
    """The end-to-end tool: an old_text whose indentation doesn't match the
    file still produces a valid unified diff (v1 would have errored)."""
    f = tmp_path / "calc.py"
    f.write_text(
        "def sum_to_n(n):\n    total = 0\n    for i in range(1, n):\n        total += i\n    return total\n",
        encoding="utf-8",
    )
    files_touched: list[str] = []
    patches: list[str] = []
    impl = _propose_patch_impl_v2(root=tmp_path, files_touched=files_touched, patches=patches)

    # Model gives the buggy line with no leading indentation (the v1 failure mode).
    out = impl(
        file="calc.py", old_text="for i in range(1, n):", new_text="    for i in range(1, n + 1):"
    )
    assert "error" not in out, out
    assert patches, "a patch fragment should have been recorded"
    assert "range(1, n + 1)" in patches[0]
    assert "calc.py" in files_touched


def test_propose_patch_v2_exact_match_still_works(tmp_path: Path) -> None:
    """The exact-match fast path (v1 behavior) is preserved."""
    f = tmp_path / "m.py"
    f.write_text("x = 1\n", encoding="utf-8")
    patches: list[str] = []
    impl = _propose_patch_impl_v2(root=tmp_path, files_touched=[], patches=patches)
    out = impl(file="m.py", old_text="x = 1", new_text="x = 2")
    assert "error" not in out
    assert "x = 2" in patches[0]


def test_propose_patch_v2_genuine_miss_still_errors(tmp_path: Path) -> None:
    """A truly-absent old_text still errors — the tolerance is for whitespace,
    not for hallucinated content."""
    f = tmp_path / "m.py"
    f.write_text("x = 1\n", encoding="utf-8")
    impl = _propose_patch_impl_v2(root=tmp_path, files_touched=[], patches=[])
    out = impl(file="m.py", old_text="def nonexistent():", new_text="pass")
    assert out.get("error")
    assert "not found" in out["error"]
