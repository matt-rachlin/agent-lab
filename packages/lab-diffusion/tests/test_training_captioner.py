"""CPU-only tests for the captioner adapters (LiteLLM mocked; JoyCaption stub)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from lab.diffusion.training import dataset_prep
from lab.diffusion.training.dataset_prep import (
    DEFAULT_CAPTION_MODEL,
    JoyCaptionCaptioner,
    LitellmVLMCaptioner,
)

PIL = pytest.importorskip("PIL")
from PIL import Image  # noqa: E402


def _png(path: Path) -> Path:
    Image.new("RGB", (32, 32), (120, 30, 200)).save(path, format="PNG")
    return path


def test_litellm_captioner_cleans_and_returns_caption(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    img = _png(tmp_path / "x.png")
    captured: dict[str, Any] = {}

    def _fake_completion(**kwargs: Any) -> tuple[dict[str, Any], int]:
        captured.update(kwargs)
        return (
            {"choices": [{"message": {"content": '  "A purple\n  square."  '}}]},
            42,
        )

    # __call__ imports lab_chat_completion lazily from the platform module.
    import lab.platform.litellm_client as lc

    monkeypatch.setattr(lc, "lab_chat_completion", _fake_completion)

    cap = LitellmVLMCaptioner()
    out = cap(img)
    assert out == "A purple square."
    assert captured["model"] == DEFAULT_CAPTION_MODEL
    assert captured["temperature"] == 0.0
    # The image rode in as a base64 data URL in the user message.
    user_msg = captured["messages"][1]
    assert user_msg["content"][1]["type"] == "image_url"
    assert user_msg["content"][1]["image_url"]["url"].startswith("data:image/png;base64,")


def test_litellm_captioner_falls_back_to_reasoning_content(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    img = _png(tmp_path / "x.png")

    def _fake_completion(**kwargs: Any) -> tuple[dict[str, Any], int]:
        return ({"choices": [{"message": {"content": "", "reasoning_content": "fallback cap"}}]}, 1)

    import lab.platform.litellm_client as lc

    monkeypatch.setattr(lc, "lab_chat_completion", _fake_completion)
    assert LitellmVLMCaptioner()(img) == "fallback cap"


def test_default_captioner_used_by_prepare_dataset(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    src = tmp_path / "in"
    src.mkdir()
    _png(src / "a.png")

    def _fake_completion(**kwargs: Any) -> tuple[dict[str, Any], int]:
        return ({"choices": [{"message": {"content": "auto caption"}}]}, 1)

    import lab.platform.litellm_client as lc

    monkeypatch.setattr(lc, "lab_chat_completion", _fake_completion)
    # No captioner passed → prepare_dataset constructs LitellmVLMCaptioner by default.
    manifest = dataset_prep.prepare_dataset(src, tmp_path / "out")
    assert manifest.items[0].caption == "auto caption"


def test_joycaption_stub_raises_install_message(tmp_path: Path) -> None:
    img = _png(tmp_path / "x.png")
    cap = JoyCaptionCaptioner()
    with pytest.raises(NotImplementedError, match=r"diffusion_lora_env_bootstrap\.sh"):
        cap(img)
