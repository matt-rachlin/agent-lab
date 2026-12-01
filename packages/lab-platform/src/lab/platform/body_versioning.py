"""Body version tag resolution (ADR-056).

A body's *default* implementation lives at its package top level
(``packages/lab-bodies/src/lab/bodies/<name>/<name>.py``) exactly as before
this ADR — nothing changes for a body nobody is iterating on. A new
iteration lands alongside it in a ``v{N}/`` submodule (the pattern already
used by :mod:`lab.bodies.bdi` for its v1/v2 split), importable without
disturbing the top-level default. :func:`resolve_version_tag` answers "which
version, at which repo commit" for a given body source path, so an EXP
driver can record that in :class:`lab.platform.exp_persistence.ExpRun`'s
free-form ``params`` dict (e.g. ``params={"body_versions": {"coder":
"v2@a3f9c1e"}}``) — no schema change needed there.

The tag is ``<folder>@<repo-head-sha>``:

* **folder** (``default`` or ``v{N}``) is the load-bearing part — it names
  which implementation ran, and is what distinguishes a v1 result from a v2
  result. Derived purely from the path; no git needed.
* **sha** is the repo HEAD short sha, read directly from the ``.git`` plain
  files (``HEAD`` → ref → loose ref or ``packed-refs``) — deliberately NOT
  via the ``git`` binary, because the sandbox images bodies run in do not
  ship git, but they DO bind-mount the repo (``.git`` included) read-only.
  The HEAD sha pins the whole tree, so it is a fully reproducible
  "check out exactly this to re-run" identifier — stronger than a per-path
  last-touch sha for the reaccess use case, and readable everywhere.

Falls back to ``<folder>@unknown`` if the sha can't be read; never raises.
"""

from __future__ import annotations

import os
import re
from pathlib import Path

#: Dispatch-time override for the repo HEAD sha. The ``.git`` directory is
#: often not world-readable (mode 750/640, owned by the repo user), so the
#: sandbox uid cannot read it even though the repo is bind-mounted. The
#: dispatch side (which runs as the repo user and CAN read ``.git``) sets
#: this env var to ``git rev-parse --short HEAD`` so the in-container run
#: records the real sha without needing ``.git`` readable. The folder part of
#: the tag is pure-path and never needs this.
_HEAD_SHA_ENV = "LAB_REPO_HEAD_SHA"

_VERSION_DIR_RE = re.compile(r"^v\d+$")

#: A body with no vN/ fork yet — the entire top-level package is "the"
#: version, tagged default rather than a folder name.
_DEFAULT_VERSION = "default"

#: Fallback when the repo sha can't be read. Matches the fail-soft convention
#: lab.core.manifest._git_state uses (returns a sentinel rather than raising).
_UNKNOWN_SHA = "unknown"

_SHORT_SHA_LEN = 7


def _version_folder(path: Path) -> str:
    """The immediate-parent directory name when it matches ``v{N}`` (a
    version-fork submodule), else "default".

    Only the immediate parent is considered — bodies are one level deep
    (``<name>/v{N}/<module>.py``), so a match further up would belong to a
    different body's package, not this one.
    """
    parent_name = path.parent.name if path.is_file() else path.name
    if _VERSION_DIR_RE.match(parent_name):
        return parent_name
    return _DEFAULT_VERSION


def _find_git_dir(start: Path) -> Path | None:
    """Walk up from ``start`` to find the repo's git directory.

    Handles both the normal case (a ``.git`` directory) and the worktree
    case (a ``.git`` *file* containing ``gitdir: <path>``). Returns the
    resolved git dir, or None if no repo is found before the filesystem root.
    """
    cur = start if start.is_dir() else start.parent
    for d in (cur, *cur.parents):
        dot_git = d / ".git"
        if dot_git.is_dir():
            return dot_git
        if dot_git.is_file():
            try:
                content = dot_git.read_text(encoding="utf-8").strip()
            except OSError:
                return None
            if content.startswith("gitdir:"):
                target = content[len("gitdir:") :].strip()
                gd = (d / target) if not Path(target).is_absolute() else Path(target)
                return gd.resolve() if gd.exists() else None
            return None
    return None


def _resolve_ref(git_dir: Path, ref: str) -> str | None:
    """Resolve a ref name (e.g. ``refs/heads/main``) to a full sha via a
    loose ref file, else ``packed-refs``. Returns None if unresolvable."""
    loose = git_dir / ref
    try:
        if loose.is_file():
            return loose.read_text(encoding="utf-8").strip() or None
    except OSError:
        return None
    packed = git_dir / "packed-refs"
    try:
        if packed.is_file():
            for line in packed.read_text(encoding="utf-8").splitlines():
                line = line.strip()
                if not line or line.startswith(("#", "^")):
                    continue
                sha, _, name = line.partition(" ")
                if name == ref:
                    return sha or None
    except OSError:
        return None
    return None


def _repo_head_sha(path: Path) -> str:
    """Short sha of the repo HEAD containing ``path``.

    Prefers the ``LAB_REPO_HEAD_SHA`` dispatch-time override (set by the host,
    which can read ``.git`` even when the sandbox uid can't); otherwise reads
    the sha from ``.git`` plain files — no ``git`` binary required (it is
    absent in the sandbox images bodies run in). Never raises.
    """
    override = os.environ.get(_HEAD_SHA_ENV)
    if override and override.strip():
        return override.strip()[:_SHORT_SHA_LEN]
    git_dir = _find_git_dir(path.resolve())
    if git_dir is None:
        return _UNKNOWN_SHA
    head = git_dir / "HEAD"
    try:
        content = head.read_text(encoding="utf-8").strip()
    except OSError:
        return _UNKNOWN_SHA
    if content.startswith("ref:"):
        ref = content[len("ref:") :].strip()
        full = _resolve_ref(git_dir, ref)
    else:
        full = content or None  # detached HEAD: raw sha
    if not full:
        return _UNKNOWN_SHA
    return full[:_SHORT_SHA_LEN]


def resolve_version_tag(module_path: str | Path) -> str:
    """Resolve a ``<folder>@<repo-head-sha>`` version tag for a body's source
    path.

    ``module_path`` is typically a body module's ``__file__`` (or its package
    directory). Returns e.g. ``"v2@a3f9c1e"`` for a body forked into a ``v2/``
    submodule, or ``"default@a3f9c1e"`` for a body still at its top-level
    implementation. The sha is the repo HEAD (read from ``.git`` directly, no
    git binary). Falls back to ``"<folder>@unknown"`` if unreadable; never
    raises.
    """
    path = Path(module_path).resolve()
    return f"{_version_folder(path)}@{_repo_head_sha(path)}"


__all__ = ["resolve_version_tag"]
