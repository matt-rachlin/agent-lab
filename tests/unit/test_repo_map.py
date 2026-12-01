"""Unit tests for `lab.platform.repo_map`."""

from __future__ import annotations

import dataclasses
from pathlib import Path

import pytest

from lab.platform.repo_map import (
    FileEntry,
    RepoMap,
    Symbol,
    build_repo_map,
    search_symbols,
    signature_headers,
)


def test_build_repo_map_indexes_python_symbols(tmp_path: Path) -> None:
    (tmp_path / "pkg").mkdir()
    (tmp_path / "pkg" / "a.py").write_text(
        "def alpha():\n    return 1\n\nclass Beta:\n    pass\n", encoding="utf-8"
    )
    (tmp_path / "pkg" / "b.py").write_text("def alpha():\n    return 2\n", encoding="utf-8")
    (tmp_path / "README.md").write_text("# project\n", encoding="utf-8")

    m = build_repo_map(tmp_path)
    assert isinstance(m, RepoMap)
    files = {f.path for f in m.files}
    assert "pkg/a.py" in files
    assert "pkg/b.py" in files
    assert "README.md" in files
    # alpha appears twice (once per file); Beta once.
    assert len(m.symbols["alpha"]) == 2
    assert m.symbols["Beta"][0].kind == "class"


def test_file_entry_repr_short() -> None:
    fe = FileEntry(path="x/y.py", lines=42, lang="python", mtime=0.0)
    assert "FileEntry" in repr(fe)
    assert "42" in repr(fe)
    assert "python" in repr(fe)


def test_build_repo_map_skips_cache_dirs(tmp_path: Path) -> None:
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "ok.py").write_text("def keep(): pass\n", encoding="utf-8")
    (tmp_path / "__pycache__").mkdir()
    (tmp_path / "__pycache__" / "noisy.py").write_text("def skip_me(): pass\n", encoding="utf-8")
    (tmp_path / ".venv").mkdir()
    (tmp_path / ".venv" / "evil.py").write_text("def evil(): pass\n", encoding="utf-8")

    m = build_repo_map(tmp_path)
    names = {s.name for syms in m.symbols.values() for s in syms}
    assert "keep" in names
    assert "skip_me" not in names
    assert "evil" not in names


def test_build_repo_map_include_globs_restricts(tmp_path: Path) -> None:
    (tmp_path / "a.py").write_text("def py_only(): pass\n", encoding="utf-8")
    (tmp_path / "a.md").write_text("text\n", encoding="utf-8")
    m = build_repo_map(tmp_path, include_globs=["*.py"])
    suffixes = {Path(f.path).suffix for f in m.files}
    assert suffixes == {".py"}


def test_build_repo_map_exclude_globs(tmp_path: Path) -> None:
    (tmp_path / "keep.py").write_text("def k(): pass\n", encoding="utf-8")
    (tmp_path / "drop.py").write_text("def d(): pass\n", encoding="utf-8")
    m = build_repo_map(tmp_path, exclude_globs=["drop.py"])
    files = {f.path for f in m.files}
    assert "keep.py" in files
    assert "drop.py" not in files


def test_build_repo_map_max_files_caps(tmp_path: Path) -> None:
    for i in range(20):
        (tmp_path / f"f{i}.py").write_text(f"def s{i}(): pass\n", encoding="utf-8")
    m = build_repo_map(tmp_path, max_files=5)
    assert len(m.files) == 5


def test_build_repo_map_rejects_nondir(tmp_path: Path) -> None:
    bogus = tmp_path / "no-such-dir"
    with pytest.raises(ValueError, match="is not a directory"):
        build_repo_map(bogus)


def test_build_repo_map_tolerates_broken_python(tmp_path: Path) -> None:
    (tmp_path / "good.py").write_text("def g(): pass\n", encoding="utf-8")
    (tmp_path / "broken.py").write_text("def : oops(\n", encoding="utf-8")
    m = build_repo_map(tmp_path)
    # `good` is indexed; the broken file is recorded as a FileEntry but yields
    # no symbols.
    assert "g" in m.symbols
    files = {f.path for f in m.files}
    assert "broken.py" in files


def test_search_symbols_ranks_exact_first(tmp_path: Path) -> None:
    (tmp_path / "x.py").write_text(
        "def verify(): pass\ndef verify_thing(): pass\ndef Verify(): pass\n",
        encoding="utf-8",
    )
    m = build_repo_map(tmp_path)
    hits = search_symbols(m, "verify")
    assert hits[0].name == "verify"
    # Case-insensitive variant comes in before substring matches.
    names_in_order = [h.name for h in hits]
    assert names_in_order.index("verify") < names_in_order.index("Verify")
    assert "verify_thing" in names_in_order


def test_search_symbols_empty_query_returns_empty(tmp_path: Path) -> None:
    (tmp_path / "x.py").write_text("def foo(): pass\n", encoding="utf-8")
    m = build_repo_map(tmp_path)
    assert search_symbols(m, "") == []


def test_search_symbols_fuzzy_fallback(tmp_path: Path) -> None:
    (tmp_path / "x.py").write_text("def verify(): pass\n", encoding="utf-8")
    m = build_repo_map(tmp_path)
    hits = search_symbols(m, "verfy")  # typo
    assert any(h.name == "verify" for h in hits)


def test_search_symbols_limit_respected(tmp_path: Path) -> None:
    src = "\n".join(f"def thing_{i}(): pass" for i in range(50)) + "\n"
    (tmp_path / "x.py").write_text(src, encoding="utf-8")
    m = build_repo_map(tmp_path)
    assert len(search_symbols(m, "thing", limit=5)) == 5


def test_build_repo_map_on_lab_bodies_finds_known_symbols() -> None:
    """End-to-end: known symbols in lab-bodies are discoverable. Guards
    against e.g. an over-eager skip filter that would silently drop the
    whole package."""
    bodies_root = Path(__file__).resolve().parents[2] / "packages" / "lab-bodies"
    if not bodies_root.is_dir():
        pytest.skip(f"lab-bodies not at expected path {bodies_root}")
    m = build_repo_map(bodies_root, include_globs=["*.py"])
    # synthesize() lives in packages/lab-bodies/src/lab/bodies/synthesizer/synthesizer.py
    synth_hits = search_symbols(m, "synthesize")
    assert any(s.name == "synthesize" and "synthesizer" in s.file for s in synth_hits)
    # verify() lives in packages/lab-bodies/src/lab/bodies/verifier/verifier.py
    verify_hits = search_symbols(m, "verify")
    assert any(s.name == "verify" and "verifier" in s.file for s in verify_hits)


def test_symbol_dataclass_frozen() -> None:
    s = Symbol(name="x", kind="function", file="a.py", line=1)
    with pytest.raises(dataclasses.FrozenInstanceError):
        s.name = "y"  # type: ignore[misc]


# ---------------------------------------------------------------------------
# PageRank + signature-header tests (Phase 0 #8)
# ---------------------------------------------------------------------------


def _write_3file_repo(tmp_path: Path) -> None:
    """Three-file synthetic repo where ``central.py`` is referenced by both
    ``caller_a.py`` and ``caller_b.py`` but references nothing of its own.

    Expected PageRank: ``central`` > both callers.
    """
    (tmp_path / "central.py").write_text(
        "def hub_func():\n    return 1\n\nclass HubClass:\n    pass\n",
        encoding="utf-8",
    )
    (tmp_path / "caller_a.py").write_text(
        "from central import hub_func, HubClass\n\n"
        "def a_uses_hub():\n    hub_func()\n    HubClass()\n",
        encoding="utf-8",
    )
    (tmp_path / "caller_b.py").write_text(
        "import central\n\ndef b_uses_hub():\n    central.hub_func()\n",
        encoding="utf-8",
    )


def test_pagerank_off_by_default_weights_are_one(tmp_path: Path) -> None:
    _write_3file_repo(tmp_path)
    m = build_repo_map(tmp_path)
    assert all(f.weight == 1.0 for f in m.files)


def test_pagerank_builds_graph_and_central_file_wins(tmp_path: Path) -> None:
    _write_3file_repo(tmp_path)
    m = build_repo_map(tmp_path, use_pagerank=True)
    by_path = {f.path: f.weight for f in m.files}
    # central is referenced by both callers → highest weight (normalised to 1.0).
    assert by_path["central.py"] == pytest.approx(1.0)
    # Callers reference but are not referenced → strictly lower weight.
    assert by_path["caller_a.py"] < by_path["central.py"]
    assert by_path["caller_b.py"] < by_path["central.py"]


def test_pagerank_search_reorders_by_centrality(tmp_path: Path) -> None:
    """When two files define a same-named symbol, the one in the more
    central file should come first under PageRank ordering."""
    (tmp_path / "popular.py").write_text("def shared(): pass\n", encoding="utf-8")
    (tmp_path / "lonely.py").write_text("def shared(): pass\n", encoding="utf-8")
    # Three files that all reference `shared` — but they import it via
    # `from popular import shared`, so the references resolve to popular.py
    # (and via name to both, but popular is the one that gets the inbound
    # graph edges from these importers).
    for i in range(3):
        (tmp_path / f"user_{i}.py").write_text(
            f"from popular import shared\n\ndef u{i}():\n    shared()\n",
            encoding="utf-8",
        )
    m = build_repo_map(tmp_path, use_pagerank=True)
    hits = search_symbols(m, "shared", use_pagerank=True)
    # Two `shared` symbols; popular.py's version should come first.
    assert [h.file for h in hits[:2]] == ["popular.py", "lonely.py"]


def test_pagerank_search_default_ordering_unchanged(tmp_path: Path) -> None:
    """Backward compat: ``search_symbols`` without ``use_pagerank`` keeps
    insertion-order ranking even when the map was built with PageRank on."""
    _write_3file_repo(tmp_path)
    plain = build_repo_map(tmp_path)
    pr = build_repo_map(tmp_path, use_pagerank=True)
    assert [s.name for s in search_symbols(plain, "hub")] == [
        s.name for s in search_symbols(pr, "hub")
    ]


def test_signature_headers_contain_classes_and_defs(tmp_path: Path) -> None:
    (tmp_path / "m.py").write_text(
        "from __future__ import annotations\n"
        "\n"
        "def alpha(x: int, y: str = 'hi') -> bool:\n"
        "    do_something()\n"
        "    return True\n"
        "\n"
        "class Beta(Base):\n"
        "    def method(self, n: int) -> None:\n"
        "        do_other()\n",
        encoding="utf-8",
    )
    m = build_repo_map(tmp_path)
    headers = signature_headers(m)
    assert "m.py" in headers
    lines = headers["m.py"]
    flat = "\n".join(lines)
    # Signatures present (with type hints).
    assert "def alpha(x: int, y: str = 'hi') -> bool:" in flat
    assert "class Beta(Base):" in flat
    assert "def method(self, n: int) -> None:" in flat
    # Bodies absent.
    assert "do_something" not in flat
    assert "do_other" not in flat
    assert "return True" not in flat


def test_signature_headers_respect_max_lines(tmp_path: Path) -> None:
    body = "\n".join(f"def fn_{i}():\n    pass\n" for i in range(50))
    (tmp_path / "many.py").write_text(body, encoding="utf-8")
    m = build_repo_map(tmp_path)
    headers = signature_headers(m, max_lines=5)
    assert len(headers["many.py"]) <= 5


def test_signature_headers_preserve_decorators(tmp_path: Path) -> None:
    (tmp_path / "deco.py").write_text(
        "from dataclasses import dataclass\n\n@dataclass(frozen=True)\nclass Thing:\n    x: int\n",
        encoding="utf-8",
    )
    m = build_repo_map(tmp_path)
    headers = signature_headers(m)
    flat = "\n".join(headers["deco.py"])
    assert "@dataclass(frozen=True)" in flat
    assert "class Thing:" in flat


def test_signature_headers_filter_by_file(tmp_path: Path) -> None:
    (tmp_path / "a.py").write_text("def a(): pass\n", encoding="utf-8")
    (tmp_path / "b.py").write_text("def b(): pass\n", encoding="utf-8")
    m = build_repo_map(tmp_path)
    headers = signature_headers(m, files=["a.py"])
    assert set(headers) == {"a.py"}


def test_build_repo_map_backward_compat_signature(tmp_path: Path) -> None:
    """Old call site without keyword args still works (no positional regress)."""
    (tmp_path / "x.py").write_text("def hi(): pass\n", encoding="utf-8")
    m = build_repo_map(tmp_path)
    assert "hi" in m.symbols
    # weight defaults to 1.0 on every entry.
    assert all(isinstance(f.weight, float) and f.weight == 1.0 for f in m.files)


def test_pagerank_isolated_files_dont_crash(tmp_path: Path) -> None:
    """A repo with no cross-file references should still produce a valid map."""
    (tmp_path / "isolated.py").write_text("def lone(): pass\n", encoding="utf-8")
    m = build_repo_map(tmp_path, use_pagerank=True)
    # max_r is 1/n with all-equal scores → weight == 1.0.
    assert m.files[0].weight == pytest.approx(1.0)
