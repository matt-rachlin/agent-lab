"""Unit tests for `lab.analyze.attribution._classify` — the EXP-018 H4
attribution rule table. No DB; pure rule evaluation against synthetic
stage_outputs.
"""

from __future__ import annotations

from lab.analyze.attribution import _classify

# Each test asserts (attrib, rule_fired) for one row of the rule table.


def test_rule1_stage_error_researcher() -> None:
    assert _classify(
        pipeline_ok=False,
        error_stage_name="researcher",
        stage_outputs=None,
        eval_passed=None,
    ) == ("researcher", "stage_error_researcher")


def test_rule2_stage_error_verifier() -> None:
    assert _classify(
        pipeline_ok=False,
        error_stage_name="verifier",
        stage_outputs=None,
        eval_passed=None,
    ) == ("verifier", "stage_error_verifier")


def test_rule3_stage_error_unknown() -> None:
    assert _classify(
        pipeline_ok=False,
        error_stage_name=None,
        stage_outputs=None,
        eval_passed=None,
    ) == ("unknown", "stage_error_unknown")
    assert _classify(
        pipeline_ok=False,
        error_stage_name="some-other-stage",
        stage_outputs=None,
        eval_passed=None,
    ) == ("unknown", "stage_error_unknown")


def test_rule4_clean_success_no_label() -> None:
    assert _classify(
        pipeline_ok=True,
        error_stage_name=None,
        stage_outputs=[{"citations": ["x"]}, {"verified_citations": ["x"]}],
        eval_passed=True,
    ) == (None, None)


def test_rule5a_no_researcher_citations() -> None:
    assert _classify(
        pipeline_ok=True,
        error_stage_name=None,
        stage_outputs=[{"citations": []}, {"verified_citations": []}],
        eval_passed=False,
    ) == ("researcher", "no_researcher_citations")


def test_rule5b_verifier_stripped_all() -> None:
    assert _classify(
        pipeline_ok=True,
        error_stage_name=None,
        stage_outputs=[{"citations": ["https://x"]}, {"verified_citations": []}],
        eval_passed=False,
    ) == ("verifier", "verifier_stripped_all_citations")


def test_rule5c_mixed_grounding_eval_failed() -> None:
    # Fallback: both stages produced citations and non-trivial answers, no
    # "Verification note:" marker — the bucket name is preserved verbatim
    # so historical (pre-v2) analyses stay comparable.
    assert _classify(
        pipeline_ok=True,
        error_stage_name=None,
        stage_outputs=[
            {"citations": ["https://x"], "answer": "Foo is a thing."},
            {
                "verified_citations": ["https://x"],
                "verified_answer": "Foo is a thing.",
            },
        ],
        eval_passed=False,
    ) == ("both", "mixed_grounding_eval_failed")


def test_rule5c_i_joint_omission() -> None:
    """v2 sub-rule (2026-06-18, F-031 followup): both researcher.answer AND
    verifier.verified_answer are empty / whitespace-only. The pipeline ran
    clean, both stages emitted citation lists, but neither produced any
    grounded prose — a genuine compositional failure."""
    assert _classify(
        pipeline_ok=True,
        error_stage_name=None,
        stage_outputs=[
            {"citations": ["https://x"], "answer": "   "},
            {"verified_citations": ["https://x"], "verified_answer": ""},
        ],
        eval_passed=False,
    ) == ("both", "joint_omission")


def test_rule5c_ii_researcher_omits() -> None:
    """v2 sub-rule (2026-06-18, F-031 followup): researcher.answer is empty /
    whitespace-only, but the verifier produced a non-empty verified_answer.
    The researcher gave the verifier nothing useful; the verifier still
    synthesized something."""
    assert _classify(
        pipeline_ok=True,
        error_stage_name=None,
        stage_outputs=[
            {"citations": ["https://x"], "answer": ""},
            {
                "verified_citations": ["https://x"],
                "verified_answer": "Based on the source, foo is a thing.",
            },
        ],
        eval_passed=False,
    ) == ("both", "researcher_omits")


def test_rule5c_iii_verifier_note_overshadowed() -> None:
    """v2 sub-rule (2026-06-18, F-031 followup): verifier.verified_answer
    contains the literal "Verification note:" marker. This is the v3
    verifier's appended note that EXP-030 v4 will suppress / restructure."""
    verified = (
        "Foo is a thing per [1].\n\n"
        "Verification note: I audited [1] via quote() and it stands. "
        "[2] was unverified by quote()."
    )
    assert _classify(
        pipeline_ok=True,
        error_stage_name=None,
        stage_outputs=[
            {"citations": ["https://x"], "answer": "Foo is a thing per [1]."},
            {
                "verified_citations": ["https://x"],
                "verified_answer": verified,
            },
        ],
        eval_passed=False,
    ) == ("both", "verifier_note_overshadowed")


def test_rule5c_subrule_priority_joint_before_omits() -> None:
    """When both researcher and verifier are empty, joint_omission wins
    over researcher_omits — researcher_omits requires the verifier to have
    synthesized something."""
    assert _classify(
        pipeline_ok=True,
        error_stage_name=None,
        stage_outputs=[
            {"citations": ["https://x"], "answer": ""},
            {"verified_citations": ["https://x"], "verified_answer": "   "},
        ],
        eval_passed=False,
    ) == ("both", "joint_omission")


def test_rule5c_subrule_priority_researcher_omits_before_note() -> None:
    """researcher_omits wins over verifier_note_overshadowed: if the
    researcher gave nothing, the failure is upstream of the verifier note."""
    verified = "Based on the source, foo is a thing.\n\nVerification note: ..."
    assert _classify(
        pipeline_ok=True,
        error_stage_name=None,
        stage_outputs=[
            {"citations": ["https://x"], "answer": ""},
            {
                "verified_citations": ["https://x"],
                "verified_answer": verified,
            },
        ],
        eval_passed=False,
    ) == ("both", "researcher_omits")


def test_rule5d_insufficient_stage_outputs() -> None:
    # None
    assert _classify(
        pipeline_ok=True,
        error_stage_name=None,
        stage_outputs=None,
        eval_passed=False,
    ) == ("unknown", "insufficient_stage_outputs")
    # Single-element list (no verifier stage)
    assert _classify(
        pipeline_ok=True,
        error_stage_name=None,
        stage_outputs=[{"citations": ["x"]}],
        eval_passed=False,
    ) == ("unknown", "insufficient_stage_outputs")


def test_eval_passed_none_is_treated_as_not_passed() -> None:
    """When the eval didn't run / was skipped, we don't claim 'clean success'.
    Rule 4 only fires on `eval_passed is True`; everything else falls through
    to rule 5's analysis."""
    out = _classify(
        pipeline_ok=True,
        error_stage_name=None,
        stage_outputs=[{"citations": []}, {"verified_citations": []}],
        eval_passed=None,
    )
    assert out == ("researcher", "no_researcher_citations")
