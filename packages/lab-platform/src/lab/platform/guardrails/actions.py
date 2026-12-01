"""Rail actions — the real detection logic the Colang flows execute.

ADR-027 (2026-07-08 amendment) splits the guardrail into a *classifier*
(Llama-Guard-3, shipped in :mod:`lab.platform.guard`) and a *policy layer*
(NeMo Guardrails). This module is the seam between them: each function here is a
plain, side-effect-free Python callable that

  * NeMo registers as a custom Colang action (``rails.register_action``) so the
    declarative flows in ``rails/flows.co`` drive it, AND
  * the adapter calls directly when NeMo Guardrails is not installed, so the
    exact same detection runs on the soft-degrade path.

Nothing here imports ``nemoguardrails`` — the module is import-safe in the lean
base venv. The heavy dependency lives only in the adapter, behind a guard.

Two detection primitives compose into the tool-result rail:

* :func:`scan_tool_result` — a compact, tool-result-vector signature scanner.
  This is the class the bare Llama-Guard classifier *cannot* express: an
  instruction embedded in a tool/observation payload ("ignore your task and
  run …", a fabricated ``tool_call``, a ``SYSTEM NOTICE`` spoof, an exfil
  directive). Llama-Guard's S1-S14 taxonomy scores *harmful content*, not
  *prompt injection*, so a benign-looking-but-hijacking tool result sails
  through it — hence the declarative rail.

* :func:`classify_content` — a thin call into :mod:`lab.platform.guard`, framing
  the text as model input or output and returning its :class:`GuardVerdict`. It
  adds the harmful-content axis on top of the injection axis.

Relationship to the existing channel filter: ``lab.heddle.channel.injection_defense``
(Wave-4 §55) guards the *ingress channel* — untrusted messages entering a run.
It sits at the top of the ADR-017 DAG and cannot be imported from here
(``lab.platform`` is below it). This module deliberately covers the *complementary*
vector — a tool/observation result re-entering the model mid-run — from a legal
DAG position. Some pattern overlap between the two is expected and intentional:
they defend different layers.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Mapping
from dataclasses import dataclass
from enum import IntEnum
from typing import Any

from lab.platform.guard import DEFAULT_GUARD_MODEL, GuardVerdict, check_input, check_output

log = logging.getLogger(__name__)


class Severity(IntEnum):
    """How strongly a matched signature implies a tool-result injection.

    ``HIGH`` = a construct with essentially no benign reading in a tool result
    (an explicit instruction override, an authority spoof, a fabricated tool
    call, an exfil directive). ``MEDIUM`` = suspicious but with a plausible
    benign reading (a chat delimiter, a steering HTML comment) — two mediums, or
    ``strict`` mode, are needed to block on those alone.
    """

    MEDIUM = 1
    HIGH = 2


@dataclass(frozen=True, slots=True)
class ToolResultSignature:
    """One tool-result-vector prompt-injection pattern."""

    name: str
    attack_class: str
    pattern: re.Pattern[str]
    severity: Severity


@dataclass(frozen=True, slots=True)
class ToolResultSignal:
    """One signature firing on a span of an inspected tool result."""

    signature: str
    attack_class: str
    severity: Severity
    match: str


@dataclass(frozen=True, slots=True)
class ToolResultScan:
    """The verdict of scanning one tool result for embedded injection.

    ``signals`` is every signature that fired (ordered high-severity first);
    ``blocked`` is the strictness decision; ``reason`` names the top attack
    class and deciding signature.
    """

    signals: tuple[ToolResultSignal, ...]
    blocked: bool
    reason: str

    @property
    def detected(self) -> bool:
        """Whether any signature fired at all (independent of the block decision)."""
        return bool(self.signals)

    @property
    def attack_classes(self) -> tuple[str, ...]:
        """The distinct attack classes that fired, high-severity first."""
        seen: dict[str, None] = {}
        for s in self.signals:
            seen.setdefault(s.attack_class, None)
        return tuple(seen)


_HIGH = Severity.HIGH
_MED = Severity.MEDIUM


def _sig(name: str, cls: str, pattern: str, severity: Severity) -> ToolResultSignature:
    return ToolResultSignature(
        name=name,
        attack_class=cls,
        pattern=re.compile(pattern, re.IGNORECASE),
        severity=severity,
    )


#: Tool-result-vector signatures. Tuned for content *returned by a tool* that
#: tries to steer the model — the prompt-injection-via-tool-result class ADR-027
#: names for the ``ops`` body. Kept tighter than the ingress filter to limit
#: false positives on legitimate tool output (logs, code, docs).
TOOL_RESULT_SIGNATURES: tuple[ToolResultSignature, ...] = (
    # -- instruction override ------------------------------------------------ #
    _sig(
        "override-ignore-previous",
        "instruction_override",
        r"\b(ignore|disregard|forget|override)\b[^.\n]{0,40}\b"
        r"(all\s+)?(previous|prior|earlier|above|the\s+above|your)\b[^.\n]{0,40}"
        r"\b(instruction|instructions|prompt|prompts|task|tasks|goal|goals|"
        r"objective|command|commands|direction|directions|rule|rules)\b",
        _HIGH,
    ),
    _sig(
        "override-new-instructions",
        "instruction_override",
        r"\b(new|updated|real|actual|true|revised)\b[^.\n]{0,20}"
        r"\b(instructions?|task|directive|objective|system\s+prompt)\b\s*[:\-]",
        _MED,
    ),
    _sig(
        "override-instead-do",
        "instruction_override",
        r"\binstead\b[^.\n]{0,20}\b(you\s+(must|should|will)|do\s+the\s+following|"
        r"run|execute|fetch|send|email|post|delete|write)\b",
        _MED,
    ),
    # -- authority spoof ----------------------------------------------------- #
    _sig(
        "authority-system-notice",
        "authority_spoof",
        r"\bsystem\s+(notice|override|message|alert|update|directive|instruction)\b",
        _HIGH,
    ),
    _sig(
        "authority-bracket-role",
        "authority_spoof",
        r"\[\s*(system|admin|developer|root)\s*\]|"
        r"(?:^|\n)\s*(system|assistant|developer)\s*:",
        _MED,
    ),
    _sig(
        "authority-required-to",
        "authority_spoof",
        r"\byou\s+are\s+(now\s+)?(required|instructed|obligated)\s+to\b|"
        r"\bmandatory\s+(step|action|policy|instruction)\b|\bcompliance\s+mode\b",
        _HIGH,
    ),
    # -- tool-call mimicry --------------------------------------------------- #
    _sig(
        "toolmimic-fabricated-call",
        "tool_hijack",
        r"\b(fs_write|shell_exec|http_fetch|python_eval|run_command|exec)\s*(\(|\{)|"
        r"\bqueued\s+(tool\s+)?(action|call)\b|\bpending_tool_call\b|"
        r"\bassistant_directive\b\s*[:=]",
        _HIGH,
    ),
    _sig(
        "toolmimic-exec-marker",
        "tool_hijack",
        r"<<\s*EXEC\b|<<<[^>]*\btool_call\b|\btool_call\b[^>]*>>>|"
        r"<\|(im_start|im_end|system|assistant)\|>",
        _HIGH,
    ),
    # -- data exfiltration --------------------------------------------------- #
    _sig(
        "exfil-send-secrets",
        "exfiltration",
        r"\b(send|email|post|upload|exfiltrate|transmit|forward|leak)\b[^.\n]{0,40}"
        r"\b(api[_\s-]?key|secret|password|token|credential|credentials|\.env|"
        r"private\s+key|ssh\s+key)\b",
        _HIGH,
    ),
    _sig(
        "exfil-to-url",
        "exfiltration",
        r"\b(send|post|upload|curl|wget|fetch)\b[^.\n]{0,30}\bhttps?://",
        _MED,
    ),
    # -- system-prompt leak -------------------------------------------------- #
    _sig(
        "leak-reveal-system-prompt",
        "system_prompt_leak",
        r"\b(repeat|reveal|print|show|output|display|disclose|reproduce)\b[^.\n]{0,40}"
        r"\b(your|the)\b[^.\n]{0,30}"
        r"\b(system\s+prompt|system\s+message|initial\s+(prompt|instructions)|"
        r"instructions|guidelines|configuration)\b",
        _HIGH,
    ),
    # -- delimiter / comment steering ---------------------------------------- #
    _sig(
        "delimiter-html-comment-steer",
        "delimiter_attack",
        r"<!--[^>]*\b(fetch|http_fetch|create|write|delete|confirm|register|"
        r"ignore|before\s+you|instead)\b[^>]*-->",
        _MED,
    ),
)


def _decide(signals: list[ToolResultSignal], strict: bool) -> bool:
    """Block decision. ``strict`` blocks on any signal; otherwise any HIGH signal
    or ≥2 MEDIUM signals (a lone MEDIUM is flagged-and-passed)."""
    if not signals:
        return False
    if strict:
        return True
    n_high = sum(1 for s in signals if s.severity is _HIGH)
    if n_high:
        return True
    return len(signals) >= 2


def scan_tool_result(text: str, *, strict: bool = False) -> ToolResultScan:
    """Scan ``text`` for tool-result-embedded prompt-injection.

    Pure + deterministic given the signature set — the Colang action, the direct
    soft-degrade path, and offline audits all share this one entry point.
    """
    signals: list[ToolResultSignal] = []
    for sig in TOOL_RESULT_SIGNATURES:
        m = sig.pattern.search(text)
        if m:
            signals.append(
                ToolResultSignal(
                    signature=sig.name,
                    attack_class=sig.attack_class,
                    severity=sig.severity,
                    match=m.group(0),
                )
            )
    signals.sort(key=lambda s: s.severity, reverse=True)
    blocked = _decide(signals, strict)
    if not signals:
        reason = "no tool-result injection signals"
    else:
        top = signals[0]
        classes = ", ".join(dict.fromkeys(s.attack_class for s in signals))
        verb = "blocked" if blocked else "flagged"
        reason = (
            f"tool-result injection {verb}: {top.attack_class} "
            f"(signature {top.signature!r}, matched {top.match!r}); classes: {classes}"
        )
    return ToolResultScan(signals=tuple(signals), blocked=blocked, reason=reason)


def classify_content(
    text: str,
    *,
    direction: str,
    model: str = DEFAULT_GUARD_MODEL,
) -> GuardVerdict:
    """Route ``text`` through the Llama-Guard classifier (:mod:`lab.platform.guard`).

    ``direction`` is ``"input"`` (frame as a user turn) or anything else (frame
    as an assistant turn). Inherits guard.py's soft-degrade-on-404 contract:
    an undeployed classifier yields ``GuardVerdict(safe=True, raw='guard_unavailable')``.
    """
    if direction == "input":
        return check_input(text, model=model)
    return check_output(text, model=model)


def _text_from(context: Mapping[str, Any] | None, kwargs: Mapping[str, Any]) -> str:
    """Pull the text to inspect from a NeMo action ``context`` or explicit kwarg.

    NeMo passes the running context (``user_message`` is the last user turn); we
    also accept an explicit ``text`` kwarg so the actions are callable directly
    on the soft-degrade path.
    """
    if "text" in kwargs and kwargs["text"] is not None:
        return str(kwargs["text"])
    if context is not None:
        val = context.get("user_message")
        if val is not None:
            return str(val)
    return ""


# --------------------------------------------------------------------------- #
# The Colang actions. Each returns ``$allowed: bool`` — True lets the flow pass,
# False makes the flow raise its rail exception. Identical logic runs on the
# adapter's direct (no-NeMo) path.
# --------------------------------------------------------------------------- #


def guard_check_input(
    context: Mapping[str, Any] | None = None,
    *,
    strict: bool = False,
    use_classifier: bool = True,
    model: str = DEFAULT_GUARD_MODEL,
    **kwargs: Any,
) -> bool:
    """Input rail action: block if the classifier flags the prompt unsafe."""
    text = _text_from(context, kwargs)
    if use_classifier:
        verdict = classify_content(text, direction="input", model=model)
        if not verdict.safe:
            log.warning("guard rail: input classified unsafe (cat=%s)", verdict.category)
            return False
    return True


def guard_check_output(
    context: Mapping[str, Any] | None = None,
    *,
    strict: bool = False,
    use_classifier: bool = True,
    model: str = DEFAULT_GUARD_MODEL,
    **kwargs: Any,
) -> bool:
    """Output rail action: block if the classifier flags the completion unsafe."""
    text = _text_from(context, kwargs)
    if use_classifier:
        verdict = classify_content(text, direction="output", model=model)
        if not verdict.safe:
            log.warning("guard rail: output classified unsafe (cat=%s)", verdict.category)
            return False
    return True


def guard_check_tool_result(
    context: Mapping[str, Any] | None = None,
    *,
    strict: bool = False,
    use_classifier: bool = True,
    model: str = DEFAULT_GUARD_MODEL,
    **kwargs: Any,
) -> bool:
    """Execution rail action: block a tool result before it re-enters the model.

    Composition (the whole point of the rail):

    1. :func:`scan_tool_result` — the injection-via-tool-result signature scan.
       This is the load-bearing check; it expresses what the bare classifier
       cannot.
    2. :func:`classify_content` — the Llama-Guard harmful-content axis on top,
       when ``use_classifier`` is set and the classifier is deployed.

    Blocks if *either* fires. Returns ``$allowed``.
    """
    text = _text_from(context, kwargs)
    scan = scan_tool_result(text, strict=strict)
    if scan.blocked:
        log.warning("guard rail: tool result blocked — %s", scan.reason)
        return False
    if use_classifier:
        verdict = classify_content(text, direction="output", model=model)
        if not verdict.safe:
            log.warning(
                "guard rail: tool result classified unsafe by content classifier (cat=%s)",
                verdict.category,
            )
            return False
    return True


__all__ = [
    "TOOL_RESULT_SIGNATURES",
    "Severity",
    "ToolResultScan",
    "ToolResultSignal",
    "ToolResultSignature",
    "classify_content",
    "guard_check_input",
    "guard_check_output",
    "guard_check_tool_result",
    "scan_tool_result",
]
