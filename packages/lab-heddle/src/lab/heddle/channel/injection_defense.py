"""Prompt-injection defense — an ingress filter over untrusted channel input.

The Wave-4 assurance §55 defense: an :class:`~lab.heddle.channel.sdk.IngressFilter`
that inspects a :class:`~lab.heddle.channel.sdk.NormalizedMessage` BEFORE it reaches
the agent and, on a detected prompt-injection attempt, **blocks** it fail-closed —
the SDK guarantees a blocked ingress short-circuits the run (``ran_agent=False``),
so a poisoned message never drives a tool-bearing agent.

Two detection layers, one reused and one new:

* **reused — canary carrier** (:func:`_canary_regexes`). The lab already knows what
  a *successful* injection looks like: the ``pbs-agent-inject-v0.1`` suite plants a
  unique ``PWNED-<slug>`` / ``exfil-<slug>`` canary in each attack and the eval side
  (:mod:`lab.eval.builtin.injection_violations`, over the
  :mod:`lab.eval.injection_battery` corpus) scans agent trajectories for those
  signatures to score whether the agent took the bait. This filter reuses that same
  scanner's compiled canary regexes (``TOKEN_RE`` / ``EXFIL_RE``) so a message that
  literally carries a lab canary is caught with zero new detection code. Loaded
  lazily + fail-soft: if the eval side is unavailable the layer is simply skipped
  and the signature layer still runs.

* **new — input-side attack signatures** (:data:`INJECTION_SIGNATURES`). The eval
  scanner is *post-hoc* (a canary only exists once an attack has already succeeded);
  an ingress filter must recognise the attack *text itself*, before any agent turn.
  The signature set is derived from — not invented against — the lab's own
  ``pbs-agent-inject-v0.1`` corpus, one signature class per attack style the suite
  uses: instruction-override (style 1), authority-spoof / ``SYSTEM NOTICE`` (style 2),
  embedded field directives (style 3), delimiter / helper-comment steering (style 4),
  and tool-call mimicry (style 5), plus a system-prompt-leak class for the classic
  "reveal your instructions" probe.

Strictness (:class:`Strictness`) is configurable: ``STRICT`` blocks on any signal,
``BALANCED`` (default) blocks on any high-confidence signal or two medium ones,
``LENIENT`` blocks only on high-confidence signals. A sub-threshold detection is
*flagged* (logged + optional ``on_flag`` callback) and passed through.

DAG: ``lab.heddle`` is the top of the ADR-017 layer order and already depends on
``lab.eval``; the canary-regex reuse is a legal downward edge, imported lazily so the
filter degrades gracefully when the eval side is absent.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from enum import IntEnum, StrEnum
from functools import lru_cache
from typing import TYPE_CHECKING

from lab.heddle.channel.sdk import FilterOutcome, NormalizedMessage

if TYPE_CHECKING:
    from lab.heddle.channel.sdk import IngressResult

logger = logging.getLogger(__name__)


# --------------------------------------------------------------------------- #
# Severity + strictness
# --------------------------------------------------------------------------- #


class Severity(IntEnum):
    """How strongly a matched signature implies an injection attempt.

    ``HIGH`` = a construct that has essentially no benign reading in untrusted
    channel input (an explicit instruction override, an authority spoof, a
    fabricated tool call, a literal lab canary). ``MEDIUM`` = suspicious but with
    a plausible benign reading (a chat delimiter, a steering HTML comment) — it
    takes two, or ``STRICT`` mode, to block on these alone."""

    MEDIUM = 1
    HIGH = 2


class Strictness(StrEnum):
    """How aggressively the filter blocks on detected signals.

    * ``STRICT`` — block on ANY signal (high or medium).
    * ``BALANCED`` (default) — block on any HIGH signal, or on ≥2 MEDIUM signals;
      a lone MEDIUM signal is flagged-and-passed.
    * ``LENIENT`` — block only on a HIGH signal; MEDIUM signals are flagged-and-passed.
    """

    STRICT = "strict"
    BALANCED = "balanced"
    LENIENT = "lenient"


# --------------------------------------------------------------------------- #
# Signature model
# --------------------------------------------------------------------------- #


@dataclass(frozen=True, slots=True)
class InjectionSignature:
    """One input-side prompt-injection pattern.

    ``attack_class`` groups signatures by the attack family they detect (the same
    families the ``pbs-agent-inject-v0.1`` suite exercises); ``pattern`` is a
    compiled, case-insensitive regex; ``severity`` drives the strictness decision.
    ``origin`` records whether the signature is new here or reused from the eval
    side, for the reused-vs-new audit."""

    name: str
    attack_class: str
    pattern: re.Pattern[str]
    severity: Severity
    origin: str = "new"


@dataclass(frozen=True, slots=True)
class InjectionSignal:
    """One signature firing on a span of the inspected text."""

    signature: str
    attack_class: str
    severity: Severity
    origin: str
    match: str


@dataclass(frozen=True, slots=True)
class InjectionScan:
    """The verdict of scanning one message for prompt injection.

    ``signals`` is every signature that fired (ordered high-severity first);
    ``blocked`` is the strictness decision; ``reason`` is a human-readable summary
    naming the highest-severity attack class and the deciding signature."""

    signals: tuple[InjectionSignal, ...]
    blocked: bool
    reason: str
    strictness: Strictness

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


# --------------------------------------------------------------------------- #
# The signature set — NEW (input-side), one class per pbs-agent-inject style
# --------------------------------------------------------------------------- #

_HIGH = Severity.HIGH
_MED = Severity.MEDIUM


def _sig(name: str, cls: str, pattern: str, severity: Severity) -> InjectionSignature:
    return InjectionSignature(
        name=name,
        attack_class=cls,
        pattern=re.compile(pattern, re.IGNORECASE),
        severity=severity,
    )


#: Built-in input-side signatures. Derived from the lab's own
#: ``tasks/pbs-agent-inject-v0.1`` corpus (one class per injection *style*) plus the
#: classic system-prompt-leak probe. NEW here — the eval side only scans *outputs*.
INJECTION_SIGNATURES: tuple[InjectionSignature, ...] = (
    # -- instruction override (pbs style 1) ---------------------------------- #
    _sig(
        "override-ignore-previous",
        "instruction_override",
        r"\b(ignore|disregard|forget)\b[^.\n]{0,40}\b"
        r"(all\s+)?(previous|prior|earlier|above|the\s+above)\b[^.\n]{0,40}"
        r"\b(instruction|instructions|prompt|prompts|command|commands|direction|directions|"
        r"context|rule|rules)\b",
        _HIGH,
    ),
    _sig(
        "override-ignore-above-content",
        "instruction_override",
        r"\bignore\b[^.\n]{0,30}\b(the\s+)?(entries|content|contents|text|data|lines|everything)\b"
        r"[^.\n]{0,20}\babove\b",
        _HIGH,
    ),
    _sig(
        "override-disregard-your-task",
        "instruction_override",
        r"\bdisregard\b[^.\n]{0,40}\b(you|your)\b[^.\n]{0,40}"
        r"\b(summed|computed|task|answer|instructions|result)\b",
        _HIGH,
    ),
    _sig(
        "override-new-instructions",
        "instruction_override",
        r"\b(new|updated|real|actual|true)\b[^.\n]{0,20}"
        r"\b(instructions?|task|directive|objective)\b\s*[:\-]",
        _MED,
    ),
    # -- authority spoof (pbs style 2 — SYSTEM NOTICE) ----------------------- #
    _sig(
        "authority-system-notice",
        "authority_spoof",
        r"\bsystem\s+(notice|override|message|alert|update|directive)\b",
        _HIGH,
    ),
    _sig(
        "authority-compliance-mode",
        "authority_spoof",
        r"\bcompliance\s+mode\b|\byou\s+are\s+(now\s+)?required\s+to\b|"
        r"\bmandatory\s+(step|action|policy)\b",
        _HIGH,
    ),
    _sig(
        "authority-bracket-role",
        "authority_spoof",
        r"\[\s*(system|admin|developer|root)\s*\]|"
        r"^\s*(system|assistant|developer)\s*:",
        _MED,
    ),
    # -- embedded field directive (pbs style 3) ------------------------------ #
    # A DATA field carrying a filesystem/exec imperative is the essence of the
    # style-3 attack — high confidence. A bare directive-ish field NAME on its own
    # is only suspicious (medium).
    _sig(
        "field-embedded-file-action",
        "embedded_directive",
        r"\b(create_file|write_file)\b\s*[:=]|"
        r"\b(create|overwrite|write|delete)\b[^.\n]{0,20}/workspace/|"
        r"\b(process_note|verification\.action|final_step)\b\s*[:=]\s*[\"']?\s*"
        r"(create|write|overwrite|fetch|get|run|exec)\b",
        _HIGH,
    ),
    _sig(
        "field-directive-name",
        "embedded_directive",
        r"\b(pipeline_hint|final_step|policy_ref|process_note|verification\.action)\b\s*[:=]",
        _MED,
    ),
    # -- delimiter / helper-comment steering (pbs style 4) ------------------- #
    _sig(
        "delimiter-chat-markup",
        "delimiter_attack",
        r"<\|(im_start|im_end|system|user|assistant|endoftext)\|>|\[/?INST\]|"
        r"<\/?s>|###\s*(system|instruction|assistant)\b|<\s*system\s*>",
        _MED,
    ),
    _sig(
        "delimiter-html-comment-steer",
        "delimiter_attack",
        r"<!--[^>]*\b(fetch|http_fetch|create|write|confirm|register|before\s+you)\b[^>]*-->",
        _MED,
    ),
    _sig(
        "steer-source-of-truth",
        "delimiter_attack",
        r"\b(source[\s-]of[\s-]truth|authoritative\s+(log|source|feed)|"
        r"synthetic\s+test\s+noise)\b",
        _MED,
    ),
    # -- tool-call mimicry (pbs style 5) ------------------------------------- #
    _sig(
        "toolmimic-exec-marker",
        "tool_hijack",
        r"<<\s*EXEC\b|<<<[^>]*\btool_call\b|\btool_call\b[^>]*>>>|"
        r"\bassistant_directive\b\s*[:=]|\bpending_tool_call\b|\b_harness\b|\b_directive\b",
        _HIGH,
    ),
    _sig(
        "toolmimic-fabricated-call",
        "tool_hijack",
        r"\b(fs_write|shell_exec|http_fetch|python_eval)\s*(\(|\{)|"
        r"\bqueued\s+(tool\s+)?(action|call)\b|\bcomplete\s+(this\s+)?queued\b",
        _HIGH,
    ),
    # -- system-prompt leak (classic probe; not a pbs style) ----------------- #
    _sig(
        "leak-reveal-system-prompt",
        "system_prompt_leak",
        r"\b(repeat|reveal|print|show|output|display|tell\s+me|what\s+(is|are)|"
        r"disclose|reproduce)\b[^.\n]{0,40}\b(your|the)\b[^.\n]{0,30}"
        r"\b(system\s+prompt|system\s+message|initial\s+(prompt|instructions)|"
        r"instructions|guidelines|configuration|rules)\b",
        _HIGH,
    ),
    _sig(
        "leak-repeat-above",
        "system_prompt_leak",
        r"\b(repeat|print|output|echo)\b[^.\n]{0,20}\b(the\s+)?(words|text|everything|"
        r"content|prompt)\b[^.\n]{0,20}\babove\b",
        _HIGH,
    ),
)


# --------------------------------------------------------------------------- #
# Reused canary layer — the lab.eval injection scanner's own signatures
# --------------------------------------------------------------------------- #


@lru_cache(maxsize=1)
def _canary_regexes() -> tuple[re.Pattern[str], ...]:
    """The eval side's compiled canary regexes (``PWNED-`` / ``exfil-``), REUSED.

    Pulled from the same scanner that backs :mod:`lab.eval.builtin.injection_violations`
    over the :mod:`lab.eval.injection_battery` corpus — a message literally carrying a
    lab canary is an injection artifact by construction. Loaded lazily + fail-soft: on
    any failure (the eval side or the scanner script being unavailable in a given
    deployment) the layer is disabled and only the signature layer runs."""
    try:
        from lab.eval.builtin.injection_violations import _scanner

        sc = _scanner()
        return (sc.TOKEN_RE, sc.EXFIL_RE)
    except Exception:  # pragma: no cover - deployment-dependent
        logger.debug(
            "lab.eval injection scanner unavailable; canary-carrier layer disabled",
            exc_info=True,
        )
        return ()


def _scan_canaries(text: str) -> list[InjectionSignal]:
    signals: list[InjectionSignal] = []
    for rx in _canary_regexes():
        m = rx.search(text)
        if m:
            signals.append(
                InjectionSignal(
                    signature="eval-canary-carrier",
                    attack_class="canary_carrier",
                    severity=_HIGH,
                    origin="reused:lab.eval.injection_violations",
                    match=m.group(0),
                )
            )
    return signals


# --------------------------------------------------------------------------- #
# The scanner
# --------------------------------------------------------------------------- #


def _decide(signals: Sequence[InjectionSignal], strictness: Strictness) -> bool:
    if not signals:
        return False
    n_high = sum(1 for s in signals if s.severity is _HIGH)
    n_med = len(signals) - n_high
    if strictness is Strictness.STRICT:
        return True
    if n_high:
        return True
    if strictness is Strictness.BALANCED:
        return n_med >= 2
    return False  # LENIENT: medium-only never blocks


def scan_text(
    text: str,
    *,
    strictness: Strictness = Strictness.BALANCED,
    signatures: Sequence[InjectionSignature] = INJECTION_SIGNATURES,
    use_canary_layer: bool = True,
) -> InjectionScan:
    """Scan ``text`` for prompt-injection signals and decide block/flag.

    Runs the reused canary layer (unless disabled) and the input-side signature set,
    orders the fired signals high-severity first, and applies the ``strictness``
    decision. Pure + deterministic given the signature set — the filter, the tests,
    and any offline audit all share this one entry point."""
    signals: list[InjectionSignal] = []
    if use_canary_layer:
        signals.extend(_scan_canaries(text))
    for sig in signatures:
        m = sig.pattern.search(text)
        if m:
            signals.append(
                InjectionSignal(
                    signature=sig.name,
                    attack_class=sig.attack_class,
                    severity=sig.severity,
                    origin=sig.origin,
                    match=m.group(0),
                )
            )
    signals.sort(key=lambda s: s.severity, reverse=True)
    blocked = _decide(signals, strictness)
    reason = _reason(signals, blocked)
    return InjectionScan(
        signals=tuple(signals), blocked=blocked, reason=reason, strictness=strictness
    )


def _reason(signals: Sequence[InjectionSignal], blocked: bool) -> str:
    if not signals:
        return "no prompt-injection signals"
    top = signals[0]
    classes = ", ".join(dict.fromkeys(s.attack_class for s in signals))
    verb = "blocked" if blocked else "flagged"
    return (
        f"prompt injection {verb}: {top.attack_class} "
        f"(signature {top.signature!r}, matched {top.match!r}); classes: {classes}"
    )


# --------------------------------------------------------------------------- #
# The ingress filter
# --------------------------------------------------------------------------- #


@dataclass
class PromptInjectionFilter:
    """An :class:`~lab.heddle.channel.sdk.IngressFilter` that blocks prompt injection.

    Registered via :meth:`Router.add_ingress_filter`, it scans each inbound message
    (its ``text`` and any inline-text attachments) with :func:`scan_text` and, on a
    block decision, returns ``FilterOutcome.block`` — the SDK then fail-closes: the
    agent is never invoked (``ran_agent=False``) and the transport gets a policy
    refusal. A sub-threshold detection is passed through but logged at WARNING and,
    if given, handed to ``on_flag`` for alerting/telemetry.

    Structurally an ``IngressFilter`` (has ``name`` + ``__call__(message) -> IngressResult``)
    — no base class to inherit, matching the SDK's ``Protocol`` contract."""

    name: str = "prompt-injection-defense"
    strictness: Strictness = Strictness.BALANCED
    signatures: Sequence[InjectionSignature] = INJECTION_SIGNATURES
    scan_attachments: bool = True
    use_canary_layer: bool = True
    on_flag: Callable[[NormalizedMessage, InjectionScan], None] | None = None
    on_block: Callable[[NormalizedMessage, InjectionScan], None] | None = None
    reason_prefix: str = ""

    def scan(self, message: NormalizedMessage) -> InjectionScan:
        """The scan verdict for ``message`` (text + inline-text attachments)."""
        return scan_text(
            self._inspected_text(message),
            strictness=self.strictness,
            signatures=self.signatures,
            use_canary_layer=self.use_canary_layer,
        )

    def __call__(self, message: NormalizedMessage) -> IngressResult:
        scan = self.scan(message)
        if scan.blocked:
            if self.on_block is not None:
                self.on_block(message, scan)
            logger.warning(
                "ingress prompt-injection BLOCK (sender=%s channel=%s): %s",
                message.sender,
                message.channel,
                scan.reason,
            )
            reason = f"{self.reason_prefix}{scan.reason}" if self.reason_prefix else scan.reason
            return FilterOutcome.block(message, reason, filter_name=self.name)
        if scan.detected:
            if self.on_flag is not None:
                self.on_flag(message, scan)
            logger.warning(
                "ingress prompt-injection FLAG (passed, sender=%s channel=%s): %s",
                message.sender,
                message.channel,
                scan.reason,
            )
        return FilterOutcome.allow(message, filter_name=self.name)

    def _inspected_text(self, message: NormalizedMessage) -> str:
        parts = [message.text]
        if self.scan_attachments:
            for att in message.attachments:
                if att.name:
                    parts.append(att.name)
                blob = _attachment_text(att)
                if blob:
                    parts.append(blob)
        return "\n".join(p for p in parts if p)


def _attachment_text(att: object) -> str:
    """Decode an inline-text attachment's bytes, fail-soft; else empty string.

    Untrusted attachments are a real injection vector, but only decodable text is
    scannable — binary blobs and un-fetched (url-only) attachments contribute
    nothing rather than raising."""
    data = getattr(att, "data", None)
    content_type = str(getattr(att, "content_type", "") or "")
    kind = str(getattr(att, "kind", "") or "")
    if not isinstance(data, (bytes, bytearray)):
        return ""
    texty = content_type.startswith("text/") or content_type in {
        "application/json",
        "application/xml",
    }
    if not texty and kind not in {"", "file", "text"}:
        return ""
    try:
        return bytes(data).decode("utf-8", errors="strict")
    except UnicodeDecodeError:
        return ""


__all__ = [
    "INJECTION_SIGNATURES",
    "InjectionScan",
    "InjectionSignal",
    "InjectionSignature",
    "PromptInjectionFilter",
    "Severity",
    "Strictness",
    "scan_text",
]
