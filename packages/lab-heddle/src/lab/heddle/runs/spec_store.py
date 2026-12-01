"""File-backed persistence for agent specs — the CRUD layer under ``heddle agent``.

The in-memory :mod:`lab.heddle.runs.registry` is the runtime truth; this module is its
*durable* face: one JSON file per ``(name, version)`` at
``<dir>/<name>@<version>.json``, discovered on startup and folded into the
registry via :func:`load_into_registry`. The two never diverge — the registry
stays the resolution surface, the files are just where a spec sleeps between
processes (mirroring how :mod:`lab.heddle.runs.skills` discovers ``SKILL.md`` files and how
:mod:`lab.heddle.runs.signing` stores one key file per signer name).

File shape (a superset of :meth:`heddle.worker.AgentSpec.to_dict`)::

    {
      "name": "researcher",
      "version": "2",
      "system_prompt": "...",
      "model_id": "qwen3-4b",
      "tools": ["read_file"],
      "confirm_tools": [],
      "max_turns": 12,
      "default": true            # optional; which version an unpinned get() serves
    }

Names and versions are filename-safe (:data:`_NAME_RE`, the same charset
:mod:`lab.heddle.runs.signing` pins for signer names) and the ``name``/``version`` inside a
file MUST match its filename — a mismatch is a :class:`ValueError` (fail-closed,
so a renamed-but-not-rewritten file can never masquerade as another spec).

Discovery is crash-proof: a corrupt or invalid file is skipped with a stderr
warning and recorded in :func:`last_errors` — one bad file must never take down
the dashboard's spec list.
"""

from __future__ import annotations

import contextlib
import json
import os
import re
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path

from lab.heddle.runs import registry
from lab.heddle.runs.worker import AgentSpec

# --------------------------------------------------------------------------- #
# Names, versions, locations
# --------------------------------------------------------------------------- #

#: Filename-safe charset for names + versions (mirrors signing.py's signer rule)
#: so a ``name@version`` pair can never traverse out of its directory.
_NAME_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*")

#: Env var naming a ``:``-separated agent-spec search path (dirs, first wins).
AGENTS_PATH_ENV = "HEDDLE_AGENTS_PATH"


def _validate_token(token: str, kind: str) -> str:
    """Reject a name/version that could escape its dir or hide a file."""
    if not _NAME_RE.fullmatch(token) or ".." in token:
        raise ValueError(f"invalid {kind} {token!r} (allowed: letters, digits, . _ -)")
    return token


def _version_key(version: str) -> tuple[tuple[int, int] | tuple[int, str], ...]:
    """Numeric-aware version sort key (twin of ``registry._version_key``)."""
    return tuple((0, int(p)) if p.isdigit() else (1, p) for p in version.split("."))


def _default_agent_dir() -> Path:
    """``$HEDDLE_CONFIG_DIR/agents`` or ``~/.config/heddle/agents``."""
    override = os.environ.get("HEDDLE_CONFIG_DIR")
    root = Path(override) if override else Path.home() / ".config" / "heddle"
    return root / "agents"


def agent_dirs() -> list[Path]:
    """The spec search path: ``$HEDDLE_AGENTS_PATH`` (``:``-split) else the default dir."""
    raw = os.environ.get(AGENTS_PATH_ENV, "").strip()
    if raw:
        return [Path(p) for p in raw.split(os.pathsep) if p]
    return [_default_agent_dir()]


def _spec_filename(name: str, version: str) -> str:
    return f"{name}@{version}.json"


# --------------------------------------------------------------------------- #
# Discovery
# --------------------------------------------------------------------------- #


@dataclass(frozen=True)
class LoadedSpec:
    """One spec parsed from disk: the spec, its version, default flag, source path."""

    spec: AgentSpec
    version: str
    default: bool
    path: Path


@dataclass(frozen=True)
class SpecError:
    """A file that failed to parse — surfaced instead of crashing discovery."""

    path: Path
    error: str


#: Errors from the most recent :func:`discover` call (cleared each call).
_LAST_ERRORS: list[SpecError] = []


def last_errors() -> list[SpecError]:
    """The invalid files skipped by the most recent :func:`discover` call."""
    return list(_LAST_ERRORS)


def _parse_spec_file(path: Path) -> LoadedSpec:
    """Parse + validate one spec file; raise ``ValueError`` on any mismatch."""
    stem = path.stem  # "<name>@<version>"
    parts = stem.split("@")
    if len(parts) != 2:
        raise ValueError(f"filename must be '<name>@<version>.json', got {path.name!r}")
    fname, fversion = parts
    _validate_token(fname, "name")
    _validate_token(fversion, "version")

    raw = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise ValueError("spec file must contain a JSON object")
    data: dict[str, object] = dict(raw)

    version = str(data.pop("version", fversion))
    default = bool(data.pop("default", False))
    if version != fversion:
        raise ValueError(
            f"version {version!r} in file does not match filename version {fversion!r}"
        )
    name = str(data.get("name", ""))
    if name != fname:
        raise ValueError(f"name {name!r} in file does not match filename name {fname!r}")

    spec = AgentSpec.from_dict(data)  # rejects unknown keys (version/default already popped)
    return LoadedSpec(spec=spec, version=version, default=default, path=path)


def discover(dirs: list[Path] | None = None) -> list[LoadedSpec]:
    """Discover every valid spec under ``dirs`` (default :func:`agent_dirs`).

    Deterministic (sorted by name then numeric-aware version); a later dir's
    ``name@version`` shadows an earlier one. Corrupt/invalid files are skipped
    with a stderr warning and recorded in :func:`last_errors` — never raised, so
    one bad file cannot take down the whole listing.
    """
    search = dirs if dirs is not None else agent_dirs()
    _LAST_ERRORS.clear()
    found: dict[tuple[str, str], LoadedSpec] = {}
    for d in search:
        if not d.is_dir():
            continue
        for path in sorted(d.glob("*.json")):
            try:
                loaded = _parse_spec_file(path)
            except (ValueError, OSError) as exc:
                _LAST_ERRORS.append(SpecError(path=path, error=str(exc)))
                print(f"heddle: skipping invalid agent spec {path}: {exc}", file=sys.stderr)
                continue
            found[(loaded.spec.name, loaded.version)] = loaded
    return sorted(found.values(), key=lambda ls: (ls.spec.name, _version_key(ls.version)))


def load_into_registry(dirs: list[Path] | None = None) -> int:
    """Fold every discovered spec into :mod:`lab.heddle.runs.registry`; return the count.

    Default resolution: among a name's versions that claim ``default``, the
    highest (numeric-aware) wins; if none claims it, the registry's own
    first-registered behavior stands. Idempotent — re-registering the same
    ``(name, version)`` overwrites in place, so calling twice is a no-op beyond
    refreshing the specs.
    """
    loaded = discover(dirs)
    by_name: dict[str, list[LoadedSpec]] = {}
    for ls in loaded:
        by_name.setdefault(ls.spec.name, []).append(ls)

    count = 0
    for name, items in by_name.items():
        ordered = sorted(items, key=lambda ls: _version_key(ls.version))
        # Register every version WITHOUT stealing the serving slot; the first
        # registration of a brand-new name still seeds the registry's default.
        for ls in ordered:
            registry.register(ls.spec, version=ls.version, default=False)
            count += 1
        claimers = [ls for ls in ordered if ls.default]
        if claimers:
            registry.set_default(name, claimers[-1].version)  # highest claimer wins
    return count


# --------------------------------------------------------------------------- #
# Mutations — save / delete / set-default
# --------------------------------------------------------------------------- #


def _atomic_write(path: Path, text: str) -> None:
    """Write ``text`` to ``path`` via a temp file + ``os.replace`` (atomic-enough)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=path.name, suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(text)
        os.replace(tmp, path)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(tmp)
        raise


def _dump(spec: AgentSpec, *, version: str, default: bool) -> str:
    """Pretty-print the on-disk JSON for ``spec`` at ``version``."""
    data = spec.to_dict()
    data["version"] = version
    data["default"] = default
    return json.dumps(data, indent=2, sort_keys=False) + "\n"


def save(
    spec: AgentSpec,
    *,
    version: str,
    default: bool,
    dir: Path | None = None,
    overwrite: bool = False,
) -> Path:
    """Persist ``spec`` at ``version`` to ``dir`` (default: first :func:`agent_dirs`).

    Refuses to clobber an existing file unless ``overwrite=True`` (a fresh
    version is never accidentally overwritten). The ``name`` inside the file is
    ``spec.name`` and must be filename-safe, as must ``version``.
    """
    _validate_token(spec.name, "name")
    _validate_token(version, "version")
    target_dir = dir if dir is not None else agent_dirs()[0]
    path = target_dir / _spec_filename(spec.name, version)
    if path.exists() and not overwrite:
        raise FileExistsError(
            f"spec {spec.name}@{version} already exists at {path} (use overwrite)"
        )
    _atomic_write(path, _dump(spec, version=version, default=default))
    return path


def delete(name: str, version: str | None = None, dirs: list[Path] | None = None) -> list[Path]:
    """Delete ``name``'s file-backed spec(s); return the paths removed.

    ``version=None`` removes every version of ``name`` across ``dirs``; a set
    ``version`` removes just that one. Only ever deletes files it actually finds
    — built-in (in-code) specs have no file and are therefore untouched.
    """
    _validate_token(name, "name")
    if version is not None:
        _validate_token(version, "version")
    search = dirs if dirs is not None else agent_dirs()
    pattern = _spec_filename(name, version) if version is not None else f"{name}@*.json"
    removed: list[Path] = []
    for d in search:
        if not d.is_dir():
            continue
        for path in sorted(d.glob(pattern)):
            path.unlink()
            removed.append(path)
    return removed


def set_default(name: str, version: str, dirs: list[Path] | None = None) -> list[Path]:
    """Point ``name``'s default at ``version`` on disk; return the files rewritten.

    Rewrites the ``default`` flag across every ``name@*.json`` (exactly one ends
    up ``true``) via temp-file + rename. Raises ``ValueError`` if no file for
    ``version`` is found — you cannot default to a version that isn't persisted.
    """
    _validate_token(name, "name")
    _validate_token(version, "version")
    search = dirs if dirs is not None else agent_dirs()
    files: list[LoadedSpec] = []
    for d in search:
        if not d.is_dir():
            continue
        for path in sorted(d.glob(f"{name}@*.json")):
            files.append(_parse_spec_file(path))
    if not any(ls.version == version for ls in files):
        known = ", ".join(sorted(ls.version for ls in files)) or "(none)"
        raise ValueError(f"no file-backed {name}@{version}; known versions: {known}")
    rewritten: list[Path] = []
    for ls in files:
        is_default = ls.version == version
        if ls.default == is_default:
            continue  # already correct — leave the file untouched
        _atomic_write(ls.path, _dump(ls.spec, version=ls.version, default=is_default))
        rewritten.append(ls.path)
    return rewritten
