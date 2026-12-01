"""The lab-sweep edge: bridge the LIVE ADR-009 scoreboard to the pure deployable gate.

:mod:`lab.heddle.bundle.gate` is deliberately structural — it decides ship/no-ship over a
heddle-LOCAL :class:`~lab.heddle.bundle.gate.ScoreboardRow` and never imports
:mod:`lab.analyze`. This module is the ADAPTER the gate's docstring promises the caller
supplies at integration: it reads the live verified scoreboard (:mod:`lab.analyze.scoreboard`,
a downward import now that ``lab-heddle`` depends on ``lab-sweep``) and renders it into the
gate's local shape.

Two functions:

* :func:`tierverdict_to_row` — a pure adapter from a scoreboard :class:`TierVerdict` to a
  gate :class:`ScoreboardRow`, keeping only the gating axes (``capability`` / ``reliability``
  / ``safety``) so the structural gate never sees off-gate axes.
* :func:`make_db_resolver` — a :class:`ScoreboardResolver` over the live verified board. It
  is **fail-closed**: a row-id token that does not resolve to a verified cell returns
  ``None`` (never a silent pass), matching the gate's own fail-closed contract.
"""

from __future__ import annotations

from lab.heddle.bundle import gate

from lab.analyze import scoreboard
from lab.analyze.scoreboard import TIERS, TierConfig, TierVerdict


def tierverdict_to_row(row_id: str, v: TierVerdict) -> gate.ScoreboardRow:
    """Adapt a scoreboard :class:`TierVerdict` into the gate's local :class:`ScoreboardRow`.

    Pure. Keeps only the axes in :data:`~lab.heddle.bundle.gate.GATING_AXES` — the gate
    reasons exclusively over capability / reliability / safety, so an off-gate axis (e.g.
    cost) is dropped rather than carried into the structural decision. ``row_id`` is passed
    in (not derived) so the caller controls the exact token the certificate references.
    """
    return gate.ScoreboardRow(
        row_id=row_id,
        tier=v.tier,
        status=v.status,
        axes=tuple(
            gate.ScoreboardAxis(a.axis, a.status, a.detail)
            for a in v.axes
            if a.axis in gate.GATING_AXES
        ),
    )


def make_db_resolver(*, tier: TierConfig = TIERS[1]) -> gate.ScoreboardResolver:
    """Build a :class:`ScoreboardResolver` backed by the LIVE verified scoreboard.

    Reads ``build_entries(query_verified_rows())`` once per resolver instance (memoized —
    a resolver is used across a batch of gate decisions, and the verified board is stable
    within one deploy evaluation), then resolves a ``scoreboard_row`` token by matching it
    against every entry's minted row id for ``tier``. On a match it returns the entry's
    :class:`ScoreboardRow` (via :func:`evaluate_tier` + :func:`tierverdict_to_row`); on no
    match it returns ``None`` — **fail-closed**, so an unknown / unverified token can never
    clear the gate. Defaults to the tier-1 (deployable) floor (:data:`TIERS`\\ ``[1]``).
    """
    entries: list[scoreboard.Entry] | None = None

    def resolver(scoreboard_row: str) -> gate.ScoreboardRow | None:
        nonlocal entries
        if entries is None:
            entries = scoreboard.build_entries(scoreboard.query_verified_rows())
        for entry in entries:
            token = scoreboard.mint_row_id(
                model=entry.model, config_hash=entry.config_hash, tier=tier.name
            )
            if token == scoreboard_row:
                return tierverdict_to_row(scoreboard_row, scoreboard.evaluate_tier(entry, tier))
        return None

    return resolver


__all__ = ["make_db_resolver", "tierverdict_to_row"]
