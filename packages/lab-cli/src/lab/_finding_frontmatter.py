"""Finding-draft frontmatter check + fence-strip.

Replicates the EXP-025 driver's H4 gate (``_strip_code_fences`` +
``_h4_frontmatter`` in ``scripts/exp025_finding_drafter_deployable.py``)
so ``lab finding draft`` can report frontmatter validity without importing
from the non-package ``scripts/`` tree. Kept byte-for-byte compatible with
the driver: the same fence-strip precedes the same byte-0 ``---`` check,
so the CLI verdict matches what the EXP-025 sweep recorded.

NOT a substitute for ``m docs lint`` — this catches the gross failures
(no frontmatter, missing required key, wrong kind); ``m docs lint`` is the
authoritative gate over a merged doc.
"""

from __future__ import annotations

import re
from typing import Any

#: Frontmatter block: opening ``---`` at byte 0, YAML body, closing ``---``.
_FRONT_RE = re.compile(r"^---\s*\n(.*?)\n---\s*\n", re.DOTALL)
_REQUIRED_FRONT = ("doc_id", "title", "kind", "status")

#: A leading ```` ```markdown ```` / ```` ``` ```` fence + its trailing close.
#: The EXP-025 F-021 H4 failure was VALID frontmatter wrapped in a fence — the
#: byte-0 ``---`` validator rejected it. Strip the wrapper before the check.
_OPEN_FENCE_RE = re.compile(r"^\s*```[^\n]*\n", re.DOTALL)
_CLOSE_FENCE_RE = re.compile(r"\n```\s*$", re.DOTALL)


def strip_code_fences(draft_md: str) -> str:
    """Strip a single leading/trailing markdown code fence wrapping the draft.

    Only strips when the draft STARTS with a fence (so an inner fenced code
    block inside a legitimately-frontmatter-first draft is left untouched).
    """
    s = (draft_md or "").strip()
    if not s.startswith("```"):
        return s
    s = _OPEN_FENCE_RE.sub("", s, count=1)
    s = _CLOSE_FENCE_RE.sub("", s, count=1)
    return s.strip()


def check_frontmatter(draft_md: str) -> dict[str, Any]:
    """Lightweight structural check of the draft's YAML frontmatter.

    Returns ``{ok, missing, kind_finding}`` (or ``{ok: False, reason,
    missing}`` when there is no frontmatter block at all). Does NOT strip
    fences — call :func:`strip_code_fences` first, mirroring the EXP-025
    driver's order.
    """
    m = _FRONT_RE.search(draft_md or "")
    if not m:
        return {"ok": False, "reason": "no frontmatter block", "missing": list(_REQUIRED_FRONT)}
    block = m.group(1)
    present = {k: bool(re.search(rf"^{k}\s*:", block, re.MULTILINE)) for k in _REQUIRED_FRONT}
    missing = [k for k, v in present.items() if not v]
    kind_ok = bool(re.search(r"^kind\s*:\s*finding\b", block, re.MULTILINE))
    ok = not missing and kind_ok
    return {"ok": ok, "missing": missing, "kind_finding": kind_ok}


__all__ = ["check_frontmatter", "strip_code_fences"]
