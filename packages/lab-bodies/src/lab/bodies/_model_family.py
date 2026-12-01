"""Model-id → family classifier, shared inside lab-bodies.

Bodies that assemble cross-family judge panels (``judge_ensemble``,
``iterated_debate``) need to know a model's family to detect self-family
judging (F-015: qwen-judging-qwen FPR 0.250). That classifier previously lived
in ``lab.eval._judge_family`` and was imported across the package boundary —
an ADR-017 violation on two counts (ARCH-1): (1) ``lab-eval`` sits *above*
``lab-bodies`` in the DAG, so it was a forbidden upward edge, and (2) it reached
into a ``_``-prefixed private module across the boundary.

This module hosts the classifier at (well, below-and-inside) the ``lab-bodies``
layer so the two bodies import it intra-package with no cross-package edge.
``lab.eval`` keeps its own ``_judge_family`` copy for the evaluator side; the two
tables should be consolidated in a future ``lab-eval``-owned change (eval may
import this downward — bodies < eval — once that lands). Keep the two family
tables in sync until then.
"""

from __future__ import annotations

#: model-id prefix → canonical family. Mirrors ``lab.eval._judge_family._FAMILIES``
#: (F-015 / ADR-026 cloud-tier families). The bare ``"qwen"`` prefix is REQUIRED
#: to catch ``qwen2.5-*`` (the ``qwen2-`` prefix misses ``qwen2.5`` — next char
#: is ``.`` not ``-``).
_FAMILIES = {
    "qwen": "qwen",
    "qwen3-": "qwen",
    "qwen2-": "qwen",
    "qwen-": "qwen",
    "gpt-oss-": "gpt-oss",
    "glm-": "glm",
    "chatglm-": "glm",
    "gemma": "gemma",
    "llama": "llama",
    "mistral": "mistral",
    "mixtral": "mistral",
    "devstral": "mistral",
    "mathstral": "mistral",
    "phi": "phi",
    "granite": "granite",
    "hermes": "hermes",
    "deepseek": "deepseek",
    "kimi": "kimi",
    "moonshot": "kimi",
    "minimax": "minimax",
    "nemotron": "nemotron",
    "claude": "claude",
    "anthropic": "claude",
}


def model_family(model_name: str) -> str | None:
    """Return a model's canonical family, or ``None`` if unknown.

    Matches on a prefix of the lowercased id or a ``/<prefix>`` path segment
    (so ``org/qwen2.5-7b`` classifies as ``qwen``). Callers treat ``None`` as
    fail-closed (unknown family is NOT assumed cross-family — see F-015).
    """
    name = model_name.lower()
    for prefix, fam in _FAMILIES.items():
        if name.startswith(prefix) or f"/{prefix}" in name:
            return fam
    return None
