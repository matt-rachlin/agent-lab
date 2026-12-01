"""Reproducible-run provenance — the Wave-4 capstone of the certify-lab-ops program.

Every experiment run should carry the fingerprint needed to recreate the environment
that produced it: the exact code (git sha), the exact dependency closure (the uv.lock
hash), and whether the tree was clean. Because model revisions and dataset shas live in
TRACKED files (the loader ``revision=`` pins and each suite's ``source_artifact_sha256``),
the git sha already pins them — so ``{git_sha, git_dirty, env_lock_sha256}`` is a complete,
generally-correct reproduction key. A run whose tree was dirty is, by definition, not
reproducible from a sha.

ExpRun stamps this into every run (see exp_persistence). ``lab repro <F-NNN|EXP-NNN>`` reads
it back and emits + verifies the reproduction recipe. The ``finding-provenance-complete``
cert asserts a run's provenance is present and clean; its falsifiability proof strips a
field and shows the cert goes red.
"""

from __future__ import annotations

import hashlib
import json
import subprocess
import sys
from dataclasses import asdict, dataclass
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[5]
_LOCK = REPO_ROOT / "uv.lock"

# The fields a run's provenance MUST carry to be reproducible-from-a-sha.
REQUIRED_FIELDS = ("git_sha", "git_dirty", "env_lock_sha256", "python")


@dataclass(frozen=True)
class Provenance:
    git_sha: str
    git_dirty: bool
    env_lock_sha256: str
    python: str
    captured_at: str | None = None  # stamped by the caller (ExpRun/tests) to keep capture pure

    def as_dict(self) -> dict[str, object]:
        return asdict(self)

    @property
    def reproducible(self) -> bool:
        """A run is reproducible-from-a-sha iff the tree was clean and the sha + lock are known."""
        return (
            not self.git_dirty
            and bool(self.git_sha)
            and self.git_sha != "unknown"
            and bool(self.env_lock_sha256)
        )


def _git(*args: str) -> str:
    try:
        return subprocess.run(
            ["git", *args], cwd=REPO_ROOT, capture_output=True, text=True, check=True
        ).stdout.strip()
    except (subprocess.CalledProcessError, FileNotFoundError):
        return ""


def _lock_sha() -> str:
    try:
        return hashlib.sha256(_LOCK.read_bytes()).hexdigest()
    except OSError:
        return ""


def capture() -> Provenance:
    """Capture the current run's reproduction fingerprint (no timestamp — pure/testable)."""
    sha = _git("rev-parse", "HEAD") or "unknown"
    dirty = bool(_git("status", "--porcelain"))
    return Provenance(
        git_sha=sha,
        git_dirty=dirty,
        env_lock_sha256=_lock_sha(),
        python=f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}",
    )


def missing_fields(prov: dict[str, object]) -> list[str]:
    """Required provenance fields absent or empty in a recorded run."""
    out: list[str] = []
    for f in REQUIRED_FIELDS:
        if f not in prov or (f != "git_dirty" and not prov[f]):
            out.append(f)
    return out


def read_run_provenance(run_dir: Path) -> dict[str, object] | None:
    """Read the provenance a run recorded (in its result.json under 'provenance')."""
    for name in ("result.json", "final.json"):
        p = run_dir / name
        if p.is_file():
            try:
                doc = json.loads(p.read_text())
            except (OSError, ValueError):
                continue
            prov = doc.get("provenance")
            if isinstance(prov, dict):
                return prov
    return None
