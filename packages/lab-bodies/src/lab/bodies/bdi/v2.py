"""BDI v2 — plan library + intention stack + intention reconsideration.

Promotes the one-step v1 scaffold in :mod:`lab.bodies.bdi.bdi` to a genuine
Belief/Desire/Intention runtime per Rao/Georgeff (1995):

- **Plan library**: pre-stored ``desire -> actions`` mappings, each gated by a
  precondition over current beliefs.
- **Intention stack**: currently-committed plan instances, with a step cursor
  and a snapshot of beliefs at commit time.
- **Intention reconsideration**: when a belief change invalidates a committed
  intention's precondition, drop it rather than blindly execute.

The v1 surface (:func:`lab.bodies.bdi.bdi.step` + tools) is preserved for
back-compat; v2 is purely additive.

The deliberation loop here is symbolic — no LLM is invoked. EXP-045
(BDI-Modulo) drives the model with this scaffold; the body in :mod:`bdi.bdi`
still runs the LLM step for cases that don't need a plan library.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

#: Beliefs are a flat key/value view of the agent's world model. Mirrors the
#: v1 ``state["beliefs"]`` shape so v1 tools and v2 models interoperate.
Beliefs = dict[str, Any]

#: A precondition is any callable that decides whether a plan is applicable
#: given current beliefs. String-DSL preconditions are out of scope (see
#: ``v2`` module docstring).
Precondition = Callable[[Beliefs], bool]


class Plan(BaseModel):
    """A pre-stored ``desire -> action-sequence`` mapping.

    ``precondition`` is consulted both when matching plans for a desire and
    when reconsidering a committed intention. Higher ``priority`` wins when
    multiple plans match the same desire; ties fall back to library order.
    """

    model_config = ConfigDict(arbitrary_types_allowed=True)

    desire: str
    precondition: Precondition
    actions: list[str]
    priority: int = 0
    name: str = ""


class PlanLibrary(BaseModel):
    """Read-only collection of :class:`Plan` instances."""

    model_config = ConfigDict(arbitrary_types_allowed=True)

    plans: list[Plan] = Field(default_factory=list)

    def matching(self, desire: str, beliefs: Beliefs) -> list[Plan]:
        """Plans whose desire matches and whose precondition holds.

        Order: highest ``priority`` first, then original library order
        (stable). Empty result means no applicable plan — the caller decides
        whether that's a no-op or a failure.
        """
        hits = [
            (idx, p)
            for idx, p in enumerate(self.plans)
            if p.desire == desire and _safe_precondition(p, beliefs)
        ]
        hits.sort(key=lambda pair: (-pair[1].priority, pair[0]))
        return [p for _, p in hits]


class Intention(BaseModel):
    """A plan the agent has committed to.

    ``step_idx`` is the next action to execute. ``beliefs_at_commit`` is the
    snapshot used to derive applicability — useful for diagnostics, not for
    reconsideration (which checks against *current* beliefs).
    """

    model_config = ConfigDict(arbitrary_types_allowed=True)

    plan: Plan
    step_idx: int = 0
    beliefs_at_commit: Beliefs = Field(default_factory=dict)
    still_valid: bool = True

    def completed(self) -> bool:
        """True iff every action in the plan has been advanced past."""
        return self.step_idx >= len(self.plan.actions)

    def next_action(self) -> str | None:
        """The action to execute now, or ``None`` if completed/invalidated."""
        if not self.still_valid or self.completed():
            return None
        return self.plan.actions[self.step_idx]

    def advance(self) -> None:
        """Move the cursor forward one action. No-op past the end."""
        if self.step_idx < len(self.plan.actions):
            self.step_idx += 1


class IntentionStack(BaseModel):
    """LIFO stack of committed intentions.

    The top of the stack is the intention currently being executed. Calls
    to :meth:`commit` push, completed intentions are popped lazily on
    :meth:`current`, and :meth:`reconsider` drops intentions whose plan
    preconditions no longer hold against current beliefs.
    """

    model_config = ConfigDict(arbitrary_types_allowed=True)

    items: list[Intention] = Field(default_factory=list)

    def commit(self, plan: Plan, beliefs: Beliefs) -> Intention:
        """Push a fresh intention for ``plan`` onto the stack."""
        intention = Intention(
            plan=plan,
            step_idx=0,
            beliefs_at_commit=dict(beliefs),
            still_valid=True,
        )
        self.items.append(intention)
        return intention

    def reconsider(self, current_beliefs: Beliefs) -> list[Intention]:
        """Drop intentions whose precondition no longer holds.

        Returns the list of dropped intentions (in stack order, bottom→top)
        with ``still_valid`` flipped to ``False`` so callers can audit which
        commitments were abandoned and why.
        """
        kept: list[Intention] = []
        dropped: list[Intention] = []
        for it in self.items:
            if _safe_precondition(it.plan, current_beliefs):
                kept.append(it)
            else:
                it.still_valid = False
                dropped.append(it)
        self.items = kept
        return dropped

    def current(self) -> Intention | None:
        """Top of the stack, skipping completed intentions.

        Lazily pops intentions whose actions have all been advanced past so
        the caller sees the next live commitment.
        """
        while self.items and self.items[-1].completed():
            self.items.pop()
        return self.items[-1] if self.items else None


# ---------------------------------------------------------------------------
# v2 deliberation step
# ---------------------------------------------------------------------------


def bdi_v2_step(
    beliefs: Beliefs,
    desires: list[str],
    *,
    library: PlanLibrary,
    stack: IntentionStack,
) -> tuple[Intention | None, list[Intention]]:
    """One BDI v2 deliberation step.

    Sequence (per Rao/Georgeff):

    1. Reconsider — drop committed intentions whose precondition no longer
       holds against current ``beliefs``.
    2. If the stack is empty or its top is complete, look up plans for each
       desire (in order) in ``library`` and commit the first applicable one.
    3. Return ``(intention_to_execute, dropped_intentions)``. The caller
       advances the cursor on the returned intention after the action runs
       (see :meth:`Intention.advance`).

    Pure: mutates only ``stack``. ``beliefs`` and ``library`` are read-only.
    """
    dropped = stack.reconsider(beliefs)

    top = stack.current()
    needs_new_commitment = top is None or top.completed() or not top.still_valid
    if needs_new_commitment:
        for desire in desires:
            candidates = library.matching(desire, beliefs)
            if candidates:
                stack.commit(candidates[0], beliefs)
                break

    return stack.current(), dropped


# ---------------------------------------------------------------------------
# Internals
# ---------------------------------------------------------------------------


def _safe_precondition(plan: Plan, beliefs: Beliefs) -> bool:
    """Call a plan's precondition, treating exceptions as False.

    A plan whose precondition raises is not applicable — better to drop the
    intention than to crash the deliberation loop.
    """
    try:
        return bool(plan.precondition(beliefs))
    except Exception:
        return False


__all__ = [
    "Beliefs",
    "Intention",
    "IntentionStack",
    "Plan",
    "PlanLibrary",
    "Precondition",
    "bdi_v2_step",
]
