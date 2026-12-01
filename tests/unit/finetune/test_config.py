"""Unit tests for lab.finetune.config — the id contract + validation."""

from __future__ import annotations

from pathlib import Path

import pytest

from lab.finetune.config import FinetuneConfig


def _cfg(**over: object) -> FinetuneConfig:
    base: dict[str, object] = {"name": "qwen3-4b-myassistant", "dataset_path": Path("/tmp/d.jsonl")}
    base.update(over)
    return FinetuneConfig(**base)  # type: ignore[arg-type]


def test_id_contract_matches_post_train_convention() -> None:
    cfg = _cfg()
    # litellm_id == ollama tag with ':' -> '-'  (post_train_setup convention)
    assert cfg.ollama_model == "qwen3-4b-myassistant-q4"
    assert cfg.ollama_tag == "qwen3-4b-myassistant-q4:latest"
    assert cfg.litellm_id == "qwen3-4b-myassistant-q4-latest"
    assert cfg.litellm_id == cfg.ollama_tag.replace(":", "-")


def test_served_quant_suffix_follows_first_quant() -> None:
    assert _cfg(quants=("q5_k_m", "q8_0")).ollama_model.endswith("-q5")
    assert _cfg(quants=("q8_0",)).ollama_model.endswith("-q8")


def test_rejects_unknown_quant() -> None:
    with pytest.raises(ValueError, match="unknown quant"):
        _cfg(quants=("q3_weird",))


def test_rejects_oversized_batch() -> None:
    with pytest.raises(ValueError, match="safe ceiling"):
        _cfg(batch_size=8)


def test_rejects_nonpositive_max_steps() -> None:
    with pytest.raises(ValueError, match="max_steps"):
        _cfg(max_steps=0)


def test_name_must_be_tag_safe() -> None:
    with pytest.raises(ValueError, match="alphanumeric"):
        _cfg(name="bad name!")


def test_resolved_output_dir_expands_and_subdirs() -> None:
    cfg = _cfg(output_dir=Path("~/x/out"))
    assert cfg.resolved_output_dir == Path.home() / "x/out/qwen3-4b-myassistant"


def test_from_yaml_roundtrip(tmp_path: Path) -> None:
    p = tmp_path / "c.yaml"
    p.write_text(_cfg(lora_r=8).to_yaml(), encoding="utf-8")
    loaded = FinetuneConfig.from_yaml(p)
    assert loaded.lora_r == 8
    assert loaded.litellm_id == "qwen3-4b-myassistant-q4-latest"
