"""Tests for cost/latency/quality-aware model selection (roadmap §63).

Two layers:

* :class:`Test_select_model` drives the pure core over faithful fixtures — the
  fixture profiles mirror real box routes (a $0 local SGLang lane, local Ollama
  workhorses, cloud gpt-oss / kimi) so each scenario proves a real selection
  rule: cheapest-that-meets-the-bar, local-first, cloud fallback, cost cap,
  capability gate, certification gate, quality/latency fail-closed.
* :class:`Test_real_catalog` parses the *actual* ``conf/serving/litellm-config.yaml``
  in this worktree (real config data — no DB) and proves the real routes flow
  through ``build_profiles`` + ``select_model`` correctly.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

_PACKAGES = Path(__file__).resolve().parents[2]
sys.path[:0] = [
    str(_PACKAGES / "lab-platform" / "src"),
    str(_PACKAGES / "lab-observability" / "src"),
    str(_PACKAGES / "lab-core" / "src"),
]

from lab.platform.model_select import (  # noqa: E402
    _POLICY_REASON,
    _SELECT_ACTOR,
    ModelProfile,
    Selection,
    TaskRequirements,
    _policy_for,
    _synthetic_catalog,
    build_profiles,
    canonical_capabilities,
    select_model,
)
from lab.platform.route_policy import (  # noqa: E402
    RoutePolicyViolation,
    WorkloadContext,
    resolve_route,
)
from lab.platform.serving_catalog import (  # noqa: E402
    ServingCatalog,
    ServingCatalogError,
    load_serving_catalog,
)


# --------------------------------------------------------------------------- #
# Faithful fixture: five routes mirroring the real box roster.                 #
# --------------------------------------------------------------------------- #
def _roster() -> list[ModelProfile]:
    return [
        # Uncertified $0 local SGLang throughput lane (qwen3-4b-awq).
        ModelProfile(
            model_id="qwen3-4b-awq",
            is_local=True,
            tier=0,
            engine="sglang",
            enabled=True,
            certified=False,
            input_cost_per_token=0.0,
            output_cost_per_token=0.0,
            capabilities=frozenset({"tool_call"}),
            context_max=40960,
            vram_gb=7.0,
            quality=0.55,
            median_latency_ms=400,
        ),
        # Certified $0 local workhorse, strong tool-calling (qwen3-14b-q4).
        ModelProfile(
            model_id="qwen3-14b-q4",
            is_local=True,
            tier=0,
            engine="llama-swap",
            enabled=True,
            certified=True,
            input_cost_per_token=0.0,
            output_cost_per_token=0.0,
            capabilities=frozenset({"tool_call", "reasoning", "json"}),
            context_max=40960,
            vram_gb=9.0,
            quality=0.91,
            median_latency_ms=2200,
        ),
        # Certified $0 local, smaller/faster, no vision (llama3.1-8b-q4).
        ModelProfile(
            model_id="llama3.1-8b-q4",
            is_local=True,
            tier=0,
            engine="ollama",
            enabled=True,
            certified=True,
            input_cost_per_token=0.0,
            output_cost_per_token=0.0,
            capabilities=frozenset({"tool_call"}),
            context_max=131072,
            vram_gb=5.0,
            quality=0.62,
            median_latency_ms=900,
        ),
        # Cheap certified cloud, big context, tool+reasoning (gpt-oss-120b-cloud).
        ModelProfile(
            model_id="gpt-oss-120b-cloud",
            is_local=False,
            tier=1,
            engine="ollama-cloud",
            enabled=True,
            certified=True,
            input_cost_per_token=2e-07,
            output_cost_per_token=8e-07,
            capabilities=frozenset({"tool_call", "reasoning", "json", "web_search"}),
            context_max=131072,
            vram_gb=None,
            quality=0.88,
            median_latency_ms=6000,
        ),
        # Pricier certified cloud reasoning oracle (kimi-k2.6-cloud).
        ModelProfile(
            model_id="kimi-k2.6-cloud",
            is_local=False,
            tier=1,
            engine="ollama-cloud",
            enabled=True,
            certified=True,
            input_cost_per_token=6e-07,
            output_cost_per_token=2.5e-06,
            capabilities=frozenset({"tool_call", "reasoning", "web_search"}),
            context_max=262144,
            vram_gb=None,
            quality=0.93,
            median_latency_ms=9000,
        ),
    ]


class Test_select_model:
    def test_default_prefers_best_local_at_zero_cost(self) -> None:
        """No constraints beyond a tool_call need → the best certified local $0
        route wins (quality tiebreak among $0 locals; uncertified lane excluded)."""
        sel = select_model(TaskRequirements(capabilities=frozenset({"tool_call"})), _roster())
        assert sel.chosen == "qwen3-14b-q4"
        assert sel.is_fallback is False
        assert sel.est_cost_usd == 0.0
        assert sel.profile is not None
        assert sel.profile.is_local

    def test_certification_gate_excludes_uncertified_sglang_lane(self) -> None:
        """qwen3-4b-awq (uncertified) is refused by default; it becomes an
        eligible candidate only when require_certified=False."""
        default = select_model(TaskRequirements(), _roster())
        assert default.chosen != "qwen3-4b-awq"
        rej = {c.profile.model_id: c.reason for c in default.considered if not c.eligible}
        assert "not certified" in rej["qwen3-4b-awq"]

        relaxed = select_model(TaskRequirements(require_certified=False), _roster())
        awq = next(c for c in relaxed.considered if c.profile.model_id == "qwen3-4b-awq")
        assert awq.eligible  # cert gate lifted → now a real candidate

    def test_high_quality_bar_forces_cloud_fallback(self) -> None:
        """min_quality above every local route's measured score empties the local
        pool → fall back to cloud, choosing the cheapest cloud that clears it."""
        sel = select_model(TaskRequirements(min_quality=0.92), _roster())
        assert sel.chosen == "kimi-k2.6-cloud"  # only cloud route >= 0.92
        assert sel.is_fallback is True
        assert sel.profile is not None
        assert not sel.profile.is_local

    def test_cheapest_cloud_that_meets_bar(self) -> None:
        """A capability only the cloud routes advertise (web_search) empties the
        local pool → the CHEAPER cloud route (gpt-oss) wins over higher-quality
        kimi, proving cheapest-that-meets-the-bar within the cloud pool."""
        sel = select_model(
            TaskRequirements(capabilities=frozenset({"web_search"}), min_quality=0.80),
            _roster(),
        )
        assert sel.chosen == "gpt-oss-120b-cloud"
        assert sel.is_fallback is True

    def test_vision_capability_gate(self) -> None:
        """No route advertises vision → nothing eligible, chosen is None with a
        transparent rationale."""
        sel = select_model(TaskRequirements(capabilities=frozenset({"vision"})), _roster())
        assert sel.chosen is None
        assert not sel.found
        assert "no eligible route" in sel.rationale

    def test_context_window_floor_excludes_short_context(self) -> None:
        """A 200k-context task excludes the 40k/131k locals; kimi (262k) is the
        only route that fits → cloud fallback on context, not quality."""
        sel = select_model(
            TaskRequirements(min_context_tokens=200000, capabilities=frozenset({"tool_call"})),
            _roster(),
        )
        assert sel.chosen == "kimi-k2.6-cloud"
        assert sel.is_fallback is True

    def test_cost_cap_excludes_expensive_cloud(self) -> None:
        """With no local eligible (quality bar) and a tight cost cap, the pricier
        cloud route is filtered and the cheaper one is chosen."""
        # 1000 in + 512 out: gpt-oss = 1000*2e-7 + 512*8e-7 = 0.0006096
        #                     kimi    = 1000*6e-7 + 512*2.5e-6 = 0.00188
        reqs = TaskRequirements(capabilities=frozenset({"web_search"}), cost_cap_usd=0.001)
        sel = select_model(reqs, _roster())
        assert sel.chosen == "gpt-oss-120b-cloud"
        kimi = next(c for c in sel.considered if c.profile.model_id == "kimi-k2.6-cloud")
        assert not kimi.eligible
        assert "cap" in kimi.reason

    def test_cost_cap_can_leave_nothing(self) -> None:
        """A cloud-only capability + a cost cap below every cloud route → no
        eligible route at all (no local has the capability)."""
        sel = select_model(
            TaskRequirements(capabilities=frozenset({"web_search"}), cost_cap_usd=0.0001),
            _roster(),
        )
        assert sel.chosen is None

    def test_latency_budget_fail_closed_on_unmeasured(self) -> None:
        """A route with no measured latency cannot clear a latency budget."""
        roster = _roster()
        roster.append(
            ModelProfile(
                model_id="mystery-local",
                is_local=True,
                tier=0,
                engine="ollama",
                enabled=True,
                certified=True,
                input_cost_per_token=0.0,
                output_cost_per_token=0.0,
                capabilities=frozenset({"tool_call"}),
                context_max=40960,
                quality=0.99,  # would win on quality...
                median_latency_ms=None,  # ...but has no measured latency
            )
        )
        sel = select_model(
            TaskRequirements(latency_budget_ms=1500, capabilities=frozenset({"tool_call"})),
            roster,
        )
        # mystery-local excluded (unmeasured); of measured <=1500ms certified
        # locals (llama3.1-8b-q4 @900), it wins.
        assert sel.chosen == "llama3.1-8b-q4"
        mystery = next(c for c in sel.considered if c.profile.model_id == "mystery-local")
        assert not mystery.eligible
        assert "no measured latency" in mystery.reason

    def test_local_first_false_still_prefers_zero_cost_but_no_fallback_flag(self) -> None:
        """With local_first=False local still wins on $0 cost, but the choice is
        not marked a fallback (it competed on equal footing)."""
        sel = select_model(
            TaskRequirements(local_first=False, capabilities=frozenset({"tool_call"})),
            _roster(),
        )
        assert sel.chosen == "qwen3-14b-q4"
        assert sel.is_fallback is False

    def test_disabled_route_never_selected(self) -> None:
        roster = [
            ModelProfile(
                model_id="disabled-local",
                is_local=True,
                tier=0,
                engine="ollama",
                enabled=False,
                certified=True,
                input_cost_per_token=0.0,
                output_cost_per_token=0.0,
                capabilities=frozenset({"tool_call"}),
                context_max=40960,
                quality=0.99,
            ),
            _roster()[3],  # gpt-oss-120b-cloud
        ]
        sel = select_model(TaskRequirements(capabilities=frozenset({"tool_call"})), roster)
        assert sel.chosen == "gpt-oss-120b-cloud"
        assert sel.is_fallback is True

    def test_rationale_and_audit_trail_present(self) -> None:
        sel = select_model(TaskRequirements(capabilities=frozenset({"tool_call"})), _roster())
        assert "qwen3-14b-q4" in sel.rationale
        assert "local" in sel.rationale
        assert len(sel.considered) == len(_roster())
        # Every considered candidate carries a reason string.
        assert all(c.reason for c in sel.considered)

    # --- bug-fix regressions (coordinator live-DB feedback) ----------------- #
    def test_zero_quality_bar_is_no_bar(self) -> None:
        """min_quality=0.0 must mean 'no quality bar' — an unmeasured model must
        NOT be fail-closed out (fail-closed applies only to a POSITIVE bar)."""
        roster = _roster()
        roster.append(
            ModelProfile(
                model_id="unmeasured-local",
                is_local=True,
                tier=0,
                engine="ollama",
                enabled=True,
                certified=True,
                input_cost_per_token=0.0,
                output_cost_per_token=0.0,
                capabilities=frozenset({"tool_call"}),
                context_max=40960,
                quality=None,  # never measured
            )
        )
        # 0.0 bar: unmeasured-local stays eligible.
        sel0 = select_model(
            TaskRequirements(min_quality=0.0, capabilities=frozenset({"tool_call"})), roster
        )
        um = next(c for c in sel0.considered if c.profile.model_id == "unmeasured-local")
        assert um.eligible
        # A POSITIVE bar still fail-closes the unmeasured model.
        selp = select_model(
            TaskRequirements(min_quality=0.5, capabilities=frozenset({"tool_call"})), roster
        )
        um2 = next(c for c in selp.considered if c.profile.model_id == "unmeasured-local")
        assert not um2.eligible
        assert "no verified quality" in um2.reason

    def test_zero_latency_budget_is_no_bar(self) -> None:
        """latency_budget_ms=0 (and None) must mean 'no latency budget'."""
        roster = _roster()
        roster.append(
            ModelProfile(
                model_id="nolatency-local",
                is_local=True,
                tier=0,
                engine="ollama",
                enabled=True,
                certified=True,
                input_cost_per_token=0.0,
                output_cost_per_token=0.0,
                capabilities=frozenset({"tool_call"}),
                context_max=40960,
                median_latency_ms=None,
            )
        )
        sel = select_model(
            TaskRequirements(latency_budget_ms=0, capabilities=frozenset({"tool_call"})), roster
        )
        nl = next(c for c in sel.considered if c.profile.model_id == "nolatency-local")
        assert nl.eligible

    def test_capability_synonyms_normalize(self) -> None:
        """A task asking for 'tools'/'function_calling' matches a model tagged
        'tool_call' (and vice versa)."""
        assert canonical_capabilities({"tools"}) == frozenset({"tool_call"})
        assert canonical_capabilities({"function_calling"}) == frozenset({"tool_call"})
        assert canonical_capabilities({"coding"}) == frozenset({"code"})
        roster = [
            ModelProfile(
                model_id="tagged-tool_call",
                is_local=True,
                tier=0,
                engine="ollama",
                enabled=True,
                certified=True,
                input_cost_per_token=0.0,
                output_cost_per_token=0.0,
                capabilities=frozenset({"tool_call"}),  # canonical tag
                context_max=40960,
                quality=0.80,
            )
        ]
        # Task uses the 'tools' synonym → must still match.
        sel = select_model(TaskRequirements(capabilities=frozenset({"tools"})), roster)
        assert sel.chosen == "tagged-tool_call"
        cand = sel.considered[0]
        assert cand.eligible
        assert not cand.low_confidence

    def test_empty_capabilities_not_excluded_but_low_confidence(self) -> None:
        """A model with NO registry capability tags is unknown, not incapable: it
        stays eligible (flagged low-confidence) and ranks BELOW a model that
        explicitly declares the required capability at the same $0 cost."""
        roster = [
            ModelProfile(
                model_id="untagged-local",
                is_local=True,
                tier=0,
                engine="ollama",
                enabled=True,
                certified=True,
                input_cost_per_token=0.0,
                output_cost_per_token=0.0,
                capabilities=frozenset(),  # empty — the real sparse case
                context_max=40960,
                quality=0.95,  # higher quality, but unconfirmed capability
            ),
            ModelProfile(
                model_id="declared-local",
                is_local=True,
                tier=0,
                engine="ollama",
                enabled=True,
                certified=True,
                input_cost_per_token=0.0,
                output_cost_per_token=0.0,
                capabilities=frozenset({"tool_call"}),
                context_max=40960,
                quality=0.70,
            ),
        ]
        sel = select_model(TaskRequirements(capabilities=frozenset({"tool_call"})), roster)
        # Both eligible, but the model that DECLARES the capability wins over the
        # untagged (low-confidence) one despite lower quality.
        untagged = next(c for c in sel.considered if c.profile.model_id == "untagged-local")
        assert untagged.eligible
        assert untagged.low_confidence
        assert sel.chosen == "declared-local"
        # If the declared one is gone, the untagged model is still selectable.
        sel2 = select_model(TaskRequirements(capabilities=frozenset({"tool_call"})), roster[:1])
        assert sel2.chosen == "untagged-local"
        assert "UNCONFIRMED" in sel2.rationale


class Test_admission_delegates_to_route_policy:
    """Prove model_select's admission is route_policy's admission — the whole
    point of the consolidation. model_select no longer re-derives the disabled /
    certified / tier / cost / local-only / frontier filters; it calls the SAME
    fail-closed resolver, so the two verdicts must agree route-by-route."""

    def _disabled_roster(self) -> list[ModelProfile]:
        roster = _roster()
        roster.append(
            ModelProfile(
                model_id="disabled-cert-local",
                is_local=True,
                tier=0,
                engine="ollama",
                enabled=False,  # route_policy -> route_disabled
                certified=True,
                input_cost_per_token=0.0,
                output_cost_per_token=0.0,
                capabilities=frozenset({"tool_call"}),
                context_max=40960,
                quality=0.99,
            )
        )
        return roster

    def _verdicts_agree(self, reqs: TaskRequirements, roster: list[ModelProfile]) -> None:
        """For every candidate, `select_model`'s policy verdict == `resolve_route`'s."""
        sel = select_model(reqs, roster)
        catalog = _synthetic_catalog(roster)
        policy = _policy_for(reqs)
        ctx = WorkloadContext(actor=_SELECT_ACTOR)
        policy_reasons = set(_POLICY_REASON.values())
        for cand in sel.considered:
            try:
                resolve_route(
                    requested_model=cand.profile.model_id,
                    context=ctx,
                    policy=policy,
                    catalog=catalog,
                )
                route_policy_refused = False
            except (RoutePolicyViolation, ServingCatalogError):
                route_policy_refused = True
            # A candidate carries a policy reason iff route_policy refused it.
            has_policy_reason = any(r in policy_reasons for r in cand.reject_reasons)
            assert has_policy_reason == route_policy_refused, cand.profile.model_id
            # A route route_policy refuses is never the winner.
            if route_policy_refused:
                assert cand.profile.model_id != sel.chosen

    def test_verdicts_agree_across_requirement_shapes(self) -> None:
        for reqs in (
            TaskRequirements(capabilities=frozenset({"tool_call"})),  # cert gate active
            TaskRequirements(require_certified=False),  # cert gate lifted
            TaskRequirements(min_quality=0.92),  # additive-only rejects
            TaskRequirements(capabilities=frozenset({"web_search"}), cost_cap_usd=0.001),
            TaskRequirements(capabilities=frozenset({"tool_call"}), cost_cap_usd=0.0001),
        ):
            self._verdicts_agree(reqs, self._disabled_roster())

    def test_route_route_policy_rejects_is_not_selected(self) -> None:
        """The uncertified SGLang lane: route_policy REFUSES it (uncertified_traffic)
        and model_select must therefore never select it (default require_certified)."""
        roster = _roster()
        reqs = TaskRequirements()  # require_certified=True
        sel = select_model(reqs, roster)
        assert sel.chosen != "qwen3-4b-awq"
        awq = next(c for c in sel.considered if c.profile.model_id == "qwen3-4b-awq")
        assert not awq.eligible
        assert _POLICY_REASON["uncertified_traffic"] in awq.reject_reasons
        # Independently, the authoritative resolver refuses the same route.
        catalog = _synthetic_catalog(roster)
        with pytest.raises(RoutePolicyViolation) as ei:
            resolve_route(
                requested_model="qwen3-4b-awq",
                context=WorkloadContext(actor=_SELECT_ACTOR),
                policy=_policy_for(reqs),
                catalog=catalog,
            )
        assert ei.value.code == "uncertified_traffic"

    def test_selected_route_is_always_route_policy_admissible(self) -> None:
        """Whatever model_select picks, route_policy independently ADMITS it under
        the same mapped policy (no re-derivation could disagree)."""
        for reqs in (
            TaskRequirements(capabilities=frozenset({"tool_call"})),
            TaskRequirements(min_quality=0.92),
            TaskRequirements(capabilities=frozenset({"web_search"}), min_quality=0.80),
        ):
            roster = _roster()
            sel = select_model(reqs, roster)
            assert sel.found
            assert sel.chosen is not None
            decision = resolve_route(
                requested_model=sel.chosen,
                context=WorkloadContext(actor=_SELECT_ACTOR),
                policy=_policy_for(reqs),
                catalog=_synthetic_catalog(roster),
            )
            assert decision.selected_model == sel.chosen


class Test_real_catalog:
    """Prove the REAL serving config's routes flow through the selector."""

    def _catalog(self) -> ServingCatalog:
        cfg = _PACKAGES.parent / "conf" / "serving" / "litellm-config.yaml"
        assert cfg.exists(), cfg
        return load_serving_catalog(cfg)

    def test_real_config_builds_profiles(self) -> None:
        catalog = self._catalog()
        profiles = build_profiles(catalog, registry={})
        # Enabled-only, and both local and cloud routes are present.
        assert profiles, "expected enabled routes from the live config"
        assert any(p.is_local for p in profiles)
        assert any(not p.is_local for p in profiles)
        assert all(p.enabled for p in profiles)

    def test_real_config_local_first_with_registry_caps(self) -> None:
        """Feed real routes + faithful registry caps; a tool_call task must pick a
        local $0 route (no cloud fallback needed)."""
        catalog = self._catalog()
        # Faithful capability metadata for two real local aliases.
        registry = {
            "qwen3-14b-q4": {
                "capabilities": frozenset({"tool_call", "reasoning"}),
                "context_max": 40960,
                "vram_gb": 9.0,
            },
            "llama3.1-8b-q4": {
                "capabilities": frozenset({"tool_call"}),
                "context_max": 131072,
                "vram_gb": 5.0,
            },
        }
        profiles = build_profiles(catalog, registry=registry)
        sel = select_model(TaskRequirements(capabilities=frozenset({"tool_call"})), profiles)
        assert sel.found
        assert sel.profile is not None
        assert sel.profile.is_local
        assert sel.est_cost_usd == 0.0
        assert sel.chosen in {"qwen3-14b-q4", "llama3.1-8b-q4"}

    def test_real_config_untagged_locals_stay_eligible(self) -> None:
        """The real box has ~30 UNTAGGED local routes ({} capabilities). A vision
        request must NOT reject them all (unknown != incapable): they stay
        eligible-but-low-confidence, and local-first keeps the pick local. The
        vision-DECLARED cloud route is eligible with FULL confidence."""
        catalog = self._catalog()
        registry = {
            "qwen3-vl-235b-cloud": {
                "capabilities": frozenset({"tool_call", "vision"}),
                "context_max": 131072,
                "vram_gb": None,
            },
        }
        profiles = build_profiles(catalog, registry=registry)
        sel = select_model(TaskRequirements(capabilities=frozenset({"vision"})), profiles)
        assert sel.found
        assert sel.profile is not None
        assert sel.profile.is_local  # local-first over the untagged pool
        chosen = next(c for c in sel.considered if c.profile.model_id == sel.chosen)
        assert chosen.low_confidence  # untagged → flagged, not excluded
        vl = next(c for c in sel.considered if c.profile.model_id == "qwen3-vl-235b-cloud")
        assert vl.eligible
        assert not vl.low_confidence  # explicitly declares vision

    def test_real_config_context_floor_forces_cloud_fallback(self) -> None:
        """A 200k-context task: every local route's context is small-or-unknown
        (fail-closed) → local pool empties → cloud fallback to the 262k-context
        alias. Proves context gating still forces a real fallback on live config."""
        catalog = self._catalog()
        registry = {
            "kimi-k2.6-cloud": {
                "capabilities": frozenset({"tool_call", "reasoning"}),
                "context_max": 262144,
                "vram_gb": None,
            },
        }
        profiles = build_profiles(catalog, registry=registry)
        sel = select_model(TaskRequirements(min_context_tokens=200000), profiles)
        assert sel.found
        assert sel.profile is not None
        assert not sel.profile.is_local
        assert sel.is_fallback is True
        assert sel.chosen == "kimi-k2.6-cloud"


class Test_live_db:
    """End-to-end against the live `lab` DB. Skips cleanly when the DB is
    unreachable (worktree gate runs without Postgres); it is the executable
    form of the coordinator's smoke check."""

    def _select(self) -> Selection:
        import psycopg

        from lab.platform.model_select import select_from_live

        try:
            return select_from_live(
                TaskRequirements(
                    capabilities=frozenset({"tools"}),
                    cost_cap_usd=1.0,
                    local_first=True,
                    require_certified=False,
                )
            )
        except psycopg.OperationalError as exc:  # pragma: no cover - env-dependent
            pytest.skip(f"live lab DB unreachable: {exc}")

    def test_tools_task_selects_real_local_model(self) -> None:
        sel = self._select()
        # A real, sensible pick — not None, local, $0, with a clear rationale.
        assert sel.found, sel.rationale
        assert sel.profile is not None
        assert sel.profile.is_local
        assert sel.est_cost_usd == 0.0
        assert sel.chosen  # a concrete litellm_id
        assert "chose local route" in sel.rationale
