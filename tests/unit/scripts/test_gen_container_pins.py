"""Unit tests for scripts/gen_container_pins.py.

The generator is the single source of truth binding the Containerfile pip pins
to uv.lock (2026-07-10 review, Deps finding 1). These tests lock in the lock
parser, the block renderer, and the marker-replace round-trip, plus a live
drift assertion that the committed Containerfiles are in sync with uv.lock (the
same check CI runs via `--check`).
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

_REPO_ROOT = Path(__file__).resolve().parents[3]
_SCRIPTS_DIR = _REPO_ROOT / "scripts"
if str(_SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS_DIR))

import gen_container_pins as gcp  # noqa: E402  (path injected above)


def test_parse_lock_extracts_versions() -> None:
    lock = '[[package]]\nname = "httpx"\nversion = "0.28.1"\n'
    lv = gcp.parse_lock(lock)
    assert lv.get("httpx") == "0.28.1"


def test_parse_lock_keeps_highest_version_for_duplicates() -> None:
    # uv.lock ships stub 0.0.1 metadata rows for workspace members; the real
    # resolved wheel must win.
    lock = (
        '[[package]]\nname = "ruamel-yaml"\nversion = "0.0.1"\n'
        '[[package]]\nname = "ruamel-yaml"\nversion = "0.19.1"\n'
    )
    assert gcp.parse_lock(lock).get("ruamel-yaml") == "0.19.1"


def test_get_raises_on_missing() -> None:
    with pytest.raises(KeyError):
        gcp.parse_lock("").get("nonexistent")


def test_render_block_maps_pip_name_to_lock_version() -> None:
    container = gcp.CONTAINERS["agent-sandbox"]
    lock = gcp.parse_lock(
        '[[package]]\nname = "ruamel-yaml"\nversion = "0.19.1"\n'
        + "".join(
            f'[[package]]\nname = "{lock_name}"\nversion = "9.9.9"\n'
            for _pip, lock_name in container.packages
            if lock_name != "ruamel-yaml"
        )
    )
    block = gcp.render_block(container, lock)
    # pip name (ruamel.yaml) on the line, lock name (ruamel-yaml) resolved.
    assert "ruamel.yaml==0.19.1" in block
    # No trailing backslash after the last package line is swallowed by the
    # template's own ` \` + rm -rf tail.
    assert block.rstrip().endswith("&& rm -rf /root/.cache")


def test_replace_block_round_trip() -> None:
    start, end = gcp.marker_pair("lab-experiment")
    text = f"FROM scratch\n{start}\nOLD CONTENT\n{end}\nUSER agent\n"
    out = gcp.replace_block(text, "lab-experiment", "NEW BLOCK")
    assert "OLD CONTENT" not in out
    assert f"{start}\nNEW BLOCK\n{end}" in out
    assert out.startswith("FROM scratch")
    assert out.endswith("USER agent\n")


def test_replace_block_missing_markers_raises() -> None:
    with pytest.raises(ValueError, match="markers"):
        gcp.replace_block("no markers here", "lab-experiment", "X")


def test_committed_containerfiles_match_lock() -> None:
    """The live drift gate: committed pin blocks == uv.lock (CI --check)."""
    lock = gcp.parse_lock((_REPO_ROOT / "uv.lock").read_text(encoding="utf-8"))
    for name, container in gcp.CONTAINERS.items():
        block = gcp.render_block(container, lock)
        current = (_REPO_ROOT / container.containerfile).read_text(encoding="utf-8")
        updated = gcp.replace_block(current, name, block)
        assert updated == current, (
            f"{container.containerfile} pin block drifted from uv.lock — run `just container-pins`"
        )
