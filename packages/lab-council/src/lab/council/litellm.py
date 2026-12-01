"""Thin wrapper over ``lab.platform.litellm_client.lab_completion`` (R9).

``lab_completion`` is the *only* transport (design §12): it carries ADR-035
tier classification, the frontier audit, MLflow tier tagging, and labjobs
visibility. council never calls a provider directly (R15). This module adds
council's own budgeted virtual key and normalizes the response into a small
:class:`CompletionResult` the engine persists to the ledger.
"""

from __future__ import annotations

import os
from typing import Any

from pydantic import BaseModel

from lab.platform.litellm_client import lab_completion

ACTOR = "council"


class CompletionResult(BaseModel):
    """Normalized completion result (subset of the LiteLLM response)."""

    model: str
    text: str
    tokens_in: int | None = None
    tokens_out: int | None = None
    cost_usd: float | None = None
    latency_ms: int | None = None
    finish_reason: str | None = None
    raw: dict[str, Any]


def _extract_text(data: dict[str, Any]) -> str:
    try:
        choices = data.get("choices") or []
        if not choices:
            return ""
        msg = choices[0].get("message") or {}
        content = msg.get("content")
        return content if isinstance(content, str) else str(content or "")
    except Exception:
        return ""


def _extract_finish_reason(data: dict[str, Any]) -> str | None:
    try:
        choices = data.get("choices") or []
        if not choices:
            return None
        reason = choices[0].get("finish_reason")
        return str(reason) if reason is not None else None
    except Exception:
        return None


def council_completion(
    *,
    model: str,
    messages: list[dict[str, str]],
    mode: str,
    tag: str,
    max_tokens: int = 4096,
    temperature: float = 0.6,
    seed: int | None = None,
    timeout_sec: int = 900,
) -> CompletionResult:
    """Issue one consult call through ``lab_completion``.

    Spend is attributed to council's own budgeted virtual key
    (``COUNCIL_LITELLM_KEY``); when unset, ``None`` is passed so
    ``lab_completion`` falls back to its ``LAB_LITELLM_KEY`` handling.
    """
    import time

    api_key = os.environ.get("COUNCIL_LITELLM_KEY") or None
    t0 = time.monotonic()
    data = lab_completion(
        model=model,
        messages=messages,
        actor=ACTOR,
        purpose=f"{mode}:{tag}",
        temperature=temperature,
        max_tokens=max_tokens,
        seed=seed,
        timeout_sec=timeout_sec,
        api_key=api_key,
    )
    latency_ms = int((time.monotonic() - t0) * 1000)
    usage = data.get("usage") or {}
    return CompletionResult(
        model=model,
        text=_extract_text(data),
        tokens_in=usage.get("prompt_tokens"),
        tokens_out=usage.get("completion_tokens"),
        cost_usd=float(usage["cost_usd"]) if usage.get("cost_usd") is not None else None,
        latency_ms=latency_ms,
        finish_reason=_extract_finish_reason(data),
        raw=data,
    )
