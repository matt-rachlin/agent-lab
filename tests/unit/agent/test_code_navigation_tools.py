"""Hermetic tests for the in-process Python code-navigation tools.

The regression tests below pin the defects found on 2026-07-15, when these
tools were `ast` name-matchers rather than resolvers. Measured then, against
`packages/lab-platform/src`:

  - ``find_references("path")`` -> 52 hits, every unrelated local named ``path``
  - ``find_definition("main")`` -> 5 undifferentiated hits
  - ``find_definition("BaseModel", root=".../lab-crew")`` -> 13 hits from
    ``.venv`` (huggingface_hub, mlflow, openai, pandas' test suite) in tens of
    seconds, because ``rglob("*.py")`` descends into virtualenvs
  - a wrong dotted path resolved anyway, because only the leaf was compared
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from lab.agent.tools import TOOL_SERVERS
from lab.agent.tools.find_definition import find_definition
from lab.agent.tools.find_references import find_references


def _fixture_tree(root: Path) -> None:
    (root / "pkg").mkdir()
    (root / "pkg" / "__init__.py").write_text("", encoding="utf-8")
    (root / "pkg" / "service.py").write_text(
        "from helpers import helper\n"
        "\n"
        "\n"
        "class Worker:\n"
        "    def run(self):\n"
        "        return helper()\n",
        encoding="utf-8",
    )
    (root / "helpers.py").write_text(
        "def helper():\n    return 1\n\n\ndef caller():\n    return helper()\n",
        encoding="utf-8",
    )
    (root / "notes.txt").write_text("def ignored():\n    return helper()\n", encoding="utf-8")


def test_find_definition_finds_python_definition(tmp_path: Path) -> None:
    _fixture_tree(tmp_path)

    result = find_definition("helper", root=str(tmp_path))

    assert result["error"] is None
    assert result["truncated"] is False
    definitions = result["definitions"]
    assert [(d["path"], d["line"], d["kind"]) for d in definitions] == [
        ("helpers.py", 1, "function")
    ]
    assert definitions[0]["snippet"] == "def helper():"
    assert definitions[0]["full_name"] == "helpers.helper"


def test_dotted_query_is_resolved_not_stripped(tmp_path: Path) -> None:
    """Regression: the leaf name must not resolve a wrong dotted path.

    The `ast` scanner did ``symbol.rsplit(".", 1)[-1]``, so
    ``pkg.helpers.helper`` matched ``helpers.helper``. That is the bug the
    previous version of this test encoded as correct behaviour.
    """
    _fixture_tree(tmp_path)

    correct = find_definition("helpers.helper", root=str(tmp_path))
    wrong = find_definition("pkg.helpers.helper", root=str(tmp_path))

    assert [d["path"] for d in correct["definitions"]] == ["helpers.py"]
    assert wrong["definitions"] == []
    assert wrong["error"] is None
    assert "did not resolve" in wrong["note"]


def test_local_variable_name_does_not_resolve(tmp_path: Path) -> None:
    """Regression: a per-function local has no project-wide identity.

    The `ast` scanner returned every unrelated local sharing the spelling
    (52 hits for ``path`` across one package).
    """
    (tmp_path / "mod_a.py").write_text(
        "def read_a(path):\n    return path.read_text()\n", encoding="utf-8"
    )
    (tmp_path / "mod_b.py").write_text(
        "def read_b(path):\n    return path.name\n", encoding="utf-8"
    )

    definitions = find_definition("path", root=str(tmp_path))
    references = find_references("path", root=str(tmp_path))

    assert definitions["definitions"] == []
    assert references["references"] == []
    assert references["error"] is None
    assert references["resolved_to"] == []
    assert "local variable" in references["note"]


def test_same_named_symbols_are_disambiguated_by_full_name(tmp_path: Path) -> None:
    """Regression: two modules each defining ``main`` are distinct symbols."""
    (tmp_path / "alpha.py").write_text("def main():\n    return 'a'\n", encoding="utf-8")
    (tmp_path / "beta.py").write_text("def main():\n    return 'b'\n", encoding="utf-8")

    result = find_definition("main", root=str(tmp_path))

    full_names = sorted(d["full_name"] for d in result["definitions"])
    assert full_names == ["alpha.main", "beta.main"]


def test_virtualenv_is_not_searched(tmp_path: Path) -> None:
    """Regression: ``rglob`` descended into ``.venv`` and reported vendored code.

    ``find_definition("BaseModel")`` returned 13 site-packages hits — including
    ``pandas/tests/io/test_sql.py`` — as definition sites of the user's symbol.
    """
    (tmp_path / "app.py").write_text("class Widget:\n    pass\n", encoding="utf-8")
    vendored = tmp_path / ".venv" / "lib" / "python3.12" / "site-packages" / "vendor"
    vendored.mkdir(parents=True)
    (vendored / "__init__.py").write_text("", encoding="utf-8")
    (vendored / "models.py").write_text("class Widget:\n    pass\n", encoding="utf-8")

    result = find_definition("Widget", root=str(tmp_path))

    paths = [d["path"] for d in result["definitions"]]
    assert paths == ["app.py"]
    assert not any(".venv" in p for p in paths)


def test_src_layout_is_resolved_from_the_repo_root(tmp_path: Path) -> None:
    """Regression: a repo root whose code lives in src layouts must still resolve.

    A ``jedi.Project`` pointed at a workspace root finds nothing, because the
    packages live under ``packages/<pkg>/src``. Measured against the real tree:
    ``find_definition("ExpRun", root="/data/lab/code")`` returned 0 definitions
    while the class plainly exists. Wrong-root failure is silent, so this pins it.
    """
    pkg_src = tmp_path / "packages" / "widget" / "src" / "ns" / "widget"
    pkg_src.mkdir(parents=True)
    (pkg_src / "core.py").write_text("class Widget:\n    pass\n", encoding="utf-8")
    plain_src = tmp_path / "src" / "toplevel"
    plain_src.mkdir(parents=True)
    (plain_src / "__init__.py").write_text("", encoding="utf-8")
    (plain_src / "thing.py").write_text("class Gadget:\n    pass\n", encoding="utf-8")

    from_root = find_definition("Widget", root=str(tmp_path))
    src_layout = find_definition("Gadget", root=str(tmp_path))

    assert [d["path"] for d in from_root["definitions"]] == [
        "packages/widget/src/ns/widget/core.py"
    ]
    assert [d["path"] for d in src_layout["definitions"]] == ["src/toplevel/thing.py"]


def test_one_unreadable_file_aborts_the_search_with_an_honest_error(
    tmp_path: Path,
) -> None:
    """Regression: jedi aborts the whole project search on an unreadable file.

    It does not skip it. Found in the real container (lab-experiment:0.5, uid
    10001): a single mode-640 file — labjobs/_daemon.py, committed by another
    session — made ``find_definition("ExpRun")`` fail across all of
    lab-platform/src. Containers read the repo as a foreign uid, so any file
    without o+r takes the whole resolver down with it.

    The behaviour under test is that this surfaces as a non-None ``error``
    naming the path, NOT as a silent empty result. Silence here would look
    exactly like "the symbol does not exist" and would have been invisible in
    an EXP cell.
    """
    (tmp_path / "ok.py").write_text("class Widget:\n    pass\n", encoding="utf-8")
    blocked = tmp_path / "blocked.py"
    blocked.write_text("x = 1\n", encoding="utf-8")
    blocked.chmod(0o000)
    try:
        if os.access(blocked, os.R_OK):  # running as root; the premise cannot hold
            pytest.skip("read permission cannot be revoked for this user")

        result = find_definition("Widget", root=str(tmp_path))

        assert result["error"] is not None
        assert "blocked.py" in result["error"]
        assert result["definitions"] == []
    finally:
        blocked.chmod(0o644)


def test_sibling_venvs_are_excluded() -> None:
    """Regression: searching from a repo root, jedi walks every directory.

    That surfaced ``.venv-diffusion/lib/python3.12/site-packages/redis/commands/
    json/path.py`` as a definition of ``path``. Exclusion is by path segment, so
    sibling envs (``.venv-interp``, ``.venv-diffusion``) are covered too.
    """
    from lab.agent.tools._jedi_nav import is_excluded

    assert is_excluded("/repo/.venv/lib/python3.12/site-packages/redis/x.py")
    assert is_excluded("/repo/.venv-diffusion/lib/python3.12/site-packages/x.py")
    assert is_excluded("/repo/.venv-interp/lib/x.py")
    assert is_excluded("/repo/venv/lib/x.py")
    assert is_excluded("/repo/node_modules/x/y.py")
    assert is_excluded("/repo/pkg/__pycache__/mod.py")
    assert is_excluded(None)
    assert not is_excluded("/repo/packages/lab-platform/src/lab/platform/x.py")
    assert not is_excluded("/repo/scripts/exp042.py")
    # 'venvy' is a real directory name, not an environment.
    assert not is_excluded("/repo/venvy/x.py")


def test_source_roots_puts_target_root_last(tmp_path: Path) -> None:
    """Top-level code (scripts/, tests/) must stay reachable alongside src layouts."""
    from lab.agent.tools._jedi_nav import source_roots

    (tmp_path / "src").mkdir()
    (tmp_path / "packages" / "a" / "src").mkdir(parents=True)

    roots = source_roots(tmp_path)

    assert roots[-1] == tmp_path
    assert tmp_path / "src" in roots
    assert tmp_path / "packages" / "a" / "src" in roots


def test_find_references_resolves_to_the_definition(tmp_path: Path) -> None:
    _fixture_tree(tmp_path)

    result = find_references("helper", root=str(tmp_path))

    assert result["error"] is None
    assert result["resolved_to"] == ["helpers.helper"]
    assert result["references"], "expected the def site plus its call sites"
    assert all(ref["path"].endswith(".py") for ref in result["references"])
    # The call inside helpers.caller() is a genuine use site.
    assert any(ref["path"] == "helpers.py" and ref["line"] == 6 for ref in result["references"])


def test_find_references_are_deduped_by_position(tmp_path: Path) -> None:
    """Regression: one row per occurrence, not per identical line.

    The `ast` scanner emitted ``body_versioning.py:66`` three times with the
    same snippet, because three occurrences shared a line.
    """
    _fixture_tree(tmp_path)

    result = find_references("helper", root=str(tmp_path))

    positions = [(ref["path"], ref["line"], ref["column"]) for ref in result["references"]]
    assert len(positions) == len(set(positions))


def test_find_references_respects_max_results(tmp_path: Path) -> None:
    _fixture_tree(tmp_path)

    result = find_references("helper", root=str(tmp_path), max_results=1)

    assert result["error"] is None
    assert len(result["references"]) == 1
    assert result["truncated"] is True


def test_non_python_file_is_ignored(tmp_path: Path) -> None:
    _fixture_tree(tmp_path)

    definitions = find_definition("ignored", root=str(tmp_path))
    references = find_references("ignored", root=str(tmp_path))

    assert definitions["definitions"] == []
    assert references["references"] == []


def test_bad_request_is_reported_as_error(tmp_path: Path) -> None:
    assert find_definition("", root=str(tmp_path))["error"] is not None
    assert find_definition("x", lang="rust", root=str(tmp_path))["error"] is not None
    assert find_references("x", root=str(tmp_path), max_results=0)["error"] is not None
    assert find_references("x", root=str(tmp_path / "nope"))["error"] is not None


def test_tools_are_registered() -> None:
    assert TOOL_SERVERS["find_definition"] == "lab.agent.tools.find_definition"
    assert TOOL_SERVERS["find_references"] == "lab.agent.tools.find_references"
