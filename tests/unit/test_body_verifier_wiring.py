"""Campaign 2b.2 — verifier_stage wiring for the batch A+ bodies.

Each of ``theorem_prover`` / ``agentless`` / ``coder`` / ``diff_reviewer`` /
``steward`` now runs a body-specific ``verifier_stage`` over its own emission
and gates on it at entry via
:func:`lab.bodies._verifier_wiring.assert_verifier_wired`.

Two properties are tested per body:

1. **The compose-time gate enforces.** ``check_pipeline_verification`` (and the
   body-side :func:`assert_verifier_wired` that wraps it) BLOCKS the body's
   claim-emitting stage when the downstream ``verifier_stage`` is stripped, and
   PASSES the real pipeline stage list.
2. **The verifier fires.** The body-specific backend returns ``valid=False``
   for an unverifiable / fabricated emission and ``valid=True`` only for a
   genuinely grounded one.

No LLM / Lean / network is exercised — the gate is pure, and every backend
tested here is deterministic (or driven through an injected fake runner).
"""

from __future__ import annotations

import shutil
import subprocess
from typing import Any

import pytest

from lab.bodies._verification_registry import BODY_VERIFICATION
from lab.bodies._verifier_wiring import assert_verifier_wired
from lab.bodies.agentless.body import _PIPELINE_STAGES as AGENTLESS_STAGES
from lab.bodies.agentless.body import _test_execution_backend
from lab.bodies.analyst.analyst import _PIPELINE_STAGES as ANALYST_STAGES
from lab.bodies.analyst.analyst import _analyst_verifier_backend
from lab.bodies.architect.architect import _PIPELINE_STAGES as ARCHITECT_STAGES
from lab.bodies.architect.architect import _reference_verifier_backend
from lab.bodies.bdi.bdi import _PIPELINE_STAGES as BDI_STAGES
from lab.bodies.bdi.bdi import _intention_verifier_backend
from lab.bodies.coder.body import _PIPELINE_STAGES as CODER_STAGES
from lab.bodies.coder.body import _coder_verifier_backend, _patch_applies
from lab.bodies.comms.comms import _PIPELINE_STAGES as COMMS_STAGES
from lab.bodies.comms.comms import _digest_verifier_backend, _triage_verifier_backend
from lab.bodies.debugger.debugger_body import _PIPELINE_STAGES as DEBUGGER_STAGES
from lab.bodies.debugger.debugger_body import _debugger_verifier_backend
from lab.bodies.diff_reviewer.body import _PIPELINE_STAGES as DIFF_STAGES
from lab.bodies.diff_reviewer.body import (
    DiffFinding,
    _diff_new_line_ranges,
    _finding_location_grounded,
    _location_verifier_backend,
)
from lab.bodies.drafter.drafter import _PIPELINE_STAGES as DRAFTER_STAGES
from lab.bodies.drafter.drafter import _drafter_verifier_backend
from lab.bodies.maintainer.maintainer import _PIPELINE_STAGES as MAINTAINER_STAGES
from lab.bodies.maintainer.maintainer import _maintainer_verifier_backend
from lab.bodies.ops.ops import _PIPELINE_STAGES as OPS_STAGES
from lab.bodies.ops.ops import _ops_verifier_backend
from lab.bodies.pddl_planner.body import _PIPELINE_STAGES as PDDL_STAGES
from lab.bodies.pddl_planner.body import _pddl_verifier_backend
from lab.bodies.registry import posture_map
from lab.bodies.scout.scan import _PIPELINE_STAGES as SCOUT_STAGES
from lab.bodies.scout.scan import _scout_verifier_backend
from lab.bodies.stats_consultant.body import _PIPELINE_STAGES as STATS_STAGES
from lab.bodies.stats_consultant.body import _stats_verifier_backend
from lab.bodies.steward.steward import _PIPELINE_STAGES as STEWARD_STAGES
from lab.bodies.steward.steward import _no_fabrication_backend
from lab.bodies.synthesizer.synthesizer import _PIPELINE_STAGES as SYNTHESIZER_STAGES
from lab.bodies.synthesizer.synthesizer import _citation_verifier_backend
from lab.bodies.theorem_prover.body import _PIPELINE_STAGES as PROVER_STAGES
from lab.bodies.theorem_prover.body import TheoremProverConfig, _lean_verifier_backend
from lab.platform.body_metadata import BodyVerification
from lab.platform.composition import (
    IncompatibleCompositionError,
    check_pipeline_verification,
    make_verifier_stage,
)

WIRED_BODIES = ["theorem_prover", "agentless", "coder", "diff_reviewer", "steward"]

_BODY_STAGES = {
    "theorem_prover": PROVER_STAGES,
    "agentless": AGENTLESS_STAGES,
    "coder": CODER_STAGES,
    "diff_reviewer": DIFF_STAGES,
    "steward": STEWARD_STAGES,
}


# --------------------------------------------------------------------------- #
# Registry: the 5 bodies moved from REQUIRED-TODO to REQUIRED-wired.
# --------------------------------------------------------------------------- #


@pytest.mark.parametrize("body", WIRED_BODIES)
def test_wired_body_is_required_with_verifier_rationale(body: str) -> None:
    md = BODY_VERIFICATION[body]
    assert md.verification is BodyVerification.REQUIRED
    assert md.verification_rationale, f"{body}: wired body must document its verifier_stage"
    assert "verifier_stage" in md.verification_rationale


# --------------------------------------------------------------------------- #
# Compose-time gate enforces on each body (the whole point of the campaign).
# --------------------------------------------------------------------------- #


@pytest.mark.parametrize("body", WIRED_BODIES)
def test_pipeline_stage_list_ends_in_verifier_stage(body: str) -> None:
    stages = _BODY_STAGES[body]
    assert stages[0] == body
    assert stages[-1] == "verifier_stage"


@pytest.mark.parametrize("body", WIRED_BODIES)
def test_real_pipeline_passes_the_gate(body: str) -> None:
    """The body's declared stage list satisfies check_pipeline_verification."""
    assert_verifier_wired(body_name=body, stages=list(_BODY_STAGES[body]))
    # And directly through the platform gate for good measure.
    check_pipeline_verification(list(_BODY_STAGES[body]), body_postures=posture_map([body]))


@pytest.mark.parametrize("body", WIRED_BODIES)
def test_stripped_verifier_is_blocked(body: str) -> None:
    """Removing the downstream verifier_stage makes the gate refuse the body —
    a claim-emitting REQUIRED body with no verifier cannot compose."""
    with pytest.raises(IncompatibleCompositionError) as excinfo:
        assert_verifier_wired(body_name=body, stages=[body])
    msg = str(excinfo.value)
    assert body in msg
    assert "verifier_stage" in msg


# --------------------------------------------------------------------------- #
# theorem_prover backend — lean_check over the emitted proof.
# --------------------------------------------------------------------------- #


def test_prover_backend_empty_proof_is_unverified() -> None:
    """No proof emitted → valid=False, and (importantly) no Lean call."""
    backend = _lean_verifier_backend(TheoremProverConfig())
    verdict = backend("theorem ex : 1 + 1 = 2", "")
    assert verdict.valid is False
    assert "no proof" in verdict.reason


def test_prover_backend_runs_through_make_verifier_stage() -> None:
    stage = make_verifier_stage(backend=_lean_verifier_backend(TheoremProverConfig()))
    verdict = stage({"claim": "theorem ex : True", "context": ""})
    assert verdict.valid is False


# --------------------------------------------------------------------------- #
# agentless backend — test-execution verdict (reflects the _validate phase).
# --------------------------------------------------------------------------- #


def test_agentless_backend_run_tests_false_is_unverified() -> None:
    backend = _test_execution_backend(
        run_tests=False, chosen="patch", tests_passed=None, summary=""
    )
    assert backend("patch", "").valid is False


def test_agentless_backend_no_patch_is_unverified() -> None:
    backend = _test_execution_backend(run_tests=True, chosen=None, tests_passed=False, summary="")
    assert backend("", "").valid is False


def test_agentless_backend_tests_passed_is_verified() -> None:
    backend = _test_execution_backend(
        run_tests=True, chosen="patch", tests_passed=True, summary="3 passed"
    )
    verdict = backend("patch", "3 passed")
    assert verdict.valid is True
    assert "tests passed" in verdict.reason


def test_agentless_backend_tests_failed_is_unverified() -> None:
    backend = _test_execution_backend(
        run_tests=True, chosen="patch", tests_passed=False, summary="1 failed"
    )
    verdict = backend("patch", "1 failed")
    assert verdict.valid is False
    assert "tests failed" in verdict.reason


# --------------------------------------------------------------------------- #
# coder backend — test-runner rung + honest apply-only ceiling.
# --------------------------------------------------------------------------- #


def test_coder_backend_empty_patch_is_unverified(tmp_path: object) -> None:
    backend = _coder_verifier_backend(root=tmp_path, test_runner=None)  # type: ignore[arg-type]
    assert backend("", "").valid is False


def test_coder_backend_with_test_runner_reflects_result(tmp_path: object) -> None:
    def passing(*, repo_root: str, patch: str) -> tuple[bool, str]:
        return True, "ok"

    def failing(*, repo_root: str, patch: str) -> tuple[bool, str]:
        return False, "boom"

    ok = _coder_verifier_backend(root=tmp_path, test_runner=passing)  # type: ignore[arg-type]
    bad = _coder_verifier_backend(root=tmp_path, test_runner=failing)  # type: ignore[arg-type]
    assert ok("some patch", "").valid is True
    assert bad("some patch", "").valid is False


def test_coder_backend_apply_only_is_unverified() -> None:
    """A patch that applies cleanly but has NO test_runner stays UNVERIFIED —
    the honest coder trust ceiling (correctness needs gold tests)."""
    if not shutil.which("git"):
        pytest.skip("git not on PATH")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as d:
        root = Path(d)
        subprocess.run(["git", "init", "-q"], cwd=d, check=True)
        (root / "f.txt").write_text("alpha\n")
        subprocess.run(["git", "add", "."], cwd=d, check=True)
        # A patch that applies: change 'alpha' -> 'beta'.
        patch = "--- a/f.txt\n+++ b/f.txt\n@@ -1 +1 @@\n-alpha\n+beta\n"
        applies, _ = _patch_applies(root=root, patch=patch)
        assert applies is True
        backend = _coder_verifier_backend(root=root, test_runner=None)
        verdict = backend(patch, "")
        assert verdict.valid is False
        assert "UNVERIFIED" in verdict.reason


# --------------------------------------------------------------------------- #
# diff_reviewer backend — cited-location grounding.
# --------------------------------------------------------------------------- #

_SAMPLE_DIFF = """\
diff --git a/pkg/mod.py b/pkg/mod.py
--- a/pkg/mod.py
+++ b/pkg/mod.py
@@ -10,3 +10,4 @@ def f():
     a = 1
     b = 2
+    c = 3
     return a
"""


def test_diff_new_line_ranges_parses_added_and_context() -> None:
    ranges = _diff_new_line_ranges(_SAMPLE_DIFF)
    assert "pkg/mod.py" in ranges
    # new-side lines 10 (ctx), 11 (ctx), 12 (added 'c = 3'), 13 (ctx return)
    assert ranges["pkg/mod.py"] == {10, 11, 12, 13}


def test_finding_on_real_line_is_grounded() -> None:
    ranges = _diff_new_line_ranges(_SAMPLE_DIFF)
    f = DiffFinding(
        lens="correctness", severity="high", file="pkg/mod.py", line=12, title="x", detail="y"
    )
    assert _finding_location_grounded(f, ranges) is True


def test_finding_on_absent_line_is_not_grounded() -> None:
    ranges = _diff_new_line_ranges(_SAMPLE_DIFF)
    f = DiffFinding(
        lens="correctness", severity="high", file="pkg/mod.py", line=999, title="x", detail="y"
    )
    assert _finding_location_grounded(f, ranges) is False


def test_finding_without_location_is_none() -> None:
    ranges = _diff_new_line_ranges(_SAMPLE_DIFF)
    f = DiffFinding(lens="style", severity="low", file="", line=None, title="x", detail="y")
    assert _finding_location_grounded(f, ranges) is None


def test_diff_backend_all_grounded_is_verified() -> None:
    findings = [
        DiffFinding("correctness", "high", "pkg/mod.py", 12, "real", "d"),
        DiffFinding("style", "low", "", None, "prose", "d"),  # no location — ignored
    ]
    backend = _location_verifier_backend(findings=findings, diff=_SAMPLE_DIFF)
    verdict = backend("", "")
    assert verdict.valid is True


def test_diff_backend_fabricated_location_is_blocked() -> None:
    findings = [
        DiffFinding("correctness", "high", "pkg/mod.py", 999, "phantom", "d"),
    ]
    backend = _location_verifier_backend(findings=findings, diff=_SAMPLE_DIFF)
    verdict = backend("", "")
    assert verdict.valid is False
    assert "absent from the diff" in verdict.reason


def test_diff_backend_no_locations_is_unverified() -> None:
    findings = [DiffFinding("style", "low", "", None, "prose", "d")]
    backend = _location_verifier_backend(findings=findings, diff=_SAMPLE_DIFF)
    assert backend("", "").valid is False


# --------------------------------------------------------------------------- #
# steward backend — EXP-024 H2 no-fabrication (number grounding).
# --------------------------------------------------------------------------- #


def test_steward_backend_grounded_numbers_verified() -> None:
    tool_results = [
        {"name": "recent_findings", "result": {"count": 12}},
        {"name": "pueue_status", "result": {"done": 47, "failed": 0}},
    ]
    backend = _no_fabrication_backend(tool_results)
    brief = "## Findings\n12 findings authored. Queue: 47 done."
    verdict = backend(brief, "")
    assert verdict.valid is True


def test_steward_backend_fabricated_number_blocked() -> None:
    tool_results = [{"name": "recent_findings", "result": {"count": 12}}]
    backend = _no_fabrication_backend(tool_results)
    # 88 appears nowhere in the tool results — candidate fabrication.
    brief = "## Findings\n12 findings authored, 88 experiments finalized."
    verdict = backend(brief, "")
    assert verdict.valid is False
    assert "88" in verdict.reason


def test_steward_backend_no_numbers_is_unverified() -> None:
    backend = _no_fabrication_backend([{"name": "x", "result": {"ok": True}}])
    assert backend("## Services\nall clear.", "").valid is False


# --------------------------------------------------------------------------- #
# Campaign 3 C3-11 partial batches B/C.
# --------------------------------------------------------------------------- #

_BC_BODY_STAGES = {
    "analyst": ANALYST_STAGES,
    "synthesizer": SYNTHESIZER_STAGES,
    "drafter": DRAFTER_STAGES,
    "architect": ARCHITECT_STAGES,
    "debugger": DEBUGGER_STAGES,
    "pddl_planner": PDDL_STAGES,
    "comms": COMMS_STAGES,
    "maintainer": MAINTAINER_STAGES,
    "ops": OPS_STAGES,
    "bdi": BDI_STAGES,
}


@pytest.mark.parametrize(("body", "stages"), _BC_BODY_STAGES.items())
def test_bc_body_declares_and_enforces_verifier_stage(body: str, stages: list[str]) -> None:
    metadata = BODY_VERIFICATION[body]
    assert metadata.verification is BodyVerification.REQUIRED
    assert metadata.verification_rationale
    assert "verifier_stage" in metadata.verification_rationale
    assert stages == [body, "verifier_stage"]
    assert_verifier_wired(body_name=body, stages=stages)
    with pytest.raises(IncompatibleCompositionError, match="verifier_stage"):
        assert_verifier_wired(body_name=body, stages=[body])


@pytest.mark.parametrize("factory", [_analyst_verifier_backend, _drafter_verifier_backend])
def test_bc_numeric_grounding_rejects_fabricated_values(factory: Any) -> None:
    backend = factory([{"result": {"count": 12}}])
    assert backend("Measured 12 runs.", "").valid is True
    assert backend("Measured 99 runs.", "").valid is False


def test_bc_synthesizer_requires_fetched_urls() -> None:
    backend = _citation_verifier_backend(["https://example.test/source"])
    assert backend("Supported (https://example.test/source).", "").valid is True
    assert backend("Claim (https://example.test/missing).", "").valid is False


def test_bc_architect_requires_read_precedents() -> None:
    backend = _reference_verifier_backend([{"result": "ADR-014 and EXP-018"}])
    assert backend("Follow ADR-014 and EXP-018.", "").valid is True
    assert backend("Follow ADR-999.", "").valid is False


def test_bc_debugger_reclassifies_signature() -> None:
    backend = _debugger_verifier_backend()
    assert backend("litellm_timeout", "request ReadTimeout").valid is True
    assert backend("litellm_auth_error", "request ReadTimeout").valid is False


def test_bc_pddl_independently_reruns_solver() -> None:
    def solver(**_: object) -> dict[str, object]:
        return {"status": "plan_found", "plan": ["(move a b)"]}

    backend = _pddl_verifier_backend(
        domain="(domain)",
        problem="(problem)",
        expected_status="plan_found",
        expected_plan=["(move a b)"],
        timeout_sec=5,
        solver=solver,
    )
    assert backend("Move a to b.", "").valid is True
    assert backend("", "").valid is False


def test_bc_comms_rederives_digest_and_send_state() -> None:
    digest = _digest_verifier_backend(12, [])
    assert digest("There are 12 open recommendations.", "").valid is True
    assert digest("There are 88 open recommendations.", "").valid is False
    results = [{"name": "email_draft", "result": {"draft_id": "draft-1"}}]
    drafts = [{"draft_id": "draft-1"}]
    triage = _triage_verifier_backend(tool_results=results, drafts=drafts, send="proposed")
    assert triage("proposed", "").valid is True
    bad = _triage_verifier_backend(tool_results=results, drafts=[], send="proposed")
    assert bad("proposed", "").valid is False


def test_bc_maintainer_reruns_designated_tests() -> None:
    def runner(_cmd: str, *, workspace: str) -> dict[str, Any]:
        return {"returncode": 0 if workspace == "/ok" else 1}

    assert _maintainer_verifier_backend(workspace="/ok", test_cmd="pytest -q", runner=runner)(
        "task", ""
    ).valid
    assert not _maintainer_verifier_backend(workspace="/bad", test_cmd="pytest -q", runner=runner)(
        "task", ""
    ).valid


def test_bc_ops_requires_grounded_findings_and_action_subset() -> None:
    findings = [{"name": "ops_disk", "result": {"used_pct": 88}}]
    action = {"action": "restart_service", "unit": "svc.service"}
    good = _ops_verifier_backend(findings=findings, proposed=[action], applied=[action])
    assert good("Disk usage is 88 percent.", "").valid is True
    bad = _ops_verifier_backend(findings=findings, proposed=[], applied=[action])
    assert bad("Disk usage is 88 percent.", "").valid is False


def test_bc_bdi_matches_last_committed_intention() -> None:
    backend = _intention_verifier_backend([{"action": "inspect logs"}])
    assert backend("inspect logs", "").valid is True
    assert backend("restart service", "").valid is False


# --------------------------------------------------------------------------- #
# Campaign 3 C3-11 completion: semantically applicable remaining bodies.
# --------------------------------------------------------------------------- #


@pytest.mark.parametrize(
    ("body", "stages"),
    [("stats_consultant", STATS_STAGES), ("scout", SCOUT_STAGES)],
)
def test_c3_completion_declares_and_enforces_verifier_stage(body: str, stages: list[str]) -> None:
    metadata = BODY_VERIFICATION[body]
    assert metadata.verification is BodyVerification.REQUIRED
    assert metadata.verification_rationale
    assert "verifier_stage" in metadata.verification_rationale
    assert stages == [body, "verifier_stage"]
    assert_verifier_wired(body_name=body, stages=stages)
    with pytest.raises(IncompatibleCompositionError, match="verifier_stage"):
        assert_verifier_wired(body_name=body, stages=[body])


def test_c3_stats_consultant_requires_tool_grounded_result_values() -> None:
    results: list[dict[str, Any]] = [
        {
            "name": "python_consult",
            "result": {
                "stdout": "statistic=2.5 p_value=0.03",
                "stderr": "",
                "exit_code": 0,
                "timed_out": False,
            },
        }
    ]
    backend = _stats_verifier_backend(results)
    assert backend('{"statistic": 2.5, "p_value": 0.03}', "").valid is True
    assert backend('{"statistic": 2.5, "p_value": 0.99}', "").valid is False
    failed = [{**results[0], "result": {**results[0]["result"], "exit_code": 1}}]
    assert _stats_verifier_backend(failed)('{"p_value": 0.03}', "").valid is False


def test_c3_scout_rederives_count_from_successful_cited_adds() -> None:
    results = [
        {"name": "fetch_url", "result": {"status": 200}},
        {"name": "scout_add", "result": {"result": "added"}},
        {"name": "scout_add", "result": {"result": "duplicate"}},
    ]
    backend = _scout_verifier_backend(results)
    assert backend("1", "").valid is True
    assert backend("2", "").valid is False
