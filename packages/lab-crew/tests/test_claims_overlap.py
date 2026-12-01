"""Pure overlap-detection logic (no Postgres)."""

from __future__ import annotations

import pytest
from lab.crew.claims import resources_overlap


@pytest.mark.parametrize(
    ("a", "b"),
    [
        ("/data/lab/code/foo.py", "/data/lab/code/foo.py"),  # identical
        ("/data/lab/code", "/data/lab/code/foo.py"),  # dir ancestor of file
        ("/data/lab/code/pkg/", "/data/lab/code/pkg/mod.py"),  # trailing slash dir
        ("/data/lab/code/*.py", "/data/lab/code/foo.py"),  # glob matches
        ("/data/lab/code/foo.py", "/data/lab/code/*.py"),  # glob matches (other side)
        ("EXP-069", "EXP-069"),  # logical id equal
        ("/data/lab/code/./foo.py", "/data/lab/code/foo.py"),  # normalization
    ],
)
def test_overlaps(a: str, b: str) -> None:
    assert resources_overlap(a, b)


@pytest.mark.parametrize(
    ("a", "b"),
    [
        ("/data/lab/code/foo.py", "/data/lab/code/bar.py"),  # siblings
        ("/data/lab/code", "/data/lab/other"),  # disjoint dirs
        ("/data/lab/code/*.py", "/data/lab/code/foo.txt"),  # glob miss
        ("EXP-069", "EXP-070"),  # different ids
        ("/data/lab/codex", "/data/lab/code"),  # prefix-but-not-dir
    ],
)
def test_disjoint(a: str, b: str) -> None:
    assert not resources_overlap(a, b)
