"""Unit tests for the dspy_compile_target body (EXP-043 dep).

Covers:
  * Module imports cleanly whether dspy is installed or not.
  * ``is_dspy_available`` matches reality.
  * When dspy is present: ``compile_verifier`` returns a CompileTargetVerifier
    with the right signature, and exercises MIPROv2 + BootstrapFewShot.
  * Soft-degrade: with dspy "absent" (find_spec patched to None),
    ``compile_verifier`` raises DSPyNotAvailable with the install hint.
  * ``ValueError`` on empty trainset or unknown optimizer.
"""

from __future__ import annotations

from typing import Any
from unittest.mock import MagicMock, patch

import pytest

from lab.bodies.dspy_compile_target import (
    DSPyNotAvailable,
    compile_verifier,
    is_dspy_available,
)

# Skip the dspy-present tests when the extra is not installed in this env.
_HAVE_DSPY = is_dspy_available()


def test_module_imports_without_dspy() -> None:
    """Import path must be soft: no dspy-required side-effects at import time."""
    import lab.bodies.dspy_compile_target as mod

    assert hasattr(mod, "compile_verifier")
    assert hasattr(mod, "DSPyNotAvailable")
    assert hasattr(mod, "is_dspy_available")


def test_dspy_not_available_carries_install_hint() -> None:
    err = DSPyNotAvailable()
    msg = str(err)
    assert "prompt-opt" in msg
    assert "uv sync" in msg


def test_soft_degrade_when_dspy_absent() -> None:
    """Patch find_spec → None; compile_verifier must raise DSPyNotAvailable."""
    with patch(
        "lab.bodies.dspy_compile_target.body.importlib.util.find_spec",
        return_value=None,
    ):
        assert is_dspy_available() is False
        with pytest.raises(DSPyNotAvailable):
            compile_verifier(
                trainset=[object()],
                target_metric=lambda ex, pred, trace=None: True,
            )


@pytest.mark.skipif(not _HAVE_DSPY, reason="dspy extra not installed")
def test_compile_verifier_returns_module_with_expected_signature() -> None:
    """End-to-end with real dspy: compile_verifier returns a CompileTargetVerifier
    instance whose underlying signature matches the EXP-043 spec.
    """
    import dspy

    from lab.bodies.dspy_compile_target.body import (
        get_compile_target_cls,
        get_signature,
    )

    Signature = get_signature()
    CompileTarget = get_compile_target_cls()

    # Signature shape matches the spec.
    fields = Signature.model_fields if hasattr(Signature, "model_fields") else {}
    field_names = set(fields)
    assert {"question", "answer", "citations", "verdict", "reason"} <= field_names

    # Build a 5-item mock trainset.
    trainset = [
        dspy.Example(
            question=f"q{i}",
            answer=f"a{i}",
            citations=f"c{i}",
            verdict="grounded",
            reason="ok",
        ).with_inputs("question", "answer", "citations")
        for i in range(5)
    ]

    def metric(example: Any, pred: Any, trace: Any = None) -> bool:
        # The mocked target metric — always 1 so the optimizer has signal.
        return True

    # Use BootstrapFewShot to keep the test cheap (MIPROv2 spawns prompt
    # proposer LLM calls; BootstrapFewShot only runs the student on
    # trainset items). The MIPROv2 path is exercised via mocks below.
    with patch.object(CompileTarget, "forward") as forward_mock:
        forward_mock.return_value = dspy.Prediction(verdict="grounded", reason="ok")
        compiled = compile_verifier(
            trainset=trainset,
            target_metric=metric,
            optimizer="bootstrap_few_shot",
            max_bootstrapped_demos=1,
            max_labeled_demos=1,
        )
    assert isinstance(compiled, CompileTarget)


@pytest.mark.skipif(not _HAVE_DSPY, reason="dspy extra not installed")
def test_mipro_v2_optimizer_loads_when_requested() -> None:
    """MIPROv2 must be the dspy class invoked when optimizer='mipro_v2'.

    We don't run the full compile (the LM proposer would make network
    calls); we patch ``MIPROv2.compile`` to verify the routing.
    """
    import dspy

    trainset = [
        dspy.Example(
            question="q",
            answer="a",
            citations="c",
            verdict="grounded",
            reason="ok",
        ).with_inputs("question", "answer", "citations")
    ]

    fake_module = MagicMock()
    fake_opt = MagicMock()
    fake_opt.compile.return_value = fake_module
    with patch.object(dspy, "MIPROv2", return_value=fake_opt) as mipro_cls:
        out = compile_verifier(
            trainset=trainset,
            target_metric=lambda ex, pred, trace=None: True,
            optimizer="mipro_v2",
        )
    assert mipro_cls.called, "MIPROv2 should be the optimizer class invoked"
    assert fake_opt.compile.called
    assert out is fake_module


@pytest.mark.skipif(not _HAVE_DSPY, reason="dspy extra not installed")
def test_empty_trainset_raises_value_error() -> None:
    with pytest.raises(ValueError, match="trainset is empty"):
        compile_verifier(
            trainset=[],
            target_metric=lambda ex, pred, trace=None: True,
        )


@pytest.mark.skipif(not _HAVE_DSPY, reason="dspy extra not installed")
def test_unknown_optimizer_raises_value_error() -> None:
    import dspy

    trainset = [
        dspy.Example(
            question="q",
            answer="a",
            citations="c",
            verdict="grounded",
            reason="ok",
        ).with_inputs("question", "answer", "citations")
    ]
    with pytest.raises(ValueError, match="unknown optimizer"):
        compile_verifier(
            trainset=trainset,
            target_metric=lambda ex, pred, trace=None: True,
            optimizer="not_a_real_optimizer",  # type: ignore[arg-type]
        )


@pytest.mark.skipif(not _HAVE_DSPY, reason="dspy extra not installed")
def test_attribute_proxy_exposes_signature_and_module() -> None:
    """``mod.VerifierSignature`` and ``mod.CompileTargetVerifier`` proxy through."""
    import lab.bodies.dspy_compile_target.body as mod

    sig = mod.VerifierSignature
    cls = mod.CompileTargetVerifier
    assert sig is mod.get_signature()
    assert cls is mod.get_compile_target_cls()


def test_attribute_proxy_unknown_attribute_raises() -> None:
    import lab.bodies.dspy_compile_target.body as mod

    with pytest.raises(AttributeError):
        _ = mod.does_not_exist
