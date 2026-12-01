"""Reject source files an agent container cannot read.

ADR-039 makes containerization an invariant: every agent runs as uid 10001 in
``lab-experiment``, reading the repo through a read-only bind mount. A file
without the world-read bit is invisible to that uid, so a mode-640 file under
``packages/*/src`` is not a style nit — it is a runtime failure for every
containerized EXP that imports it.

This recurs because it is nobody's intent. Editor and agent writes land at 0640
under the default umask, git tracks only the executable bit, and every gate we
run (ruff, mypy, pyright, pytest) executes as uid 1000, which can read the file
fine. The breakage surfaces only inside a container, as a ``PermissionError`` on
an unrelated-looking import.

Found 2026-07-15: five container-visible files were mode 640 — four from other
sessions' commits that same day. One of them (``labjobs/_daemon.py``) was enough
to abort jedi's entire project search inside the container, so
``find_definition("ExpRun")`` failed across all of ``lab-platform/src`` while
every host-side test stayed green.

Modes:
    --check (default): exit 1 listing offenders.
    --fix: chmod the offenders to be world-readable and exit 0.
"""

from __future__ import annotations

import argparse
import stat
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent

#: Paths a container actually mounts and puts on PYTHONPATH. ``apps/`` is
#: deliberately absent — TUIs run on the host as uid 1000 and are never bind-
#: mounted into an agent container, so their mode is not load-bearing.
_GUARDED_PREFIXES: tuple[str, ...] = ("packages/",)

#: Only source the interpreter imports. Data files under packages/ are read by
#: the code that owns them, which can be responsible for its own modes.
_GUARDED_SUFFIXES: tuple[str, ...] = (".py", ".pyi")


def _tracked_files() -> list[str]:
    out = subprocess.run(
        ["git", "ls-files", "-z", "--", *_GUARDED_PREFIXES],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        check=True,
    )
    return [p for p in out.stdout.split("\0") if p]


def _is_guarded(rel: str) -> bool:
    if not rel.endswith(_GUARDED_SUFFIXES):
        return False
    # Only src trees ride the container PYTHONPATH; packages/*/tests do not.
    parts = rel.split("/")
    return len(parts) > 2 and parts[0] == "packages" and parts[2] == "src"


def _offenders() -> list[tuple[str, int]]:
    found: list[tuple[str, int]] = []
    for rel in _tracked_files():
        if not _is_guarded(rel):
            continue
        path = REPO_ROOT / rel
        if not path.is_file():
            continue
        mode = path.stat().st_mode
        if not mode & stat.S_IROTH:
            found.append((rel, stat.S_IMODE(mode)))
    return sorted(found)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="report offenders (default)")
    parser.add_argument("--fix", action="store_true", help="chmod offenders world-readable")
    parser.add_argument("files", nargs="*", help="ignored; the scan is repo-wide")
    args = parser.parse_args()

    offenders = _offenders()
    if not offenders:
        return 0

    if args.fix:
        for rel, mode in offenders:
            path = REPO_ROOT / rel
            path.chmod(stat.S_IMODE(mode) | stat.S_IROTH)
            print(f"fixed {oct(mode)[2:]} -> {oct(stat.S_IMODE(path.stat().st_mode))[2:]}  {rel}")
        return 0

    print(
        f"ERROR: {len(offenders)} source file(s) under packages/*/src are not "
        f"world-readable.\nAn agent container (ADR-039, uid 10001) cannot import "
        f"them; every containerized EXP touching them fails with PermissionError, "
        f"while host-side gates stay green.\n",
        file=sys.stderr,
    )
    for rel, mode in offenders:
        print(f"  {oct(mode)[2:]}  {rel}", file=sys.stderr)
    print(
        "\nFix: python scripts/container-readable-perms.py --fix\n"
        "(git does not track the read bit, so this changes no file content.)",
        file=sys.stderr,
    )
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
