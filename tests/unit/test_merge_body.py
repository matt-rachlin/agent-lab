"""Unit tests for `lab.bodies.merge`.

Cover the four contracts called out in the body's docstring:

1. Config translation: lab API → mergekit YAML (key renames, dtype
   normalization, density gating per method).
2. Soft-degrade: mergekit-unavailable returns structured status, not
   ImportError.
3. Dry-run: skips invocation, returns yaml in ``reason``.
4. DARE-TIES emits density + weight params in the per-model block.
"""

from __future__ import annotations

from typing import Any

import pytest
import yaml

from lab.bodies.merge.body import (
    MERGE_METHODS,
    MergeConfig,
    MergeResult,
    ModelEntry,
    _build_mergekit_yaml,
    merge_models,
)

# ---------------------------------------------------------------------------
# fixtures
# ---------------------------------------------------------------------------


def _dare_ties_config(output: str = "/tmp/merged-out") -> MergeConfig:
    return MergeConfig(
        method="dare_ties",
        base_model="unsloth/Qwen3-4B",
        models=[
            ModelEntry(model="qwen3-4b-ft-toolcall-exp037-dora-s1", weight=0.5),
            ModelEntry(model="qwen3-4b-grpo-toolcall-exp049-s3", weight=0.5),
        ],
        output_path=output,
        dtype="bf16",
        density=0.5,
        weight_normalize=True,
    )


# ---------------------------------------------------------------------------
# config translation
# ---------------------------------------------------------------------------


def test_method_constants_match_literal() -> None:
    """MERGE_METHODS runtime tuple matches the MergeMethod literal."""
    assert set(MERGE_METHODS) == {
        "dare_ties",
        "linear",
        "slerp",
        "ties",
        "task_arithmetic",
    }


def test_build_yaml_dare_ties_emits_density_and_weight() -> None:
    """DARE-TIES requires per-model density + weight in mergekit's schema."""
    cfg = _dare_ties_config()
    out = _build_mergekit_yaml(cfg)
    assert out["merge_method"] == "dare_ties"
    assert out["base_model"] == "unsloth/Qwen3-4B"
    assert out["dtype"] == "bfloat16"  # lab bf16 → mergekit bfloat16
    assert out["parameters"]["normalize"] is True
    assert len(out["models"]) == 2
    for m in out["models"]:
        assert "weight" in m["parameters"]
        assert "density" in m["parameters"]
        assert m["parameters"]["density"] == 0.5


def test_build_yaml_per_model_density_override_wins() -> None:
    """A per-ModelEntry density overrides the config-level density."""
    cfg = MergeConfig(
        method="dare_ties",
        base_model="base",
        models=[
            ModelEntry(model="a", weight=0.5, density=0.8),
            ModelEntry(model="b", weight=0.5),  # falls back to config.density
        ],
        output_path="/tmp/out",
        density=0.3,
    )
    out = _build_mergekit_yaml(cfg)
    assert out["models"][0]["parameters"]["density"] == 0.8
    assert out["models"][1]["parameters"]["density"] == 0.3


def test_build_yaml_linear_omits_density() -> None:
    """Linear merge has no concept of density — it shouldn't be emitted."""
    cfg = MergeConfig(
        method="linear",
        base_model="base",
        models=[ModelEntry(model="a", weight=0.5)],
        output_path="/tmp/out",
    )
    out = _build_mergekit_yaml(cfg)
    params = out["models"][0]["parameters"]
    assert "weight" in params
    assert "density" not in params


def test_build_yaml_ties_emits_density() -> None:
    """TIES uses density (drop rate) too, like dare_ties."""
    cfg = MergeConfig(
        method="ties",
        base_model="base",
        models=[ModelEntry(model="a", weight=0.5)],
        output_path="/tmp/out",
        density=0.4,
    )
    out = _build_mergekit_yaml(cfg)
    assert out["models"][0]["parameters"]["density"] == 0.4


def test_build_yaml_dtype_normalization() -> None:
    """lab dtype names map to mergekit's longform names."""
    for lab_dtype, mk_dtype in [
        ("bf16", "bfloat16"),
        ("fp16", "float16"),
        ("fp32", "float32"),
    ]:
        cfg = MergeConfig(
            method="linear",
            base_model="base",
            models=[ModelEntry(model="a")],
            output_path="/tmp/out",
            dtype=lab_dtype,  # type: ignore[arg-type]
        )
        out = _build_mergekit_yaml(cfg)
        assert out["dtype"] == mk_dtype


def test_build_yaml_round_trips_through_yaml_dump() -> None:
    """The translated config must serialize cleanly as mergekit YAML."""
    cfg = _dare_ties_config()
    out = _build_mergekit_yaml(cfg)
    dumped = yaml.safe_dump(out, sort_keys=False)
    reloaded: dict[str, Any] = yaml.safe_load(dumped)
    assert reloaded == out


# ---------------------------------------------------------------------------
# dry-run
# ---------------------------------------------------------------------------


def test_dry_run_returns_yaml_in_reason() -> None:
    cfg = _dare_ties_config()
    result = merge_models(config=cfg, dry_run=True)
    assert result.status == "success"
    assert result.runtime_sec == 0.0
    assert result.reason is not None
    # Parse the embedded YAML to confirm it's the would-be config.
    parsed: dict[str, Any] = yaml.safe_load(result.reason)
    assert parsed["merge_method"] == "dare_ties"
    assert parsed["dtype"] == "bfloat16"


def test_dry_run_does_not_write_files(tmp_path: Any) -> None:
    """Dry-run must not create the output directory."""
    out = tmp_path / "would-be-output"
    cfg = _dare_ties_config(output=str(out))
    result = merge_models(config=cfg, dry_run=True)
    assert result.status == "success"
    assert not out.exists()


def test_dry_run_lists_merged_models_in_order() -> None:
    cfg = _dare_ties_config()
    result = merge_models(config=cfg, dry_run=True)
    assert result.models_merged == [
        "qwen3-4b-ft-toolcall-exp037-dora-s1",
        "qwen3-4b-grpo-toolcall-exp049-s3",
    ]


# ---------------------------------------------------------------------------
# soft-degrade
# ---------------------------------------------------------------------------


def test_soft_degrade_when_mergekit_unavailable(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """When mergekit isn't importable the body returns a structured signal."""
    import lab.bodies.merge.body as body_mod

    monkeypatch.setattr(body_mod, "_mergekit_available", lambda: False)
    cfg = _dare_ties_config()
    result = merge_models(config=cfg, dry_run=False)
    assert result.status == "mergekit_unavailable"
    assert result.reason is not None
    assert "uv sync -E merge" in result.reason
    assert result.models_merged == [
        "qwen3-4b-ft-toolcall-exp037-dora-s1",
        "qwen3-4b-grpo-toolcall-exp049-s3",
    ]


def test_soft_degrade_does_not_create_output_dir(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Any
) -> None:
    """A soft-degrade must not produce a misleading empty output dir."""
    import lab.bodies.merge.body as body_mod

    monkeypatch.setattr(body_mod, "_mergekit_available", lambda: False)
    out = tmp_path / "should-not-exist"
    cfg = _dare_ties_config(output=str(out))
    result = merge_models(config=cfg, dry_run=False)
    assert result.status == "mergekit_unavailable"
    assert not out.exists()


# ---------------------------------------------------------------------------
# mocked mergekit invocation
# ---------------------------------------------------------------------------


def test_mocked_mergekit_invocation_translates_config(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Any
) -> None:
    """Pretend mergekit is installed; assert the YAML reaches MergeConfiguration."""
    import lab.bodies.merge.body as body_mod

    captured: dict[str, Any] = {}

    class _FakeMergeConfiguration:
        @classmethod
        def model_validate(cls, data: dict[str, Any]) -> _FakeMergeConfiguration:
            captured["yaml"] = data
            return cls()

    class _FakeMergeOptions:
        pass

    def _fake_run_merge(cfg: Any, out_dir: str, *, options: Any = None) -> None:
        captured["out_dir"] = out_dir
        captured["cfg_type"] = type(cfg).__name__

    fake_module_config = type("M", (), {"MergeConfiguration": _FakeMergeConfiguration})
    fake_module_merge = type(
        "M", (), {"MergeOptions": _FakeMergeOptions, "run_merge": _fake_run_merge}
    )

    monkeypatch.setitem(__import__("sys").modules, "mergekit", type("M", (), {}))
    monkeypatch.setitem(__import__("sys").modules, "mergekit.config", fake_module_config)
    monkeypatch.setitem(__import__("sys").modules, "mergekit.merge", fake_module_merge)
    monkeypatch.setattr(body_mod, "_mergekit_available", lambda: True)

    out = tmp_path / "merged"
    cfg = _dare_ties_config(output=str(out))
    result = merge_models(config=cfg, dry_run=False)

    assert isinstance(result, MergeResult)
    assert result.status == "success"
    assert result.reason is None
    # YAML correctly translated and passed to mergekit's loader.
    assert captured["yaml"]["merge_method"] == "dare_ties"
    assert captured["yaml"]["dtype"] == "bfloat16"
    assert captured["out_dir"] == str(out)
    # Output dir created.
    assert out.exists()


def test_mocked_mergekit_error_returns_error_status(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Any
) -> None:
    """When mergekit raises, the body returns status='error' with the reason."""
    import lab.bodies.merge.body as body_mod

    class _FakeMergeConfiguration:
        @classmethod
        def model_validate(cls, data: dict[str, Any]) -> _FakeMergeConfiguration:
            return cls()

    class _FakeMergeOptions:
        pass

    def _boom(*args: Any, **kwargs: Any) -> None:
        raise RuntimeError("CUDA OOM during merge")

    fake_module_config = type("M", (), {"MergeConfiguration": _FakeMergeConfiguration})
    fake_module_merge = type("M", (), {"MergeOptions": _FakeMergeOptions, "run_merge": _boom})

    monkeypatch.setitem(__import__("sys").modules, "mergekit", type("M", (), {}))
    monkeypatch.setitem(__import__("sys").modules, "mergekit.config", fake_module_config)
    monkeypatch.setitem(__import__("sys").modules, "mergekit.merge", fake_module_merge)
    monkeypatch.setattr(body_mod, "_mergekit_available", lambda: True)

    cfg = _dare_ties_config(output=str(tmp_path / "out"))
    result = merge_models(config=cfg, dry_run=False)
    assert result.status == "error"
    assert result.reason is not None
    assert "CUDA OOM" in result.reason


# ---------------------------------------------------------------------------
# validation
# ---------------------------------------------------------------------------


def test_density_out_of_range_rejected() -> None:
    """Pydantic guards density to [0, 1]."""
    with pytest.raises(ValueError, match="density"):
        MergeConfig(
            method="dare_ties",
            base_model="b",
            models=[ModelEntry(model="a")],
            output_path="/tmp/x",
            density=1.5,
        )


def test_unknown_method_rejected() -> None:
    """Method outside the literal set is rejected by pydantic."""
    with pytest.raises(ValueError, match="method"):
        MergeConfig(
            method="kaleidoscope",  # type: ignore[arg-type]
            base_model="b",
            models=[ModelEntry(model="a")],
            output_path="/tmp/x",
        )
