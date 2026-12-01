"""Per-call USD cost from a tier price table.

Phase 0 #2 of plan-master-2026-06-18. F-030 flagged ``cost_usd`` as NULL
on the bulk of ``experiment_runs`` rows. We use token volume + a static
per-model price table (input USD / 1M tokens, output USD / 1M tokens)
because the lab spans 30+ identifiers across local + hosted backends
and a single source of truth (LiteLLM proxy) does not cover the local
backends.

The table is *deliberately conservative*:

* Local Ollama / vLLM models → ``0.0`` USD (no marginal cost).
* Hosted models priced at mid-2026 list rates known at authoring time.
* Any model not in the table returns ``None`` (caller skips rather
  than fabricates a number).

Use :func:`compute_cost_usd` for the per-call wire-up and the backfill
script. The :data:`MODEL_PRICES` dict is intentionally an open
module-level constant so callers can extend it for ad-hoc experiments
without a code change.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Final

__all__ = [
    "MODEL_PRICES",
    "ModelPrice",
    "compute_cost_usd",
    "resolve_price",
]


@dataclass(frozen=True)
class ModelPrice:
    """USD price per **1M tokens** for one model identifier.

    Attributes:
        input_per_1m: input-side price in USD per 1,000,000 tokens.
        output_per_1m: output-side price in USD per 1,000,000 tokens.
        note: free-form annotation (citation / dated source / TODO).
    """

    input_per_1m: Decimal
    output_per_1m: Decimal
    note: str = ""


def _p(input_per_1m: float | str, output_per_1m: float | str, note: str = "") -> ModelPrice:
    return ModelPrice(
        input_per_1m=Decimal(str(input_per_1m)),
        output_per_1m=Decimal(str(output_per_1m)),
        note=note,
    )


# Mid-2026 list prices. Local models priced at 0 (no marginal compute
# cost charged back; GPU-second cost lives in cost_gpu_sec). Keys cover
# the litellm_id values that appear in ``experiment_runs`` for the
# 31-model F-030 backfill window.
MODEL_PRICES: Final[dict[str, ModelPrice]] = {
    # --- Anthropic (mid-2026 list) -----------------------------------
    "claude-opus-4-7": _p(15.00, 75.00, "Anthropic list price 2026-06"),
    "claude-sonnet-4-5": _p(3.00, 15.00, "Anthropic list price 2026-06"),
    "claude-haiku-4-5": _p(1.00, 5.00, "Anthropic list price 2026-06"),
    "claude-fable-1": _p(0.80, 4.00, "Anthropic list price 2026-06"),
    # --- OpenAI (mid-2026 list) --------------------------------------
    "gpt-4o-mini": _p(0.15, 0.60, "OpenAI list price 2026-06"),
    "gpt-oss-120b-cloud": _p(0.50, 1.50, "TODO: pricing — hosted GPT-OSS-120B mid-2026 estimate"),
    "gpt-oss-20b-cloud": _p(0.10, 0.30, "TODO: pricing — hosted GPT-OSS-20B mid-2026 estimate"),
    # --- Moonshot / Kimi ---------------------------------------------
    "kimi-k2.6-cloud": _p(0.60, 2.50, "Moonshot list price 2026-06"),
    # --- Z.ai / GLM --------------------------------------------------
    "glm-5.1-cloud": _p(0.50, 1.50, "TODO: pricing — Z.ai GLM-5.1 hosted estimate"),
    # --- DeepSeek ----------------------------------------------------
    "deepseek-v4-pro-cloud": _p(0.27, 1.10, "DeepSeek list price 2026-06"),
    # --- MiniMax -----------------------------------------------------
    "minimax-m3-cloud": _p(0.30, 1.20, "TODO: pricing — MiniMax M3 hosted estimate"),
    # --- Qwen hosted -------------------------------------------------
    "qwen3-coder-480b-cloud": _p(0.80, 2.40, "TODO: pricing — Qwen3-Coder-480B hosted estimate"),
    "qwen3-vl-235b-cloud": _p(0.50, 1.50, "TODO: pricing — Qwen3-VL-235B hosted estimate"),
    # --- Local: marginal cost == 0 -----------------------------------
    "qwen3-4b": _p(0.0, 0.0, "local"),
    "qwen3-4b-awq": _p(0.0, 0.0, "local"),
    "qwen3-4b-ft-toolcall-q4-latest": _p(0.0, 0.0, "local"),
    "qwen3-14b-q4": _p(0.0, 0.0, "local"),
    "qwen3-30b-a3b-moe": _p(0.0, 0.0, "local"),
    "qwen3-30b-a3b-ollama": _p(0.0, 0.0, "local"),
    "qwen3-coder-30b": _p(0.0, 0.0, "local"),
    "qwen2.5-coder-32b-q4_k_m": _p(0.0, 0.0, "local"),
    "llama3.1-8b-q4": _p(0.0, 0.0, "local"),
    "llama-3.3-70b-q4-local": _p(0.0, 0.0, "local"),
    "guard/llama-guard-3-8b": _p(0.0, 0.0, "local (Ollama llama-guard3:8b, ADR-027)"),
    "gemma3-12b-q4": _p(0.0, 0.0, "local"),
    "gemma4-12b": _p(0.0, 0.0, "local"),
    "phi4": _p(0.0, 0.0, "local"),
    "phi-4-reasoning-14b": _p(0.0, 0.0, "local"),
    "nemotron-3-nano-4b": _p(0.0, 0.0, "local"),
    "nemotron-nano-9b-v2": _p(0.0, 0.0, "local"),
    "nemotron-nano-9b-v2-ollama": _p(0.0, 0.0, "local"),
    "hermes-4.3-36b": _p(0.0, 0.0, "local"),
    "devstral-24b": _p(0.0, 0.0, "local"),
    "granite4-tiny-h": _p(0.0, 0.0, "local"),
    "gpt-oss-20b-local": _p(0.0, 0.0, "local"),
    "gpt-oss-20b-ollama": _p(0.0, 0.0, "local"),
    "embeddinggemma-latest": _p(0.0, 0.0, "local embedding model"),
}


_ONE_MILLION = Decimal("1000000")


def resolve_price(model: str) -> ModelPrice | None:
    """Look up the price for a model identifier.

    Tries an exact match first, then a case-insensitive match. Returns
    ``None`` when the model is unknown so callers can choose to skip
    rather than fabricate a number.
    """
    if not model:
        return None
    if model in MODEL_PRICES:
        return MODEL_PRICES[model]
    lowered = model.lower()
    for key, price in MODEL_PRICES.items():
        if key.lower() == lowered:
            return price
    return None


def compute_cost_usd(
    model: str,
    tokens_in: int | None,
    tokens_out: int | None,
) -> Decimal | None:
    """Compute the per-call USD cost for one ``experiment_runs`` row.

    Args:
        model: the model identifier as it appears in ``models.litellm_id``.
        tokens_in: input/prompt tokens; ``None`` is treated as 0.
        tokens_out: output/completion tokens; ``None`` is treated as 0.

    Returns:
        Decimal cost in USD, or ``None`` when the model is unknown to
        the price table. A known-free local model with non-zero tokens
        returns ``Decimal("0")``.
    """
    price = resolve_price(model)
    if price is None:
        return None
    t_in = Decimal(int(tokens_in or 0))
    t_out = Decimal(int(tokens_out or 0))
    cost = (t_in * price.input_per_1m + t_out * price.output_per_1m) / _ONE_MILLION
    # experiment_runs.cost_usd is NUMERIC(10,6) — quantize so we never
    # hand psycopg a value the column can't store.
    return cost.quantize(Decimal("0.000001"))
