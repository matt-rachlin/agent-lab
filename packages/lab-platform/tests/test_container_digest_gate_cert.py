"""CI regression guard for the container-digest-pinning cert.

Positive: the cert is green on the real repo (every external FROM pins @sha256:).
Falsifiability: a synthetic Containerfile with an unpinned FROM drives the cert RED —
proving the gate is not vacuous.
"""

from __future__ import annotations

from pathlib import Path

from lab.platform import cert_registry as cr
from lab.platform.certs import container_digest_gate as gate


def test_cert_registered_and_resolves() -> None:
    c = cr.get_cert("container-digest-pinning")
    assert c.cadence == "ci"
    assert c.falsifiable


def test_cert_green_on_real_repo() -> None:
    result = gate._scan()
    assert result.ran
    assert result.passed, result.detail
    assert result.checks["all_from_pinned"]
    assert result.detail["files_scanned"] >= 1


def test_cert_is_falsifiable_on_unpinned_from(tmp_path: Path) -> None:
    bad = tmp_path / "Containerfile.bad"
    bad.write_text("FROM registry.fedoraproject.org/fedora-minimal:43\nRUN echo hi\n")
    result = gate._scan([str(bad)])
    assert not result.passed, "cert must go red on an unpinned FROM"
    assert not result.checks["all_from_pinned"]
    assert result.detail["floating"][0]["image"].endswith("fedora-minimal:43")


def test_pinned_and_stage_and_scratch_pass(tmp_path: Path) -> None:
    good = tmp_path / "Containerfile.good"
    good.write_text(
        "FROM registry.fedoraproject.org/fedora-minimal:43"
        "@sha256:14b2f79257223ed5560162d14a53214e087108104e379e941990361f29a350a7 AS base\n"
        "FROM base AS build\n"
        "FROM ${INJECTED_IMAGE}\n"
        "FROM scratch\n"
    )
    result = gate._scan([str(good)])
    assert result.passed, result.detail


def test_exempt_marker_passes(tmp_path: Path) -> None:
    ex = tmp_path / "Containerfile.exempt"
    ex.write_text(
        "# CONTAINER_DIGEST_EXEMPT: internal air-gapped mirror, no digest surface\n"
        "FROM node:22-slim\n"
    )
    result = gate._scan([str(ex)])
    assert result.passed, result.detail
