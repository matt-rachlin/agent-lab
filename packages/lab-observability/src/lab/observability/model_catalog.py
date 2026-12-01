"""Single source of truth for model tier / layer classification data.

Before this module the same tables were copy-pasted across four places and
drifted:

- ``lab.platform.litellm_client.LOCAL_MODEL_HINTS`` / ``classify_layer``
- ``lab.platform.model_tier.classify_tier`` / ``TIER_OVERRIDES``
- ``lab.observability.quota._MODEL_WEIGHTS``
- ``apps/eval-dashboard/pages/3_Leaderboard.py`` (its own duplicated copy)

They drifted: the quota weights still keyed the *old* cloud model names
(``deepseek-v31-671b-cloud``, ``kimi-k2-thinking-cloud``) after the LiteLLM
config and cost table had moved on to ``deepseek-v4-pro-cloud`` /
``kimi-k2.6-cloud``.

This module holds the canonical **data** only — no I/O, no platform imports —
so it sits at the bottom of the package DAG (lab-observability) and can be
imported by both ``lab.observability.quota`` (same package) and
``lab.platform.*`` (platform depends on observability). The tier suffix rules +
overrides live here; the ``classify_tier`` function itself stays in
``lab.platform.model_tier`` (reading these tables) so existing importers and
its runtime-override monkeypatch keep working. The layer classifier that needs
frontier regexes likewise stays in ``lab.platform`` where those patterns live.

Cross-check when editing: model ids must match ``conf/serving/litellm-config.yaml``
``model_name`` values and ``lab.observability.cost.MODEL_PRICES`` keys.

Authoritative source (2026-07-16, EXEC-01): the *live* per-alias tier / layer /
engine roster is now :mod:`lab.platform.serving_catalog`, which parses the
serving YAML directly. The suffix rules + ``TIER_OVERRIDES`` below remain the
**conservative fallback** for off-config names (``classify_tier`` consults the
catalog first, then these), and ``MODEL_WEIGHTS`` stays the quota-tracker cost
weight. This module is no longer the tier source of truth for aliases that are
actually in the serving config.
"""

from __future__ import annotations

from typing import Literal

Tier = Literal[0, 1, 2]

# --- Layer classification hints (ADR-035) -------------------------------
#: Substrings that mark a model_id as a *local* (Layer-1) build. Mirrors the
#: copy in ``lab.platform.litellm_client`` (which can't yet import this module
#: — see the follow-up note in that file's tests).
LOCAL_MODEL_HINTS: tuple[str, ...] = (
    "qwen3-",
    "gemma",
    "deepseek-r1-7b",
    "deepseek-r1-14b",
    "llama-",
    "-q4",
    "-q5",
    "-q8",
    "-gguf",
    "-local",
)

# --- Tier classification (ADR-026) --------------------------------------
#: Suffix → tier rules. Order matters: frontier before cloud.
CLOUD_SUFFIX = "-cloud"
FRONTIER_SUFFIX = "-frontier"

#: Explicit per-model tier overrides for names that don't match a suffix rule.
#: Keys match ``model_litellm_id`` exactly (no fuzzy match).
TIER_OVERRIDES: dict[str, Tier] = {
    # Pre-existing models whose names ARE cloud but don't end -cloud:
    # (none today; populated when a non-suffixed cloud model lands)
}


# --- Quota cost weights -------------------------------------------------
#: Relative GPU-second "cost weight" per 1K output tokens, per cloud model.
#: Calibrate empirically. Keys are canonical ``litellm_id`` values — verified
#: against ``lab.observability.cost.MODEL_PRICES`` and the LiteLLM config
#: (2026-07-10 drift fix: v31-671b → v4-pro, k2-thinking → k2.6).
MODEL_WEIGHTS: dict[str, float] = {
    "gpt-oss-20b-cloud": 1.0,
    "gpt-oss-120b-cloud": 6.0,
    "qwen3-coder-480b-cloud": 24.0,
    "deepseek-v4-pro-cloud": 33.0,
    "kimi-k2.6-cloud": 50.0,
    "qwen3-vl-235b-cloud": 12.0,
    # Legacy route still present in litellm-config.yaml; keep its weight so
    # historical experiment_runs rows don't fall to the default.
    "deepseek-v31-671b-cloud": 33.0,
}

#: Fallback weight for a cloud model absent from :data:`MODEL_WEIGHTS`.
DEFAULT_MODEL_WEIGHT = 5.0


__all__ = [
    "CLOUD_SUFFIX",
    "DEFAULT_MODEL_WEIGHT",
    "FRONTIER_SUFFIX",
    "LOCAL_MODEL_HINTS",
    "MODEL_WEIGHTS",
    "TIER_OVERRIDES",
    "Tier",
]
