"""Pins manifest v2 schema additions per 2026-06-15 audit P3.3.

Distinct from ``test_manifest_v2.py`` which targets ``lab.rag.manifest``
(chunker manifest). This file targets ``lab.core.manifest`` (run manifest).
"""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

from lab.core.manifest import capture


def test_manifest_version_is_2() -> None:
    m = capture(persist=False)
    assert m.payload["manifest_version"] == 2


def test_lock_sha_populated_when_lock_present() -> None:
    m = capture(persist=False)
    # Repo root derived from this file (tests/unit/X.py -> parents[2]) so the
    # lock file is found off-box on a clean CI clone.
    if (Path(__file__).resolve().parents[2] / "uv.lock").exists():
        assert m.payload["lock_sha"] is not None
        assert len(m.payload["lock_sha"]) == 64  # hex sha256


def test_litellm_cfg_sha_field_present() -> None:
    # Should not raise even if config file absent; field must always exist.
    m = capture(persist=False)
    assert "litellm_cfg_sha" in m.payload
    val = m.payload["litellm_cfg_sha"]
    assert val is None or (isinstance(val, str) and len(val) == 64)


def test_llama_swap_and_model_pool_fields_present() -> None:
    m = capture(persist=False)
    assert "llama_swap_sha" in m.payload
    assert "model_pool_sha" in m.payload


def test_sweep_yaml_sha_none_by_default() -> None:
    m = capture(persist=False)
    assert m.payload["sweep_yaml_sha"] is None


def test_sweep_yaml_sha_populated_when_arg_given(tmp_path: Path) -> None:
    p = tmp_path / "fake-sweep.yaml"
    p.write_text("models: [foo]\n")
    m = capture(persist=False, active_sweep_yaml=p)
    assert m.payload["sweep_yaml_sha"] is not None
    assert len(m.payload["sweep_yaml_sha"]) == 64


def test_resolved_cfg_sha_stable() -> None:
    cfg = {"b": 2, "a": 1, "nested": {"y": "z", "x": 0}}
    m1 = capture(persist=False, resolved_hydra_cfg=cfg)
    m2 = capture(persist=False, resolved_hydra_cfg={"a": 1, "nested": {"x": 0, "y": "z"}, "b": 2})
    assert m1.payload["resolved_cfg_sha"] == m2.payload["resolved_cfg_sha"]


def test_nvidia_distinguishes_missing(monkeypatch) -> None:
    from lab.core import manifest as mfst

    monkeypatch.setattr(
        mfst,
        "_nvidia_info",
        lambda: {
            "gpu_name": "missing: nvidia-smi not on PATH",
            "driver_version": "missing: nvidia-smi not on PATH",
        },
    )
    m = capture(persist=False)
    nvidia_str = json.dumps(m.payload.get("nvidia", {}))
    assert "missing:" in nvidia_str
    assert "unknown" not in nvidia_str


def test_nvidia_helper_handles_three_failure_modes(monkeypatch) -> None:
    """Direct test of the helper to prove FileNotFoundError vs CalledProcessError vs empty."""
    from lab.core import manifest as mfst

    # FileNotFoundError
    def fnf(*a, **kw):
        raise FileNotFoundError(2, "no such file", "nvidia-smi")

    monkeypatch.setattr(mfst.subprocess, "check_output", fnf)
    result = mfst._nvidia_info()
    assert result["gpu_name"].startswith("missing:")
    cuda = mfst._cuda_version()
    assert cuda.startswith("missing:")

    # CalledProcessError
    def cpe(*a, **kw):
        raise subprocess.CalledProcessError(returncode=9, cmd=a[0])

    monkeypatch.setattr(mfst.subprocess, "check_output", cpe)
    result = mfst._nvidia_info()
    assert result["gpu_name"].startswith("error:")
    assert "9" in result["gpu_name"]
    cuda = mfst._cuda_version()
    assert cuda.startswith("error:")

    # empty output
    monkeypatch.setattr(mfst.subprocess, "check_output", lambda *a, **kw: "")
    result = mfst._nvidia_info()
    assert result["gpu_name"].startswith("empty:")
    cuda = mfst._cuda_version()
    assert cuda.startswith("empty:")
