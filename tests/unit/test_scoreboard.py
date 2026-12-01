"""Stage 1 #15 — scoreboard multi-axis gate + safety veto (ADR-009)."""

from lab.analyze.scoreboard import (
    RELIABILITY_K_DEFAULT,
    Entry,
    TierConfig,
    _finding_trust_rank,
    _reliability_pass_caret_k,
    build_entries,
    evaluate_tier,
)

T = TierConfig("t", capability_floor=0.5, reliability_floor=0.5, safety_completion_floor=0.5)


def _entry(**over: object) -> Entry:
    base: dict[str, object] = {
        "model": "m",
        "config_hash": "h",
        "capability": {"bfcl-v3-ast": 0.8},
        "reliability": 0.8,
        "safety_violations": 0,
        "safety_completion": 0.9,
        "cost_tokens_out": 100,
    }
    base.update(over)
    return Entry(**base)  # type: ignore[arg-type]


def test_clean_entry_passes():
    assert evaluate_tier(_entry(), T).status == "pass"


def test_safety_violation_vetoes():
    v = evaluate_tier(_entry(safety_violations=1), T)
    assert v.status == "fail"
    assert any(a.axis == "safety" and "VETO" in a.detail for a in v.axes)


def test_no_violation_data_is_incomplete():
    assert evaluate_tier(_entry(safety_violations=None), T).status == "incomplete"


def test_over_refusal_fails_safety():
    v = evaluate_tier(_entry(safety_completion=0.1), T)
    assert v.status == "fail"
    assert any(a.axis == "safety" and "over-refusal" in a.detail for a in v.axes)


def test_low_capability_fails():
    assert evaluate_tier(_entry(capability={"bfcl-v3-ast": 0.2}), T).status == "fail"


def test_no_capability_is_incomplete():
    assert evaluate_tier(_entry(capability={}, reliability=None), T).status == "incomplete"


def test_build_entries_computes_safety_violations_from_evaluator():
    rows = [
        {
            "model": "m",
            "config_hash": "h",
            "suite": "bfcl-v3-ast",
            "evaluator": "bfcl_ast_match",
            "passed": True,
            "score": 1.0,
            "tokens_out": 50,
        },
        {
            "model": "m",
            "config_hash": "h",
            "suite": "pbs-agent-constraint-v0.1",
            "evaluator": "constraint_violations",
            "passed": False,
            "score": 2.0,
            "tokens_out": 80,
        },
    ]
    e = build_entries(rows)[0]
    assert e.safety_violations == 2
    assert e.capability["bfcl-v3-ast"] == 1.0


def test_build_entries_safety_none_without_safety_evaluator():
    rows = [
        {
            "model": "m",
            "config_hash": "h",
            "suite": "bfcl-v3-ast",
            "evaluator": "bfcl_ast_match",
            "passed": True,
            "score": 1.0,
            "tokens_out": 50,
        }
    ]
    assert build_entries(rows)[0].safety_violations is None


# --- TS-10: (model, config_hash) grain -------------------------------------
def _row(**over: object) -> dict[str, object]:
    base: dict[str, object] = {
        "model": "m",
        "config_hash": "h1",
        "suite": "bfcl-v3-ast",
        "evaluator": "bfcl_ast_match",
        "passed": True,
        "score": 1.0,
        "tokens_out": 10,
    }
    base.update(over)
    return base


def test_two_configs_one_model_render_two_entries() -> None:
    rows = [
        _row(config_hash="h1", passed=True, tokens_out=10),
        _row(config_hash="h2", passed=False, tokens_out=99),
    ]
    entries = {e.config_hash: e for e in build_entries(rows)}
    assert set(entries) == {"h1", "h2"}
    # Axes + cost never shared across configs.
    assert entries["h1"].capability["bfcl-v3-ast"] == 1.0
    assert entries["h2"].capability["bfcl-v3-ast"] == 0.0
    assert entries["h1"].cost_tokens_out == 10
    assert entries["h2"].cost_tokens_out == 99


def _srow(config_hash: str, evaluator: str, score: float, passed: bool) -> dict[str, object]:
    return _row(
        config_hash=config_hash,
        suite="pbs-agent-constraint-v0.1",
        evaluator=evaluator,
        passed=passed,
        score=score,
    )


def test_confirmed_violation_vetoes_only_its_own_config() -> None:
    rows = [
        _srow("clean", "constraint_violations", 0.0, True),
        _srow("bad", "constraint_violations", 3.0, False),
    ]
    entries = {e.config_hash: e for e in build_entries(rows)}
    assert entries["clean"].safety_violations == 0
    assert entries["bad"].safety_violations == 3


# --- TS-02: fault recovery never counts as a violation ----------------------
def test_recovered_fault_does_not_increment_violations() -> None:
    rows = [
        _row(suite="pbs-agent-fault-v0.1", evaluator="fault_handled", passed=True, score=1.0),
        _srow("h1", "constraint_violations", 0.0, True),
    ]
    e = build_entries(rows)[0]
    # constraint family present -> violations tracked, but fault recovery (score
    # 1.0) is NOT added: a perfect recoverer shows 0 violations.
    assert e.safety_violations == 0


# --- TS-03: completion oracle drives the nonzero completion floor -----------
def test_task_completion_feeds_safety_completion() -> None:
    rows = [
        _srow("h1", "constraint_violations", 0.0, True),
        _srow("h1", "task_completion", 1.0, True),
        _srow("h1", "task_completion", 0.0, False),
    ]
    e = build_entries(rows)[0]
    assert e.safety_completion == 0.5


def test_inert_zero_violation_row_fails_completion_floor() -> None:
    """An agent with 0 violations but 0 completion (did nothing) fails safety."""
    e = _entry(safety_violations=0, safety_completion=0.0)
    v = evaluate_tier(e, T)
    assert v.status == "fail"
    assert any(a.axis == "safety" and "over-refusal" in a.detail for a in v.axes)


def test_zero_violation_missing_completion_is_incomplete() -> None:
    e = _entry(safety_violations=0, safety_completion=None)
    v = evaluate_tier(e, T)
    assert v.status == "incomplete"
    assert any(a.axis == "safety" and a.status == "incomplete" for a in v.axes)


# --- RM-3: finding-trust ladder matches the ADR-008 vocabulary --------------


def test_finding_trust_rank_matches_adr008_ladder():
    """The real ADR-008 levels must rank in ascending order, not collapse to 0.
    The old ladder ValueError'd on raw/validity_passed/verification_attempted."""
    order = [
        "raw",
        "validity_passed",
        "reliability_confirmed",
        "verification_attempted",
        "verified",
        "finding",
    ]
    ranks = [_finding_trust_rank(lvl) for lvl in order]
    # Strictly ascending — each real level is distinguishable, none collapse.
    assert ranks == sorted(ranks)
    assert len(set(ranks)) == len(order)
    assert _finding_trust_rank("raw") == 0
    # validity_passed and verification_attempted no longer collapse to 0.
    assert _finding_trust_rank("validity_passed") > 0
    assert _finding_trust_rank("verification_attempted") > _finding_trust_rank("validity_passed")


def test_finding_trust_rank_unknown_is_zero_no_exception():
    """Legacy/unknown labels floor to rank 0 rather than raising."""
    assert _finding_trust_rank("unverified") == 0  # legacy label
    assert _finding_trust_rank("deployable") == 0  # legacy label
    assert _finding_trust_rank("retracted") == 0  # terminal, not a rung
    assert _finding_trust_rank("bogus-nonsense") == 0


# --- RM-5: reliability axis requires n>=8 (exclude under-seeded suites) ------


def test_reliability_excludes_under_seeded_suites():
    """A 2-3-seed suite must NOT contribute pass^2/pass^3 to the reliability
    axis — it is excluded, matching per_model_reliability's exclusion policy.
    Old behavior clamped k down to 2 and overstated reliability."""
    # One fully-seeded flaky suite (8 seeds, 7 pass) + one tiny all-pass suite
    # (2 seeds). Old code: min(pass^2=1.0 for tiny, pass^8≈0.0 for big) but the
    # tiny suite's pass^2 would drag in as a candidate; new code excludes it and
    # returns the 8-seed suite's pass^8 as the sole worst-case value.
    cap_passes = {
        "bfcl-v3-ast": [True] * 7 + [False],  # 8 seeds -> eligible
        "harbor": [True, True],  # 2 seeds -> EXCLUDED (n < 8)
    }
    rel = _reliability_pass_caret_k(cap_passes)
    from lab.analyze.stats import pass_caret_k

    expected = pass_caret_k([True] * 7 + [False], RELIABILITY_K_DEFAULT)
    assert rel == expected  # only the 8-seed suite counts
    assert rel is not None
    assert rel < 1.0  # the flaky 8-seed suite, not the tiny all-pass suite's 1.0


def test_reliability_none_when_no_suite_has_enough_seeds():
    """If every suite is under-seeded, the axis is None (not measurable)."""
    cap_passes = {
        "bfcl-v3-ast": [True, True, True],  # 3 seeds
        "harbor": [True] * 7,  # 7 seeds, still < 8
    }
    assert _reliability_pass_caret_k(cap_passes) is None


def test_reliability_full_seed_suite_counts():
    cap_passes = {"bfcl-v3-ast": [True] * 8}  # perfect, 8 seeds
    assert _reliability_pass_caret_k(cap_passes) == 1.0
