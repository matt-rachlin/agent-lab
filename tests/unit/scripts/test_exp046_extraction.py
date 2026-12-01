"""Unit tests for the EXP-046 proof extractor + assembler.

Both were broken before 2026-06-20:

* ``_extract_proof_block`` used substring match ``"```lean" in text``,
  which caught ``` ```lean4 ``` (the fence DeepSeek-R1 actually emits)
  but left the literal ``4\\n`` at the start of the extracted text.
* ``_run_cell``'s inline assembler concatenated the model's full
  theorem restatement after ``task.formal_statement`` (which ends with
  ``:= sorry``) — producing two overlapping decls that Lean rejected.

These tests pin the corrected behavior so future edits can't silently
regress to identical-zero pass rates.
"""

from __future__ import annotations

import importlib
import sys
from pathlib import Path

import pytest

# Repo root derived from this file (tests/unit/scripts/X.py -> parents[3]) so
# the script import resolves off-box on a clean CI clone.
REPO_ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(REPO_ROOT / "scripts"))


@pytest.fixture(scope="module")
def mod():
    return importlib.import_module("exp046_theorem_prover")


def _task(mod, *, header: str = "", formal: str = "theorem t : 1 = 1 := sorry"):
    return mod.Task(
        slug="test",
        category="algebra",
        formal_statement=formal,
        header=header,
        informal_stmt="",
        informal_proof="",
    )


def test_extract_lean4_fence_strips_language_tag(mod) -> None:
    """The 2026-06-20 bug: ``"```lean" in text`` left ``4\\n`` in the
    extracted proof. Regex match consumes the tag cleanly."""
    response = "Here is the proof:\n```lean4\ntheorem t : 1 = 1 := by rfl\n```\n"
    out = mod._extract_proof_block(response)
    assert out.startswith("theorem t")
    assert not out.startswith("4")


def test_extract_lean_fence(mod) -> None:
    response = "```lean\nby simp\n```"
    assert mod._extract_proof_block(response) == "by simp"


def test_extract_generic_fence_when_no_lean_tag(mod) -> None:
    """Some models emit a bare ```` ``` ```` or pick another lang tag.
    Still grab the body."""
    response = "Reasoning…\n```\nby omega\n```"
    assert mod._extract_proof_block(response) == "by omega"


def test_extract_no_fence_returns_stripped_text(mod) -> None:
    assert mod._extract_proof_block("  by trivial  ") == "by trivial"


def test_extract_picks_lean_fence_over_other_fence(mod) -> None:
    response = (
        "Step 1:\n```python\nprint('not the proof')\n```\n"
        "Now the actual proof:\n```lean4\nby simp\n```"
    )
    assert mod._extract_proof_block(response) == "by simp"


def test_looks_like_full_theorem_true(mod) -> None:
    assert mod._looks_like_full_theorem(
        "theorem mathd_algebra_182 (y : C) : 7 * y = 7 * y := by rfl"
    )
    assert mod._looks_like_full_theorem("lemma foo : 1 = 1 := rfl")
    assert mod._looks_like_full_theorem("example : True := trivial")


def test_looks_like_full_theorem_false(mod) -> None:
    assert not mod._looks_like_full_theorem("by simp")
    assert not mod._looks_like_full_theorem("rfl")
    assert not mod._looks_like_full_theorem("by\n  intro x\n  exact x")


def test_assemble_full_theorem_extracts_body_and_uses_suite_statement(mod) -> None:
    """2026-06-20: the suite's ``task.formal_statement`` is the canonical
    statement to evaluate. The model often restates the theorem with a
    weakened goal, renamed args, or different universe — we must NOT
    trust that restatement. Extract the proof body and splice it into
    the suite's declaration."""
    task = _task(
        mod,
        header="import Mathlib.Algebra.BigOperators.Basic\nopen BigOperators",
        formal="theorem mathd_algebra_182 (y : C) : 7 * (3 * y + 2) = 21 * y + 14 := sorry",
    )
    # Model restates with a subtly weaker goal: ``y : Real`` instead of
    # ``y : C`` (Complex). If we trusted the model, we'd evaluate the
    # easier version. We don't.
    emit = "theorem mathd_algebra_182 (y : Real) : 7 * (3 * y + 2) = 21 * y + 14 := by\n  ring"
    out = mod._assemble_for_lean(task=task, model_emit=emit)
    # Umbrella import substituted for the suite's outdated path.
    assert out.count("import Mathlib") == 1
    assert "BigOperators.Basic" not in out
    # `open` directive from the header is preserved.
    assert "open BigOperators" in out
    # Theorem declaration appears exactly once — the suite's, not the
    # model's. ``(y : C)`` from the suite is preserved; ``(y : Real)``
    # from the model is dropped.
    assert out.count("theorem mathd_algebra_182") == 1
    assert "(y : C)" in out
    assert "(y : Real)" not in out
    # Proof body extracted from the model's emit.
    assert "by\n  ring" in out or "by ring" in out or ":= by" in out
    # No stray sorry.
    assert "sorry" not in out


def test_assemble_strips_model_emit_imports(mod) -> None:
    """The model sometimes emits its own `import Mathlib.X.Y` inside the
    fence. We strip those — the umbrella is the only import we ship."""
    task = _task(
        mod,
        header="",
        formal="theorem t : 1 = 1 := sorry",
    )
    emit = "import Mathlib.Data.Real.Basic\nimport Mathlib.Tactic.Ring\ntheorem t : 1 = 1 := by rfl"
    out = mod._assemble_for_lean(task=task, model_emit=emit)
    assert out.count("import ") == 1  # only the umbrella
    assert "Data.Real.Basic" not in out


def test_assemble_tactic_only_strips_sorry(mod) -> None:
    """When the model returns a bare tactic, strip the ``:= sorry`` from
    the formal statement before splicing."""
    task = _task(
        mod,
        header="import Mathlib.Tactic.Ring",
        formal="theorem t : 1 = 1 := sorry",
    )
    out = mod._assemble_for_lean(task=task, model_emit="by rfl")
    assert "sorry" not in out
    assert ":= by rfl" in out
    assert out.count("theorem t") == 1
    assert out.count("import Mathlib") == 1


def test_assemble_tactic_only_when_no_sorry_suffix(mod) -> None:
    task = _task(mod, formal="theorem t : 1 = 1 :=")
    out = mod._assemble_for_lean(task=task, model_emit="by rfl")
    assert ":= by rfl" in out


def test_assemble_no_header_still_imports_umbrella(mod) -> None:
    task = _task(mod, header="", formal="theorem t : 1 = 1 := sorry")
    out = mod._assemble_for_lean(task=task, model_emit="by rfl")
    # The umbrella is always there now — older test asserted no import,
    # but stripping all imports left the file unable to find tactics.
    assert out.startswith("import Mathlib")
    assert "theorem t" in out


def test_extract_proof_body_finds_first_top_level_separator(mod) -> None:
    """Top-level `:=` is the proof separator. Nested `:=` inside
    `(x : Nat := default)` etc. should not be mistaken for it."""
    decl = "theorem t (n : Nat) (h : 0 ≤ n) : n + 0 = n := by simp"
    body = mod._extract_proof_body(decl)
    assert body == "by simp"


def test_extract_proof_body_skips_paren_internals(mod) -> None:
    """Make sure `(x : Nat) := value` inside an arg list doesn't
    short-circuit the scan. Lean syntax allows default-value args
    written ``(x : Nat := 0)`` — the ``:=`` there is at depth 1."""
    decl = "theorem t (x : Nat := 0) : x = x := rfl"
    body = mod._extract_proof_body(decl)
    assert body == "rfl"


def test_extract_proof_body_multiline_tactic_block(mod) -> None:
    decl = (
        "theorem amc12a_2019_p21\n"
        "  (z : C)\n"
        "  (h0 : z = (1 + Complex.I) / Real.sqrt 2) :\n"
        "  P z := by\n"
        "  have h1 : z = z := rfl\n"
        "  rw [h0]\n"
        "  ring"
    )
    body = mod._extract_proof_body(decl)
    assert body is not None
    assert body.startswith("by")
    assert "have h1 : z = z := rfl" in body
    assert "ring" in body


def test_extract_proof_body_none_when_no_separator(mod) -> None:
    assert mod._extract_proof_body("theorem t : 1 = 1") is None
    assert mod._extract_proof_body("by simp") is None


def test_assemble_strips_model_restated_type_signature(mod) -> None:
    """Concrete adversarial case: the suite says ``z : C`` (Complex),
    the model restates as ``z : Real`` because it found the easier
    problem in its reasoning. The assembled output must reflect the
    SUITE's ``C``, not the model's ``Real``."""
    task = _task(
        mod,
        formal="theorem t (z : C) : z * z = z^2 := sorry",
    )
    emit = "theorem t (z : Real) : z * z = z^2 := by\n  ring"
    out = mod._assemble_for_lean(task=task, model_emit=emit)
    assert "(z : C)" in out
    assert "(z : Real)" not in out
    assert ":= by" in out
    assert "ring" in out
