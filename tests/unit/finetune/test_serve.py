"""Unit tests for lab.finetune.serve — the pure Modelfile / LiteLLM-route builders."""

from __future__ import annotations

from pathlib import Path

import pytest

from lab.finetune.config import FinetuneConfig
from lab.finetune.serve import build_litellm_route, build_modelfile, upsert_litellm_route

_BASE_MODELFILE = (
    "FROM /some/base.gguf\n"
    'TEMPLATE """{{ .Prompt }}"""\n'
    "PARAMETER stop <|im_end|>\n"
    "PARAMETER temperature 0.6\n"
    'SYSTEM "you are helpful"\n'
)


def _cfg(**over: object) -> FinetuneConfig:
    base: dict[str, object] = {"name": "qwen3-4b-myassistant", "dataset_path": Path("/tmp/d.jsonl")}
    base.update(over)
    return FinetuneConfig(**base)  # type: ignore[arg-type]


def test_build_modelfile_swaps_from_keeps_template_and_params() -> None:
    mf = build_modelfile(Path("/out/a-q4_k_m.gguf"), _BASE_MODELFILE)
    assert mf.startswith("FROM /out/a-q4_k_m.gguf\n")
    assert 'TEMPLATE """{{ .Prompt }}"""' in mf
    assert "PARAMETER stop <|im_end|>" in mf
    assert "PARAMETER temperature 0.6" in mf
    # SYSTEM line from the base is NOT carried (only TEMPLATE + PARAMETERs).
    assert "SYSTEM" not in mf


def test_build_modelfile_appends_license() -> None:
    mf = build_modelfile(Path("/out/a.gguf"), _BASE_MODELFILE, "my license")
    assert 'LICENSE """' in mf
    assert "my license" in mf


def test_build_modelfile_rejects_missing_template() -> None:
    with pytest.raises(ValueError, match="no TEMPLATE"):
        build_modelfile(Path("/out/a.gguf"), "FROM x\nPARAMETER stop y\n")


def test_litellm_route_uses_the_id_contract() -> None:
    route = build_litellm_route(_cfg())
    assert "model_name: qwen3-4b-myassistant-q4-latest" in route
    assert "model: ollama_chat/qwen3-4b-myassistant-q4:latest" in route


def test_upsert_route_inserts_before_settings_block() -> None:
    conf = "model_list:\n  - model_name: other\n\nlitellm_settings:\n  drop_params: true\n"
    new, changed = upsert_litellm_route(conf, _cfg())
    assert changed is True
    # inserted immediately before litellm_settings:
    assert new.index("model_name: qwen3-4b-myassistant-q4-latest") < new.index("litellm_settings:")


def test_upsert_route_is_idempotent() -> None:
    conf = "model_list:\n\nlitellm_settings:\n"
    once, changed1 = upsert_litellm_route(conf, _cfg())
    twice, changed2 = upsert_litellm_route(once, _cfg())
    assert changed1 is True
    assert changed2 is False
    assert once == twice


def test_upsert_route_appends_when_no_anchor() -> None:
    conf = "model_list:\n  - model_name: other\n"
    new, changed = upsert_litellm_route(conf, _cfg())
    assert changed is True
    assert "qwen3-4b-myassistant-q4-latest" in new
