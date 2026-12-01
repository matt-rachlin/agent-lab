"""RAG source fetchers — git / html_single / manpage transform + skip logic.

The fetcher modules had zero test coverage. Network / subprocess / `man` are
mocked at the boundary; the *transform* logic (path classification, per-extension
rendering, man-url parsing, manpage->markdown, extraction gating) is exercised
for real.

Load-bearing regression pinned here: `git._is_doc_path` once matched a filter
like ``"doc"`` against ``"vendor/mydocument.md"`` via naive substring — the code
comment documents the fix (segment / prefix / glob match only).
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from lab.rag._budget import BudgetTracker, DomainRateLimiter
from lab.rag._plan import PlannedSource
from lab.rag.fetchers import FetcherContext, html_single, manpage
from lab.rag.fetchers import git as git_fetcher
from lab.rag.manifest import Budget

# ---------------------------------------------------------------------------
# git._is_doc_path
# ---------------------------------------------------------------------------


def test_is_doc_path_rejects_non_doc_extension() -> None:
    assert git_fetcher._is_doc_path(Path("src/main.py"), None) is False
    assert git_fetcher._is_doc_path(Path("Makefile"), None) is False


def test_is_doc_path_accepts_doc_extension_default_heuristic() -> None:
    # No filter: any doc-extension file is accepted (default heuristic returns True).
    assert git_fetcher._is_doc_path(Path("random/notes.md"), None) is True
    assert git_fetcher._is_doc_path(Path("guide.rst"), None) is True


def test_is_doc_path_filter_matches_path_segment() -> None:
    assert git_fetcher._is_doc_path(Path("project/doc/intro.md"), ["doc"]) is True


def test_is_doc_path_filter_does_not_substring_match() -> None:
    # THE REGRESSION: filter "doc" must NOT match "vendor/mydocument.md".
    # A naive `"doc" in path` would wrongly return True here.
    assert git_fetcher._is_doc_path(Path("vendor/mydocument.md"), ["doc"]) is False


def test_is_doc_path_filter_prefix_match() -> None:
    assert git_fetcher._is_doc_path(Path("src/docs/api.md"), ["src/docs"]) is True
    # a prefix that is only a partial segment must not match
    assert git_fetcher._is_doc_path(Path("src/docsource/api.md"), ["src/docs"]) is False


def test_is_doc_path_filter_glob_match() -> None:
    assert git_fetcher._is_doc_path(Path("a/b/readme.md"), ["**/*.md"]) is True
    assert git_fetcher._is_doc_path(Path("a/b/readme.rst"), ["**/*.md"]) is False


# ---------------------------------------------------------------------------
# git._render — per-extension rendering
# ---------------------------------------------------------------------------


def test_render_markdown_is_verbatim() -> None:
    body = b"# Title\n\nsome **bold** text"
    assert git_fetcher._render(Path("x.md"), body) == "# Title\n\nsome **bold** text"


def test_render_txt_is_code_fenced() -> None:
    out = git_fetcher._render(Path("notes.txt"), b"plain text")
    assert out == "```\nplain text\n```"


def test_render_rst_is_verbatim_text() -> None:
    out = git_fetcher._render(Path("guide.rst"), b"Title\n=====\nbody")
    assert out == "Title\n=====\nbody"


def test_render_decodes_invalid_utf8_without_raising() -> None:
    # errors="replace" — a lone continuation byte must not crash rendering.
    out = git_fetcher._render(Path("x.md"), b"ok \xff done")
    assert "ok" in out
    assert "done" in out


# ---------------------------------------------------------------------------
# git.fetch — skip when git absent
# ---------------------------------------------------------------------------


def _ctx(tmp_path: Path) -> FetcherContext:
    return FetcherContext(
        kb_dir=tmp_path,
        budget=BudgetTracker(Budget()),
        rate_limiter=DomainRateLimiter(default_seconds=0.0),
    )


def _source(url: str = "https://example.com/x", **kw: Any) -> PlannedSource:
    return PlannedSource(url=url, type=kw.pop("type", "git-repo"), **kw)


def test_git_fetch_skips_when_git_missing(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("lab.rag.fetchers.git.shutil.which", lambda _name: None)
    res = git_fetcher.fetch(_source(), _ctx(tmp_path))
    assert res.skipped is True
    assert res.skipped_reason is not None
    assert "git" in res.skipped_reason


# ---------------------------------------------------------------------------
# manpage._parse_man_url
# ---------------------------------------------------------------------------


def test_parse_man_url_with_section() -> None:
    assert manpage._parse_man_url("man:bash(1)") == ("bash", "1")


def test_parse_man_url_bare_name() -> None:
    assert manpage._parse_man_url("man:bash") == ("bash", None)


def test_parse_man_url_no_prefix_with_section() -> None:
    assert manpage._parse_man_url("printf(3)") == ("printf", "3")


def test_parse_man_url_rejects_garbage() -> None:
    with pytest.raises(ValueError, match="unparseable"):
        manpage._parse_man_url("not a valid url!!")


# ---------------------------------------------------------------------------
# manpage._to_markdown
# ---------------------------------------------------------------------------


def test_to_markdown_emits_title_header() -> None:
    md = manpage._to_markdown("NAME\n     bash - shell", "bash", "1")
    assert md.splitlines()[0] == "# bash(1) — manpage"


def test_to_markdown_uppercase_headings_become_h2() -> None:
    text = "NAME\n     bash\nDESCRIPTION\n     a shell"
    md = manpage._to_markdown(text, "bash", "1")
    assert "## Name" in md
    assert "## Description" in md


def test_to_markdown_no_section_omits_parenthetical() -> None:
    md = manpage._to_markdown("SYNOPSIS\n text", "foo", None)
    assert md.splitlines()[0] == "# foo — manpage"


def test_manpage_fetch_skips_when_man_missing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("lab.rag.fetchers.manpage.shutil.which", lambda _name: None)
    res = manpage.fetch(_source(url="man:bash(1)", type="manpage"), _ctx(tmp_path))
    assert res.skipped is True
    assert res.skipped_reason is not None
    assert "man" in res.skipped_reason


def test_manpage_fetch_skips_on_unparseable_url(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("lab.rag.fetchers.manpage.shutil.which", lambda _name: "/usr/bin/man")
    res = manpage.fetch(_source(url="!!bad!!", type="manpage"), _ctx(tmp_path))
    assert res.skipped is True
    assert "manpage error" in (res.skipped_reason or "")


# ---------------------------------------------------------------------------
# html_single.fetch — httpx mocked at the boundary
# ---------------------------------------------------------------------------


class _FakeResponse:
    def __init__(self, text: str, url: str = "https://example.com/final") -> None:
        self.text = text
        self.url = url

    def raise_for_status(self) -> None:  # no-op: simulate 2xx
        return None


def test_html_fetch_skips_on_http_error(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def _boom(*_a: Any, **_kw: Any) -> Any:
        raise RuntimeError("connection refused")

    monkeypatch.setattr("lab.rag.fetchers.html_single.httpx.get", _boom)
    res = html_single.fetch(_source(type="html-single-page"), _ctx(tmp_path))
    assert res.skipped is True
    assert "http error" in (res.skipped_reason or "")


def test_html_fetch_skips_on_empty_body(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        "lab.rag.fetchers.html_single.httpx.get", lambda *a, **k: _FakeResponse("   \n  ")
    )
    res = html_single.fetch(_source(type="html-single-page"), _ctx(tmp_path))
    assert res.skipped is True
    assert "empty body" in (res.skipped_reason or "")


def test_html_fetch_skips_on_thin_extraction(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Non-empty HTML but extraction yields < 200 chars -> skip (the boundary
    # that guards against nav-only / boilerplate pages).
    monkeypatch.setattr(
        "lab.rag.fetchers.html_single.httpx.get",
        lambda *a, **k: _FakeResponse("<html><body>x</body></html>"),
    )
    monkeypatch.setattr(html_single, "_extract", lambda html, url: ("short", "T"))
    res = html_single.fetch(_source(type="html-single-page"), _ctx(tmp_path))
    assert res.skipped is True
    assert "200" in (res.skipped_reason or "")


def test_html_fetch_success_returns_doc(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    long_md = "# Heading\n\n" + ("real substantive content. " * 20)
    monkeypatch.setattr(
        "lab.rag.fetchers.html_single.httpx.get",
        lambda *a, **k: _FakeResponse("<html><body>lots</body></html>"),
    )
    monkeypatch.setattr(html_single, "_extract", lambda html, url: (long_md, "Real Title"))
    res = html_single.fetch(_source(type="html-single-page"), _ctx(tmp_path))
    assert res.skipped is False
    assert len(res.docs) == 1
    doc = res.docs[0]
    assert doc.body_markdown == long_md
    assert doc.title == "Real Title"
    assert doc.raw_ext == ".html"
    assert doc.url == "https://example.com/final"  # final (post-redirect) url
