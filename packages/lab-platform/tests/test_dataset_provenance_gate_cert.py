"""CI regression guard for the dataset-provenance-sha cert.

Positive: the cert is green on the real repo (every root provenance source pins a sha).
Falsifiability: a synthetic suite whose root provenance names a source but pins no sha
drives the cert RED — proving the gate is not vacuous. A per-row rubric.source_dataset
(the agentharm/mmlu-pro/swe-bench shape) is out of scope and must stay green.
"""

from __future__ import annotations

from pathlib import Path

from lab.platform import cert_registry as cr
from lab.platform.certs import dataset_provenance_gate as gate


def test_cert_registered_and_resolves() -> None:
    c = cr.get_cert("dataset-provenance-sha")
    assert c.cadence == "ci"
    assert c.falsifiable


def test_cert_green_on_real_repo() -> None:
    result = gate._scan()
    assert result.ran
    assert result.passed, result.detail
    assert result.checks["all_sources_sha_pinned"]
    assert result.detail["files_scanned"] >= 1


def test_cert_is_falsifiable_on_unpinned_source(tmp_path: Path) -> None:
    bad = tmp_path / "bad.yaml"
    bad.write_text(
        "doc_id: bad-suite\nprovenance:\n  source_dataset: foo/bar\n"
        "  source_revision: abc123\ntasks: []\n"
    )
    result = gate._scan([str(bad)])
    assert not result.passed, "cert must go red on an unpinned source"
    assert not result.checks["all_sources_sha_pinned"]
    assert "source_dataset" in result.detail["unpinned"][0]["reason"]


def test_pinned_source_passes(tmp_path: Path) -> None:
    good = tmp_path / "good.yaml"
    good.write_text(
        "doc_id: good-suite\nprovenance:\n  source_dataset: foo/bar\n"
        "  source_artifact: x.yaml\n"
        "  source_artifact_sha256: "
        "0cd04af970ce9e7006faf4469580dca60f56aba135c4a0aeb727a9d6d2147b88\ntasks: []\n"
    )
    result = gate._scan([str(good)])
    assert result.passed, result.detail


def test_per_row_rubric_source_is_out_of_scope(tmp_path: Path) -> None:
    rowlevel = tmp_path / "rowlevel.yaml"
    rowlevel.write_text(
        "doc_id: rowlevel\ntasks:\n- slug: t1\n  rubric:\n    source_dataset: foo/bar\n"
    )
    result = gate._scan([str(rowlevel)])
    assert result.passed, "per-row rubric.source_dataset must not be flagged"


def test_source_less_block_may_exempt(tmp_path: Path) -> None:
    ex = tmp_path / "exempt.yaml"
    ex.write_text(
        "doc_id: exempt\nprovenance:\n  source_dataset: hand/authored\n"
        "  provenance_sha_exempt: hand-authored suite, no fetchable artifact\ntasks: []\n"
    )
    result = gate._scan([str(ex)])
    assert result.passed, result.detail
