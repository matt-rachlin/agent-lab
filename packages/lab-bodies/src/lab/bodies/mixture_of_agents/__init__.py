"""lab.bodies.mixture_of_agents — Wang et al. MoA (ICLR 2025 spotlight).

Layered fan-out + aggregation. Layer-1 proposers generate diverse
candidate responses; layer-2+ aggregators see ALL layer-1 outputs and
re-synthesize; multiple layers iterate.

Empirical claim: SOTA on AlpacaEval 2.0 (65.1% vs GPT-4o 57.5%) using
only open-weight models. **Cap layers at 3** per MARS arXiv:2509.20502
and SPRT-debate arXiv:2605.19193 — "more rounds rarely help past 4."

Tier per ADR-026 §5: composition's effective authority is the union of
proposer + aggregator tiers. Common deployment pattern is cheap-local
proposers + tier-1 cloud aggregator.
"""

from lab.bodies.mixture_of_agents.body import (
    MoAResult,
    mixture_of_agents,
)

__all__ = ["MoAResult", "mixture_of_agents"]
