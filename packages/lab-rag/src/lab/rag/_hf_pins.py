"""HF revision pin lookup helper. Added by 2026-06-15 audit P3.5.

Reads ``conf/models/hf_revisions.yaml`` (resolved relative to the repo
root). Entries whose ``revision`` is missing or starts with ``TODO`` are
treated as unpinned — the helpers return ``None`` so callers fall back to
HEAD without crashing. A one-time stderr WARN fires on first import if
any TODO entries remain.
"""

from __future__ import annotations

import sys
from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml

# packages/lab-rag/src/lab/rag/_hf_pins.py
#   parents[0] = rag/
#   parents[1] = lab/
#   parents[2] = src/
#   parents[3] = lab-rag/
#   parents[4] = packages/
#   parents[5] = <repo root>
_PINS_PATH = Path(__file__).resolve().parents[5] / "conf" / "models" / "hf_revisions.yaml"


@lru_cache(maxsize=1)
def _load() -> dict[str, Any]:
    if not _PINS_PATH.exists():
        return {"datasets": {}, "models": {}}
    data = yaml.safe_load(_PINS_PATH.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        return {"datasets": {}, "models": {}}
    data.setdefault("datasets", {})
    data.setdefault("models", {})
    return data


def _is_real_revision(rev: str | None) -> bool:
    return bool(rev) and not (rev or "").startswith("TODO")


def dataset_revision(repo_id: str) -> str | None:
    """Return the pinned revision for ``repo_id`` or ``None`` if unpinned."""
    entry = _load().get("datasets", {}).get(repo_id) or {}
    rev = entry.get("revision")
    return rev if _is_real_revision(rev) else None


def model_revision(repo_id: str) -> str | None:
    """Return the pinned revision for ``repo_id`` or ``None`` if unpinned."""
    entry = _load().get("models", {}).get(repo_id) or {}
    rev = entry.get("revision")
    return rev if _is_real_revision(rev) else None


_WARNED: list[bool] = [False]


def _warn_todo_pins_once() -> None:
    if _WARNED[0]:
        return
    _WARNED[0] = True
    data = _load()
    todos: list[str] = []
    for kind in ("datasets", "models"):
        for name, entry in (data.get(kind) or {}).items():
            rev = (entry or {}).get("revision") if isinstance(entry, dict) else None
            if (rev or "").startswith("TODO"):
                todos.append(f"{kind}/{name}")
    if todos:
        head = ", ".join(todos[:3])
        suffix = "..." if len(todos) > 3 else ""
        print(
            f"warn: {len(todos)} HF revision pins still TODO (P3.5); using HEAD: {head}{suffix}",
            file=sys.stderr,
        )


_warn_todo_pins_once()
