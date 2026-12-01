# LAB_COMPLETION_EXEMPT: this IS the wrapper implementation.
"""Lab-aware LiteLLM client — the single audited LLM dispatch chokepoint.

Every lab LLM call funnels through one internal :func:`_post_chat` so the
per-call discipline is applied in exactly one place (2026-07-10 master
review, "no single instrumented chokepoint"). The three public entry
points — :func:`lab_completion`, :func:`call_via_harness`, and the
agent-runtime fallback wrapper :func:`lab_chat_completion` — are thin
shells around it. On each call ``_post_chat``:

- **Layer classification** (per ADR-035): tags L1 / L2 / L3 from the
  model_id pattern map, and **tier classification** (ADR-026) for the
  spend ledger.
- **Frontier audit** (ADR-035 §"Layer 3"): L3 calls auto-fire
  ``record_frontier_call`` for the audit log + MLflow tier tag, and go
  through the soft-gate ``assert_frontier_allowed``; a genuine tier-2 call
  hits the HARD ``assert_frontier_admission`` guard (EXEC-05).
- **Route policy** (EXEC-03/04/06): when a ``WorkloadContext`` is supplied,
  ``resolve_route`` enforces the local-only floor, body max-tier, and
  certified-traffic (SGLang) guard BEFORE dispatch, and logs a route receipt.
- **Spend authority** (ADR-026 / EXEC-07): ATOMIC reservation — ``reserve_spend``
  reserves the call's MAXIMUM cost BEFORE the request (fail-closed — a cap/tier
  refusal or an unreachable ledger on a tier>0 call aborts), ``finalize_spend``
  records the ACTUAL cost after (fail-open, idempotent on the reservation id),
  and ``release_spend`` frees the hold if the call never bills. A concurrent
  burst therefore cannot cross the daily ceiling.
- **MLflow tier tagging**: any active MLflow run gets ``tier=local`` /
  ``cloud`` / ``frontier``.
- **Cost accounting**: prefers the proxy's ``usage.cost_usd``; when that
  is 0/absent (all local + Ollama-Cloud calls) computes a proxy-dollar
  from the token counts x the static rate table and marks it
  ``cost_source="proxy_rate"`` vs ``"provider"``.
- **labjobs visibility**: per-call latency + cost logged to the active
  ``Job`` if one is in scope.

The client is a drop-in shim — callers swap ``litellm.completion(...)``
for ``lab_completion(model, messages, ...)`` and get the discipline
for free.
"""

from __future__ import annotations

import contextlib
import logging
import os
import time
from typing import Any

import httpx

from lab.observability.cost import compute_cost_usd
from lab.platform.frontier_audit import (
    assert_frontier_admission,
    assert_frontier_allowed,
    is_frontier,
    record_frontier_call,
)
from lab.platform.model_harness import ModelHarness, ParsedResponse
from lab.platform.model_tier import Tier, classify_tier
from lab.platform.route_policy import (
    RoutePolicy,
    WorkloadContext,
    build_receipt,
    resolve_route,
)
from lab.platform.serving_catalog import ServingCatalogError, get_serving_catalog
from lab.platform.spend import finalize_spend, release_spend, reserve_spend

logger = logging.getLogger(__name__)

DEFAULT_LITELLM_URL = "http://localhost:4000"
DEFAULT_TIMEOUT_SEC = 120

# ADR-035 layer classification. Local first (cheapest), cloud OS second
# (Ollama Cloud default), frontier last (matched via FRONTIER_MODEL_PATTERNS
# in frontier_audit).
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


def classify_layer(model_id: str) -> str:
    """Return ``'local'`` / ``'cloud'`` / ``'frontier'`` for ``model_id``.

    Order matters: frontier takes precedence over cloud (some L3 models
    have ``-cloud`` in the slug); cloud takes precedence over local
    (some L2 IDs share substrings with quantized local builds).
    """
    if is_frontier(model_id):
        return "frontier"
    if "-cloud" in model_id:
        return "cloud"
    if any(h in model_id for h in LOCAL_MODEL_HINTS):
        return "local"
    return "cloud"


def _tag_mlflow_tier(layer: str, model_id: str) -> None:
    try:
        import mlflow  # pyright: ignore[reportMissingImports]

        run = mlflow.active_run()  # pyright: ignore[reportAttributeAccessIssue]
        if run is None:
            return
        mlflow.set_tag("tier", layer)  # pyright: ignore[reportAttributeAccessIssue]
        mlflow.set_tag("model_id", model_id)  # pyright: ignore[reportAttributeAccessIssue]
    except Exception as exc:  # pragma: no cover
        logger.debug("mlflow tag skipped (%s)", exc)


def _emit_labjob_log(line: str) -> None:
    """Push a log line into the active labjob if one is in scope."""
    try:
        from lab.platform.labjobs import current_job

        job = current_job()
        if job is not None:
            job.log(line)
    except Exception as exc:  # pragma: no cover
        logger.debug("labjob log skipped (%s)", exc)


def _maybe_record_usage(
    *,
    actor: str,
    model: str,
    layer: str,
    response: dict[str, Any],
    elapsed: float,
    purpose: str,
) -> None:
    """Persist this call's usage to the profiling sink — OPT-IN, soft-degrading.

    No-op unless ``LAB_USAGE_TRACE`` is set (the default). When enabled, folds in
    the ambient ``usage_context`` (stage / trace_id / run_id) and writes an
    ``llm_call_trace`` row for the ``profile_by_actor`` / ``profile_by_stage``
    rollups. Never raises — profiling must not break an LLM call. The env check
    runs first so the disabled hot path costs one ``os.environ`` lookup and no
    import / DB round-trip.
    """
    # Env check first (inline, no import) so the disabled path is zero-cost.
    if os.environ.get("LAB_USAGE_TRACE", "").strip().lower() not in ("1", "true", "yes", "on"):
        return
    try:
        from lab.platform.usage_trace import record_completion

        record_completion(
            actor=actor,
            model=model,
            layer=layer,
            response=response,
            elapsed_sec=elapsed,
            purpose=purpose,
        )
    except Exception as exc:  # pragma: no cover - profiling never breaks a call
        logger.debug("usage_trace record skipped (%s)", exc)


# Round-ish num_ctx values a truncated response tends to land on. When a
# completion stops with finish_reason=length AND total_tokens sits within 2% of
# one of these, the likely cause is a too-small num_ctx swallowing the whole
# budget before the completion turn — the gemma num_ctx=4096 failure mode where
# tool results fill 4096 total and the completion turn gets ~1 token. Load-
# dependent, masquerades as a prompt/capability bug; the WARN is the cheap
# tell-tale.
_SUSPECT_CTX_SIZES: tuple[int, ...] = (2048, 4096, 8192, 16384, 32768, 65536, 131072)


def _warn_if_ceiling_truncation(data: dict[str, Any], model: str) -> None:
    """Log a WARNING when a completion looks num_ctx-truncated. Never raises."""
    try:
        choices = data.get("choices") or []
        if not choices:
            return
        finish_reason = choices[0].get("finish_reason")
        if finish_reason != "length":
            return
        usage = data.get("usage") or {}
        total = usage.get("total_tokens")
        if not isinstance(total, (int, float)) or total <= 0:
            return
        for size in _SUSPECT_CTX_SIZES:
            if abs(total - size) <= 0.02 * size:
                logger.warning(
                    "finish_reason=length with total_tokens=%s ~= context ceiling %d for "
                    "model %r — suspected num_ctx truncation (e.g. gemma num_ctx=4096 fills "
                    "the budget with tool results and leaves the completion turn ~1 token). "
                    "Raise num_ctx (e.g. 8192) or shrink the prompt.",
                    total,
                    size,
                    model,
                )
                return
    except Exception as exc:  # pragma: no cover - detector must never break a call
        logger.debug("ceiling-truncation detector skipped (%s)", exc)


def _resolve_cost(model: str, usage: dict[str, Any]) -> tuple[float, str]:
    """Resolve per-call USD cost, preferring the provider's number.

    Returns ``(cost_usd, cost_source)``:

    - ``("provider")`` when the proxy reported a positive
      ``usage.cost_usd``.
    - ``("proxy_rate")`` when we fall back to the static rate table
      (``lab.observability.cost``) — the case for every local + Ollama-
      Cloud call, which report ``cost_usd == 0``.
    - ``(0.0, "provider")`` when the model is unknown to the rate table
      (nothing to attribute; never fabricate a number).
    """
    provider = float(usage.get("cost_usd") or 0.0)
    if provider > 0:
        return provider, "provider"
    computed = compute_cost_usd(model, usage.get("prompt_tokens"), usage.get("completion_tokens"))
    if computed is not None:
        return float(computed), "proxy_rate"
    return 0.0, "provider"


def _estimate_max_cost_usd(model: str, body: dict[str, Any]) -> float:
    """Upper-bound USD cost of this call, for the pre-call spend reservation.

    Prefers the live serving catalog's per-token price; estimates prompt tokens
    from message length (chars/4) and output tokens from ``max_tokens``. Falls
    back to the static rate table when the model is off-config. Returns 0.0 when
    no price is known (a floor of 1 micro is still reserved by ``reserve_spend``
    for tier>0 so an unpriced paid call cannot bypass the at-cap boundary).
    """
    max_tokens = int(body.get("max_tokens") or 4096)
    prompt_chars = sum(len(str(m.get("content") or "")) for m in body.get("messages") or [])
    prompt_tokens = prompt_chars // 4
    try:
        route = get_serving_catalog().get(model)
    except Exception:  # pragma: no cover - fail-soft to the rate table
        route = None
    if route is not None and (route.input_cost_per_token or route.output_cost_per_token):
        return route.max_call_cost_usd(max_output_tokens=max_tokens, prompt_tokens=prompt_tokens)
    computed = compute_cost_usd(model, prompt_tokens, max_tokens)
    return float(computed) if computed is not None else 0.0


def _enforce_route_policy(
    *,
    model: str,
    actor: str,
    tier: Tier,
    workload: WorkloadContext | None,
    policy: RoutePolicy | None,
) -> None:
    """Run the provider-neutral route policy when a workload context is supplied.

    Opt-in: callers that pass a :class:`WorkloadContext` get the full fail-closed
    policy (SGLang-certified guard, private/local-only floor, body max-tier,
    frontier admission, cost ceiling) BEFORE dispatch, plus a route receipt in
    the labjob log. Off-config models (not in the catalog) skip policy resolution
    but STILL get the tier-2 admission guard below.
    """
    if workload is None:
        return
    try:
        catalog = get_serving_catalog()
        decision = resolve_route(
            requested_model=model, context=workload, policy=policy, catalog=catalog
        )
    except ServingCatalogError:
        return  # off-config alias: no catalog metadata to enforce against
    receipt = build_receipt(
        decision,
        context=workload,
        policy=policy or RoutePolicy(),
        catalog_source=str(catalog.source_path),
    )
    _emit_labjob_log(f"[route-receipt] {receipt.as_dict()}")


def _post_chat(
    *,
    model: str,
    body: dict[str, Any],
    actor: str,
    purpose: str,
    timeout_sec: int,
    url: str | None,
    api_key: str | None,
    harness_label: str = "",
    workload: WorkloadContext | None = None,
    policy: RoutePolicy | None = None,
) -> tuple[dict[str, Any], float]:
    """The single audited LLM dispatch chokepoint.

    All three public entry points build a request body and funnel it
    through here so the per-call discipline (layer/tier classification,
    frontier audit, spend gate, MLflow tag, cost accounting, labjob log,
    usage trace) lives in exactly one place.

    Fail-open vs fail-closed (mirrors ``spend.py``'s documented posture):

    - The **pre-call spend authority check is FAIL-CLOSED**: for a
      tier>0 call, a cap refusal *or* an unreachable ledger aborts the
      request — we never spend cloud money we cannot account for.
      tier-0 short-circuits inside ``check_spend_authority`` with no DB
      round-trip, so local calls are unaffected when Postgres is down.
    - **Everything else is FAIL-OPEN**: the post-call ``record_spend``,
      labjob log, usage trace, frontier audit, and MLflow tag never
      abort a completed call if their sink is down.

    Returns ``(response_json, elapsed_seconds)``. Raises ``RuntimeError``
    when ``LAB_LITELLM_KEY`` is unset and ``httpx.HTTPStatusError`` on a
    non-2xx response.
    """
    layer = classify_layer(model)
    tier: Tier = classify_tier(model)
    base_url = (url or os.environ.get("LAB_LITELLM_URL", DEFAULT_LITELLM_URL)).rstrip("/")
    key = api_key or os.environ.get("LAB_LITELLM_KEY", "").strip()
    if not key:
        raise RuntimeError("LAB_LITELLM_KEY not set; cannot dispatch LLM call")

    if layer == "frontier":
        # Surfaces a warning by default; raises only under LAB_FRONTIER_STRICT=1.
        assert_frontier_allowed(actor, model_id=model)

    # HARD frontier admission (EXEC-05): a genuine tier-2 call is refused unless
    # a provider is explicitly configured + the actor is allowlisted. Inert by
    # owner decision, so this aborts any tier-2 dispatch by default. Keyed on
    # spend-tier 2, so a tier-1 layer=frontier model is unaffected.
    assert_frontier_admission(actor=actor, model_id=model, tier=tier)

    # Provider-neutral route policy (EXEC-03/04/06) — opt-in via workload.
    _enforce_route_policy(model=model, actor=actor, tier=tier, workload=workload, policy=policy)

    # Safety plane, pre-call (ADR-026 / EXEC-07). ATOMIC reservation: reserve
    # this call's MAXIMUM cost before HTTP so a concurrent burst can't cross the
    # daily ceiling. FAIL-CLOSED: a SpendCapExceeded / TierForbidden refusal OR a
    # Postgres-down error on a tier>0 call propagates and aborts. tier-0
    # short-circuits with no DB touch.
    reservation = reserve_spend(
        actor=actor, tier=tier, max_cost_usd=_estimate_max_cost_usd(model, body)
    )

    _tag_mlflow_tier(layer, model)

    try:
        t0 = time.monotonic()
        with httpx.Client(timeout=timeout_sec) as client:
            resp = client.post(
                base_url + "/v1/chat/completions",
                json=body,
                headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
            )
            resp.raise_for_status()
            data: dict[str, Any] = resp.json()
        elapsed = time.monotonic() - t0
    except BaseException:
        # The call never produced billable output — release the hold so it stops
        # counting against the ceiling (FAIL-OPEN: never mask the real error).
        with contextlib.suppress(Exception):
            release_spend(reservation=reservation)
        raise

    usage = data.get("usage") or {}
    _warn_if_ceiling_truncation(data, model)
    cost_usd, cost_source = _resolve_cost(model, usage)
    label = f" ({harness_label})" if harness_label else ""
    _emit_labjob_log(
        f"[{layer}]{label} {model} actor={actor} elapsed={elapsed:.1f}s "
        f"cost=${cost_usd:.4f} ({cost_source})"
    )
    _maybe_record_usage(
        actor=actor, model=model, layer=layer, response=data, elapsed=elapsed, purpose=purpose
    )

    if layer == "frontier":
        record_frontier_call(
            model_id=model,
            actor=actor,
            purpose=purpose,
            cost_usd=cost_usd,
            extra={"elapsed_seconds": elapsed, "cost_source": cost_source},
        )

    # Safety plane, post-call (ADR-026 / EXEC-07). Finalize the reservation with
    # the ACTUAL cost — idempotent on the reservation id, so a retried finalize
    # adds nothing. FAIL-OPEN: a ledger error never aborts a completed call.
    with contextlib.suppress(Exception):
        finalize_spend(reservation=reservation, actual_usd=cost_usd)

    return data, elapsed


def lab_completion(
    *,
    model: str,
    messages: list[dict[str, str]],
    actor: str,
    purpose: str = "",
    temperature: float = 0.0,
    max_tokens: int = 4096,
    seed: int | None = None,
    timeout_sec: int = DEFAULT_TIMEOUT_SEC,
    url: str | None = None,
    api_key: str | None = None,
    extra_body: dict[str, Any] | None = None,
    workload: WorkloadContext | None = None,
    policy: RoutePolicy | None = None,
) -> dict[str, Any]:
    """Issue a chat-completion call against the LiteLLM proxy with the full
    lab-aware discipline (see :func:`_post_chat`).

    Returns the raw JSON response. ``temperature`` defaults to ``0.0``
    (deterministic); sampling is an explicit opt-in. ``actor`` is required
    (used by the frontier audit + the ADR-026 spend gate); ``purpose`` is
    a short human-readable string for the audit row.

    ``workload`` + ``policy`` (opt-in) enforce the provider-neutral route policy
    before dispatch: a :class:`WorkloadContext` carries the local-only floor,
    body max-tier, and certified-traffic intent so the call is refused
    (fail-closed) if the requested route violates them.
    """
    body: dict[str, Any] = {
        "model": model,
        "messages": messages,
        "temperature": temperature,
        "max_tokens": max_tokens,
    }
    if seed is not None:
        body["seed"] = seed
    if extra_body:
        body.update(extra_body)

    data, _elapsed = _post_chat(
        model=model,
        body=body,
        actor=actor,
        purpose=purpose,
        timeout_sec=timeout_sec,
        url=url,
        api_key=api_key,
        workload=workload,
        policy=policy,
    )
    return data


def call_via_harness(
    *,
    harness: ModelHarness,
    actor: str,
    messages: list[dict[str, Any]],
    purpose: str = "",
    tools: list[dict[str, Any]] | None = None,
    thinking: bool | None = None,
    tool_choice: str | dict[str, Any] | None = None,
    max_tokens: int | None = None,
    temperature: float = 0.0,
    seed: int | None = None,
    timeout_sec: int = DEFAULT_TIMEOUT_SEC,
    url: str | None = None,
    api_key: str | None = None,
    extra_body: dict[str, Any] | None = None,
    **model_specific: Any,
) -> tuple[ParsedResponse, float]:
    """Call the LiteLLM proxy through a per-model harness.

    The harness (e.g. ``get_harness("glm-5.2-cloud")``) shapes the
    request body for one specific model — thinking control, reasoning
    effort, response_format quirks — and parses the response back into a
    normalized :class:`ParsedResponse`. New bodies / evaluators that need
    per-model decoding-surface correctness (the F-037 class of confound)
    should prefer this over :func:`lab_completion`.

    Routes through the same :func:`_post_chat` chokepoint as
    ``lab_completion`` (ADR-035 layer classification + frontier audit,
    ADR-026 spend gate, MLflow tier tag, cost accounting, labjobs). It
    just uses the harness for body shaping and response parsing.

    ``extra_body`` is a caller-supplied dict of wire-level passthrough
    knobs (e.g. Ollama ``num_ctx``, vendor options) merged into the body
    AFTER the harness builds it — these are transport-level, not harness-
    semantic, so they bypass the harness's ``reject_unknown_kwargs``
    guard. This is what lets the agent runtime keep the common
    ``num_ctx`` case on the audited harness path instead of the fallback.

    Returns ``(parsed, elapsed_seconds)``. Raises ``RuntimeError`` if
    ``LAB_LITELLM_KEY`` is unset, or ``httpx.HTTPStatusError`` on
    non-2xx. Per-model knobs (e.g. ``reasoning_effort``) flow through
    ``**model_specific`` to the harness's ``build_request``.
    """
    model = harness.name
    body = harness.build_request(
        messages=messages,
        tools=tools,
        thinking=thinking,
        tool_choice=tool_choice,
        max_tokens=max_tokens,
        temperature=temperature,
        seed=seed,
        **model_specific,
    )

    # The harness body uses OpenAI-standard top-level keys plus an
    # optional ``extra_body`` for backend-native knobs. The litellm
    # proxy merges extra_body into the top-level body server-side;
    # flatten here so the wire shape is consistent. Caller-supplied
    # ``extra_body`` (num_ctx, vendor passthrough) is merged last.
    harness_extra = body.pop("extra_body", None)
    if harness_extra:
        body.update(harness_extra)
    if extra_body:
        body.update(extra_body)

    data, elapsed = _post_chat(
        model=model,
        body=body,
        actor=actor,
        purpose=purpose,
        timeout_sec=timeout_sec,
        url=url,
        api_key=api_key,
        harness_label="harness",
    )
    return harness.parse_response(data), elapsed


def lab_chat_completion(
    *,
    model: str,
    messages: list[dict[str, Any]],
    actor: str,
    purpose: str = "",
    temperature: float = 0.0,
    top_p: float = 1.0,
    max_tokens: int | None = None,
    tools: list[dict[str, Any]] | None = None,
    tool_choice: str | dict[str, Any] | None = None,
    extra: dict[str, Any] | None = None,
    timeout_sec: int = DEFAULT_TIMEOUT_SEC,
    url: str | None = None,
    api_key: str | None = None,
) -> tuple[dict[str, Any], int]:
    """Audited platform-level wrapper around ``lab.core.llm.call_litellm_chat``.

    Builds the identical request shape as ``call_litellm_chat`` (the raw
    core client) but routes the POST through :func:`_post_chat` so the
    agent-runtime *fallback* path — non-harness models, or exotic wire
    extras — carries the SAME per-call discipline (spend gate, frontier
    audit, tier tag, cost accounting) as the harness path. Previously
    this fallback hit ``core.llm.call_litellm_chat`` directly and bypassed
    all audit (2026-07-10 review, Security #11 / Observability #2).

    Returns ``(response_json, latency_ms)`` matching ``call_litellm_chat``
    so it is a drop-in for the agent runtime's fallback branch.
    """
    body: dict[str, Any] = {
        "model": model,
        "messages": messages,
        "temperature": temperature,
        "top_p": top_p,
    }
    if max_tokens is not None:
        body["max_tokens"] = max_tokens
    if tools:
        body["tools"] = tools
        if tool_choice is not None:
            body["tool_choice"] = tool_choice
    if extra:
        for k, v in extra.items():
            if k == "system_prompt":
                # Consumed locally by message-building precedence, per
                # call_litellm_chat; never forwarded on the wire.
                continue
            body[k] = v

    data, elapsed = _post_chat(
        model=model,
        body=body,
        actor=actor,
        purpose=purpose,
        timeout_sec=timeout_sec,
        url=url,
        api_key=api_key,
        harness_label="fallback",
    )
    return data, int(elapsed * 1000)
