"""Registry load + validation (R1, R3)."""

from __future__ import annotations

from datetime import date
from pathlib import Path
from typing import Any

import pytest
import yaml

from lab.council.registry import RegistryError, load_registry

MINIMAL_CARD: dict[str, Any] = {
    "id": "m1",
    "litellm_route": "m1-cloud",
    "provider": "ollama-cloud",
    "routing_tags": ["general"],
    "strengths": [
        {
            "claim": "c",
            "benchmark": "b",
            "score": "s",
            "source_url": "https://example.com",
            "as_of": date(2026, 1, 1),
        }
    ],
}


def _write(tmp_path: Path, cards: list[dict[str, Any]], **top: object) -> Path:
    doc: dict[str, object] = {
        "version": 1,
        "routing_vocab": ["general", "orchestration"],
        "panel_synthesizer": cards[0]["id"] if cards else "m1",
        "cards": cards,
    }
    doc.update(top)
    p = tmp_path / "registry.yaml"
    p.write_text(yaml.safe_dump(doc))
    return p


def test_seed_registry_loads(registry_path: Path) -> None:
    reg = load_registry(registry_path)
    ids = {c.id for c in reg.cards}
    # v1 admission set (R5): kimi / glm / deepseek active, Claude baseline,
    # plus the two retired qwen cards (kept for ledger joins).
    assert {
        "kimi-k2.6",
        "glm-5.2",
        "deepseek-v4-pro",
        "claude-baseline",
        "qwen3-coder-480b",
        "qwen3-coder-30b-local",
    } <= ids
    # active routable set is exactly the three advantage cards (R5a)
    assert {c.id for c in reg.routable()} == {"kimi-k2.6", "glm-5.2", "deepseek-v4-pro"}
    # the qwen cards are retired -> not routable
    for retired in ("qwen3-coder-480b", "qwen3-coder-30b-local"):
        card = reg.by_id(retired)
        assert card is not None
        assert card.status == "retired"
        assert card.is_routable is False
    baseline = reg.by_id("claude-baseline")
    assert baseline is not None
    assert baseline.baseline is True
    assert baseline.is_routable is False
    # every strength is fully evidenced
    for card in reg.cards:
        assert card.strengths
        for s in card.strengths:
            assert s.claim
            assert s.benchmark
            assert s.score
            assert s.source_url
            assert s.as_of


def test_evidenceless_card_rejected(tmp_path: Path) -> None:
    card = dict(MINIMAL_CARD)
    card["strengths"] = []
    p = _write(tmp_path, [card])
    with pytest.raises(RegistryError):
        load_registry(p)


def test_strength_missing_field_rejected(tmp_path: Path) -> None:
    card = dict(MINIMAL_CARD)
    card["strengths"] = [{"claim": "c", "benchmark": "b", "score": "s"}]  # no url/as_of
    p = _write(tmp_path, [card])
    with pytest.raises(RegistryError):
        load_registry(p)


def test_unknown_routing_tag_rejected(tmp_path: Path) -> None:
    card = dict(MINIMAL_CARD)
    card["routing_tags"] = ["general", "not-a-real-tag"]
    p = _write(tmp_path, [card])
    with pytest.raises(RegistryError):
        load_registry(p)


def test_nonbaseline_without_route_rejected(tmp_path: Path) -> None:
    card = dict(MINIMAL_CARD)
    card["litellm_route"] = None
    p = _write(tmp_path, [card])
    with pytest.raises(RegistryError):
        load_registry(p)


def test_missing_file_is_error(tmp_path: Path) -> None:
    with pytest.raises(RegistryError):
        load_registry(tmp_path / "nope.yaml")
