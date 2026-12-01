"""Self-family judging warning per F-015 (qwen-judging-qwen FPR 0.250).

Added by 2026-06-15 audit P1.2; extended 2026-06-16 per ADR-026 to cover
the cloud-tier model families (kimi K2.6, deepseek V4 Pro, minimax M3,
glm-5.1 cloud, etc.) — same family check, same risk.
"""

from __future__ import annotations

import warnings

_FAMILIES = {
    # qwen lineage (local + cloud variants share family). The bare "qwen" prefix
    # is REQUIRED to catch qwen2.5-* / qwen2-math-* (the "qwen2-" prefix misses
    # "qwen2.5" because the next char is "." not "-").
    "qwen": "qwen",
    "qwen3-": "qwen",
    "qwen2-": "qwen",
    "qwen-": "qwen",
    # gpt-oss / openai-derived open-weight
    "gpt-oss-": "gpt-oss",
    # glm / chatglm (z.ai); covers both local and `glm-5.1-cloud` cloud variants
    "glm-": "glm",
    "chatglm-": "glm",
    # google
    "gemma": "gemma",
    # meta
    "llama": "llama",
    # mistral / mixtral — devstral (Devstral) and mathstral are Mistral models
    # whose ids do NOT start with "mistral"; register them explicitly.
    "mistral": "mistral",
    "mixtral": "mistral",
    "devstral": "mistral",
    "mathstral": "mistral",
    # microsoft phi (phi4 / phi-4-* )
    "phi": "phi",
    # ibm granite
    "granite": "granite",
    # nousresearch hermes (own family — mixed lineage, keep it self-contained)
    "hermes": "hermes",
    # deepseek (V3/V4/R1; local + cloud variants share family)
    "deepseek": "deepseek",
    # moonshot kimi (K2 / K2.6; local + cloud variants share family)
    "kimi": "kimi",
    "moonshot": "kimi",
    # 2026-06-16 ADR-026 cloud-tier extensions:
    "minimax": "minimax",
    "nemotron": "nemotron",
    "claude": "claude",
    "anthropic": "claude",
}


class UnknownFamilyError(ValueError):
    """Raised when a model's judge family cannot be determined.

    Fail-closed (audit correctness #12 / F-015): an UNKNOWN family used to be
    treated as cross-family, which silently re-enabled self-judging for any new
    alias. We now refuse rather than guess — register the alias prefix in
    ``_FAMILIES``."""


def _family(model_name: str) -> str | None:
    name = model_name.lower()
    for prefix, fam in _FAMILIES.items():
        if name.startswith(prefix) or f"/{prefix}" in name:
            return fam
    return None


def warn_if_same_family(subject_model: str, judge_model: str) -> None:
    """Emit a UserWarning when subject and judge share family (F-015 leniency).

    FAILS CLOSED on an unknown family: if either model's family cannot be
    determined we raise :class:`UnknownFamilyError` rather than assume it is
    safely cross-family. Treating unknown as cross-family reintroduced
    self-judging for every unregistered alias (F-015)."""
    s = _family(subject_model)
    j = _family(judge_model)
    if s is None or j is None:
        unknown = [m for m, fam in ((subject_model, s), (judge_model, j)) if fam is None]
        raise UnknownFamilyError(
            f"unknown judge family for {unknown!r}: cannot certify cross-family "
            "judging (F-015). Register the model's alias prefix in "
            "lab.eval._judge_family._FAMILIES before using it as subject or judge."
        )
    if s == j:
        warnings.warn(
            f"self-family judging: subject={subject_model!r} judge={judge_model!r} "
            f"share family {s!r}; F-015 measured FPR 0.250 in this configuration",
            UserWarning,
            stacklevel=2,
        )


def pick_cross_family_judge(
    subject_model: str,
    *,
    candidates: list[str],
) -> str | None:
    """Return the first candidate judge whose family differs from
    ``subject_model``'s family. Returns None only if every candidate is
    same-family (or the candidate list is empty).

    FAILS CLOSED (audit correctness #12 / F-015): if the subject's family OR any
    candidate's family is unknown we raise :class:`UnknownFamilyError` rather
    than silently treat the unknown as cross-family — the exact hole that let a
    new alias self-judge. Register the alias in ``_FAMILIES``.

    Added 2026-06-17 per the literature-survey amendment (A7): the
    `n_eff` family-diversity diagnostic is meaningful only when the
    panel actually contains cross-family judges.
    """
    s = _family(subject_model)
    if s is None:
        raise UnknownFamilyError(
            f"unknown judge family for subject {subject_model!r}: cannot pick a "
            "cross-family judge. Register its alias prefix in "
            "lab.eval._judge_family._FAMILIES."
        )
    for c in candidates:
        cf = _family(c)
        if cf is None:
            raise UnknownFamilyError(
                f"unknown judge family for candidate {c!r}: cannot certify it as "
                "cross-family. Register its alias prefix in "
                "lab.eval._judge_family._FAMILIES."
            )
        if cf != s:
            return c
    return None
