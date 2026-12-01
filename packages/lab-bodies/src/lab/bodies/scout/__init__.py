"""lab.bodies.scout — research scout body (ADR-010 / ADR-011)."""

from lab.bodies.scout.scan import run_scan
from lab.bodies.scout.scout import (
    _frontmatter_title,
    add_recommendation,
    context_bundle,
    list_recommendations,
)
from lab.bodies.scout.tools import build_tools, fetch_url

__all__ = [
    "_frontmatter_title",
    "add_recommendation",
    "build_tools",
    "context_bundle",
    "fetch_url",
    "list_recommendations",
    "run_scan",
]
