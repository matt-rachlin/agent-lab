"""The lab certification registry — the backbone of the "certify every lab op" program.

A *certifier* is a runnable, falsifiable proof that a load-bearing operational claim
holds on the real path (see docs/plans/plan-certify-lab-ops-2026-07-17.md for the
standard). Certs self-register here so one surface — ``lab cert`` and the cert
scoreboard — can list them, run them by tier, and show "certified vs asserted".

Two certifier shapes are supported so both cheap in-process guards and heavyweight
infra/GPU drivers fit one contract:

* ``run`` — an in-process callable returning a :class:`CertResult` (CI-tier, deterministic).
* ``command`` + ``artifact`` — a subprocess argv (from the repo root) that writes a JSON
  artifact; the registry reads ``artifact_pass_key`` (optionally == ``artifact_pass_value``)
  for the verdict. Used for certs that need real podman/GPU/services.

Every certifier declares ``falsifiability_ref`` — where the proof that it goes RED on the
guarded failure lives (a ``path::test`` or a driver flag). A cert without one is listed as
``falsifiable=unproven`` on the scoreboard: a debt indicator, per the plan's non-negotiable.
"""

from __future__ import annotations

import importlib
import json
import subprocess
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

REPO_ROOT = Path(__file__).resolve().parents[5]
# Canonical per-cert verdict files the scoreboard reads (written on every execute()).
CERT_RESULTS_DIR = REPO_ROOT / "analysis" / "certs"

Cadence = Literal["ci", "scheduled", "paid"]
_CADENCES: tuple[Cadence, ...] = ("ci", "scheduled", "paid")

# Modules that self-register certifiers on import. discover() imports each; a cert
# is added simply by appending its module here (or by living in lab.platform.certs).
_CERT_MODULES: tuple[str, ...] = ("lab.platform.certs",)


@dataclass(frozen=True)
class CertResult:
    """The outcome of running one certifier."""

    name: str
    passed: bool
    checks: Mapping[str, bool] = field(default_factory=dict)
    detail: Mapping[str, Any] = field(default_factory=dict)
    ran: bool = True  # False = prerequisites absent / the cert could not execute
    error: str | None = None


@dataclass(frozen=True)
class Certifier:
    """A registered certification of one load-bearing lab claim."""

    name: str
    domain: str
    cadence: Cadence
    summary: str
    falsifiability_ref: str | None = None
    run: Callable[[], CertResult] | None = None
    command: list[str] | None = None
    artifact: Path | None = None
    artifact_pass_key: str = "passed"  # noqa: S105 — a JSON key name, not a secret
    artifact_pass_value: Any = True

    def __post_init__(self) -> None:
        if self.cadence not in _CADENCES:
            raise ValueError(
                f"{self.name}: cadence must be one of {_CADENCES}, got {self.cadence!r}"
            )
        if (self.run is None) == (self.command is None):
            raise ValueError(f"{self.name}: provide exactly one of run= or command=")
        if self.command is not None and self.artifact is None:
            raise ValueError(f"{self.name}: command= certs must declare an artifact= path")

    @property
    def falsifiable(self) -> bool:
        return self.falsifiability_ref is not None

    def execute(self, *, timeout: int = 1800) -> CertResult:
        """Run the cert and persist its verdict to the canonical scoreboard file."""
        result = self._invoke(timeout=timeout)
        _persist_result(result)
        return result

    def _invoke(self, *, timeout: int = 1800) -> CertResult:
        if self.run is not None:
            try:
                return self.run()
            except Exception as exc:  # a cert crash is a real (non-)result, not a raise
                return CertResult(self.name, passed=False, ran=False, error=repr(exc))
        assert self.command is not None
        assert self.artifact is not None
        try:
            proc = subprocess.run(
                self.command,
                cwd=REPO_ROOT,
                capture_output=True,
                text=True,
                timeout=timeout,
                check=False,
            )
        except (subprocess.TimeoutExpired, FileNotFoundError) as exc:
            return CertResult(self.name, passed=False, ran=False, error=repr(exc))
        if not self.artifact.is_file():
            return CertResult(
                self.name,
                passed=False,
                ran=False,
                error=f"artifact not written: {self.artifact} (rc={proc.returncode})",
            )
        try:
            doc = json.loads(self.artifact.read_text())
        except (OSError, ValueError) as exc:
            return CertResult(self.name, passed=False, ran=False, error=f"bad artifact: {exc!r}")
        passed = doc.get(self.artifact_pass_key) == self.artifact_pass_value
        checks = doc.get("checks") if isinstance(doc.get("checks"), dict) else {}
        return CertResult(
            self.name, passed=bool(passed), checks=checks, detail={"rc": proc.returncode}
        )


def _persist_result(result: CertResult) -> None:
    """Write a cert's verdict to ``analysis/certs/<name>.json`` for the scoreboard.

    Every ``execute()`` writes here — both ``command=`` certs (which also drop their own
    richer artifact) and ``run=`` certs (which otherwise left no on-disk trace, so the
    scoreboard showed them as "never"). Best-effort: a write failure never fails the cert.
    """
    try:
        CERT_RESULTS_DIR.mkdir(parents=True, exist_ok=True)
        (CERT_RESULTS_DIR / f"{result.name}.json").write_text(
            json.dumps(
                {
                    "name": result.name,
                    "passed": result.passed,
                    "ran": result.ran,
                    "checks": dict(result.checks),
                    "error": result.error,
                    "ran_at": datetime.now(tz=UTC).isoformat(),
                },
                indent=2,
                sort_keys=True,
            )
        )
    except OSError:
        pass


_REGISTRY: dict[str, Certifier] = {}


def register_cert(certifier: Certifier) -> Certifier:
    """Register a certifier (idempotent by name; re-registration replaces)."""
    _REGISTRY[certifier.name] = certifier
    return certifier


def discover() -> None:
    """Import every cert module so their ``register_cert`` calls run.

    Imports each package in ``_CERT_MODULES`` AND auto-imports every submodule of it,
    so a new cert is added by dropping a ``lab.platform.certs.<name>`` module — no
    shared __init__ edit, which keeps parallel cert authoring collision-free.
    """
    import pkgutil

    for mod_name in _CERT_MODULES:
        try:
            pkg = importlib.import_module(mod_name)
        except ModuleNotFoundError:
            continue
        pkg_path = getattr(pkg, "__path__", None)
        if pkg_path is None:
            continue
        for info in pkgutil.iter_modules(pkg_path):
            if info.name.startswith("_"):
                continue
            try:
                importlib.import_module(f"{mod_name}.{info.name}")
            except ModuleNotFoundError:
                continue


def iter_certs(*, cadence: Cadence | None = None, domain: str | None = None) -> list[Certifier]:
    discover()
    out = [c for c in _REGISTRY.values() if (cadence is None or c.cadence == cadence)]
    if domain is not None:
        out = [c for c in out if c.domain == domain]
    return sorted(out, key=lambda c: (c.domain, c.name))


def get_cert(name: str) -> Certifier:
    discover()
    if name not in _REGISTRY:
        raise KeyError(f"no registered certifier {name!r}")
    return _REGISTRY[name]


def run_cert(name: str, *, timeout: int = 1800) -> CertResult:
    return get_cert(name).execute(timeout=timeout)
