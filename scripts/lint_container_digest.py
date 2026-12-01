#!/usr/bin/env python3
# LAB_GATES: exempt=labjobs reason=sub-second static text lint, no model/GPU
# EXP_PERSISTENCE_EXEMPT  # pure static analyzer
"""Reproducibility gate: every Containerfile/Dockerfile ``FROM`` that pulls an
external image must pin it by ``@sha256:`` digest.

A ``FROM fedora-minimal:43`` line resolves to whatever that tag points at *today*;
the registry re-pushes the tag under the same name (fedora-minimal:43 already drifted
from the digest this repo pinned), so an unpinned base silently rebuilds a *different*
image than the one an experiment was validated against — the same non-reproducibility
class that ``lint_model_revision.py`` guards for model loads. ``agent-sandbox`` and
``lab-experiment`` already pin ``@sha256:``; this gate makes that the rule everywhere.

A ``FROM`` line complies if any of:
  * the image ref carries an ``@sha256:...`` digest (pinned);
  * ``FROM scratch`` (the empty base — nothing to pin);
  * the ref is variable-driven (``FROM ${VAR}`` / ``FROM $VAR``) — the caller injects
    an already-pinned value (e.g. heddle-pipeline's ``${HEDDLE_RUNTIME_IMAGE}``);
  * the ref names an earlier build stage in the same file (``FROM builder AS final``,
    where ``builder`` was introduced by a previous ``... AS builder``).

An external image that genuinely cannot be pinned may carry an inline
``# CONTAINER_DIGEST_EXEMPT: <reason>`` marker on the ``FROM`` line or the line directly
above it — a debt indicator, not a silent bypass.

Usage:
    python scripts/lint_container_digest.py [PATH ...]   # default: tracked Container/Dockerfiles
Exit 0 = clean (also writes analysis/container-digest-cert.json), 1 = floating FROM found.
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
EXEMPT_MARKER = "CONTAINER_DIGEST_EXEMPT"
ARTIFACT = REPO_ROOT / "analysis" / "container-digest-cert.json"

# A line is a FROM instruction (case-insensitive, leading whitespace allowed).
_FROM_RE = re.compile(r"^\s*FROM\s+(?P<rest>.+?)\s*$", re.IGNORECASE)


class _Finding:
    __slots__ = ("image", "line", "path")

    def __init__(self, path: Path, line: int, image: str) -> None:
        self.path = path
        self.line = line
        self.image = image


def _image_ref(rest: str) -> str | None:
    """The image token of a FROM instruction, or None if it has no operands.

    Skips ``--platform=...`` (and any other ``--flag``) that may precede the ref.
    """
    for tok in rest.split():
        if tok.startswith("--"):
            continue
        return tok
    return None


def _is_stage_alias(rest: str) -> str | None:
    """If ``FROM x AS y`` declares stage name ``y``, return the lowercased ``y``."""
    parts = rest.split()
    for i, tok in enumerate(parts[:-1]):
        if tok.upper() == "AS":
            return parts[i + 1].lower()
    return None


def scan_file(path: Path) -> list[_Finding]:
    lines = path.read_text(encoding="utf-8").splitlines()
    stage_names: set[str] = set()
    out: list[_Finding] = []
    for idx, raw in enumerate(lines):
        m = _FROM_RE.match(raw)
        if m is None:
            continue
        rest = m.group("rest")
        image = _image_ref(rest)
        # register the stage alias (usable by later FROMs) regardless of compliance
        alias = _is_stage_alias(rest)
        if image is not None and not _compliant(image, stage_names, raw, lines, idx):
            out.append(_Finding(path, idx + 1, image))
        if alias is not None:
            stage_names.add(alias)
    return out


def _compliant(image: str, stage_names: set[str], raw: str, lines: list[str], idx: int) -> bool:
    low = image.lower()
    if "@sha256:" in low:
        return True
    if low == "scratch":
        return True
    if "$" in image:  # ${VAR} or $VAR — caller injects a pinned value
        return True
    if low in stage_names:  # reference to an earlier build stage
        return True
    if EXEMPT_MARKER in raw:
        return True
    return idx > 0 and EXEMPT_MARKER in lines[idx - 1]


def _default_targets() -> list[Path]:
    """The lab's OWN Container/Dockerfiles — GIT-TRACKED only, so vendored files
    (.venv*, analysis checkouts) and the .claude/worktrees copies are excluded."""
    import subprocess

    try:
        out = subprocess.run(
            [
                "git",
                "ls-files",
                "-z",
                "**/Containerfile*",
                "**/Dockerfile*",
                "Containerfile*",
                "Dockerfile*",
            ],
            cwd=REPO_ROOT,
            capture_output=True,
            text=True,
            check=True,
        ).stdout
    except (subprocess.CalledProcessError, FileNotFoundError):
        out = ""
    files = [REPO_ROOT / rel for rel in out.split("\0") if rel]
    return sorted(
        p
        for p in files
        if p.is_file() and p.suffix != ".md" and p.name.startswith(("Containerfile", "Dockerfile"))
    )


def _collect_files(args: list[str]) -> list[Path]:
    if not args:
        return _default_targets()
    files: list[Path] = []
    for a in args:
        t = Path(a)
        t = t if t.is_absolute() else REPO_ROOT / t
        if t.is_dir():
            files.extend(
                f
                for f in sorted(t.rglob("*"))
                if f.is_file()
                and f.name.startswith(("Containerfile", "Dockerfile"))
                and f.suffix != ".md"
            )
        elif t.is_file():
            files.append(t)
    return files


def _rel(path: Path) -> Path:
    try:
        return path.relative_to(REPO_ROOT)
    except ValueError:
        return path


def _write_artifact(files: list[Path], findings: list[_Finding]) -> None:
    try:
        ARTIFACT.parent.mkdir(parents=True, exist_ok=True)
        ARTIFACT.write_text(
            json.dumps(
                {
                    "passed": not findings,
                    "checks": {"all_from_pinned": not findings},
                    "detail": {
                        "files_scanned": len(files),
                        "floating": [
                            {"path": str(_rel(f.path)), "line": f.line, "image": f.image}
                            for f in findings
                        ],
                    },
                },
                indent=2,
            )
            + "\n"
        )
    except OSError:
        pass  # artifact is a convenience for the cert driver; never fail the lint on it


def main(argv: list[str] | None = None) -> int:
    args = argv if argv is not None else sys.argv[1:]
    files = _collect_files(args)
    findings: list[_Finding] = []
    for f in files:
        findings.extend(scan_file(f))
    _write_artifact(files, findings)
    if not findings:
        print(
            f"container-digest gate: OK ({len(files)} files, every external FROM pinned by @sha256)"
        )
        return 0
    print("container-digest gate: UNPINNED FROM (no @sha256: digest):", file=sys.stderr)
    for finding in findings:
        print(f"  {_rel(finding.path)}:{finding.line}  FROM {finding.image}", file=sys.stderr)
    print(
        f"\n{len(findings)} floating FROM. Pin with image@sha256:<digest> (resolve via "
        f"`skopeo inspect docker://<ref>`); genuinely-unpinnable bases may carry "
        f"# {EXEMPT_MARKER}: <reason>.",
        file=sys.stderr,
    )
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
