"""Falsifiability guard for the serving-health cert.

The cert (``scripts/certify_serving_health.py``) certifies that a reasoning
model's answer is *surfaced* — the fix for the gpt-oss/reasoning empty-content
class: prefer ``content``, fall back to ``reasoning_content``. These CPU-only
tests prove the ``reasoning_content`` fallback is load-bearing: drop it and a
reasoning model that leaves ``content`` empty loses its answer (cert would go
RED). No serving stack needed.
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

from lab.platform.exec_fabric_cert import extract_integer

_REPO_ROOT = Path(__file__).resolve().parents[3]
_CERT_PATH = _REPO_ROOT / "scripts" / "certify_serving_health.py"


def _load_cert() -> object:
    spec = importlib.util.spec_from_file_location("_serving_health_cert", _CERT_PATH)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module  # dataclass field resolution needs it in sys.modules
    spec.loader.exec_module(module)
    return module


def test_surface_answer_prefers_content() -> None:
    cert = _load_cert()
    msg = {"content": "42", "reasoning_content": "let me think... 17 + 25"}
    assert cert.surface_answer(msg) == 42  # type: ignore[attr-defined]


def test_reasoning_content_fallback_is_load_bearing() -> None:
    """THE regression proof: a reasoning model leaves content empty; the answer
    lives only in reasoning_content. WITH the fallback it surfaces; WITHOUT it
    (the pre-fix code path) it is lost — so the cert would go RED on that regression.
    """
    cert = _load_cert()
    # A reasoning model: empty answer channel, answer stated in the reasoning channel.
    msg = {"content": "", "reasoning_content": "17 + 25 = 42"}

    # WITH the fix (the cert's real surfacing logic):
    assert cert.surface_answer(msg) == 42  # type: ignore[attr-defined]

    # WITHOUT the fallback (pre-fix: content channel only) the answer is lost:
    pre_fix_answer = extract_integer(msg.get("content"))
    assert pre_fix_answer is None


def test_empty_everything_surfaces_nothing() -> None:
    cert = _load_cert()
    assert cert.surface_answer({"content": "", "reasoning_content": ""}) is None  # type: ignore[attr-defined]
