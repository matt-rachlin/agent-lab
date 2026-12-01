"""Tests for the fresh-eval bridge (``lab.heddle.bundle.fresh_eval``).

NO real inference: the BFCL scorer (:func:`compute_bfcl_pass_rate`) and the DB-backed
``tool_choice`` resolver are MONKEYPATCHED to stub results. The tests pin:

* the pass-rate → ``tier_status`` mapping (pass / fail / incomplete) against a synthetic rate;
* the honest ``run_trust="validity_passed"`` + ``battery_verdict="inconclusive"`` ceiling;
* a present, deterministic ``run_config_hash``;
* end-to-end through :func:`run_report_card`: a ``valid`` certificate, the ``verified``
  promotion refused PURELY (no DB), and the deploy gate refusing the certified Bundle.
* the scorer's own aggregation (``call_litellm_chat`` + ``load_bfcl_tasks`` stubbed).
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

import httpx
import pytest
from lab.heddle.bundle import (
    AgentSystemBundle,
    BodyRef,
    ModelPolicy,
    run_report_card,
)
from lab.heddle.bundle import fresh_eval as fe
from lab.heddle.bundle.fresh_eval import BfclPassRate, FreshEvalSuiteRunner
from lab.heddle.bundle.registry import BundleRegistry, RegistryError

_CREATED = datetime(2026, 7, 21, 12, 0, 0, tzinfo=UTC)


def _bundle(**overrides: Any) -> AgentSystemBundle:
    fields: dict[str, Any] = {
        "name": "kimi-assistant",
        "version": 1,
        "created_at": _CREATED,
        "body": BodyRef(name="coder", version="0.4"),
        "model": ModelPolicy(default="kimi-k2.6-cloud", privacy_class="private-cloud-ok"),
    }
    fields.update(overrides)
    return AgentSystemBundle.declare(**fields)


def _stub_rate(pass_rate: float | None, *, n_graded: int = 8, n_infra: int = 0) -> BfclPassRate:
    n_passed = 0 if pass_rate is None else round(pass_rate * n_graded)
    return BfclPassRate(
        pass_rate=pass_rate,
        n_passed=n_passed,
        n_graded=0 if pass_rate is None else n_graded,
        n_infra_errors=n_infra,
        n_tasks=8,
        seeds=1,
    )


def _patch_scorer(
    monkeypatch: pytest.MonkeyPatch, rate: BfclPassRate, *, tool_choice: str = "auto"
) -> None:
    monkeypatch.setattr(fe, "_resolve_tool_choice", lambda model: tool_choice)
    monkeypatch.setattr(
        fe,
        "compute_bfcl_pass_rate",
        lambda **kwargs: rate,
    )


# ----- tier_status mapping from a synthetic pass-rate ----------------------- #


def test_pass_rate_above_floor_is_pass(monkeypatch: pytest.MonkeyPatch) -> None:
    # tier-1-deployable floor is 0.75; 0.80 clears it.
    _patch_scorer(monkeypatch, _stub_rate(0.80))
    report = FreshEvalSuiteRunner("tier-1-deployable").run(_bundle(), suite="bfcl-v3-ast")

    assert report.tier_status == "pass"
    assert report.run_trust == "validity_passed"
    assert report.battery_verdict == "inconclusive"
    assert report.run_config_hash is not None
    assert report.run_config_hash.startswith("cfg:")
    assert report.model == "kimi-k2.6-cloud"
    assert any("pass-rate 0.800" in a for a in report.axis_detail)


def test_pass_rate_below_floor_is_fail(monkeypatch: pytest.MonkeyPatch) -> None:
    _patch_scorer(monkeypatch, _stub_rate(0.50))
    report = FreshEvalSuiteRunner("tier-1-deployable").run(_bundle(), suite="bfcl-v3-ast")
    assert report.tier_status == "fail"
    assert report.run_trust == "validity_passed"


def test_no_graded_cells_is_incomplete(monkeypatch: pytest.MonkeyPatch) -> None:
    _patch_scorer(monkeypatch, _stub_rate(None, n_graded=0, n_infra=8))
    report = FreshEvalSuiteRunner("tier-1-deployable").run(_bundle(), suite="bfcl-v3-ast")
    assert report.tier_status == "incomplete"
    assert any("excluded 8 infra" in a for a in report.axis_detail)


def test_tier_0_floor_admits_lower_rate(monkeypatch: pytest.MonkeyPatch) -> None:
    # 0.65 fails tier-1 (0.75) but passes tier-0 (0.60) — the floor is tier-scoped.
    _patch_scorer(monkeypatch, _stub_rate(0.65))
    assert (
        FreshEvalSuiteRunner("tier-0-measured").run(_bundle(), suite="bfcl-v3-ast").tier_status
        == "pass"
    )
    assert (
        FreshEvalSuiteRunner("tier-1-deployable").run(_bundle(), suite="bfcl-v3-ast").tier_status
        == "fail"
    )


def test_unknown_tier_raises(monkeypatch: pytest.MonkeyPatch) -> None:
    _patch_scorer(monkeypatch, _stub_rate(0.9))
    with pytest.raises(ValueError, match="unknown tier"):
        FreshEvalSuiteRunner("tier-99-bogus").run(_bundle(), suite="bfcl-v3-ast")


def test_explicit_tool_choice_skips_db_resolver(monkeypatch: pytest.MonkeyPatch) -> None:
    # An explicit tool_choice must bypass the DB resolver entirely.
    def _boom(model: str) -> str:
        raise AssertionError("_resolve_tool_choice must not be called when tool_choice is set")

    monkeypatch.setattr(fe, "_resolve_tool_choice", _boom)
    monkeypatch.setattr(fe, "compute_bfcl_pass_rate", lambda **kwargs: _stub_rate(0.9))
    report = FreshEvalSuiteRunner("tier-1-deployable", tool_choice="auto").run(
        _bundle(), suite="bfcl-v3-ast"
    )
    assert report.tier_status == "pass"
    assert any("tool_choice='auto'" in a for a in report.axis_detail)


# ----- config hash: present + deterministic + sensitive --------------------- #


def test_config_hash_deterministic_and_param_sensitive() -> None:
    common: dict[str, Any] = {
        "model": "kimi-k2.6-cloud",
        "suite": "bfcl-v3-ast",
        "tier": "tier-1-deployable",
        "seeds": 1,
        "tool_choice": "auto",
        "categories": ("simple", "multiple"),
    }
    h1 = fe._run_config_hash(n_tasks=8, **common)
    h2 = fe._run_config_hash(n_tasks=8, **common)
    h3 = fe._run_config_hash(n_tasks=16, **common)
    assert h1 == h2
    assert h1 != h3


# ----- end-to-end through run_report_card (stub scorer, no DB) --------------- #


def test_report_card_mints_valid_cert_and_refuses_verified(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _patch_scorer(monkeypatch, _stub_rate(0.90))
    certified, outcome = run_report_card(
        _bundle(),
        suite="bfcl-v3-ast",
        runner=FreshEvalSuiteRunner("tier-1-deployable", tool_choice="auto"),
    )
    cert = certified.certificate
    assert cert is not None
    # Tier passed but the run is only validity_passed → 'valid' cert, not 'verified'.
    assert cert.trust_level == "valid"
    assert cert.verdict == "capable-but-not-deployable"
    # The verified promotion was attempted and REFUSED purely (battery verdict != 'holds'),
    # surfaced in axis_detail — never raised.
    assert any("refused" in a for a in outcome.axis_detail)


def test_deploy_gate_refuses_fresh_certified_bundle(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Any
) -> None:
    _patch_scorer(monkeypatch, _stub_rate(0.90))
    certified, _ = run_report_card(
        _bundle(),
        suite="bfcl-v3-ast",
        runner=FreshEvalSuiteRunner("tier-1-deployable", tool_choice="auto"),
    )
    reg = BundleRegistry(root=tmp_path)
    reg.register(certified)
    reg.promote(certified.address, "certified", evidence="row")
    # Deploy is refused: trust_level 'valid' != 'verified' (+ no real_drive / image_digest).
    with pytest.raises(RegistryError, match="deployable-evidence bar not cleared"):
        reg.promote(certified.address, "deployed")


# ----- compute_bfcl_pass_rate: aggregation (call + loader stubbed) ----------- #


def _tasks(n: int) -> list[Any]:
    return [
        fe._Task(
            input=f"q{i}",
            system="sys",
            tools=[{"type": "function", "function": {"name": "f", "parameters": {}}}],
            raw_functions=[{"name": "f"}],
            ground_truth=[{"f": {}}],
            category="simple",
        )
        for i in range(n)
    ]


def _grade_by_name(**kwargs: Any) -> dict[str, Any]:
    tcs = kwargs["tool_calls"]
    ok = bool(tcs) and tcs[0]["function"]["name"] == "f"
    return {"valid": ok}


def test_compute_pass_rate_aggregates(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(fe, "_load_round_robin", lambda n, cats: _tasks(4))
    monkeypatch.setattr(fe, "list_harnesses", list)  # unharnessed → call_litellm_chat

    # Deterministic per-task verdicts: first two "valid", last two not — plus one infra error.
    calls: dict[str, int] = {"n": 0}

    def _fake_call(**kwargs: Any) -> tuple[dict[str, Any], int]:
        i = calls["n"]
        calls["n"] += 1
        if i == 3:
            raise OSError("transport boom")
        name = "f" if i < 2 else "wrong"
        resp = {
            "choices": [
                {"message": {"tool_calls": [{"function": {"name": name, "arguments": "{}"}}]}}
            ]
        }
        return resp, 5

    monkeypatch.setattr(fe, "call_litellm_chat", _fake_call)
    monkeypatch.setattr(fe, "grade_bfcl_response", _grade_by_name)

    result = fe.compute_bfcl_pass_rate(
        model="kimi-k2.6-cloud", n_tasks=4, seeds=1, tool_choice="auto"
    )
    # 4 tasks: idx0,1 pass; idx2 fail; idx3 infra-error (excluded) → 2/3 graded.
    assert result.n_graded == 3
    assert result.n_passed == 2
    assert result.n_infra_errors == 1
    assert result.pass_rate == pytest.approx(2 / 3)


@pytest.mark.parametrize(
    "exc",
    [
        httpx.ReadTimeout("boom"),
        httpx.ConnectError("refused"),
        httpx.HTTPStatusError(
            "429", request=httpx.Request("POST", "http://x"), response=httpx.Response(429)
        ),
    ],
)
def test_httpx_errors_count_as_infra_not_crash(
    monkeypatch: pytest.MonkeyPatch, exc: httpx.HTTPError
) -> None:
    # The MUST fix: httpx.HTTPError subclasses (Timeout/Connect/HTTPStatus) are NOT OSError,
    # so before the fix a proxy 429/500/407 or a mid-eval timeout PROPAGATED out and crashed
    # the whole certification. They must now be caught, tallied as infra, and EXCLUDED from
    # the denominator — never raised.
    monkeypatch.setattr(fe, "_load_round_robin", lambda n, cats: _tasks(3))
    monkeypatch.setattr(fe, "list_harnesses", list)

    calls: dict[str, int] = {"n": 0}

    def _fake_call(**kwargs: Any) -> tuple[dict[str, Any], int]:
        i = calls["n"]
        calls["n"] += 1
        if i == 0:
            raise exc  # first cell: an httpx transport/HTTP fault
        resp = {
            "choices": [
                {"message": {"tool_calls": [{"function": {"name": "f", "arguments": "{}"}}]}}
            ]
        }
        return resp, 5

    monkeypatch.setattr(fe, "call_litellm_chat", _fake_call)
    monkeypatch.setattr(fe, "grade_bfcl_response", _grade_by_name)

    # Must NOT raise: the httpx fault is caught and excluded.
    result = fe.compute_bfcl_pass_rate(
        model="kimi-k2.6-cloud", n_tasks=3, seeds=1, tool_choice="auto"
    )
    assert result.n_infra_errors == 1
    assert result.n_graded == 2  # the httpx-errored cell is excluded from the denominator
    assert result.n_passed == 2
    assert result.pass_rate == pytest.approx(1.0)


def test_harnessed_model_routes_via_harness(monkeypatch: pytest.MonkeyPatch) -> None:
    # The SHOULD fix: a model in list_harnesses() must go through call_via_harness (native
    # decoding-surface knobs), NOT the plain call_litellm_chat path — else the F-037 prose
    # confound drags a harnessed reasoning model to 0 and diverges from the real battery.
    from lab.platform.model_harness import ParsedResponse, ToolCall

    monkeypatch.setattr(fe, "_load_round_robin", lambda n, cats: _tasks(2))
    monkeypatch.setattr(fe, "list_harnesses", lambda: ["glm-5.2-cloud"])
    monkeypatch.setattr(fe, "get_harness", lambda name: object())

    routed: dict[str, int] = {"harness": 0, "plain": 0}

    def _fake_harness(**kwargs: Any) -> tuple[ParsedResponse, float]:
        routed["harness"] += 1
        parsed = ParsedResponse(
            content="",
            reasoning="",
            tool_calls=(ToolCall(id="c1", name="f", arguments="{}"),),
            finish_reason="tool_calls",
        )
        return parsed, 1.0

    def _boom_plain(**kwargs: Any) -> tuple[dict[str, Any], int]:
        routed["plain"] += 1
        raise AssertionError("harnessed model must NOT take the call_litellm_chat path")

    monkeypatch.setattr(fe, "call_via_harness", _fake_harness)
    monkeypatch.setattr(fe, "call_litellm_chat", _boom_plain)
    monkeypatch.setattr(fe, "grade_bfcl_response", _grade_by_name)

    result = fe.compute_bfcl_pass_rate(
        model="glm-5.2-cloud", n_tasks=2, seeds=1, tool_choice="required"
    )
    assert routed == {"harness": 2, "plain": 0}
    assert result.n_graded == 2
    assert result.n_passed == 2


def test_unharnessed_kimi_takes_plain_path(monkeypatch: pytest.MonkeyPatch) -> None:
    # kimi-k2.6-cloud is unharnessed → its 0.25 real number is on the plain path (unchanged).
    monkeypatch.setattr(fe, "_load_round_robin", lambda n, cats: _tasks(1))
    monkeypatch.setattr(fe, "list_harnesses", lambda: ["glm-5.2-cloud", "gpt-oss-120b-cloud"])

    routed: dict[str, int] = {"plain": 0}

    def _fake_call(**kwargs: Any) -> tuple[dict[str, Any], int]:
        routed["plain"] += 1
        return {
            "choices": [
                {"message": {"tool_calls": [{"function": {"name": "f", "arguments": "{}"}}]}}
            ]
        }, 5

    def _boom_harness(**kwargs: Any) -> tuple[Any, float]:
        raise AssertionError("unharnessed kimi must NOT route via the harness")

    monkeypatch.setattr(fe, "call_litellm_chat", _fake_call)
    monkeypatch.setattr(fe, "call_via_harness", _boom_harness)
    monkeypatch.setattr(fe, "grade_bfcl_response", _grade_by_name)

    result = fe.compute_bfcl_pass_rate(
        model="kimi-k2.6-cloud", n_tasks=1, seeds=1, tool_choice="auto"
    )
    assert routed["plain"] == 1
    assert result.n_passed == 1
