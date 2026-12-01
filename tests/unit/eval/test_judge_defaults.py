"""Pins the judge defaults to glm-5.1-cloud per F-015.

Added by 2026-06-15 audit P1.2.
"""

from __future__ import annotations

import inspect
import warnings

# Import for side-effect of registering the evaluator.
import lab.eval.builtin.llm_judge_quality  # noqa: F401
from lab.eval._judge_family import warn_if_same_family
from lab.eval.framework import _REGISTRY
from lab.inspect_bridge import scorer


def test_llm_judge_quality_default_is_glm_5_1():
    """The registered judge_model for llm_judge_quality is glm-5.1-cloud."""
    entry = _REGISTRY["llm_judge_quality"]
    assert entry.judge_model == "glm-5.1-cloud"


def test_trajectory_judge_default_is_glm_5_1():
    sig = inspect.signature(scorer.trajectory_judge)
    assert sig.parameters["judge_model"].default == "glm-5.1-cloud"


def test_self_family_warning():
    with warnings.catch_warnings(record=True) as w:
        warnings.simplefilter("always")
        warn_if_same_family("qwen3-4b", "qwen3-4b-ft-toolcall-q4")
        assert any("self-family" in str(x.message) for x in w)


def test_cross_family_no_warning():
    with warnings.catch_warnings(record=True) as w:
        warnings.simplefilter("always")
        warn_if_same_family("qwen3-4b", "glm-5.1-cloud")
        assert not any("self-family" in str(x.message) for x in w)
