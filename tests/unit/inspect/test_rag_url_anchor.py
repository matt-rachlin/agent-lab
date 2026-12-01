"""Unit tests for `_url_anchor` — the attribution scorer's URL matcher.

`attribution()` awards full credit (1.0) when the agent's final message cites
a retrieved source, and it does so via `_url_anchor`, which reduces a full URL
to a `host/first-two-path-segments` anchor so a loose reference ("see
gnu.org/software/bash") still counts. The end-to-end scorer is tested in
``tests/unit/test_scorer_attribution.py``; this file pins the anchor reduction
itself, including the shapes that must return None so a non-URL never produces
a spurious match.
"""

from __future__ import annotations

from lab.inspect_bridge.scorers.rag import _url_anchor


def test_anchor_takes_host_and_first_two_path_segments() -> None:
    """A deep URL reduces to host + first two path segments, www stripped."""
    anchor = _url_anchor("https://www.gnu.org/software/bash/manual/bash.html")
    assert anchor == "gnu.org/software/bash"


def test_anchor_host_only_when_no_path() -> None:
    """A bare host URL reduces to just the host."""
    assert _url_anchor("https://example.com") == "example.com"


def test_anchor_host_only_when_path_is_root_slash() -> None:
    """A trailing-slash-only path contributes nothing beyond the host."""
    assert _url_anchor("http://example.com/") == "example.com"


def test_anchor_lowercases_host() -> None:
    """Anchors are lowercased so matching against the response is case-robust."""
    assert _url_anchor("https://Docs.Python.ORG/3/library") == "docs.python.org/3/library"


def test_anchor_single_path_segment() -> None:
    """One path segment yields host/segment (not host// or a stray join)."""
    assert _url_anchor("https://gnu.org/software") == "gnu.org/software"


def test_anchor_non_url_returns_none() -> None:
    """A string that isn't an http(s) URL yields None, never a false anchor."""
    assert _url_anchor("just some prose about bash") is None
    assert _url_anchor("ftp://example.com/x") is None
