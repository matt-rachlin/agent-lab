#!/usr/bin/env python3
# LAB_GATES: exempt=labjobs reason=sub-second static YAML lint, no model/GPU
# EXP_PERSISTENCE_EXEMPT  # pure static analyzer
"""Reproducibility gate: an eval suite that declares a *top-level provenance block*
naming a source must pin that source's ``source_artifact_sha256`` (or equivalent sha).

A derived suite (e.g. ``minif2f-valid-retrieval-v0.1.yaml`` — 150 rows selected +
labelled from a source artifact) records where it came from in a document-root
``provenance:`` mapping. If that mapping names a source (``source_dataset`` /
``source_artifact`` / ``source_revision`` / ``source_url`` / any ``source_*`` key)
but pins no digest, the derivation input can silently change and the suite is no longer
reproducible from its stated inputs. The exemplar pins ``source_artifact_sha256`` next to
its ``source_artifact``; this gate makes that mandatory for every root provenance block.

Scope (deliberate): only the document-root ``provenance:`` mapping, or a document-root
``source_dataset`` / ``source_artifact`` key, is in scope. Per-row attribution tags such
as ``rubric.source_dataset`` (agentharm / mmlu-pro / swe-bench rows naming their upstream
HF dataset) are row-level provenance metadata, NOT a derived-artifact provenance block,
and are out of scope — flagging them would demand a per-row sha the suites never carried.

A root provenance block complies if it contains a sha key: any key whose name contains
``sha256`` or ends in ``_sha`` (e.g. ``source_artifact_sha256``), or a nested
``failure_evidence`` list whose entries carry ``sha256``. A block that legitimately has
no fetchable source (a hand-authored suite documenting only ``selection``/``recipe``)
may carry ``provenance_sha_exempt: <reason>`` — a debt indicator, not a silent bypass.

Usage:
    python scripts/lint_dataset_provenance.py [PATH ...]   # default: docs/exp/_data/*.yaml
Exit 0 = clean (writes analysis/dataset-provenance-cert.json), 1 = unpinned source found.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

import yaml

REPO_ROOT = Path(__file__).resolve().parents[1]
DATA_DIR = REPO_ROOT / "docs" / "exp" / "_data"
ARTIFACT = REPO_ROOT / "analysis" / "dataset-provenance-cert.json"
EXEMPT_KEY = "provenance_sha_exempt"

# Keys that, at document root, mean "this suite is derived from a named source".
_SOURCE_KEYS = (
    "source_dataset",
    "source_artifact",
    "source_revision",
    "source_url",
    "source_split",
)


class _Finding:
    __slots__ = ("path", "reason")

    def __init__(self, path: Path, reason: str) -> None:
        self.path = path
        self.reason = reason


def _has_sha(obj: Any) -> bool:
    """True if a sha is pinned anywhere within this provenance mapping/list."""
    if isinstance(obj, dict):
        for key, val in obj.items():
            k = str(key).lower()
            if ("sha256" in k or k.endswith("_sha") or k == "sha") and val:
                return True  # a present, non-empty sha value
            if _has_sha(val):
                return True
        return False
    if isinstance(obj, list):
        return any(_has_sha(item) for item in obj)
    return False


def _names_a_source(prov: dict[str, Any]) -> bool:
    if any(k in prov for k in _SOURCE_KEYS):
        return True
    return any(str(k).lower().startswith("source") for k in prov)


def scan_file(path: Path) -> _Finding | None:
    try:
        doc = yaml.safe_load(path.read_text(encoding="utf-8"))
    except yaml.YAMLError as exc:
        return _Finding(path, f"unparseable YAML: {exc}")
    if not isinstance(doc, dict):
        return None

    # Assemble the root-level provenance view: an explicit provenance: mapping and/or
    # any root-level source_* keys.
    prov: dict[str, Any] = {}
    root_prov = doc.get("provenance")
    if isinstance(root_prov, dict):
        prov.update(root_prov)
    for k, v in doc.items():
        if str(k).lower().startswith("source"):
            prov[k] = v

    if not prov:
        return None  # no root provenance declared — out of scope
    if not _names_a_source(prov):
        return None  # a provenance block that names no external source
    if prov.get(EXEMPT_KEY):
        return None
    if _has_sha(prov):
        return None
    src = next((f"{k}={prov[k]!r}" for k in _SOURCE_KEYS if k in prov), "a source")
    return _Finding(path, f"root provenance names {src} but pins no *_sha256")


def _collect_files(args: list[str]) -> list[Path]:
    if not args:
        return sorted(DATA_DIR.glob("*.yaml"))
    files: list[Path] = []
    for a in args:
        t = Path(a)
        t = t if t.is_absolute() else REPO_ROOT / t
        if t.is_dir():
            files.extend(sorted(t.glob("*.yaml")))
        elif t.suffix in (".yaml", ".yml"):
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
                    "checks": {"all_sources_sha_pinned": not findings},
                    "detail": {
                        "files_scanned": len(files),
                        "unpinned": [
                            {"path": str(_rel(f.path)), "reason": f.reason} for f in findings
                        ],
                    },
                },
                indent=2,
            )
            + "\n"
        )
    except OSError:
        pass


def main(argv: list[str] | None = None) -> int:
    args = argv if argv is not None else sys.argv[1:]
    files = _collect_files(args)
    findings: list[_Finding] = []
    for f in files:
        finding = scan_file(f)
        if finding is not None:
            findings.append(finding)
    _write_artifact(files, findings)
    if not findings:
        print(
            f"dataset-provenance gate: OK ({len(files)} suites, every root provenance "
            f"source pins a sha)"
        )
        return 0
    print("dataset-provenance gate: UNPINNED source provenance:", file=sys.stderr)
    for finding in findings:
        print(f"  {_rel(finding.path)}  {finding.reason}", file=sys.stderr)
    print(
        f"\n{len(findings)} suite(s) name a source without a sha. Pin "
        f"source_artifact_sha256 (see docs/exp/_data/minif2f-valid-retrieval-v0.1.yaml); "
        f"a source-less block may carry {EXEMPT_KEY}: <reason>.",
        file=sys.stderr,
    )
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
