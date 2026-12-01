"""Shared compatibility helpers for body implementations.

The bodies deliberately keep their local private aliases for compatibility with
existing imports and monkeypatch-based tests.  This module owns the common
implementation and the variants that need to remain behaviourally distinct.
"""

from __future__ import annotations

import os
import re
from pathlib import Path

_DEFAULT_CODE_ROOT = "/data/lab/code"
_DEFAULT_TAILNET_HOST = "100.64.0.10"


def code_root() -> Path:
    """Resolve the body code root using the historic environment fallback."""
    return Path(os.environ.get("LAB_CODE_ROOT", _DEFAULT_CODE_ROOT))


def tailnet_host() -> str:
    """Resolve the MLflow host used when no explicit tracking URI is set."""
    return os.environ.get("LAB_TAILNET_HOST", _DEFAULT_TAILNET_HOST)


def mlflow_base_urls(tailnet: str | None = None) -> list[str]:
    """Return MLflow REST bases, preferring an explicit URI when configured."""
    explicit = os.environ.get("MLFLOW_TRACKING_URI") or os.environ.get("LAB_MLFLOW_URL")
    if explicit:
        return [explicit.rstrip("/")]
    host = tailnet if tailnet is not None else tailnet_host()
    return [f"http://{host}:5050", "http://127.0.0.1:5050"]


_FRONTMATTER_TITLE_RE = re.compile(r"^title:\s*['\"]?(.+?)['\"]?\s*$", re.MULTILINE)


def frontmatter_title(
    text: str,
    *,
    frontmatter_only: bool = True,
    heading_fallback: bool = True,
    default: str = "(untitled)",
) -> str:
    """Extract a markdown title while preserving the bodies' parsing variants."""
    title_source = text
    if frontmatter_only:
        title_source = text.split("---", 2)[1] if text.startswith("---") else ""
    match = _FRONTMATTER_TITLE_RE.search(title_source)
    if match:
        return match.group(1).strip()
    if heading_fallback:
        for line in text.splitlines():
            if line.startswith("# "):
                return line[2:].strip()
    return default


_THINK_BLOCK_RE_CASE_SENSITIVE = re.compile(r"<think>.*?</think>", re.DOTALL)
_THINK_BLOCK_RE_IGNORE_CASE = re.compile(r"<think>.*?</think>", re.DOTALL | re.IGNORECASE)
_ORPHAN_CLOSE_THINK_RE = re.compile(r"^.*?</think>", re.DOTALL | re.IGNORECASE)


def strip_think_tags(content: str, *, block_ignore_case: bool = True) -> str:
    """Remove complete think blocks and a leading orphan closing tag."""
    block_re = _THINK_BLOCK_RE_IGNORE_CASE if block_ignore_case else _THINK_BLOCK_RE_CASE_SENSITIVE
    cleaned = block_re.sub("", content)
    return _ORPHAN_CLOSE_THINK_RE.sub("", cleaned).strip()
