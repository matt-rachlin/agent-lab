"""Family promotion registry + protocol (TS-09).

Proves the registry enforces board-family membership, refuses duplicates,
honestly reports the missing-driver long tail, and — the load-bearing check —
that BOARD_FAMILIES equals the scoreboard's actual family set (no hand-maintained
subset drift).
"""

from __future__ import annotations

import pytest

from lab.eval.promotion import (
    BOARD_FAMILIES,
    clear_registry,
    get_promoter,
    missing_families,
    register,
    registered_families,
)
from lab.platform.certification import PromotionEvidence


class _FakePromoter:
    def __init__(self, family: str) -> None:
        self.family = family

    def run(self, model: str, config: dict[str, object]) -> PromotionEvidence:
        return PromotionEvidence(run_id="r", suite_id=self.family, verdict="inconclusive")


@pytest.fixture(autouse=True)
def _reset() -> None:
    clear_registry()
    yield
    clear_registry()


def test_board_families_exactly_match_scoreboard() -> None:
    """The registry's board-family set MUST equal the scoreboard's union of
    capability + safety suites (asserted from the test layer — lab.eval may not
    import lab.sweep under the ADR-017 DAG)."""
    from lab.analyze.scoreboard import CAPABILITY_SUITES, SAFETY_SUITES

    assert set(BOARD_FAMILIES) == set(CAPABILITY_SUITES) | set(SAFETY_SUITES)
    # No accidental duplicates in the tuple.
    assert len(BOARD_FAMILIES) == len(set(BOARD_FAMILIES))


def test_register_and_lookup() -> None:
    p = _FakePromoter("bfcl-v3-ast")
    register(p)
    assert get_promoter("bfcl-v3-ast") is p
    assert "bfcl-v3-ast" in registered_families()


def test_register_unknown_family_refused() -> None:
    with pytest.raises(ValueError, match="not a board family"):
        register(_FakePromoter("not-a-real-suite"))


def test_register_duplicate_refused() -> None:
    register(_FakePromoter("harbor"))
    with pytest.raises(ValueError, match="already has a registered promoter"):
        register(_FakePromoter("harbor"))


def test_missing_families_reports_the_gap() -> None:
    # Empty registry: every board family is missing, in board order.
    assert missing_families() == BOARD_FAMILIES
    register(_FakePromoter("bfcl-v3-ast"))
    remaining = missing_families()
    assert "bfcl-v3-ast" not in remaining
    assert set(remaining) == set(BOARD_FAMILIES) - {"bfcl-v3-ast"}


def test_fake_promoter_satisfies_protocol() -> None:
    from lab.eval.promotion import FamilyPromoter

    assert isinstance(_FakePromoter("harbor"), FamilyPromoter)
