#!/usr/bin/env python3
"""Vulnerability audit of the resolved dependency set (uv.lock).

The lab had no recurring advisory loop — the 2026-07-10 review (Dependencies
finding 4) found a dozen vulnerable locked packages only because someone ran a
one-off OSV scan. This script closes that gap: `just dep-audit` + a weekly
systemd-user timer run it warn-only so new advisories surface automatically.

Scanner selection (prefers the native uv.lock reader):
  1. ``osv-scanner --lockfile=uv.lock`` if osv-scanner is on PATH — reads the
     lock directly, no export, no resolver.
  2. else ``pip-audit`` against ``uv export --frozen`` output, audited with
     ``--no-deps`` so the pydantic override's pip-side ResolutionImpossible
     (Deps finding 10) never triggers — we check the already-resolved pins as
     they stand in the lock, we do not re-resolve.

Warn-only: prints a per-package advisory summary and ALWAYS exits 0 when the
scan itself succeeded (vulnerabilities are reported, not gated). Exit 2 only if
no scanner is available or the scan tooling errors — a broken audit must be
visible, a vulnerable-but-scanned tree is warn-and-continue.

labjobs-wrapped so the weekly run shows up in the TUI like every other lab job.

Usage:
  python scripts/dep_audit.py                 # human summary
  python scripts/dep_audit.py --json OUT.json # also dump raw findings
  just dep-audit
"""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

# labjobs client (drop-in for the retired jobs_status). Always importable in
# the lab venv this script runs under (`uv run` / the systemd unit); the client
# itself silently no-ops when the TUI is down.
from lab.platform.labjobs import Job

REPO_ROOT = Path(__file__).resolve().parent.parent
LOCK_PATH = REPO_ROOT / "uv.lock"


@dataclass
class Finding:
    name: str
    version: str
    advisories: list[str] = field(default_factory=list)


@dataclass
class ScanResult:
    scanner: str
    findings: list[Finding] = field(default_factory=list)
    n_packages_scanned: int = 0
    raw: object = None

    @property
    def total_advisories(self) -> int:
        return sum(len(f.advisories) for f in self.findings)


def _run(cmd: list[str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(cmd, capture_output=True, text=True, check=False, cwd=str(REPO_ROOT))


def scan_osv() -> ScanResult:
    """Scan uv.lock natively with osv-scanner."""
    proc = _run(["osv-scanner", "--lockfile", str(LOCK_PATH), "--format", "json"])
    # osv-scanner exits 1 when vulns are found; only treat parse failure as error.
    try:
        data = json.loads(proc.stdout or "{}")
    except json.JSONDecodeError as exc:  # pragma: no cover - tool-shape guard
        raise RuntimeError(f"osv-scanner output not JSON: {exc}\n{proc.stderr}") from exc

    findings: list[Finding] = []
    n_pkgs = 0
    for res in data.get("results", []):
        for pkg in res.get("packages", []):
            n_pkgs += 1
            info = pkg.get("package", {})
            vulns = pkg.get("vulnerabilities", [])
            if vulns:
                findings.append(
                    Finding(
                        name=info.get("name", "?"),
                        version=info.get("version", "?"),
                        advisories=[v.get("id", "?") for v in vulns],
                    )
                )
    return ScanResult("osv-scanner", findings, n_pkgs, data)


def scan_pip_audit() -> ScanResult:
    """Export the frozen lock and audit the pinned set with pip-audit --no-deps."""
    with tempfile.NamedTemporaryFile("w+", suffix=".txt", delete=False) as tf:
        reqs_path = Path(tf.name)
    try:
        export = _run(
            [
                "uv",
                "export",
                "--frozen",
                "--no-hashes",
                "--no-emit-project",
                "-o",
                str(reqs_path),
            ]
        )
        if export.returncode != 0:
            raise RuntimeError(f"uv export failed:\n{export.stderr}")

        # Drop editable workspace members (`-e ./packages/...`) — they carry no
        # PyPI advisories and pip-audit can't resolve them offline.
        lines = [
            ln
            for ln in reqs_path.read_text(encoding="utf-8").splitlines()
            if not ln.startswith("-e ")
        ]
        reqs_path.write_text("\n".join(lines) + "\n", encoding="utf-8")

        proc = _run(["pip-audit", "-r", str(reqs_path), "--no-deps", "-f", "json"])
        # pip-audit exits 1 when vulns are found; stdout still holds the JSON.
        if not proc.stdout.strip():
            raise RuntimeError(f"pip-audit produced no output:\n{proc.stderr}")
        data = json.loads(proc.stdout)
    finally:
        reqs_path.unlink(missing_ok=True)

    rows = data.get("dependencies", []) if isinstance(data, dict) else data
    findings: list[Finding] = []
    for row in rows:
        vulns = row.get("vulns", [])
        if vulns:
            findings.append(
                Finding(
                    name=row.get("name", "?"),
                    version=row.get("version", "?"),
                    advisories=[v.get("id", "?") for v in vulns],
                )
            )
    return ScanResult("pip-audit", findings, len(rows), data)


def run_scan() -> ScanResult:
    if shutil.which("osv-scanner"):
        return scan_osv()
    if shutil.which("pip-audit"):
        return scan_pip_audit()
    raise RuntimeError(
        "no vulnerability scanner found — install osv-scanner "
        "(preferred: reads uv.lock natively) or pip-audit"
    )


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument(
        "--json",
        type=Path,
        default=None,
        help="write the raw scanner findings to this path",
    )
    args = ap.parse_args(argv)

    with Job("dep-audit — uv.lock vulnerability scan") as job:
        try:
            result = run_scan()
        except RuntimeError as exc:
            print(f"dep-audit: ERROR — {exc}", file=sys.stderr)
            job.log(f"scan tooling error: {exc}")
            return 2

        # Iterate the vulnerable packages, mirroring each into the labjobs bar
        # so the weekly run is legible in the TUI.
        findings = sorted(result.findings, key=lambda f: len(f.advisories), reverse=True)
        bar = job.bar("advisories", total=max(len(findings), 1))
        print(f"dep-audit [{result.scanner}]: scanned {result.n_packages_scanned} packages\n")
        for i, f in enumerate(findings):
            ids = ", ".join(f.advisories[:6])
            if len(f.advisories) > 6:
                ids += ", ..."
            print(f"  {f.name:24} {f.version:14} {len(f.advisories):3}  {ids}")
            bar.update(i + 1, message=f"{f.name} ({len(f.advisories)})")
            job.log(f"{f.name}=={f.version}: {len(f.advisories)} advisories")

        n_pkgs = len(result.findings)
        total = result.total_advisories
        summary = (
            f"\ndep-audit: {total} advisories across {n_pkgs} packages (warn-only; not a gate)."
        )
        print(summary)
        job.log(summary.strip())

        if args.json:
            args.json.write_text(json.dumps(result.raw, indent=2), encoding="utf-8")
            print(f"raw findings → {args.json}")

    # Warn-only: a completed scan always exits 0 even with advisories.
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
