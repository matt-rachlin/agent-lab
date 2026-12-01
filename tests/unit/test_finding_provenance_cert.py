"""CI guard + falsifiability proof for the finding-provenance-complete cert."""

from __future__ import annotations

import pytest

from lab.platform.certs.finding_provenance import _run
from lab.platform.provenance import Provenance


def test_provenance_cert_passes() -> None:
    result = _run()
    assert result.ran
    assert result.passed, dict(result.checks)
    assert result.checks["provenance_complete"]
    assert result.checks["git_sha_present"]


def test_cert_red_when_provenance_incomplete(monkeypatch: pytest.MonkeyPatch) -> None:
    """Simulate the regression: ExpRun stamps an incomplete provenance (no git sha).
    The cert must go red — otherwise it would rubber-stamp non-reproducible runs."""
    import lab.platform.provenance as prov_mod

    monkeypatch.setattr(
        prov_mod,
        "capture",
        lambda: Provenance(git_sha="", git_dirty=False, env_lock_sha256="x", python="3.12"),
    )
    result = _run()
    assert not result.checks["git_sha_present"]
    assert not result.checks["provenance_complete"]
    assert not result.passed


def test_registry_resolves_the_cert() -> None:
    from lab.platform import cert_registry as cr

    c = cr.get_cert("finding-provenance-complete")
    assert c.cadence == "ci"
    assert c.falsifiable
