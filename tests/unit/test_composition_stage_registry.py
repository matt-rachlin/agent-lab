"""Tests for the platform-layer STAGE_REGISTRY (ADR-014 §5 items 1-4).

Covers the four generic stage roles registered in
:mod:`lab.platform.composition`: ``retriever`` / ``verifier_stage`` /
``critic`` / ``planner``. Each test asserts:

1. The default closure-factory returns a ``Stage`` callable.
2. Invoking the default backend raises ``NotImplementedError`` with a wiring
   hint (matches the ``_stub_factory`` pattern in
   :mod:`lab.sweep.runner.composition_cell`).
3. A swap-in alt backend threads through the factory and into the stage.
4. ``STAGE_REGISTRY[<name>]`` round-trips to the same factory.
5. A small end-to-end ``pipeline()`` example wires retriever → verifier →
   critic → planner with all four backends provided — exercises the typed
   I/O contracts (RetrievedChunk / Verdict / Critique / Plan).

Pure in-process; no DB, no LLM, no network.
"""

from __future__ import annotations

from typing import Any

import pytest

from lab.platform.composition import (
    STAGE_REGISTRY,
    Critique,
    Plan,
    RetrievedChunk,
    Verdict,
    make_critic,
    make_planner,
    make_retriever,
    make_verifier_stage,
    pipeline,
)

# -- Registry round-trip --------------------------------------------------- #


def test_registry_has_four_new_stage_names() -> None:
    """Phase 1 F deliverable: 4 new entries land in STAGE_REGISTRY."""
    for name in ("retriever", "verifier_stage", "critic", "planner"):
        assert name in STAGE_REGISTRY, f"missing stage {name!r}"


@pytest.mark.parametrize(
    ("name", "factory"),
    [
        ("retriever", make_retriever),
        ("verifier_stage", make_verifier_stage),
        ("critic", make_critic),
        ("planner", make_planner),
    ],
)
def test_registry_round_trip(name: str, factory: Any) -> None:
    """Each registered name resolves to the matching `make_*` factory."""
    assert STAGE_REGISTRY[name] is factory


# -- retriever stage ------------------------------------------------------- #


def test_retriever_default_backend_raises() -> None:
    stage = make_retriever()
    with pytest.raises(NotImplementedError, match="retriever stage default backend"):
        stage("hello")


def test_retriever_default_backend_via_registry_raises() -> None:
    stage = STAGE_REGISTRY["retriever"]()
    with pytest.raises(NotImplementedError):
        stage({"query": "x", "top_k": 2})


def test_retriever_swap_in_backend_threads_query_and_k() -> None:
    captured: dict[str, Any] = {}

    def fake(q: str, k: int) -> list[RetrievedChunk]:
        captured["q"] = q
        captured["k"] = k
        return [RetrievedChunk(text=f"chunk for {q}", source="s1", score=0.9)]

    stage = make_retriever(backend=fake, top_k=7)

    # String input — uses factory default `top_k`.
    out = stage("alpha")
    assert isinstance(out, list)
    assert len(out) == 1
    assert isinstance(out[0], RetrievedChunk)
    assert captured == {"q": "alpha", "k": 7}

    # Dict input — per-call override wins.
    captured.clear()
    stage({"query": "beta", "top_k": 3})
    assert captured == {"q": "beta", "k": 3}


# -- verifier_stage -------------------------------------------------------- #


def test_verifier_stage_default_backend_raises() -> None:
    stage = make_verifier_stage()
    with pytest.raises(NotImplementedError, match="verifier_stage default backend"):
        stage({"claim": "c", "context": "ctx"})


def test_verifier_stage_swap_in_backend_threads_claim_and_context() -> None:
    captured: dict[str, str] = {}

    def fake(claim: str, ctx: str) -> Verdict:
        captured["claim"] = claim
        captured["ctx"] = ctx
        return Verdict(valid=True, reason="matched ctx")

    stage = make_verifier_stage(backend=fake)

    v = stage({"claim": "the sky is blue", "context": "blue sky"})
    assert isinstance(v, Verdict)
    assert v.valid is True
    assert v.reason == "matched ctx"
    assert captured == {"claim": "the sky is blue", "ctx": "blue sky"}

    # Plain-string input — context defaults to empty.
    captured.clear()
    stage("naked claim")
    assert captured == {"claim": "naked claim", "ctx": ""}


# -- critic stage ---------------------------------------------------------- #


def test_critic_default_backend_raises() -> None:
    stage = make_critic()
    with pytest.raises(NotImplementedError, match="critic stage default backend"):
        stage({"output": "x", "rubric": "r"})


def test_critic_swap_in_backend_threads_output_and_rubric() -> None:
    captured: dict[str, Any] = {}

    def fake(output: Any, rubric: str) -> Critique:
        captured["output"] = output
        captured["rubric"] = rubric
        return Critique(score=0.8, comments="solid")

    stage = make_critic(backend=fake, rubric="default-rubric")

    # Dict-shaped input with explicit rubric override.
    c = stage({"output": {"a": 1}, "rubric": "override-rubric"})
    assert isinstance(c, Critique)
    assert c.score == pytest.approx(0.8)
    assert captured == {"output": {"a": 1}, "rubric": "override-rubric"}

    # Bare-value input — factory default rubric applies.
    captured.clear()
    stage("just an output string")
    assert captured == {"output": "just an output string", "rubric": "default-rubric"}


# -- planner stage --------------------------------------------------------- #


def test_planner_default_backend_raises() -> None:
    stage = make_planner()
    with pytest.raises(NotImplementedError, match="planner stage default backend"):
        stage("ship the agent")


def test_planner_swap_in_backend_threads_goal() -> None:
    captured: dict[str, str] = {}

    def fake(goal: str) -> Plan:
        captured["goal"] = goal
        return Plan(steps=["step 1", "step 2"])

    stage = make_planner(backend=fake)
    p = stage("write the README")
    assert isinstance(p, Plan)
    assert p.steps == ["step 1", "step 2"]
    assert captured["goal"] == "write the README"

    # Dict-shaped input with explicit `goal` key.
    captured.clear()
    stage({"goal": "build pipeline"})
    assert captured["goal"] == "build pipeline"


def test_pddl_planner_stub_dead_path_is_removed() -> None:
    """COMP-13: the stale ``_pddl_planner_stub`` public dead path is gone.

    The real ``pddl_planner`` body (independently verified) is registered in
    ``lab.bodies._verification_registry``; the platform layer no longer exports a
    knowingly-dead stub a caller could select.
    """
    import lab.platform.composition as comp

    assert not hasattr(comp, "_pddl_planner_stub")
    assert "_pddl_planner_stub" not in comp.__all__


# -- End-to-end pipeline example (composition usage) ----------------------- #


def test_compose_pipeline_retriever_verifier_critic_planner() -> None:
    """Worked example: a pipeline of all four stages with alt backends.

    Demonstrates the closure-factory pattern composed end-to-end. Each stage
    forwards a payload shape the next stage understands; the pipeline records
    per-stage outputs for attribution (ADR-014 §5 item 1).
    """

    def ret(q: str, k: int) -> list[RetrievedChunk]:
        return [RetrievedChunk(text="blue sky", source="kb#1", score=0.9)][:k]

    def ver(claim: str, ctx: str) -> Verdict:
        return Verdict(valid=ctx in claim or claim in ctx, reason=f"ctx={ctx!r}")

    def crit(output: Any, _rubric: str) -> Critique:
        # Higher score if the verifier said valid.
        valid = bool(getattr(output, "valid", False))
        return Critique(score=0.9 if valid else 0.1, comments="ok" if valid else "no")

    def plan(goal: str) -> Plan:
        return Plan(steps=[f"address: {goal}"])

    retriever_stage = make_retriever(backend=ret, top_k=1)
    verifier_stage = make_verifier_stage(backend=ver)
    critic_stage = make_critic(backend=crit, rubric="grounded")
    planner_stage = make_planner(backend=plan)

    # Wire intermediate type adapters — pipeline threads raw stage outputs;
    # in a real composition the body itself would do this, but here we keep
    # adapters explicit so the test reads like a tutorial.
    def to_verifier_input(chunks: list[RetrievedChunk]) -> dict[str, str]:
        ctx = chunks[0].text if chunks else ""
        return {"claim": "blue sky", "context": ctx}

    def to_planner_input(c: Critique) -> str:
        return f"improve score from {c.score}"

    pr = pipeline(
        [
            ("retriever", retriever_stage),
            ("to_verifier", to_verifier_input),
            ("verifier_stage", verifier_stage),
            ("critic", critic_stage),
            ("to_planner", to_planner_input),
            ("planner", planner_stage),
        ],
        initial_input="blue sky",
    )
    assert pr.ok, pr.error
    assert isinstance(pr.final_output, Plan)
    assert pr.final_output.steps == ["address: improve score from 0.9"]
    # Per-stage outputs landed (process eval / attribution surface).
    assert len(pr.stage_outputs) == 6
    assert isinstance(pr.stage_outputs[0][0], RetrievedChunk)
    assert isinstance(pr.stage_outputs[2], Verdict)
    assert isinstance(pr.stage_outputs[3], Critique)
