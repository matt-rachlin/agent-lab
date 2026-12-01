"""Prompt registry — Postgres-backed, content-addressed (ADR-034).

Bodies under ``packages/lab-bodies/`` currently inline prompt strings,
which makes MLflow runs lose reproducibility on body edits. This module
is the canonical store: every prompt has a stable ``sha256`` over its
body plus a ``(name, version)`` natural key.

Public surface::

    from lab.core.prompts import register, get, retire, Prompt, tag_prompt_sha

    sha = register("drafter.synthesize", "v1", body, metadata={"author": "m"})
    p   = get("drafter.synthesize")                # latest non-retired
    p   = get("drafter.synthesize", version="v1")  # exact pin
    p   = get(sha=sha)                             # content-addressed pin
    retire("drafter.synthesize", "v1")             # soft-delete
    tag_prompt_sha(p)                              # write lab.prompt_sha to current MLflow run

Reproducibility contract:

* ``register`` returns the ``sha256`` of the body. The same body is
  always the same sha; re-registering the same ``(name, version)`` with
  the same body is idempotent and returns the existing sha. Re-registering
  with a different body raises ``PromptConflict``.
* ``get`` accepts ``(name, version)`` OR ``sha`` — exactly one resolution
  path. Default ``version`` is the most recently created non-retired row
  for that name.
* ``retire`` marks ``retired_at = now()``. Retired rows are excluded from
  the "latest" default lookup but remain fetchable by exact ``version``
  or by ``sha``. (Trust auditing needs every historically-used prompt to
  remain resolvable.)
* If Postgres is unreachable, all calls raise ``PromptRegistryError`` —
  there is no silent no-op, because this is correctness-critical for
  MLflow run provenance.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from datetime import datetime
from typing import Any

import psycopg

from lab.core.settings import get_settings

__all__ = [
    "Prompt",
    "PromptConflict",
    "PromptNotFound",
    "PromptRegistryError",
    "get",
    "register",
    "retire",
    "sha256_of",
    "tag_prompt_sha",
]


# ---------------------------------------------------------------------------
# Exceptions
# ---------------------------------------------------------------------------


class PromptRegistryError(RuntimeError):
    """Base error — raised when the registry cannot satisfy a request.

    Wraps Postgres connection / OperationalError failures so callers see a
    clear failure mode rather than a leaky driver exception.
    """


class PromptConflict(PromptRegistryError):
    """Raised when ``register`` is asked to overwrite a different body
    under an existing ``(name, version)`` pair, or when a body's sha256
    already exists under a different ``(name, version)``.
    """


class PromptNotFound(PromptRegistryError):
    """Raised by ``get`` when no prompt matches the lookup."""


# ---------------------------------------------------------------------------
# Dataclass
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Prompt:
    """One materialized prompt row from ``lab.prompts``."""

    name: str
    version: str
    sha256: str
    body: str
    metadata: dict[str, Any]
    created_at: datetime
    retired_at: datetime | None


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def sha256_of(body: str) -> str:
    """Stable content hash for a prompt body.

    The body is hashed as UTF-8 bytes with no normalization — whitespace
    is significant, intentionally (matches the ADR's "content-addressed"
    commitment).
    """
    return hashlib.sha256(body.encode("utf-8")).hexdigest()


def _connect() -> psycopg.Connection[Any]:
    try:
        return psycopg.connect(get_settings().pg_dsn)
    except psycopg.OperationalError as exc:  # pragma: no cover - infra path
        raise PromptRegistryError(f"prompts registry: Postgres unreachable ({exc})") from exc


def _row_to_prompt(row: tuple[Any, ...]) -> Prompt:
    name, version, sha256, body, metadata, created_at, retired_at = row
    if isinstance(metadata, str):  # pragma: no cover - psycopg returns dict
        metadata = json.loads(metadata)
    return Prompt(
        name=name,
        version=version,
        sha256=sha256,
        body=body,
        metadata=dict(metadata or {}),
        created_at=created_at,
        retired_at=retired_at,
    )


_SELECT = "SELECT name, version, sha256, body, metadata, created_at, retired_at FROM prompts"


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


def register(
    name: str,
    version: str,
    body: str,
    metadata: dict[str, Any] | None = None,
) -> str:
    """Insert a prompt and return its ``sha256``.

    Idempotent on exact match: registering the same ``(name, version,
    body)`` returns the existing sha. Conflict cases:

    * ``(name, version)`` exists but body differs → :class:`PromptConflict`
    * body's sha already exists under different ``(name, version)`` →
      :class:`PromptConflict`
    """
    if not name or not version:
        raise ValueError("register: name and version are required")
    sha = sha256_of(body)
    meta_json = json.dumps(metadata or {})
    with _connect() as conn, conn.cursor() as cur:
        # Same (name, version)?
        cur.execute(
            "SELECT sha256, body FROM prompts WHERE name = %s AND version = %s",
            (name, version),
        )
        existing = cur.fetchone()
        if existing is not None:
            existing_sha, existing_body = existing
            if existing_sha == sha and existing_body == body:
                return str(existing_sha)
            raise PromptConflict(
                f"prompts: ({name!r}, {version!r}) already registered with "
                f"a different body (existing sha={existing_sha!s}, new sha={sha})"
            )

        # Same sha under a different name/version?
        cur.execute(
            "SELECT name, version FROM prompts WHERE sha256 = %s",
            (sha,),
        )
        sha_collision = cur.fetchone()
        if sha_collision is not None:
            other_name, other_version = sha_collision
            raise PromptConflict(
                f"prompts: sha {sha} already registered as ({other_name!r}, {other_version!r})"
            )

        cur.execute(
            "INSERT INTO prompts (name, version, sha256, body, metadata) "
            "VALUES (%s, %s, %s, %s, %s::jsonb)",
            (name, version, sha, body, meta_json),
        )
        conn.commit()
    return sha


def get(
    name: str | None = None,
    version: str | None = None,
    *,
    sha: str | None = None,
) -> Prompt:
    """Resolve a prompt by ``(name, version)`` or by content ``sha``.

    Exactly one of ``name`` (with optional ``version``) and ``sha`` must
    be supplied:

    * ``get("foo")``                — latest non-retired ``foo``.
    * ``get("foo", "v2")``          — exact pin (returns retired rows too).
    * ``get(sha="abc...")``         — content-addressed pin.

    Raises :class:`PromptNotFound` if nothing matches.
    """
    if sha is not None and name is not None:
        raise ValueError("get: pass name OR sha, not both")
    if sha is None and name is None:
        raise ValueError("get: must pass name or sha")

    with _connect() as conn, conn.cursor() as cur:
        if sha is not None:
            cur.execute(_SELECT + " WHERE sha256 = %s", (sha,))
            row = cur.fetchone()
        elif version is not None:
            cur.execute(
                _SELECT + " WHERE name = %s AND version = %s",
                (name, version),
            )
            row = cur.fetchone()
        else:
            cur.execute(
                _SELECT
                + " WHERE name = %s AND retired_at IS NULL "
                + "ORDER BY created_at DESC LIMIT 1",
                (name,),
            )
            row = cur.fetchone()

    if row is None:
        if sha is not None:
            raise PromptNotFound(f"prompts: no row with sha {sha}")
        raise PromptNotFound(f"prompts: no row for ({name!r}, version={version!r})")
    return _row_to_prompt(row)


def retire(name: str, version: str) -> None:
    """Mark a prompt as retired (soft-delete).

    Retired prompts are excluded from the default "latest" lookup but
    remain fetchable by exact ``(name, version)`` or by ``sha``. Raises
    :class:`PromptNotFound` if the row does not exist.
    """
    with _connect() as conn, conn.cursor() as cur:
        cur.execute(
            "UPDATE prompts SET retired_at = NOW() "
            "WHERE name = %s AND version = %s AND retired_at IS NULL",
            (name, version),
        )
        if cur.rowcount == 0:
            # Either nonexistent or already retired — disambiguate.
            cur.execute(
                "SELECT 1 FROM prompts WHERE name = %s AND version = %s",
                (name, version),
            )
            if cur.fetchone() is None:
                raise PromptNotFound(
                    f"prompts: cannot retire ({name!r}, {version!r}) — not registered"
                )
        conn.commit()


# ---------------------------------------------------------------------------
# MLflow integration
# ---------------------------------------------------------------------------


def tag_prompt_sha(prompt: Prompt) -> bool:
    """Stamp the current MLflow run with ``lab.prompt_sha=<prompt.sha256>``.

    Best-effort. Returns ``True`` on success, ``False`` if MLflow is not
    importable or no run is active. Never raises — the registry must not
    block a body that happens to be running without a tracking server,
    but bodies that *care* about provenance can inspect the return value.
    """
    try:
        import mlflow
    except ImportError:  # pragma: no cover - mlflow is a hard dep
        return False
    try:
        if mlflow.active_run() is None:  # pyright: ignore[reportAttributeAccessIssue]
            return False
        mlflow.set_tag("lab.prompt_sha", prompt.sha256)  # pyright: ignore[reportAttributeAccessIssue]
        return True
    except Exception:
        return False
