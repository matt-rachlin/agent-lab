"""Cert-verdict persistence + scoreboard resolution.

``Certifier.execute()`` must write a canonical ``analysis/certs/<name>.json`` for EVERY
cert (both ``run=`` and ``command=``) so the scoreboard can show a verdict — the run= certs
previously left no on-disk trace and read "never". The CLI's ``_last_verdict`` must then
report the FRESHER of the canonical file and (for command= certs) the driver's own artifact,
so an out-of-band dispatched run (e.g. a scheduled GPU matrix) is still reflected.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

import lab.platform.cert_registry as cr
from lab.cli import cert as cli


def test_execute_persists_a_run_cert_verdict(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(cr, "CERT_RESULTS_DIR", tmp_path)
    c = cr.Certifier(
        name="unit-persist-probe",
        domain="test",
        cadence="ci",
        summary="x",
        run=lambda: cr.CertResult("unit-persist-probe", passed=True, checks={"k": True}),
    )
    result = c.execute()
    assert result.passed
    doc = json.loads((tmp_path / "unit-persist-probe.json").read_text())
    assert doc["name"] == "unit-persist-probe"
    assert doc["passed"] is True
    assert doc["ran"] is True
    assert doc["checks"] == {"k": True}
    assert doc["ran_at"]  # a timestamp was stamped


def test_execute_persists_a_crash_as_not_ran(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A cert whose callable raises is a non-result (ran=False) — and that is persisted,
    so the scoreboard can show NO-RUN rather than silently reading stale/never."""
    monkeypatch.setattr(cr, "CERT_RESULTS_DIR", tmp_path)

    def boom() -> cr.CertResult:
        raise RuntimeError("nope")

    c = cr.Certifier(name="unit-crash-probe", domain="test", cadence="ci", summary="x", run=boom)
    result = c.execute()
    assert not result.ran
    assert not result.passed
    doc = json.loads((tmp_path / "unit-crash-probe.json").read_text())
    assert doc["ran"] is False
    assert doc["passed"] is False


def _command_cert(art: Path) -> cr.Certifier:
    return cr.Certifier(
        name="fresh-probe",
        domain="test",
        cadence="scheduled",
        summary="x",
        command=["true"],
        artifact=art,
        artifact_pass_key="enforcement_status",
        artifact_pass_value="PASS",
    )


def test_last_verdict_reads_out_of_band_artifact(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """No canonical file, but the driver wrote its own artifact (dispatched run) — the
    scoreboard must still report its verdict via the artifact_pass_key, not 'never'."""
    monkeypatch.setattr(cr, "CERT_RESULTS_DIR", tmp_path / "certs")
    art = tmp_path / "cert-exec-fabric.json"
    art.write_text(json.dumps({"enforcement_status": "PASS"}))
    verdict, age = cli._last_verdict(_command_cert(art))
    assert verdict == "PASS"
    assert age != "never"


def test_last_verdict_prefers_the_fresher_source(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """When both sources exist, the newer timestamp wins — a fresh canonical FAIL must
    override a stale artifact PASS, and vice-versa."""
    canon_dir = tmp_path / "certs"
    canon_dir.mkdir()
    monkeypatch.setattr(cr, "CERT_RESULTS_DIR", canon_dir)
    art = tmp_path / "cert-exec-fabric.json"
    art.write_text(json.dumps({"enforcement_status": "PASS"}))  # mtime ~ now
    cert = _command_cert(art)
    canon = canon_dir / "fresh-probe.json"

    # canonical is NEWER (2030) and FAIL -> it wins over the artifact PASS
    canon.write_text(
        json.dumps(
            {
                "name": "fresh-probe",
                "passed": False,
                "ran": True,
                "ran_at": "2030-01-01T00:00:00+00:00",
            }
        )
    )
    assert cli._last_verdict(cert)[0] == "FAIL"

    # canonical is OLDER (2020) and FAIL -> the artifact PASS (mtime ~ now) wins
    canon.write_text(
        json.dumps(
            {
                "name": "fresh-probe",
                "passed": False,
                "ran": True,
                "ran_at": "2020-01-01T00:00:00+00:00",
            }
        )
    )
    assert cli._last_verdict(cert)[0] == "PASS"


def test_last_verdict_never_without_any_source(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(cr, "CERT_RESULTS_DIR", tmp_path)
    c = cr.Certifier(
        name="no-trace-probe",
        domain="test",
        cadence="ci",
        summary="x",
        run=lambda: cr.CertResult("no-trace-probe", passed=True),
    )
    assert cli._last_verdict(c) == ("—", "never")
