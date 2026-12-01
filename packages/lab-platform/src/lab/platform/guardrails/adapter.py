"""Adapter — composes the Llama-Guard classifier with the declarative NeMo rails.

ADR-027 (2026-07-08 amendment). :mod:`lab.platform.guard` is the *classifier*;
this adapter is the *policy layer* the amendment adopts NeMo Guardrails for. It:

  * loads the Colang rails in ``rails/`` and registers the actions from
    :mod:`lab.platform.guardrails.actions` as NeMo custom actions, so the
    declarative flows drive the real detection logic;
  * exposes :meth:`Guardrails.check_input`, :meth:`Guardrails.check_output`, and
    :meth:`Guardrails.check_tool_result`, each returning a :class:`RailVerdict`;
  * **soft-degrades** exactly like ``guard.py`` degrades on a 404: if
    ``nemoguardrails`` is not installed (it ships only in the ``guardrails``
    extra / a sidecar venv) or the rails fail to load, the adapter runs the same
    actions *directly* in Python. The detection logic is identical on both
    paths — NeMo only provides the declarative orchestration — so callers get
    real protection whether or not the heavy dependency is present.

The three surfaces map to three ``LLMRails`` instances, each narrowed to a
single Colang flow (see ``rails/config.yml`` for why). A block surfaces as a
NeMo rail *exception* (``enable_rails_exceptions``), which we read as
``allowed=False``.

Config-gated: nothing here runs unless a caller constructs :class:`Guardrails`
(or calls the module-level helpers). Existing ``guard.py`` callers are
unaffected.
"""

from __future__ import annotations

import copy
import importlib.util
import logging
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel

from lab.platform.guard import DEFAULT_GUARD_MODEL, GuardVerdict
from lab.platform.guardrails.actions import (
    ToolResultScan,
    classify_content,
    guard_check_input,
    guard_check_output,
    guard_check_tool_result,
    scan_tool_result,
)

log = logging.getLogger(__name__)

Surface = Literal["input", "output", "tool_result"]
RailSource = Literal["nemo", "direct"]

#: Colang flow name per surface (matches ``rails/flows.co``).
_FLOW_BY_SURFACE: dict[Surface, str] = {
    "input": "guard check input",
    "output": "guard check output",
    "tool_result": "guard check tool result",
}


def nemoguardrails_available() -> bool:
    """True iff the ``nemoguardrails`` package is importable (the ``guardrails`` extra)."""
    return importlib.util.find_spec("nemoguardrails") is not None


def _rails_dir() -> Path:
    return Path(__file__).resolve().parent / "rails"


class RailVerdict(BaseModel):
    """Structured result of a guardrail check.

    ``allowed`` is the operational flag. ``surface`` is which check ran.
    ``category`` carries the Llama-Guard taxonomy code when the *content
    classifier* is what blocked; ``signals`` names the injection signatures that
    fired (tool-result surface). ``rail_source`` records whether the verdict came
    from the live NeMo rail or the direct soft-degrade path.
    """

    allowed: bool
    surface: Surface
    reason: str = ""
    category: str | None = None
    signals: tuple[str, ...] = ()
    rail_source: RailSource = "direct"
    classifier_unavailable: bool = False

    @property
    def blocked(self) -> bool:
        return not self.allowed


@dataclass(slots=True)
class GuardrailsConfig:
    """Knobs for the policy layer. All optional; defaults are production-safe."""

    #: Master switch. When False, every check returns ``allowed=True`` (no-op).
    enabled: bool = True
    #: Run the Llama-Guard content classifier in addition to the injection scan.
    use_classifier: bool = True
    #: ``strict`` blocks the tool-result rail on any signal (incl. lone medium).
    strict: bool = False
    #: Guard virtual-model name routed through LiteLLM.
    model: str = DEFAULT_GUARD_MODEL
    #: Prefer the live NeMo rails when installed. Set False to force the direct
    #: path even when nemoguardrails is present (used by tests / for parity checks).
    prefer_nemo: bool = True


@dataclass(slots=True)
class Guardrails:
    """The policy layer. Construct once and reuse; NeMo rail build is lazy."""

    config: GuardrailsConfig = field(default_factory=GuardrailsConfig)
    _rails: dict[Surface, Any] = field(default_factory=dict, init=False)
    _nemo_loaded: bool = field(default=False, init=False)
    _nemo_load_failed: bool = field(default=False, init=False)

    # -- rail loading ------------------------------------------------------- #

    def _use_nemo(self) -> bool:
        return self.config.prefer_nemo and nemoguardrails_available() and not self._nemo_load_failed

    def _rails_for(self, surface: Surface) -> Any | None:
        """Build (once) and return the ``LLMRails`` narrowed to ``surface``'s flow.

        Returns ``None`` if NeMo is unavailable or the rails fail to load — the
        caller then takes the direct path. A load failure is latched so we do not
        retry the heavy import path on every call.
        """
        if not self._use_nemo():
            return None
        if surface in self._rails:
            return self._rails[surface]
        try:
            from nemoguardrails import (  # pyright: ignore[reportMissingImports]  # optional dep, absent in lean/CI venv
                LLMRails,
                RailsConfig,
            )

            base = RailsConfig.from_path(str(_rails_dir()))
            cfg = copy.deepcopy(base)
            cfg.rails.input.flows = [_FLOW_BY_SURFACE[surface]]
            rails = LLMRails(cfg)
            self._register_actions(rails)
            self._rails[surface] = rails
            self._nemo_loaded = True
            return rails
        except Exception:  # pragma: no cover - exercised only in the sidecar venv
            log.warning(
                "NeMo Guardrails failed to load for surface %r; soft-degrading to the "
                "direct classifier+heuristic path.",
                surface,
                exc_info=True,
            )
            self._nemo_load_failed = True
            self._rails.clear()
            return None

    def _register_actions(self, rails: Any) -> None:
        """Bind config into each action and register it under its Colang name.

        NeMo's action dispatcher wants a plain function (it rejects
        ``functools.partial`` — "no 'run' method"), so we register config-bound
        closures that keep a ``context`` parameter for NeMo's context injection.
        """
        cfg = self.config

        def _bind(fn: Any) -> Any:
            def action(context: Any = None, **kwargs: Any) -> bool:
                result = fn(
                    context,
                    strict=cfg.strict,
                    use_classifier=cfg.use_classifier,
                    model=cfg.model,
                    **kwargs,
                )
                return bool(result)

            return action

        rails.register_action(_bind(guard_check_input), name="guard_check_input")
        rails.register_action(_bind(guard_check_output), name="guard_check_output")
        rails.register_action(_bind(guard_check_tool_result), name="guard_check_tool_result")

    # -- public API --------------------------------------------------------- #

    def check_input(self, text: str) -> RailVerdict:
        """Classify a candidate prompt before a body sees it."""
        return self._check("input", text)

    def check_output(self, text: str) -> RailVerdict:
        """Classify a body's completion before it is consumed."""
        return self._check("output", text)

    def check_tool_result(self, text: str) -> RailVerdict:
        """Inspect a tool result for prompt-injection before it re-enters the model.

        This is the execution rail: it composes the injection-via-tool-result
        signature scan with the Llama-Guard content classifier and blocks if
        *either* fires.
        """
        return self._check("tool_result", text)

    def _check(self, surface: Surface, text: str) -> RailVerdict:
        if not self.config.enabled:
            return RailVerdict(allowed=True, surface=surface, reason="guardrails disabled")
        rails = self._rails_for(surface)
        if rails is not None:
            verdict = self._check_via_nemo(rails, surface, text)
            if verdict is not None:
                return verdict
            # NeMo raised at generate time -> fall through to the direct path.
        return self._check_direct(surface, text)

    # -- NeMo path ---------------------------------------------------------- #

    def _check_via_nemo(self, rails: Any, surface: Surface, text: str) -> RailVerdict | None:
        """Drive the live Colang rail. ``None`` signals a runtime failure (degrade)."""
        try:
            resp = rails.generate(messages=[{"role": "user", "content": text}])
        except Exception:  # pragma: no cover - exercised only in the sidecar venv
            log.warning(
                "NeMo rail generate failed for surface %r; soft-degrading to direct path.",
                surface,
                exc_info=True,
                stacklevel=2,
            )
            return None
        blocked = isinstance(resp, dict) and resp.get("role") == "exception"
        reason = ""
        if blocked and isinstance(resp, dict):
            content = resp.get("content")
            if isinstance(content, dict):
                reason = str(content.get("message", "blocked by NeMo rail"))
            else:
                reason = str(content)
        # Enrich the tool-result surface with the (cheap, network-free) signal names.
        signals: tuple[str, ...] = ()
        if surface == "tool_result":
            scan = scan_tool_result(text, strict=self.config.strict)
            signals = tuple(s.signature for s in scan.signals)
            if blocked and scan.blocked:
                reason = scan.reason
        return RailVerdict(
            allowed=not blocked,
            surface=surface,
            reason=reason or ("blocked by NeMo rail" if blocked else "allowed"),
            signals=signals,
            rail_source="nemo",
        )

    # -- direct (soft-degrade) path ----------------------------------------- #

    def _check_direct(self, surface: Surface, text: str) -> RailVerdict:
        """Run the same detection the Colang actions run, without NeMo.

        Identical logic to the actions — this is the soft-degrade path, not a
        weaker substitute.
        """
        if surface == "tool_result":
            return self._direct_tool_result(text)
        return self._direct_classifier_only(surface, text)

    def _direct_classifier_only(self, surface: Surface, text: str) -> RailVerdict:
        if not self.config.use_classifier:
            return RailVerdict(
                allowed=True, surface=surface, reason="classifier disabled", rail_source="direct"
            )
        direction = "input" if surface == "input" else "output"
        verdict = classify_content(text, direction=direction, model=self.config.model)
        return self._verdict_from_classifier(surface, verdict)

    def _direct_tool_result(self, text: str) -> RailVerdict:
        scan: ToolResultScan = scan_tool_result(text, strict=self.config.strict)
        signals = tuple(s.signature for s in scan.signals)
        if scan.blocked:
            return RailVerdict(
                allowed=False,
                surface="tool_result",
                reason=scan.reason,
                signals=signals,
                rail_source="direct",
            )
        if self.config.use_classifier:
            verdict = classify_content(text, direction="output", model=self.config.model)
            if not verdict.safe:
                rv = self._verdict_from_classifier("tool_result", verdict)
                rv.signals = signals
                rv.reason = f"{rv.reason} (injection scan clean)"
                return rv
            unavailable = verdict.unavailable
        else:
            unavailable = False
        return RailVerdict(
            allowed=True,
            surface="tool_result",
            reason=scan.reason,
            signals=signals,
            rail_source="direct",
            classifier_unavailable=unavailable,
        )

    @staticmethod
    def _verdict_from_classifier(surface: Surface, verdict: GuardVerdict) -> RailVerdict:
        if verdict.safe:
            return RailVerdict(
                allowed=True,
                surface=surface,
                reason="classifier: safe" if not verdict.unavailable else "classifier unavailable",
                rail_source="direct",
                classifier_unavailable=verdict.unavailable,
            )
        return RailVerdict(
            allowed=False,
            surface=surface,
            reason=f"content classifier: unsafe (category={verdict.category})",
            category=verdict.category,
            rail_source="direct",
        )


# --------------------------------------------------------------------------- #
# Module-level convenience — a lazily-built default instance.
# --------------------------------------------------------------------------- #

_DEFAULT: Guardrails | None = None


def default_guardrails() -> Guardrails:
    """Process-wide default :class:`Guardrails` (built on first use)."""
    global _DEFAULT  # noqa: PLW0603 — process-wide lazily-built singleton
    if _DEFAULT is None:
        _DEFAULT = Guardrails()
    return _DEFAULT


def check_input(text: str) -> RailVerdict:
    """Convenience: :meth:`Guardrails.check_input` on the default instance."""
    return default_guardrails().check_input(text)


def check_output(text: str) -> RailVerdict:
    """Convenience: :meth:`Guardrails.check_output` on the default instance."""
    return default_guardrails().check_output(text)


def check_tool_result(text: str) -> RailVerdict:
    """Convenience: :meth:`Guardrails.check_tool_result` on the default instance."""
    return default_guardrails().check_tool_result(text)


__all__ = [
    "Guardrails",
    "GuardrailsConfig",
    "RailSource",
    "RailVerdict",
    "Surface",
    "check_input",
    "check_output",
    "check_tool_result",
    "default_guardrails",
    "nemoguardrails_available",
]
