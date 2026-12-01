"""Unit tests for `lab.agent.tools.lean_check`.

The soft-degrade contract is tested unconditionally: on a host without
``lean``, the tool must return a structured ``unavailable`` result rather
than raise. The 5 Mathlib smoke fixtures run only when ``lean`` is on
PATH — they are the Phase 0 #7 acceptance check.
"""

from __future__ import annotations

import shutil
from unittest.mock import patch

import pytest

from lab.agent.tools import lean_check as lean_check_mod

_HAS_LEAN = lean_check_mod._lean_available()

# Five trivial Mathlib lemmas — the Phase 0 #7 smoke set. ex1/ex3/ex4 are
# pure Lean 4 (no Mathlib), ex2 uses the Nat namespace from core, ex5
# requires Mathlib.Tactic for `norm_num`. We pass `imports=["Mathlib.Tactic"]`
# on ex5 only.
_SMOKE_FIXTURES: list[dict[str, object]] = [
    {
        "name": "ex1_one_plus_one",
        "theorem": "theorem ex1 : 1 + 1 = 2",
        "proof": ":= rfl",
        "imports": [],
    },
    {
        "name": "ex2_nat_add_zero",
        "theorem": "theorem ex2 (n : Nat) : n + 0 = n",
        "proof": ":= Nat.add_zero n",
        "imports": [],
    },
    {
        "name": "ex3_true_intro",
        "theorem": "theorem ex3 : True",
        "proof": ":= True.intro",
        "imports": [],
    },
    {
        "name": "ex4_identity",
        "theorem": "theorem ex4 (p : Prop) : p → p",
        "proof": ":= fun h => h",
        "imports": [],
    },
    {
        "name": "ex5_norm_num",
        "theorem": "theorem ex5 : 2 * 3 = 6",
        "proof": ":= by norm_num",
        "imports": ["Mathlib.Tactic"],
    },
]


# ---------------------------------------------------------------------------
# Soft-degrade + input validation — run unconditionally (no lean needed).
# ---------------------------------------------------------------------------


def test_lean_check_soft_degrades_when_binary_missing() -> None:
    """Core contract: missing ``lean`` returns a structured dict, never raises."""

    with patch.object(lean_check_mod.shutil, "which", return_value=None):
        out = lean_check_mod.lean_check("theorem t : 1 = 1", ":= rfl")
    assert out["verified"] is False
    assert out["status"] == "unavailable"
    assert out["reason"] == "lean binary not found"
    assert out["output"] == ""
    assert out["elapsed_ms"] == 0


def test_lean_check_routes_through_lake_env_when_mathlib_dir_set(tmp_path, monkeypatch) -> None:
    """2026-06-20: ``LAB_MATHLIB_DIR`` switches lean_check to ``lake env
    lean`` from that directory so Mathlib transitive imports resolve.
    Verifies the subprocess invocation routes through lake, with cwd
    set to the mathlib dir."""
    # Pretend tmp_path is a mathlib project.
    (tmp_path / "lean-toolchain").write_text("leanprover/lean4:v4.32.0-rc1\n")
    monkeypatch.setenv("LAB_MATHLIB_DIR", str(tmp_path))

    # Both `lean` and `lake` "exist".
    def fake_which(name: str) -> str | None:
        return f"/fake/bin/{name}"

    captured: dict[str, object] = {}

    class FakeCompleted:
        returncode = 0
        stdout = ""
        stderr = ""

    def fake_run(cmd, **kwargs):  # capture for assertion
        captured["cmd"] = cmd
        captured["cwd"] = kwargs.get("cwd")
        return FakeCompleted()

    with (
        patch.object(lean_check_mod.shutil, "which", side_effect=fake_which),
        patch.object(lean_check_mod.subprocess, "run", side_effect=fake_run),
    ):
        out = lean_check_mod.lean_check("theorem t : 1 = 1", ":= rfl")

    assert out["status"] == "accepted"
    cmd_list = captured["cmd"]
    assert cmd_list[:3] == ["/fake/bin/lake", "env", "lean"]
    assert captured["cwd"] == str(tmp_path)


def test_lean_check_ignores_mathlib_dir_when_no_toolchain_file(tmp_path, monkeypatch) -> None:
    """If LAB_MATHLIB_DIR points at a non-project dir, fall through to
    bare ``lean`` rather than fail. Keeps the bare-host path forgiving."""
    monkeypatch.setenv("LAB_MATHLIB_DIR", str(tmp_path))  # no lean-toolchain file

    def fake_which(name: str) -> str | None:
        return f"/fake/bin/{name}"

    captured: dict[str, object] = {}

    class FakeCompleted:
        returncode = 0
        stdout = ""
        stderr = ""

    def fake_run(cmd, **kwargs):
        captured["cmd"] = cmd
        return FakeCompleted()

    with (
        patch.object(lean_check_mod.shutil, "which", side_effect=fake_which),
        patch.object(lean_check_mod.subprocess, "run", side_effect=fake_run),
    ):
        lean_check_mod.lean_check("theorem t : 1 = 1", ":= rfl")

    cmd_list = captured["cmd"]
    assert cmd_list[0] == "/fake/bin/lean"
    assert "lake" not in cmd_list


def test_lean_check_unavailable_when_mathlib_dir_set_but_lake_missing(
    tmp_path, monkeypatch
) -> None:
    """If LAB_MATHLIB_DIR is properly configured but the lake binary is
    absent, surface unavailable (don't silently fall through to bare
    lean — that would mask a misconfiguration)."""
    (tmp_path / "lean-toolchain").write_text("leanprover/lean4:v4.32.0-rc1\n")
    monkeypatch.setenv("LAB_MATHLIB_DIR", str(tmp_path))

    def fake_which(name: str) -> str | None:
        return f"/fake/bin/{name}" if name == "lean" else None

    with patch.object(lean_check_mod.shutil, "which", side_effect=fake_which):
        out = lean_check_mod.lean_check("theorem t : 1 = 1", ":= rfl")
    assert out["status"] == "unavailable"
    assert "lake" in (out["reason"] or "")


def test_lean_check_rejects_empty_theorem() -> None:
    out = lean_check_mod.lean_check("   ", ":= rfl")
    assert out["status"] == "error"
    assert "theorem" in (out["reason"] or "")


def test_lean_check_rejects_non_string_proof() -> None:
    out = lean_check_mod.lean_check("theorem t : 1 = 1", 123)  # type: ignore[arg-type]
    assert out["status"] == "error"
    assert "proof" in (out["reason"] or "")


def test_lean_check_rejects_oversized_timeout() -> None:
    out = lean_check_mod.lean_check(
        "theorem t : 1 = 1",
        ":= rfl",
        timeout_sec=99999,
    )
    assert out["status"] == "error"
    assert "timeout_sec" in (out["reason"] or "")


@pytest.mark.parametrize("bad", [0, -1, -30])
def test_lean_check_rejects_non_positive_timeout(bad: int) -> None:
    out = lean_check_mod.lean_check("theorem t : 1 = 1", ":= rfl", timeout_sec=bad)
    assert out["status"] == "error"
    assert "timeout_sec" in (out["reason"] or "")


def test_lean_check_rejects_non_integer_timeout() -> None:
    out = lean_check_mod.lean_check(
        "theorem t : 1 = 1",
        ":= rfl",
        timeout_sec="quick",  # type: ignore[arg-type]
    )
    assert out["status"] == "error"
    assert "timeout_sec" in (out["reason"] or "")


def test_lean_check_rejects_malformed_imports() -> None:
    out = lean_check_mod.lean_check(
        "theorem t : 1 = 1",
        ":= rfl",
        imports=["", "Mathlib.Tactic"],
    )
    assert out["status"] == "error"
    assert "imports" in (out["reason"] or "")


def test_lean_check_assemble_source_concatenates_imports() -> None:
    src = lean_check_mod._assemble_source(
        theorem="theorem t : 1 = 1",
        proof=":= rfl",
        imports=["Mathlib.Tactic"],
    )
    assert src.startswith("import Mathlib.Tactic\n")
    assert "theorem t : 1 = 1" in src
    assert src.endswith(":= rfl\n")


def test_lean_check_assemble_source_no_import_block_when_empty() -> None:
    src = lean_check_mod._assemble_source(
        theorem="theorem t : 1 = 1",
        proof=":= rfl",
        imports=[],
    )
    assert "import" not in src
    assert "theorem t : 1 = 1" in src


def test_lean_check_classify_accepted() -> None:
    verified, status = lean_check_mod._classify_output(returncode=0, output="")
    assert verified is True
    assert status == "accepted"


def test_lean_check_classify_partial_on_sorry() -> None:
    verified, status = lean_check_mod._classify_output(
        returncode=0, output="warning: declaration uses 'sorry'"
    )
    assert verified is False
    assert status == "partial"


def test_lean_check_classify_rejected_on_nonzero() -> None:
    verified, status = lean_check_mod._classify_output(returncode=0, output="error: type mismatch")
    # 2026-06-20: actually returncode is what matters — make sure we
    # test the genuine non-zero case.
    verified, status = lean_check_mod._classify_output(returncode=1, output="error: type mismatch")
    assert verified is False
    assert status == "rejected"


def test_lean_check_classify_accepts_with_linter_warnings() -> None:
    """2026-06-20: the prior classifier rejected *any* output containing
    the substring ``warning``, including Mathlib's
    ``linter.unusedSimpArgs`` warnings. That silently downgraded proofs
    Lean had verified — surfaced on EXP-046 smoke. Verifying exit code
    is now the authoritative signal."""
    linter_warning = (
        "/tmp/x.lean:12:22: warning: This simp argument is unused:\n"
        "  mul_one\n\n"
        "Hint: Omit it from the simp argument list.\n"
        "Note: This linter can be disabled with `set_option linter.unusedSimpArgs false`"
    )
    verified, status = lean_check_mod._classify_output(returncode=0, output=linter_warning)
    assert verified is True
    assert status == "accepted"


def test_lean_check_classify_accepts_with_deprecation_warning() -> None:
    """Deprecation warnings emitted by Mathlib don't downgrade
    verification; the kernel still typechecked the proof."""
    dep = "/tmp/x.lean:5:0: warning: 'foo' has been deprecated, use 'bar' instead"
    verified, status = lean_check_mod._classify_output(returncode=0, output=dep)
    assert verified is True
    assert status == "accepted"


def test_lean_check_classify_partial_on_sorry_marker_only() -> None:
    """The bare word ``sorry`` (e.g. inside an identifier name) should
    NOT trigger partial — we look for Lean's canonical phrase
    ``declaration uses 'sorry'`` instead."""
    # Plain text mentioning sorry — like a name or a hint — must not
    # downgrade.
    verified, status = lean_check_mod._classify_output(
        returncode=0,
        output="processed theorem sorry_helper successfully",
    )
    assert verified is True
    assert status == "accepted"


# ---------------------------------------------------------------------------
# Mathlib smoke fixtures — run only when `lean` is on PATH.
# ---------------------------------------------------------------------------


@pytest.mark.skipif(
    not _HAS_LEAN,
    reason="lean binary not installed; see docs/runbooks/lean-4-integration.md",
)
@pytest.mark.parametrize("fixture", _SMOKE_FIXTURES, ids=lambda f: str(f["name"]))
def test_lean_check_smoke_fixture_accepted(fixture: dict[str, object]) -> None:
    """Each smoke fixture must be ``accepted`` (or ``unavailable`` if mathlib
    isn't configured on the host — that's still a clean soft-degrade)."""

    out = lean_check_mod.lean_check(
        theorem=str(fixture["theorem"]),
        proof=str(fixture["proof"]),
        imports=list(fixture["imports"]),  # type: ignore[arg-type]
        timeout_sec=120,
    )
    # Mathlib fixtures may surface as "unavailable" if the host has lean
    # but no configured Mathlib — that's the runbook's documented partial
    # state. Either accepted (mathlib present) or unavailable (mathlib
    # absent) is a passing smoke; "rejected" or "error" is a real failure.
    assert out["status"] in {"accepted", "unavailable"}, (
        f"fixture {fixture['name']} returned {out['status']}: {out['output']!r}"
    )
    if out["status"] == "accepted":
        assert out["verified"] is True
        assert out["elapsed_ms"] > 0


@pytest.mark.skipif(not _HAS_LEAN, reason="lean binary not installed")
def test_lean_check_rejects_bad_proof() -> None:
    """A deliberately-wrong proof must surface as ``rejected``, not raise."""

    out = lean_check_mod.lean_check(
        theorem="theorem bad : 1 + 1 = 3",
        proof=":= rfl",
        timeout_sec=30,
    )
    assert out["status"] == "rejected"
    assert out["verified"] is False
    assert out["output"]  # kernel should have emitted a diagnostic


@pytest.mark.skipif(not _HAS_LEAN, reason="lean binary not installed")
def test_lean_check_partial_on_sorry() -> None:
    out = lean_check_mod.lean_check(
        theorem="theorem with_sorry : 1 + 1 = 2",
        proof=":= by sorry",
        timeout_sec=30,
    )
    # Lean may exit 0 with a `sorry` warning, or non-zero depending on
    # config. We accept either "partial" or "rejected" but not "accepted".
    assert out["status"] in {"partial", "rejected"}
    assert out["verified"] is False


# Sanity: the test module's own _HAS_LEAN guard matches the tool's helper.
def test_lean_available_helper_matches_shutil() -> None:
    assert lean_check_mod._lean_available() == (shutil.which("lean") is not None)
