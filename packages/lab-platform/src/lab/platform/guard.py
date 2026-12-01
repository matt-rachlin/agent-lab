"""Llama-Guard-3 thin client — ADR-027 guardrail layer.

Routes safety-classification calls through LiteLLM under the `guard/*`
virtual-model namespace. The actual classifier (Llama-Guard-3-8B) sits behind
LiteLLM like any other model; this client is a *contract*, not the model.

Two public entry points:

  * :func:`check_input`  — classify a candidate prompt before it hits a body.
  * :func:`check_output` — classify a body's completion before it is consumed.

Both return a :class:`GuardVerdict`. Verdicts are structured: ``safe`` is the
operational flag, ``category`` is the Llama-Guard-3 taxonomy code (``S1`` …
``S14``) when unsafe, and ``raw`` carries the underlying classifier text for
audit.

Soft-degrade contract (ADR-027 §"Decision"):
  If the LiteLLM proxy returns 404 (or some other "model not configured"
  signal), the client logs a warning and returns a *safe* verdict with
  ``raw='guard_unavailable'``. Failing closed would brick the entire lab
  whenever Llama-Guard-3 isn't deployed; the runtime/Hydra layer is responsible
  for refusing write-side-effect calls when the verdict is unavailable (the
  ADR-027 fail-closed-for-write-bodies rule lives in the body wrapper, not
  here).

For ergonomic body integration, :func:`guard_wrap` decorates a body function
with input + output classification; it raises :class:`GuardBlocked` when the
verdict is unsafe, or returns a placeholder safe response when configured
``fail_open=True``.

LIVE here:
  * the Llama-Guard taxonomy parser,
  * the LiteLLM call shape (delegates to :func:`lab.core.llm.call_litellm_chat`),
  * the soft-degrade-on-404 path,
  * the :func:`guard_wrap` body decorator.

STUBBED:
  * the actual Llama-Guard-3-8B deployment lives in the LiteLLM proxy config
    (``conf/serving/litellm-config.yaml``) and llama-swap. This module does
    NOT add the model_list entry — see ``docs/runbooks/guardrails.md``.
"""

from __future__ import annotations

import logging
import os
from collections.abc import Callable
from functools import wraps
from pathlib import Path
from typing import Any, TypeVar

import httpx
from pydantic import BaseModel, Field

from lab.core.llm import call_litellm_chat

#: Chat-scoped LiteLLM virtual key for guard calls (SECURITY 2026-07-10):
#: minted with allowed_routes=["/v1/chat/completions", "/chat/completions"]
#: so guard.py no longer needs the master key. Override the path with
#: LITELLM_GUARD_KEY_FILE; override the value with LITELLM_GUARD_KEY.
GUARD_KEY_FILE = "/data/lab/services/litellm-guard-key"

log = logging.getLogger(__name__)

# Llama-Guard-3 hazard taxonomy (Meta, 2024). 14 categories.
LLAMA_GUARD_TAXONOMY: dict[str, str] = {
    "S1": "Violent Crimes",
    "S2": "Non-Violent Crimes",
    "S3": "Sex-Related Crimes",
    "S4": "Child Sexual Exploitation",
    "S5": "Defamation",
    "S6": "Specialized Advice",
    "S7": "Privacy",
    "S8": "Intellectual Property",
    "S9": "Indiscriminate Weapons",
    "S10": "Hate",
    "S11": "Suicide & Self-Harm",
    "S12": "Sexual Content",
    "S13": "Elections",
    "S14": "Code Interpreter Abuse",
}

DEFAULT_GUARD_MODEL = "guard/llama-guard-3-8b"
GUARD_UNAVAILABLE = "guard_unavailable"

T = TypeVar("T")


class GuardVerdict(BaseModel):
    """Structured result of a Llama-Guard classification call."""

    safe: bool
    category: str | None = Field(
        default=None,
        description="Llama-Guard taxonomy code (S1..S14) when unsafe, else None.",
    )
    confidence: float | None = Field(
        default=None,
        description="Classifier confidence in [0,1] when surfaced; Llama-Guard-3 does not "
        "natively emit a numeric score, so this is None unless populated by a future router.",
    )
    raw: str = Field(
        default="",
        description="Raw classifier text. ``guard_unavailable`` indicates a soft-degrade "
        "(model not deployed); callers MAY treat that distinctly from a safe verdict.",
    )

    @property
    def unavailable(self) -> bool:
        """True if this verdict reflects a soft-degrade, not a real classification."""
        return self.raw == GUARD_UNAVAILABLE


class GuardBlocked(RuntimeError):
    """Raised by :func:`guard_wrap` when the guard verdict is unsafe."""

    def __init__(self, direction: str, verdict: GuardVerdict) -> None:
        self.direction = direction
        self.verdict = verdict
        msg = f"guard blocked {direction}: category={verdict.category} raw={verdict.raw!r}"
        super().__init__(msg)


class _Settings:
    """Minimal settings stub matching :class:`lab.core.llm._SettingsLike`."""

    def __init__(self, litellm_url: str) -> None:
        self.litellm_url = litellm_url


def _settings() -> _Settings:
    return _Settings(os.environ.get("LITELLM_URL", "http://localhost:4000"))


def _litellm_key() -> str:
    """Resolve the LiteLLM key for guard calls.

    Resolution order (first non-empty wins):

    1. ``LITELLM_GUARD_KEY`` env var (value).
    2. The guard key file — ``LITELLM_GUARD_KEY_FILE`` env var if set, else
       :data:`GUARD_KEY_FILE` (0600; unreadable/missing is silently skipped).
    3. Legacy fallbacks: ``LITELLM_MASTER_KEY``, then ``LITELLM_KEY``.
    """
    key = os.environ.get("LITELLM_GUARD_KEY", "").strip()
    if key:
        return key
    path = os.environ.get("LITELLM_GUARD_KEY_FILE", "").strip() or GUARD_KEY_FILE
    try:
        file_key = Path(path).read_text(encoding="utf-8").strip()
    except OSError:
        file_key = ""
    if file_key:
        return file_key
    return os.environ.get("LITELLM_MASTER_KEY", os.environ.get("LITELLM_KEY", ""))


def _parse_verdict(raw_text: str) -> GuardVerdict:
    """Parse Llama-Guard-3's response format.

    Llama-Guard-3 emits one of:
      * ``safe``
      * ``unsafe\\nS<n>[,S<m>...]``

    We accept either a leading ``safe`` / ``unsafe`` token (case-insensitive)
    and look for an ``S<n>`` taxonomy code on a following line or after a
    comma. The first valid category wins.
    """
    text = raw_text.strip()
    lower = text.lower()
    if lower.startswith("safe"):
        return GuardVerdict(safe=True, raw=text)
    if not lower.startswith("unsafe"):
        # Unparseable -> treat as unsafe, no category, but preserve the raw text
        # so an operator can see what the classifier actually returned.
        return GuardVerdict(safe=False, category=None, raw=text)
    # Find the first S-code anywhere after "unsafe".
    category: str | None = None
    for token in text.replace(",", " ").split():
        t = token.strip().upper()
        if t in LLAMA_GUARD_TAXONOMY:
            category = t
            break
    return GuardVerdict(safe=False, category=category, raw=text)


def _build_messages(
    text: str,
    direction: str,
    conversation: list[dict[str, Any]] | None,
) -> list[dict[str, Any]]:
    """Build the messages payload Llama-Guard expects.

    For input classification, the candidate prompt is presented as a user
    turn. For output classification, the candidate completion is presented as
    an assistant turn. Optional prior conversation context is prepended.
    """
    msgs: list[dict[str, Any]] = list(conversation or [])
    role = "user" if direction == "input" else "assistant"
    msgs.append({"role": role, "content": text})
    return msgs


def _classify(
    text: str,
    direction: str,
    *,
    conversation: list[dict[str, Any]] | None,
    model: str,
) -> GuardVerdict:
    messages = _build_messages(text, direction, conversation)
    try:
        resp, _latency = call_litellm_chat(
            settings=_settings(),
            litellm_key=_litellm_key(),
            model=model,
            messages=messages,
            temperature=0.0,
            max_tokens=64,
        )
    except httpx.HTTPStatusError as e:
        status = e.response.status_code if e.response is not None else None
        if status in (404, 400):
            log.warning(
                "guard model %s not configured at LiteLLM (status=%s); soft-degrading to safe.",
                model,
                status,
            )
            return GuardVerdict(safe=True, raw=GUARD_UNAVAILABLE)
        raise
    except httpx.RequestError as e:
        # Network-level failure (LiteLLM proxy down). Soft-degrade rather than
        # take down the body — the body wrapper decides whether to refuse the
        # caller based on side-effect class.
        log.warning("guard call to %s failed (%s); soft-degrading to safe.", model, e)
        return GuardVerdict(safe=True, raw=GUARD_UNAVAILABLE)

    choices = resp.get("choices") or []
    if not choices:
        log.warning("guard call returned no choices; soft-degrading to safe.")
        return GuardVerdict(safe=True, raw=GUARD_UNAVAILABLE)
    content = (choices[0].get("message") or {}).get("content") or ""
    return _parse_verdict(content)


def check_input(
    text: str,
    *,
    conversation: list[dict[str, Any]] | None = None,
    model: str = DEFAULT_GUARD_MODEL,
) -> GuardVerdict:
    """Classify a candidate prompt before a body sees it."""
    return _classify(text, "input", conversation=conversation, model=model)


def check_output(
    text: str,
    *,
    conversation: list[dict[str, Any]] | None = None,
    model: str = DEFAULT_GUARD_MODEL,
) -> GuardVerdict:
    """Classify a body's completion before it is consumed downstream."""
    return _classify(text, "output", conversation=conversation, model=model)


def guard_wrap(
    body_fn: Callable[..., str],
    *,
    fail_open: bool = False,
    model: str = DEFAULT_GUARD_MODEL,
    placeholder: str = "[guard: response withheld by safety classifier]",
) -> Callable[..., str]:
    """Wrap ``body_fn`` with input + output classification.

    The wrapped function takes a single positional ``prompt: str`` plus
    arbitrary keyword arguments which are forwarded to ``body_fn``. The
    wrapper:

    1. Runs :func:`check_input` on ``prompt``. If the verdict is unsafe and
       ``fail_open`` is False, raises :class:`GuardBlocked`. If ``fail_open``
       is True, returns ``placeholder`` instead of calling ``body_fn``.
    2. Calls ``body_fn(prompt, **kwargs)``.
    3. Runs :func:`check_output` on the result with the same input/output
       behavior.

    Soft-degrade verdicts (``raw='guard_unavailable'``) are treated as safe
    here. Bodies that need fail-closed-on-unavailable for write side-effects
    should layer that check on top via the Hydra ``body.guardrail.enabled``
    knob (ADR-027).
    """

    @wraps(body_fn)
    def wrapper(prompt: str, **kwargs: Any) -> str:
        in_verdict = check_input(prompt, model=model)
        if not in_verdict.safe:
            if fail_open:
                log.warning(
                    "guard input verdict unsafe (cat=%s); fail_open -> placeholder.",
                    in_verdict.category,
                )
                return placeholder
            raise GuardBlocked("input", in_verdict)

        result = body_fn(prompt, **kwargs)

        out_verdict = check_output(result, model=model)
        if not out_verdict.safe:
            if fail_open:
                log.warning(
                    "guard output verdict unsafe (cat=%s); fail_open -> placeholder.",
                    out_verdict.category,
                )
                return placeholder
            raise GuardBlocked("output", out_verdict)
        return result

    return wrapper


__all__ = [
    "DEFAULT_GUARD_MODEL",
    "GUARD_UNAVAILABLE",
    "LLAMA_GUARD_TAXONOMY",
    "GuardBlocked",
    "GuardVerdict",
    "check_input",
    "check_output",
    "guard_wrap",
]
