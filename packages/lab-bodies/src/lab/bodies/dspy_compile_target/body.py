"""DSPy compile-target body — verifier signature wrapped as a dspy.Module.

EXP-043 dep. The verifier (``lab.bodies.verifier.verifier._SYSTEM``) is the
hand-tuned baseline. EXP-043 asks: can DSPy MIPROv2 compile a better prompt
against the v4 labeler-tagged failure split? To compile against it, the
verifier body has to expose a ``dspy.Module`` shape that takes the same
``(question, answer, citations)`` triple and emits ``(verdict, reason)``.

Soft-degrade contract:

  * Import is always safe — even when ``dspy`` is missing. The lab-bodies
    package can be loaded without the ``prompt-opt`` extra installed.
  * Symbols that NEED dspy (``VerifierSignature``, ``CompileTargetVerifier``,
    ``compile_verifier``) raise / are stubs that raise on use, with the
    install instruction in the error message.
  * ``is_dspy_available()`` is the cheap probe callers use to gate logic.

Coupling note: this module deliberately does NOT import
``lab.bodies.verifier`` at module scope. The verifier body's ``_SYSTEM``
prompt is the starting program for MIPRO compilation, but the compilation
sidecar (``scripts/mipro_compile_verifier.py`` per the EXP-043 plan) is
where that string is loaded — keeping it out of this module keeps the
import surface narrow and the soft-degrade boundary clean.
"""

from __future__ import annotations

import importlib.util
from collections.abc import Callable
from typing import Any, Literal

_INSTALL_HINT = (
    "DSPy is not installed in this environment. Install the prompt-opt extra:\n"
    "    uv sync -E prompt-opt\n"
    "or, ad-hoc:\n"
    "    uv pip install 'dspy>=3.2,<4'"
)


class DSPyNotAvailable(ImportError):
    """Raised when DSPy is required but not importable.

    Carries the install instruction in its message so the error surface is
    actionable from logs without a separate lookup.
    """

    def __init__(self, message: str | None = None) -> None:
        super().__init__(message or _INSTALL_HINT)


def is_dspy_available() -> bool:
    """Cheap probe — True iff ``import dspy`` would succeed.

    Uses importlib.util.find_spec to avoid the actual import cost (DSPy
    pulls heavy deps on first import). Caches nothing — call once at
    module load time on the caller's side if you care.
    """
    return importlib.util.find_spec("dspy") is not None


def _require_dspy() -> Any:
    """Lazy ``import dspy`` with a clear error if it's missing."""
    if not is_dspy_available():
        raise DSPyNotAvailable()
    import dspy  # pyright: ignore[reportMissingImports]  # optional dep, absent in lean/CI venv

    return dspy


# ---------------------------------------------------------------------------
# Lazy class factory — building the dspy.Signature / dspy.Module subclasses
# at IMPORT time would break the soft-degrade contract (dspy required at
# import). We build them on first use instead.
# ---------------------------------------------------------------------------


_BUILT: dict[str, Any] = {}


def _build_classes() -> tuple[Any, Any]:
    """Construct VerifierSignature + CompileTargetVerifier; cache them.

    Returns (VerifierSignature, CompileTargetVerifier).
    """
    if "sig" in _BUILT and "mod" in _BUILT:
        return _BUILT["sig"], _BUILT["mod"]
    dspy = _require_dspy()

    class VerifierSignature(dspy.Signature):  # type: ignore[misc,name-defined]
        """Verify an answer's grounding against retrieved citations."""

        question: str = dspy.InputField()
        answer: str = dspy.InputField()
        citations: str = dspy.InputField()
        verdict: str = dspy.OutputField(desc="grounded | unverified | rejected")
        reason: str = dspy.OutputField()

    class CompileTargetVerifier(dspy.Module):  # type: ignore[misc,name-defined]
        """Verifier wrapped as a dspy.Module so MIPRO can compile it.

        Uses ``dspy.ChainOfThought`` over ``VerifierSignature`` — CoT is
        the standard scaffold MIPROv2 was designed to optimize (the
        proposer mutates the instruction + the demos in the bootstrapped
        few-shot pool). For a body whose hand-tuned prompt is already a
        terse rule list, ``dspy.Predict`` would be the leaner alternative;
        we pick CoT because the verifier's failure mode in F-031 is "the
        model decides what to flag" — exactly what a CoT scaffold has
        room to learn.
        """

        def __init__(self) -> None:
            super().__init__()
            self.verify = dspy.ChainOfThought(VerifierSignature)

        def forward(self, question: str, answer: str, citations: str) -> Any:  # dspy.Prediction
            return self.verify(question=question, answer=answer, citations=citations)

    _BUILT["sig"] = VerifierSignature
    _BUILT["mod"] = CompileTargetVerifier
    return VerifierSignature, CompileTargetVerifier


def get_signature() -> Any:
    """Return the (lazily built) ``VerifierSignature`` class. Requires dspy."""
    sig, _ = _build_classes()
    return sig


def get_compile_target_cls() -> Any:
    """Return the (lazily built) ``CompileTargetVerifier`` class. Requires dspy."""
    _, mod = _build_classes()
    return mod


# Public attribute-style access — proxied through __getattr__ so the names
# `VerifierSignature` and `CompileTargetVerifier` work for callers BUT
# import-time access still fails fast with DSPyNotAvailable when dspy is
# missing (rather than at instance-construction time).
def __getattr__(name: str) -> Any:
    if name == "VerifierSignature":
        return get_signature()
    if name == "CompileTargetVerifier":
        return get_compile_target_cls()
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


# ---------------------------------------------------------------------------
# Compile entry point — wraps DSPy's MIPROv2 / BootstrapFewShot optimizers.
# ---------------------------------------------------------------------------


def compile_verifier(
    *,
    trainset: list[Any],  # list[dspy.Example] — typed Any to keep import lazy
    target_metric: Callable[[Any, Any, Any | None], float | bool],
    optimizer: Literal["mipro_v2", "bootstrap_few_shot"] = "mipro_v2",
    **optimizer_kwargs: Any,
) -> Any:  # CompileTargetVerifier
    """Compile a verifier prompt against a trainset using DSPy.

    Args:
        trainset: list of ``dspy.Example`` rows. Each example should carry
            inputs ``(question, answer, citations)`` and optionally a gold
            ``verdict`` / ``reason`` the metric can compare against.
        target_metric: callable ``(example, prediction, trace=None) -> float|bool``
            matching DSPy's metric protocol. The EXP-043 metric is the
            attribution-v2 labeler's negation of
            ``verifier_note_overshadowed`` — but the choice is the caller's.
        optimizer: ``"mipro_v2"`` (default) or ``"bootstrap_few_shot"``.
        **optimizer_kwargs: forwarded to the DSPy optimizer constructor
            (e.g. ``num_candidates``, ``init_temperature`` for MIPROv2;
            ``max_bootstrapped_demos`` for BootstrapFewShot).

    Returns:
        A compiled ``CompileTargetVerifier`` instance (same class, with
        the optimizer's chosen instruction + demos baked in).

    Raises:
        DSPyNotAvailable: if dspy is not installed.
        ValueError: if ``trainset`` is empty or ``optimizer`` is unknown.
    """
    dspy = _require_dspy()
    if not trainset:
        raise ValueError("compile_verifier: trainset is empty")
    if optimizer not in {"mipro_v2", "bootstrap_few_shot"}:
        raise ValueError(
            f"compile_verifier: unknown optimizer {optimizer!r} "
            "(expected 'mipro_v2' or 'bootstrap_few_shot')"
        )
    _, CompileTarget = _build_classes()
    student = CompileTarget()
    if optimizer == "mipro_v2":
        opt = dspy.MIPROv2(metric=target_metric, **optimizer_kwargs)
    else:
        opt = dspy.BootstrapFewShot(metric=target_metric, **optimizer_kwargs)
    compiled = opt.compile(student=student, trainset=trainset)
    return compiled
