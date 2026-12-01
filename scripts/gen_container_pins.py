#!/usr/bin/env python3
"""Generate the pip-install pin block for the lab Containerfiles from uv.lock.

The `containers/Containerfile.*` images bind-mount the lab source and must run
the *same* dependency versions the host `.venv` / uv.lock resolves — otherwise
in-container experiment evidence runs on a Python stack the host mypy/pytest
gates never saw (2026-07-10 review, Dependencies finding 1: pydantic drift).

This script is the single source of truth for those pin blocks. It reads the
resolved versions from `uv.lock` and rewrites the region between the marker
comments

    # >>> gen_container_pins:<name> >>>
    ... generated RUN block ...
    # <<< gen_container_pins:<name> <<<

in each Containerfile. Package *lists* (which deps each image installs) live
here in ``CONTAINERS`` — only the versions come from the lock, so a `uv lock
--upgrade` followed by `--write` keeps the images honest automatically.

Stdlib only — no external deps (runs in CI before `uv sync`).

Usage:
  python scripts/gen_container_pins.py --write   # rewrite the pin blocks
  python scripts/gen_container_pins.py --check    # exit 1 if a block is stale
  python scripts/gen_container_pins.py            # print the blocks to stdout

Exit codes:
  0 — up to date (or written)
  1 — drift detected (--check), or a lock/marker error
"""

from __future__ import annotations

import argparse
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
LOCK_PATH = REPO_ROOT / "uv.lock"


@dataclass(frozen=True)
class Container:
    """One Containerfile pin block.

    ``packages`` maps the *pip* install name (as it appears on the pip command
    line) to the *uv.lock* package name (usually identical; ``ruamel.yaml`` is
    the classic divergence → ``ruamel-yaml``).
    """

    name: str
    containerfile: str
    # (pip_name, lock_name) — order is preserved in the rendered block.
    packages: list[tuple[str, str]]
    # The RUN command wrapping the package list. ``{pkgs}`` is replaced with the
    # indented, backslash-continued list (no trailing backslash on the block).
    template: str
    indent: str = "        "


CONTAINERS: dict[str, Container] = {
    "lab-experiment": Container(
        name="lab-experiment",
        containerfile="containers/Containerfile.lab-experiment",
        packages=[
            ("pyyaml", "pyyaml"),
            ("httpx", "httpx"),
            ("redis", "redis"),
            ("pydantic", "pydantic"),
            ("pydantic-settings", "pydantic-settings"),
            ("omegaconf", "omegaconf"),
            ("hydra-core", "hydra-core"),
            ("rich", "rich"),
            ("z3-solver", "z3-solver"),
            ("sympy", "sympy"),
            ("hypothesis", "hypothesis"),
            ("tqdm", "tqdm"),
            ("click", "click"),
            ("anyio", "anyio"),
        ],
        template=(
            "RUN python3.12 -m pip install --no-cache-dir --no-warn-script-location \\\n{pkgs}"
        ),
    ),
    "agent-sandbox": Container(
        name="agent-sandbox",
        containerfile="containers/Containerfile.agent-sandbox",
        packages=[
            ("mcp", "mcp"),
            ("httpx", "httpx"),
            ("pydantic", "pydantic"),
            ("pydantic-settings", "pydantic-settings"),
            ("ruamel.yaml", "ruamel-yaml"),
            ("ollama", "ollama"),
            ("lancedb", "lancedb"),
            ("pyarrow", "pyarrow"),
            ("rank-bm25", "rank-bm25"),
            ("tenacity", "tenacity"),
            ("redis", "redis"),
            ("trafilatura", "trafilatura"),
        ],
        template=(
            "RUN python3.12 -m ensurepip --upgrade \\\n"
            "    && python3.12 -m pip install --no-cache-dir \\\n"
            "{pkgs} \\\n"
            "    && rm -rf /root/.cache"
        ),
    ),
}


@dataclass
class LockVersions:
    """Resolved name -> version from uv.lock."""

    versions: dict[str, str] = field(default_factory=dict)

    def get(self, lock_name: str) -> str:
        key = lock_name.lower()
        if key not in self.versions:
            raise KeyError(f"{lock_name!r} not found in uv.lock")
        return self.versions[key]


def parse_lock(lock_text: str) -> LockVersions:
    """Extract the resolved version for every [[package]] block in uv.lock.

    uv.lock ships stub 0.0.1 metadata packages for workspace members; we keep
    the *highest* version seen per name so a real resolved wheel wins over any
    such stub (only relevant for names we don't request, but cheap insurance).
    """
    out: dict[str, str] = {}
    for block in lock_text.split("[[package]]"):
        nm = re.search(r'^name = "([^"]+)"', block, re.M)
        ver = re.search(r'^version = "([^"]+)"', block, re.M)
        if not (nm and ver):
            continue
        key = nm.group(1).lower()
        val = ver.group(1)
        if key not in out or _version_key(val) > _version_key(out[key]):
            out[key] = val
    return LockVersions(out)


def _version_key(v: str) -> tuple[int, ...]:
    parts: list[int] = []
    for chunk in re.split(r"[.\-+]", v):
        m = re.match(r"\d+", chunk)
        parts.append(int(m.group()) if m else 0)
    return tuple(parts)


def render_block(container: Container, lock: LockVersions) -> str:
    """Render the RUN block (no marker comments) for one container."""
    lines = [
        f"{container.indent}{pip_name}=={lock.get(lock_name)}"
        for pip_name, lock_name in container.packages
    ]
    pkgs = " \\\n".join(lines)
    return container.template.format(pkgs=pkgs)


def marker_pair(name: str) -> tuple[str, str]:
    return (
        f"# >>> gen_container_pins:{name} >>>",
        f"# <<< gen_container_pins:{name} <<<",
    )


def replace_block(text: str, name: str, block: str) -> str:
    """Replace the marked region in ``text`` with ``block``.

    The markers themselves are preserved; the generated RUN command sits
    between them. Raises if the markers are missing or unbalanced.
    """
    start, end = marker_pair(name)
    pattern = re.compile(
        re.escape(start) + r"\n.*?\n" + re.escape(end),
        re.DOTALL,
    )
    replacement = f"{start}\n{block}\n{end}"
    new_text, n = pattern.subn(lambda _m: replacement, text)
    if n == 0:
        raise ValueError(
            f"markers for {name!r} not found in Containerfile (expected {start!r} ... {end!r})"
        )
    if n > 1:
        raise ValueError(f"markers for {name!r} appear {n} times; expected 1")
    return new_text


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    group = ap.add_mutually_exclusive_group()
    group.add_argument("--write", action="store_true", help="rewrite the pin blocks in place")
    group.add_argument(
        "--check",
        action="store_true",
        help="exit 1 if any pin block is stale (CI drift gate)",
    )
    ap.add_argument(
        "--only",
        choices=sorted(CONTAINERS),
        help="operate on a single container only",
    )
    args = ap.parse_args()

    if not LOCK_PATH.exists():
        print(f"error: {LOCK_PATH} not found", file=sys.stderr)
        return 1
    lock = parse_lock(LOCK_PATH.read_text(encoding="utf-8"))

    names = [args.only] if args.only else list(CONTAINERS)
    stale: list[str] = []

    for name in names:
        container = CONTAINERS[name]
        block = render_block(container, lock)
        cf_path = REPO_ROOT / container.containerfile

        if not (args.write or args.check):
            # print mode
            start, end = marker_pair(name)
            print(f"{start}\n{block}\n{end}\n")
            continue

        current = cf_path.read_text(encoding="utf-8")
        try:
            updated = replace_block(current, name, block)
        except ValueError as exc:
            print(f"error [{name}]: {exc}", file=sys.stderr)
            return 1

        if updated == current:
            continue
        if args.check:
            stale.append(name)
            print(f"STALE: {container.containerfile} pin block drifted from uv.lock")
        else:
            cf_path.write_text(updated, encoding="utf-8")
            print(f"wrote {container.containerfile}")

    if args.check and stale:
        print(
            "\nRun `python scripts/gen_container_pins.py --write` and commit the result.",
            file=sys.stderr,
        )
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
