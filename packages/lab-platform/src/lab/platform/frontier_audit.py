# ruff: noqa: S112
"""Frontier-tier audit hook + dispatch guard for ADR-035 scarcity discipline.

Per ADR-035 §"Layer 3 — Frontier", every Layer-3 model call must:

1. Emit an audit log line to a fixed JSONL file so the lab can grep
   for frontier usage post-hoc.
2. Tag any active MLflow run with ``tier=frontier`` so the scoreboard
   reader can distinguish L2-deployable from L3-dependent claims.
3. Increment a per-actor counter so the ADR-026 cost cap surfaces
   the L3 spend immediately, not just at the end of a sweep.

The hook is structural — scripts must invoke ``record_frontier_call``
before or after the actual LiteLLM call. Wiring into the LiteLLM
proxy itself (so the audit is automatic) is a Phase-N integration
documented in ``docs/runbooks/frontier-tier-audit-2026-06-19.md``.

Frontier-model identification: a model_id is frontier if it matches
any pattern in :data:`FRONTIER_MODEL_PATTERNS`. Match is regex on the
model name as known to LiteLLM (the same name the proxy routes on).

**Soft gate (amended 2026-06-19).** The original draft of this module
shipped a hard runtime block (``LAB_FRONTIER_API_ENABLED`` +
allowlist). The user reverted: the scope of work — not env-var
registration — is the gate. We simply don't write L3-dispatching code
yet. ``assert_frontier_allowed`` remains as a warn-and-log soft
check (so a stray L3 call surfaces at runtime), but it no longer
raises by default. The discipline is upstream: code reviews + the
ADR-035 scarcity rule keep L3 dispatch out of scripts until we
decide to wire it.
"""

from __future__ import annotations

import json
import logging
import os
import re
import threading
import time
from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

# Models classified as Layer 3 per ADR-035. Update with intention; every
# entry here is a model whose call costs Layer-3 budget. Pattern is matched
# with ``re.search`` against the LiteLLM model_id.
FRONTIER_MODEL_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"^claude-(opus|sonnet|haiku|fable)"),
    re.compile(r"^gpt-5"),
    re.compile(r"^gpt-4\.5"),
    re.compile(r"^o1-"),
    re.compile(r"^o3-"),
    re.compile(r"^gemini-(2|3)"),
    re.compile(r"^deepseek-r1-(671b|huge)"),  # the very-large open-source ones
    re.compile(r"^qwen3-coder-480b-cloud"),  # currently the most expensive OS on Ollama Cloud
)

AUDIT_LOG_PATH = Path(
    os.environ.get("LAB_FRONTIER_AUDIT_LOG", "/data/lab/logs/frontier-audit.jsonl")
)


def _audit_log_path() -> Path:
    """Read the audit-log path at CALL time so tests can redirect it via env
    without reload() (reload corrupts cross-module class/function identity)."""
    return Path(os.environ.get("LAB_FRONTIER_AUDIT_LOG", "/data/lab/logs/frontier-audit.jsonl"))


_lock = threading.Lock()


class FrontierDispatchBlocked(RuntimeError):
    """Raised by ``assert_frontier_allowed`` ONLY when
    ``LAB_FRONTIER_STRICT=1`` is set. The soft-gate default warns and
    logs rather than raising. Per the 2026-06-19 amendment, the gate is
    the scope of our work — not an env-var registration."""


@dataclass
class FrontierCall:
    """One record written per Layer-3 call."""

    ts: float
    model_id: str
    actor: str
    purpose: str
    cost_usd: float
    extra: dict[str, Any] = field(default_factory=dict)

    def as_dict(self) -> dict[str, Any]:
        d = {
            "ts": self.ts,
            "ts_iso": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(self.ts)),
            "model_id": self.model_id,
            "actor": self.actor,
            "purpose": self.purpose,
            "cost_usd": self.cost_usd,
        }
        if self.extra:
            d["extra"] = self.extra
        return d


def is_frontier(model_id: str, *, patterns: Iterable[re.Pattern[str]] | None = None) -> bool:
    """Return True if ``model_id`` matches any frontier pattern."""
    pats = patterns or FRONTIER_MODEL_PATTERNS
    return any(p.search(model_id) for p in pats)


def assert_frontier_allowed(actor: str, *, model_id: str | None = None) -> None:
    """Soft check that an L3 dispatch is intentional.

    Per the 2026-06-19 amendment, the gate is the scope of our work,
    not env-var registration. Default behavior is a single WARNING log
    line + audit record so a stray L3 call surfaces. To make the gate
    hard (raise :class:`FrontierDispatchBlocked`), set
    ``LAB_FRONTIER_STRICT=1`` — useful for CI / production runs where
    you want a definitive failure rather than a log line.

    Call this BEFORE the actual LiteLLM call so the warning fires in
    the right place; the function does not block by default.
    """
    strict = os.environ.get("LAB_FRONTIER_STRICT", "0") == "1"
    msg = (
        f"[frontier-soft-gate] Layer-3 dispatch attempted; "
        f"actor={actor!r} model_id={model_id!r}. Per ADR-035 the call is "
        f"recorded in the audit log; review whether L3 is on the deployable "
        f"critical path here."
    )
    if strict:
        raise FrontierDispatchBlocked(msg)
    logger.warning(msg)


def frontier_provider_configured() -> bool:
    """True only when a Tier-2 provider is EXPLICITLY configured AND live.

    Owner decision (2026-07-16, layers-to-shipped): Tier-2/frontier stays inert
    with an *enforced* guard — structurally ready, zero live frontier spend. A
    provider counts as configured only when BOTH:

    * ``LAB_FRONTIER_PROVIDER`` names it (explicit operator opt-in), AND
    * the live serving catalog actually carries an ENABLED tier-2 route.

    With neither present (the shipped default) this returns False and
    :func:`assert_frontier_admission` refuses all tier-2 routing. This replaces
    the old soft warn-only posture with the hard admission ADR-035 §270-288
    always intended.
    """
    if not os.environ.get("LAB_FRONTIER_PROVIDER", "").strip():
        return False
    try:
        from lab.platform.serving_catalog import get_serving_catalog

        cat = get_serving_catalog()
        return any(cat.routes[name].enabled for name in cat.by_tier(2))
    except Exception:  # pragma: no cover - absent/broken catalog => not configured
        return False


def _frontier_actor_allowed(actor: str) -> bool:
    """True if ``actor`` is on the explicit ``LAB_FRONTIER_ACTORS`` allowlist."""
    allow = {a.strip() for a in os.environ.get("LAB_FRONTIER_ACTORS", "").split(",") if a.strip()}
    return actor in allow


def assert_frontier_admission(*, actor: str, model_id: str, tier: int) -> None:
    """HARD admission guard for genuine Tier-2 (frontier) routing (EXEC-05).

    Enforced, not opt-in: a tier-2 call is REFUSED unless a provider is
    explicitly configured AND the actor is on the frontier allowlist. Keyed on
    the ADR-026 spend **tier**, not the ADR-035 scoreboard *layer* — so an
    open-weight tier-1 cloud model tagged ``layer=frontier`` for cost-visibility
    (e.g. ``qwen3-coder-480b-cloud``) is NOT blocked; only a real frontier
    admission (tier 2) is.

    Raises :class:`FrontierDispatchBlocked` when tier == 2 and either no
    provider is configured (the shipped default — frontier is inert) or the
    actor is not allowlisted. tier < 2 returns immediately.
    """
    if tier < 2:
        return
    if not frontier_provider_configured():
        raise FrontierDispatchBlocked(
            f"[frontier-admission] tier-2 routing refused for actor={actor!r} "
            f"model_id={model_id!r}: no Tier-2 provider configured. Frontier is inert "
            f"by owner decision (layers-to-shipped 2026-07-16) — set LAB_FRONTIER_PROVIDER "
            f"AND add an enabled tier-2 route to conf/serving/litellm-config.yaml to lift it."
        )
    if not _frontier_actor_allowed(actor):
        raise FrontierDispatchBlocked(
            f"[frontier-admission] tier-2 routing refused: actor={actor!r} is not on the "
            f"LAB_FRONTIER_ACTORS allowlist (model_id={model_id!r})."
        )


def _append_audit_line(record: FrontierCall) -> None:
    """Append one JSON line to the audit log; idempotent on directory."""
    _p = _audit_log_path()
    _p.parent.mkdir(parents=True, exist_ok=True)
    with _lock, _p.open("a", encoding="utf-8") as f:
        f.write(json.dumps(record.as_dict(), sort_keys=True) + "\n")


def _tag_active_mlflow_run(model_id: str) -> None:
    """If an MLflow run is active, tag it ``tier=frontier``.

    Silent no-op if MLflow isn't installed or no run is active — the
    scoreboard reader picks this up at query time on whatever runs do
    have the tag.
    """
    try:
        import mlflow  # pyright: ignore[reportMissingImports]

        run = mlflow.active_run()  # pyright: ignore[reportAttributeAccessIssue]
        if run is None:
            return
        mlflow.set_tag("tier", "frontier")  # pyright: ignore[reportAttributeAccessIssue]
        mlflow.set_tag("frontier_model_id", model_id)  # pyright: ignore[reportAttributeAccessIssue]
    except Exception as exc:  # pragma: no cover
        logger.debug("mlflow tag skipped (%s)", exc)


def record_frontier_call(
    *,
    model_id: str,
    actor: str,
    purpose: str,
    cost_usd: float = 0.0,
    extra: dict[str, Any] | None = None,
) -> bool:
    """Record a frontier-tier call per ADR-035 §scarcity-discipline.

    Returns True if the call was classified as frontier (and audit fired),
    False if the model_id is not in the frontier list. Callers should
    invoke this BEFORE the actual LiteLLM call for cost-cap-style gates,
    or AFTER if they want to record actual ``cost_usd`` (the call site
    knows its own cost).

    The function is idempotent on infrastructure: it lazily creates the
    audit-log directory; it silently no-ops on MLflow if the run isn't
    active.
    """
    if not is_frontier(model_id):
        return False
    record = FrontierCall(
        ts=time.time(),
        model_id=model_id,
        actor=actor,
        purpose=purpose,
        cost_usd=cost_usd,
        extra=extra or {},
    )
    _append_audit_line(record)
    _tag_active_mlflow_run(model_id)
    logger.info(
        "[frontier-audit] model=%s actor=%s purpose=%s cost=$%.4f",
        model_id,
        actor,
        purpose,
        cost_usd,
    )
    return True


def summarize_audit_log(
    *, log_path: Path | None = None, since_ts: float | None = None
) -> dict[str, Any]:
    """Quick aggregate over the audit log; for scoreboard / dashboard use.

    Returns ``{total_calls, total_cost_usd, by_actor, by_model_id}``.
    """
    path = log_path or _audit_log_path()
    if not path.exists():
        return {
            "total_calls": 0,
            "total_cost_usd": 0.0,
            "by_actor": {},
            "by_model_id": {},
        }
    total_calls = 0
    total_cost = 0.0
    by_actor: dict[str, dict[str, Any]] = {}
    by_model: dict[str, dict[str, Any]] = {}
    with path.open(encoding="utf-8") as f:
        for line in f:
            try:
                rec = json.loads(line)
            except Exception:
                continue
            if since_ts is not None and float(rec.get("ts", 0)) < since_ts:
                continue
            total_calls += 1
            cost = float(rec.get("cost_usd", 0.0))
            total_cost += cost
            actor = str(rec.get("actor", "unknown"))
            model_id = str(rec.get("model_id", "unknown"))
            by_actor.setdefault(actor, {"calls": 0, "cost_usd": 0.0})
            by_actor[actor]["calls"] += 1
            by_actor[actor]["cost_usd"] += cost
            by_model.setdefault(model_id, {"calls": 0, "cost_usd": 0.0})
            by_model[model_id]["calls"] += 1
            by_model[model_id]["cost_usd"] += cost
    return {
        "total_calls": total_calls,
        "total_cost_usd": total_cost,
        "by_actor": by_actor,
        "by_model_id": by_model,
    }
