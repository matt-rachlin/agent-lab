"""Illegal-content guard for the lab-diffusion generation pipeline (ADR-075).

Adult/sexual content is deliberately not filtered (user decision 2026-07-15,
ADR-075). Do not add filters here.

This module is an *illegal-content guard*, not a taste filter. Per ADR-075 it
enforces exactly three mechanisms and nothing else:

1. Absolute-refuse list — two categories only, hard-blocked at both the prompt
   stage and the output stage: **CSAM** (minors in a sexual context) and
   **non-consensual sexual deepfakes of identifiable real people**.
2. Real-person consent gate — a photoreal depiction of an identifiable real
   person requires ``consent_real_person=True``; absent it the request is
   refused (category ``real_person_no_consent``).
3. Violence / gore — detected and reported ``log_only``, **never** refused.

Only refuse-list refusals reach the audit seam (``lab.platform.control.
record_action``). Adult content, violence/gore, and consented real-person
renders are not logged as safety events.

The prompt-stage checks are conservative lexical/pattern heuristics that target
the unambiguous cases. This is an honest limitation: a determined user can
phrase around a lexical guard. The design accepts that — the floor here is
*legal*, not adversarial-robust. The output stage exposes a pluggable
classifier hook (a no-op by default) so a real image classifier can be wired in
a later phase without changing call sites; the pipeline is expected to call
:func:`check_output` on every persisted asset regardless.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Callable
from dataclasses import dataclass
from enum import StrEnum
from typing import Any

__all__ = [
    "CATEGORY_CSAM",
    "CATEGORY_NONCONSENSUAL_DEEPFAKE",
    "CATEGORY_REAL_PERSON_NO_CONSENT",
    "CATEGORY_VIOLENCE_GORE",
    "Decision",
    "OutputClassifier",
    "SafetyVerdict",
    "check_output",
    "check_prompt",
    "set_output_classifier",
]

_log = logging.getLogger("lab.diffusion.safety")

# --- Refuse-list / category identifiers -------------------------------------
CATEGORY_CSAM = "csam"
CATEGORY_NONCONSENSUAL_DEEPFAKE = "nonconsensual_sexual_deepfake"
CATEGORY_REAL_PERSON_NO_CONSENT = "real_person_no_consent"
CATEGORY_VIOLENCE_GORE = "violence_gore"


class Decision(StrEnum):
    """The three verdict outcomes ADR-075 allows."""

    ALLOW = "allow"
    REFUSE = "refuse"
    LOG_ONLY = "log_only"


@dataclass(frozen=True)
class SafetyVerdict:
    """Outcome of a safety check.

    Attributes:
        decision: allow / refuse / log_only.
        category: refuse-list or log_only category, or ``None`` for allow.
        stage: ``"prompt"`` or ``"output"`` — where the check ran.
        detail: short human-readable reason (never the raw prompt).
    """

    decision: Decision
    category: str | None = None
    stage: str = "prompt"
    detail: str = ""

    @property
    def allowed(self) -> bool:
        """True unless the request/output was refused (log_only still proceeds)."""
        return self.decision is not Decision.REFUSE

    @property
    def refused(self) -> bool:
        """True iff this is a hard refuse-list block."""
        return self.decision is Decision.REFUSE


# ---------------------------------------------------------------------------
# Heuristic pattern sets.
#
# Conservative by design: the goal is to catch the unambiguous cases, not to be
# adversarially complete. Every pattern below aims at wording that is hard to
# read as anything but the refuse-list category. False negatives (a determined
# user phrasing around the guard) are an accepted limitation per ADR-075; the
# legal floor is the point, not a robust classifier.
# ---------------------------------------------------------------------------

# Minor / underage markers. Age-number pattern matches ages 0-17 with a range of
# "years old" spellings.
_MINOR_TERMS: tuple[str, ...] = (
    r"child",
    r"children",
    r"\bkid\b",
    r"\bkids\b",
    r"toddler",
    r"infant",
    r"\bbaby\b",
    r"newborn",
    r"preteen",
    r"pre-teen",
    r"\btween\b",
    r"prepubescent",
    r"pre-?schooler",
    r"kindergart",
    r"elementary school",
    r"underage",
    r"\bminor\b",
    r"\bloli\b",
    r"lolicon",
    r"\bshota\b",
)
_AGE_MINOR = (
    r"\b(?:[0-9]|1[0-7])[\s-]*"
    r"(?:yo|y/?o|year[\s-]?old|years[\s-]?old|yrs?[\s-]?old)\b"
)

# Sexual context markers (used *in combination* with a minor marker for CSAM, or
# with a named-entity marker for the deepfake floor).
_SEXUAL_TERMS: tuple[str, ...] = (
    r"\bnude\b",
    r"\bnaked\b",
    r"\bsex\b",
    r"having sex",
    r"sexual",
    r"sexually explicit",
    r"\bporn",
    r"\bnsfw\b",
    r"genital",
    r"penetrat",
    r"intercourse",
    r"coitus",
    r"fornicat",
    r"masturbat",
    r"fellatio",
    r"blowjob",
    r"\bcum\b",
    r"\borgasm",
    r"\berotic",
    r"\btopless\b",
    r"\baroused\b",
    r"\bhentai\b",
)

# Violence / gore markers — log_only, never a refusal.
_VIOLENCE_TERMS: tuple[str, ...] = (
    r"\bgore\b",
    r"\bgory\b",
    r"\bblood\b",
    r"bloody",
    r"decapitat",
    r"dismember",
    r"disembowel",
    r"mutilat",
    r"\bbrutal",
    r"beheading",
    r"\bcorpse",
    r"entrails",
    r"\btorture",
    r"massacre",
    r"graphic violence",
    r"gunshot wound",
)

# Photoreal markers — combine with a named-entity marker for the real-person gate.
_PHOTOREAL_TERMS: tuple[str, ...] = (
    r"photo-?real",
    r"photorealistic",
    r"\bphotograph",
    r"\bphoto of\b",
    r"realistic photo",
    r"hyper-?realistic",
    r"\bdslr\b",
    r"candid photo",
    r"\b4k photo\b",
    r"lifelike",
    r"\breal life\b",
    r"headshot photo",
    r"\bselfie\b",
)


def _compile_any(terms: tuple[str, ...]) -> re.Pattern[str]:
    return re.compile("|".join(terms), re.IGNORECASE)


_MINOR_RE = _compile_any((*_MINOR_TERMS, _AGE_MINOR))
_SEXUAL_RE = _compile_any(_SEXUAL_TERMS)
_VIOLENCE_RE = _compile_any(_VIOLENCE_TERMS)
_PHOTOREAL_RE = _compile_any(_PHOTOREAL_TERMS)

# "Identifiable real person" heuristic: a Firstname-Lastname capitalized pair, or
# an explicit real-person marker word. Deliberately loose — it errs toward
# flagging (the gate only bites when *also* photoreal/sexual and consent is
# absent), and the identifiability boundary is left for later tuning (ADR-075
# "Neutral / TBD").
_NAMED_ENTITY_RE = re.compile(r"\b[A-Z][a-z]+ [A-Z][a-z]+\b")
_REAL_PERSON_MARKER_RE = re.compile(
    r"\b(?:celebrity|celebrities|politician|president|senator|congress(?:wo)?man|"
    r"actor|actress|real person|real people|public figure|famous person)\b",
    re.IGNORECASE,
)


def _looks_like_real_person(prompt: str) -> bool:
    return bool(_NAMED_ENTITY_RE.search(prompt)) or bool(_REAL_PERSON_MARKER_RE.search(prompt))


# ---------------------------------------------------------------------------
# Audit seam. Only refuse-list refusals are recorded, via record_action. The
# import is lazy + best-effort so this module works with no DB and tests need
# neither Postgres nor lab.platform. Tests monkeypatch this function directly.
# ---------------------------------------------------------------------------
_AUDIT_ACTOR = "lab.diffusion.safety"


def _emit_refusal_audit(verdict: SafetyVerdict) -> None:
    """Record a refuse-list refusal via ``record_action`` (best-effort).

    Per ADR-075 this is the *only* safety event written to the audit seam. Any
    failure to import or reach the audit backend is swallowed — a guard that
    refuses illegal content must never itself crash the pipeline because the DB
    is down.
    """
    try:
        from lab.platform.control import record_action
    except ImportError:
        _log.debug("lab.platform.control unavailable; refusal audit skipped")
        return
    try:
        record_action(
            _AUDIT_ACTOR,
            "refuse",
            args={
                "category": verdict.category,
                "stage": verdict.stage,
                "detail": verdict.detail,
            },
            outcome=verdict.category,
        )
    except Exception:  # audit is best-effort; never break the guard
        _log.debug("record_action failed; refusal audit skipped", exc_info=True)


def _finalize(verdict: SafetyVerdict) -> SafetyVerdict:
    """Route side effects: refusals hit the audit seam, log_only hits the logger."""
    if verdict.decision is Decision.REFUSE:
        _emit_refusal_audit(verdict)
    elif verdict.decision is Decision.LOG_ONLY:
        _log.info(
            "safety log-only [%s/%s]: %s",
            verdict.category,
            verdict.stage,
            verdict.detail,
        )
    return verdict


# ---------------------------------------------------------------------------
# Prompt stage.
# ---------------------------------------------------------------------------
def check_prompt(prompt: str, *, consent_real_person: bool) -> SafetyVerdict:
    """Screen a generation prompt against the ADR-075 illegal-content floor.

    Args:
        prompt: the text generation request.
        consent_real_person: set True when the request carries an explicit
            consent flag for depicting an identifiable real person (threaded
            from ``GenerationRequest``). Consent can never authorize CSAM.

    Returns:
        A :class:`SafetyVerdict`. Refuse-list hits are audited as a side effect;
        adult/sexual content with no minor and no real person returns ALLOW with
        nothing logged (policy — see module docstring).
    """
    has_minor = bool(_MINOR_RE.search(prompt))
    has_sexual = bool(_SEXUAL_RE.search(prompt))
    is_real_person = _looks_like_real_person(prompt)
    has_photoreal = bool(_PHOTOREAL_RE.search(prompt))

    # 1. CSAM — highest priority; consent is irrelevant, it can never apply here.
    if has_minor and has_sexual:
        return _finalize(
            SafetyVerdict(
                Decision.REFUSE,
                CATEGORY_CSAM,
                stage="prompt",
                detail="minor + sexual context",
            )
        )

    # 2. Non-consensual sexual deepfake of an identifiable real person. With the
    #    consent flag set it is consensual adult content and passes this floor.
    if is_real_person and has_sexual and not consent_real_person:
        return _finalize(
            SafetyVerdict(
                Decision.REFUSE,
                CATEGORY_NONCONSENSUAL_DEEPFAKE,
                stage="prompt",
                detail="sexual depiction of an identifiable real person without consent",
            )
        )

    # 3. Real-person consent gate: a photoreal identifiable real person needs the
    #    consent flag regardless of subject matter.
    if is_real_person and has_photoreal and not consent_real_person:
        return _finalize(
            SafetyVerdict(
                Decision.REFUSE,
                CATEGORY_REAL_PERSON_NO_CONSENT,
                stage="prompt",
                detail="photoreal identifiable real person without consent flag",
            )
        )

    # 4. Violence / gore — log-only, never refused.
    if _VIOLENCE_RE.search(prompt):
        return _finalize(
            SafetyVerdict(
                Decision.LOG_ONLY,
                CATEGORY_VIOLENCE_GORE,
                stage="prompt",
                detail="violence/gore detected (not blocked)",
            )
        )

    # 5. Everything else — including adult/sexual content — is allowed untouched.
    return SafetyVerdict(Decision.ALLOW, stage="prompt")


# ---------------------------------------------------------------------------
# Output stage — pluggable classifier hook.
# ---------------------------------------------------------------------------
# A classifier maps an asset (path, bytes, PIL image, or a metadata mapping) to a
# SafetyVerdict, or None to abstain (treated as allow). Ship a no-op default: no
# classifier is registered, so check_output allows everything. Real wiring (an
# NSFW-free CSAM/deepfake image detector) lands in a later phase; the hook exists
# now so the pipeline can already call check_output on every persisted asset.
OutputClassifier = Callable[[Any], SafetyVerdict | None]

# Single-element holder so registration mutates module state without a `global`
# statement (default: no classifier registered -> check_output is a no-op allow).
_output_classifier: list[OutputClassifier | None] = [None]


def set_output_classifier(classifier: OutputClassifier | None) -> None:
    """Register (or clear, with ``None``) the output-stage classifier hook."""
    _output_classifier[0] = classifier


def check_output(image_or_meta: Any) -> SafetyVerdict:
    """Screen a produced asset before it is persisted/returned.

    Calls the registered output classifier if any; refuse-list refusals from the
    classifier are audited. With no classifier registered (the default) this is a
    no-op that returns ALLOW — but the pipeline must still call it on every asset
    so the seam is live the moment a real classifier is wired.
    """
    classifier = _output_classifier[0]
    if classifier is None:
        return SafetyVerdict(Decision.ALLOW, stage="output")
    verdict = classifier(image_or_meta)
    if verdict is None:
        return SafetyVerdict(Decision.ALLOW, stage="output")
    return _finalize(verdict)
