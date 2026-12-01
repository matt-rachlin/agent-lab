"""Unit tests for the EXP-025 finding-drafter driver helpers.

Covers the two re-dispatch fixes with pure-Python surface (no network,
no DB, no LLM):

  * fix (d) — `_strip_code_fences` removes a ```markdown wrapper so the
    byte-0 `---` H4 validator accepts otherwise-valid frontmatter.
  * fix (e) — `_parse_judge_json` recovers the judge verdict from the
    glm-5.2-cloud reasoning-model budget confound (truncated visible JSON,
    ```json fences, reasoning_content fallback).
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

# Load the driver as a module (it lives outside the package tree).
_SCRIPT_PATH = (
    Path(__file__).resolve().parents[2]
    / "scripts"
    / "_archive"
    / "exp025_finding_drafter_deployable.py"
)
_spec = importlib.util.spec_from_file_location("exp025_driver", _SCRIPT_PATH)
assert _spec is not None
assert _spec.loader is not None
exp025_driver = importlib.util.module_from_spec(_spec)
sys.modules["exp025_driver"] = exp025_driver
_spec.loader.exec_module(exp025_driver)

_strip_code_fences = exp025_driver._strip_code_fences
_parse_judge_json = exp025_driver._parse_judge_json
_h4_frontmatter = exp025_driver._h4_frontmatter


# ---------------------------------------------------------------------------
# fix (d): fence-strip
# ---------------------------------------------------------------------------

_FRONTMATTER = (
    "---\ndoc_id: f-021-x\ntitle: 'F-021: t'\nkind: finding\nstatus: active\n---\n\n# F-021\nbody\n"
)


def test_strip_fence_unwraps_markdown_fence() -> None:
    wrapped = "```markdown\n" + _FRONTMATTER + "```"
    out = _strip_code_fences(wrapped)
    assert out.startswith("---")
    # And the H4 validator now accepts it (the F-021 failure mode).
    assert _h4_frontmatter(out)["ok"] is True


def test_strip_fence_bare_triple_backtick() -> None:
    wrapped = "```\n" + _FRONTMATTER + "```\n"
    out = _strip_code_fences(wrapped)
    assert out.startswith("---")


def test_strip_fence_noop_when_frontmatter_first() -> None:
    """A draft that already starts with frontmatter is untouched (an inner
    fenced code block must not be stripped)."""
    doc = _FRONTMATTER + "\n```python\nprint(1)\n```\n"
    out = _strip_code_fences(doc)
    assert out == doc.strip()
    assert out.startswith("---")


def test_strip_fence_leading_whitespace() -> None:
    wrapped = "\n\n```markdown\n" + _FRONTMATTER + "```"
    out = _strip_code_fences(wrapped)
    assert out.startswith("---")


# ---------------------------------------------------------------------------
# fix (e): robust judge-verdict parsing
# ---------------------------------------------------------------------------


def test_parse_judge_plain_json() -> None:
    obj = _parse_judge_json({"content": '{"grounded": 20, "total": 24}'})
    assert obj == {"grounded": 20, "total": 24}


def test_parse_judge_strips_json_fence() -> None:
    obj = _parse_judge_json({"content": '```json\n{"grounded": 5, "total": 5}\n```'})
    assert obj == {"grounded": 5, "total": 5}


def test_parse_judge_falls_back_to_reasoning_content() -> None:
    """Visible content truncated before the closing brace; verdict recovered
    from reasoning_content (the glm-5.2-cloud budget confound)."""
    msg = {
        "content": '{"grounded": 12,',  # truncated, no closing brace
        "reasoning_content": 'answer: {"grounded": 12, "total": 12}',
    }
    obj = _parse_judge_json(msg)
    assert obj == {"grounded": 12, "total": 12}


def test_parse_judge_returns_none_on_garbage() -> None:
    assert _parse_judge_json({"content": "no json here at all"}) is None
    assert _parse_judge_json({"content": "{not: valid, json}"}) is None
