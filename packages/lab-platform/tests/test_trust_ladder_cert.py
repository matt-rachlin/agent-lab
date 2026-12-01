"""CI regression guard + falsifiability proof for the trust-ladder cert.

Runs ``scripts/certify_trust_ladder.py``'s real-path checks against the actual
ADR-008 promotion gate (:mod:`lab.platform.certification`) and proves the cert is
NOT vacuous: when the evidence gate is simulated-removed, the cert goes RED.
"""

from __future__ import annotations

import importlib.util
from collections.abc import Iterator
from pathlib import Path
from types import ModuleType

import pytest

_REPO_ROOT = Path(__file__).resolve().parents[3]
_CERT_PATH = _REPO_ROOT / "scripts" / "certify_trust_ladder.py"


def _load_cert() -> ModuleType:
    spec = importlib.util.spec_from_file_location("_trust_ladder_cert", _CERT_PATH)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_trust_ladder_cert_passes() -> None:
    cert = _load_cert()
    result = cert.run_checks()
    assert result["passed"], result["checks"]
    c = result["checks"]
    # Every deployable-rung promotion of an under-evidenced candidate is refused.
    assert c["insufficient_refused"]
    assert c["refuted_verification_refused"]
    assert c["abstained_verification_refused"]
    assert c["underpowered_contamination_refused"]
    # The real entry point raises PromotionRefused before any DB write.
    assert c["promote_refuses_before_db_write"]
    # Non-vacuity + targeting controls.
    assert c["complete_evidence_allowed"]
    assert c["insufficient_allowed_at_low_rung"]


def test_cert_is_falsifiable_when_the_evidence_gate_is_removed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Simulate the regression the cert guards: the evidence gate is removed
    (``refusal_reasons`` -> []). The insufficient candidate is then accepted and
    ``promote`` proceeds past the gate toward a real DB write. The cert must fail.
    """
    cert = _load_cert()
    import lab.core.pg_pool as pg_pool
    from lab.platform import certification

    # Regression: the evidence gate always says "no reasons to refuse".
    monkeypatch.setattr(certification, "refusal_reasons", lambda *a, **k: [])

    # Guard hermeticity + prove the bypass: if the gate is gone, promote() would
    # reach the DB. Make that reach an unmistakable, side-effect-free failure.
    class _GateBypassed(RuntimeError):
        pass

    def _boom() -> Iterator[object]:
        raise _GateBypassed("promotion reached the DB with no evidence gate")

    monkeypatch.setattr(pg_pool, "pg_connection", _boom)

    result = cert.run_checks()

    assert not result["passed"], "cert must go RED when the evidence gate is removed"
    c = result["checks"]
    assert not c["insufficient_refused"], "un-gated: insufficient evidence no longer refused"
    assert not c["refuted_verification_refused"]
    assert not c["promote_refuses_before_db_write"], "promote bypassed the gate toward the DB"
    detail = result["detail"]["promote_refusal"]
    assert detail["kind"] == "_GateBypassed", detail
