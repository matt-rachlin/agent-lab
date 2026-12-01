"""Unit tests for `lab.bodies.bdi.v2` (plan library + intention stack)."""

from __future__ import annotations

from lab.bodies.bdi import (
    Beliefs,
    Intention,
    IntentionStack,
    Plan,
    PlanLibrary,
    bdi_v2_step,
)

# ---------------------------------------------------------------------------
# Fixtures — small reusable preconditions
# ---------------------------------------------------------------------------


def _has_umbrella(b: Beliefs) -> bool:
    return bool(b.get("has_umbrella"))


def _is_raining(b: Beliefs) -> bool:
    return b.get("weather") == "rain"


def _is_sunny(b: Beliefs) -> bool:
    return b.get("weather") == "sun"


def _always(_: Beliefs) -> bool:
    return True


# ---------------------------------------------------------------------------
# PlanLibrary.matching
# ---------------------------------------------------------------------------


def test_plan_library_matching_filters_by_desire() -> None:
    lib = PlanLibrary(
        plans=[
            Plan(desire="stay-dry", precondition=_always, actions=["open-umbrella"]),
            Plan(desire="exercise", precondition=_always, actions=["go-running"]),
        ]
    )
    hits = lib.matching("stay-dry", {})
    assert [p.actions for p in hits] == [["open-umbrella"]]


def test_plan_library_matching_filters_by_precondition() -> None:
    lib = PlanLibrary(
        plans=[
            Plan(desire="stay-dry", precondition=_has_umbrella, actions=["open-umbrella"]),
            Plan(desire="stay-dry", precondition=_always, actions=["seek-shelter"]),
        ]
    )
    # No umbrella → only the unconditional shelter plan applies.
    hits = lib.matching("stay-dry", {"weather": "rain"})
    assert [p.actions for p in hits] == [["seek-shelter"]]
    # With umbrella → both apply; library order preserved (both priority 0).
    hits = lib.matching("stay-dry", {"has_umbrella": True})
    assert [p.actions for p in hits] == [["open-umbrella"], ["seek-shelter"]]


def test_plan_library_matching_orders_by_priority() -> None:
    lib = PlanLibrary(
        plans=[
            Plan(desire="g", precondition=_always, actions=["a-low"], priority=0),
            Plan(desire="g", precondition=_always, actions=["a-high"], priority=10),
            Plan(desire="g", precondition=_always, actions=["a-mid"], priority=5),
        ]
    )
    hits = lib.matching("g", {})
    assert [p.actions[0] for p in hits] == ["a-high", "a-mid", "a-low"]


def test_plan_library_matching_swallows_precondition_exceptions() -> None:
    def boom(_: Beliefs) -> bool:
        raise RuntimeError("explode")

    lib = PlanLibrary(plans=[Plan(desire="g", precondition=boom, actions=["x"])])
    assert lib.matching("g", {}) == []


# ---------------------------------------------------------------------------
# IntentionStack.commit + current
# ---------------------------------------------------------------------------


def test_intention_stack_commit_and_current() -> None:
    stack = IntentionStack()
    assert stack.current() is None
    plan = Plan(desire="g", precondition=_always, actions=["a", "b"])
    it = stack.commit(plan, {"day": "Tue"})
    assert isinstance(it, Intention)
    assert stack.current() is it
    assert it.beliefs_at_commit == {"day": "Tue"}
    assert it.step_idx == 0
    assert it.still_valid is True
    assert it.next_action() == "a"


def test_intention_stack_current_skips_completed() -> None:
    stack = IntentionStack()
    plan = Plan(desire="g", precondition=_always, actions=["a"])
    it = stack.commit(plan, {})
    it.advance()
    assert it.completed()
    assert stack.current() is None
    assert stack.items == []


def test_intention_advance_past_end_is_noop() -> None:
    plan = Plan(desire="g", precondition=_always, actions=["a"])
    it = Intention(plan=plan)
    it.advance()
    it.advance()
    assert it.step_idx == 1
    assert it.next_action() is None


# ---------------------------------------------------------------------------
# IntentionStack.reconsider
# ---------------------------------------------------------------------------


def test_reconsider_drops_invalidated_intentions() -> None:
    stack = IntentionStack()
    rain_plan = Plan(desire="stay-dry", precondition=_is_raining, actions=["open-umbrella"])
    sun_plan = Plan(desire="get-tan", precondition=_is_sunny, actions=["sunbathe"])
    stack.commit(rain_plan, {"weather": "rain"})
    stack.commit(sun_plan, {"weather": "sun"})
    # Belief flips: it's now raining, the sun plan must drop.
    dropped = stack.reconsider({"weather": "rain"})
    assert [d.plan.actions for d in dropped] == [["sunbathe"]]
    assert all(not d.still_valid for d in dropped)
    assert [it.plan.actions for it in stack.items] == [["open-umbrella"]]


def test_reconsider_keeps_all_when_preconditions_hold() -> None:
    stack = IntentionStack()
    plan = Plan(desire="g", precondition=_always, actions=["a"])
    stack.commit(plan, {})
    dropped = stack.reconsider({"anything": "goes"})
    assert dropped == []
    assert len(stack.items) == 1


# ---------------------------------------------------------------------------
# End-to-end bdi_v2_step
# ---------------------------------------------------------------------------


def test_bdi_v2_step_end_to_end_belief_shift_drops_then_commits() -> None:
    """2-plan library, 2 desires; beliefs shift; first intention drops and
    second commits in the same step."""
    rain_plan = Plan(
        desire="stay-dry",
        precondition=_is_raining,
        actions=["open-umbrella", "walk-fast"],
        name="rain-plan",
    )
    sun_plan = Plan(
        desire="get-tan",
        precondition=_is_sunny,
        actions=["sunbathe"],
        name="sun-plan",
    )
    library = PlanLibrary(plans=[rain_plan, sun_plan])
    stack = IntentionStack()
    desires = ["stay-dry", "get-tan"]

    # Step 1: it's raining → commit the rain plan, no drops.
    rain_beliefs: Beliefs = {"weather": "rain"}
    cur, dropped = bdi_v2_step(rain_beliefs, desires, library=library, stack=stack)
    assert dropped == []
    assert cur is not None
    assert cur.plan.name == "rain-plan"
    assert cur.next_action() == "open-umbrella"

    # Step 2: belief shifts to sun → the rain intention is invalidated and
    # dropped; the sun plan commits in the same step.
    sun_beliefs: Beliefs = {"weather": "sun"}
    cur, dropped = bdi_v2_step(sun_beliefs, desires, library=library, stack=stack)
    assert len(dropped) == 1
    assert dropped[0].plan.name == "rain-plan"
    assert dropped[0].still_valid is False
    assert cur is not None
    assert cur.plan.name == "sun-plan"
    assert cur.next_action() == "sunbathe"


def test_bdi_v2_step_no_applicable_plan_returns_none() -> None:
    library = PlanLibrary(
        plans=[Plan(desire="stay-dry", precondition=_is_raining, actions=["a"])],
    )
    stack = IntentionStack()
    cur, dropped = bdi_v2_step({"weather": "sun"}, ["stay-dry"], library=library, stack=stack)
    assert cur is None
    assert dropped == []
    assert stack.items == []


def test_bdi_v2_step_keeps_current_intention_when_still_valid() -> None:
    """A live, mid-execution intention should not be replaced just because
    other desires are present."""
    rain_plan = Plan(
        desire="stay-dry",
        precondition=_is_raining,
        actions=["open-umbrella", "walk-fast"],
        name="rain-plan",
    )
    library = PlanLibrary(plans=[rain_plan])
    stack = IntentionStack()
    bdi_v2_step({"weather": "rain"}, ["stay-dry"], library=library, stack=stack)
    # Pretend the body executed step 0; advance the cursor.
    top = stack.current()
    assert top is not None
    top.advance()

    cur, dropped = bdi_v2_step({"weather": "rain"}, ["stay-dry"], library=library, stack=stack)
    assert dropped == []
    assert cur is top
    assert cur.next_action() == "walk-fast"
    assert len(stack.items) == 1


def test_bdi_v2_step_picks_higher_priority_plan() -> None:
    high = Plan(desire="g", precondition=_always, actions=["high"], priority=10, name="hi")
    low = Plan(desire="g", precondition=_always, actions=["low"], priority=0, name="lo")
    library = PlanLibrary(plans=[low, high])
    stack = IntentionStack()
    cur, _ = bdi_v2_step({}, ["g"], library=library, stack=stack)
    assert cur is not None
    assert cur.plan.name == "hi"
