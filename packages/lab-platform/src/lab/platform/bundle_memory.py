"""Durable per-Bundle (per-agent) long-term memory — Wave-4 "Memory subsystem".

A deployed Agent-System Bundle (ADR-079) needs somewhere to keep what it has
learned about the world and its user *across every session and every run*:
standing facts, user preferences, and long-lived context. This module is that
store — a typed API over the Postgres ``bundle_memory`` table (migration
``032_bundle_memory.sql``), scoped to the Bundle identity that owns each memory.

It is deliberately a THIRD kind of memory, sibling to (not a replacement for):

* :mod:`lab.platform.agent_memory` — ephemeral working/session memory (Valkey
  TTL + filesystem), keyed by ``(body, session_id)``. Dies with the session.
* :mod:`lab.platform.memory_store` — episodic *trajectory* memory (ADR-030):
  "I tried X for goal Y, verifier rejected it because Z", keyed by a LAR actor.

``bundle_memory`` is durable long-term semantic memory keyed by the **Bundle
identity** — the thing a deployed agent *is*.

Scoping = isolation
-------------------
Every memory carries a ``scope`` string and every read/write filters
``WHERE scope = %s``. There is no API path that omits the scope predicate, so
agent A can never read agent B's memories. Derive the scope from a Bundle with
:func:`scope_for_bundle`:

* ``granularity="name"`` (default) → ``"bundle:<name>"`` — durable memory that
  a re-certified new *version* of the same logical agent inherits.
* ``granularity="digest"`` → the Bundle's ``sha256:…`` content address — strict
  per-immutable-Bundle isolation (a new version starts with empty memory).

Semantic recall (optional, real by default)
-------------------------------------------
:meth:`BundleMemory.remember` embeds content via :mod:`lab.rag.embedder` and
stores the **native-width** vector in an undimensioned ``vector`` column,
pinning the model id in ``embed_model``. :meth:`BundleMemory.recall` embeds the
query and ranks by exact cosine distance over the scope's rows *that share the
query's embedding model* (the drift guard). When the embedder is unreachable it
soft-degrades to a lexical + recency search — never a hard failure. This avoids
the ``014_episodic_memory`` fixed-``vector(1024)`` trap where the 4096-dim
production embedder degraded every recall to substring search.

The module is import-side-effect free: no DB connection at import time.
"""

from __future__ import annotations

import hashlib
import logging
import re
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import Any, Literal, Protocol, runtime_checkable

import psycopg
from psycopg.types.json import Json
from pydantic import BaseModel, ConfigDict, Field

from lab.core.pg_pool import pg_connection

logger = logging.getLogger(__name__)

#: The durable-memory kinds a deployed agent keeps. ``fact`` = something true
#: about the world/task; ``preference`` = a user's standing choice (usually
#: carries a ``key``); ``context`` = long-lived situational background.
MemoryKind = Literal["fact", "preference", "context"]

#: Embed-fn contract: text -> ``(vector, model_id)`` or ``None`` to store no
#: embedding (and fall back to lexical recall). Tests inject deterministic ones;
#: the production path uses :func:`_default_embed`.
EmbedFn = Callable[[str], tuple[list[float], str] | None]

#: Migration that provisions the backing table (used by :func:`ensure_schema`).
MIGRATION_FILENAME = "032_bundle_memory.sql"


@runtime_checkable
class _BundleLike(Protocol):
    """Structural view of an Agent-System Bundle sufficient to scope memory.

    Declared structurally (not imported from ``lab.heddle``) so this
    ``lab.platform`` module never takes an upward ADR-017 DAG edge on
    ``lab.heddle``. Any object exposing ``name`` and ``address`` fits.
    """

    @property
    def name(self) -> str: ...

    @property
    def address(self) -> str: ...


def scope_for_bundle(
    bundle: _BundleLike,
    *,
    granularity: Literal["name", "digest"] = "name",
) -> str:
    """Return the memory ``scope`` string for a Bundle.

    ``name`` (default) → ``"bundle:<name>"``: durable memory shared across
    re-certified versions of the same logical agent. ``digest`` → the Bundle's
    sealed ``sha256:…`` address: strict per-immutable-Bundle isolation.

    The two namespaces are kept provably disjoint: a digest scope must start
    with ``sha256:`` (Bundle addresses always do) so it can never collide with a
    ``bundle:<name>`` scope.
    """
    if granularity == "digest":
        address = bundle.address
        if not address.startswith("sha256:"):
            raise ValueError(
                f"digest scope must be a sha256:… content address, got {address!r} — "
                "refusing to risk a collision with the bundle:<name> namespace"
            )
        return address
    name = bundle.name
    if not name:
        raise ValueError("bundle has an empty name; cannot derive a memory scope")
    return f"bundle:{name}"


class Memory(BaseModel):
    """A single durable memory row."""

    model_config = ConfigDict(frozen=False, arbitrary_types_allowed=True)

    memory_id: int | None = None
    scope: str
    kind: MemoryKind = "fact"
    key: str | None = None
    content: str
    metadata: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime | None = None
    updated_at: datetime | None = None


class RecallResult(list["Memory"]):
    """A recall hit list plus recall-quality telemetry.

    Behaves as a plain ``list[Memory]`` (indexing / iteration / ``len`` /
    equality), so callers that only want the memories are unaffected. The extra
    fields make semantic degradation *visible* rather than silent (R1):

    * ``out_of_space_count`` — how many returned rows fell OUTSIDE the query's
      embedding space (a different/upgraded ``embed_model`` or a NULL embedding)
      and were surfaced by the lexical+recency top-up instead of by cosine.
      A non-zero value means "some of these hits were not semantically ranked".
    * ``in_space_count`` — the length of the cosine-ranked prefix.
    """

    out_of_space_count: int
    in_space_count: int

    def __init__(
        self,
        items: list[Memory],
        *,
        out_of_space_count: int = 0,
        in_space_count: int | None = None,
    ) -> None:
        super().__init__(items)
        self.out_of_space_count = out_of_space_count
        self.in_space_count = (
            in_space_count if in_space_count is not None else len(items) - out_of_space_count
        )


# --- Helpers --------------------------------------------------------------- #


_WHITESPACE_RE = re.compile(r"\s+")


def _normalize_for_hash(content: str) -> str:
    return _WHITESPACE_RE.sub(" ", content.strip().lower())


def dedup_hash(content: str) -> str:
    """SHA-256 of whitespace-collapsed, lowercased ``content``."""
    return hashlib.sha256(_normalize_for_hash(content).encode("utf-8")).hexdigest()


def _default_embed(text: str) -> tuple[list[float], str] | None:
    """Embed ``text`` via ``lab.rag.embedder``, returning ``(vector, model)``.

    Returns ``None`` on any failure (network, import, empty result) so the
    caller soft-degrades to ``embedding=NULL`` + lexical recall.
    """
    try:
        from lab.rag.embedder import embed_texts

        result = embed_texts([text], use_cache=True)
    except Exception as exc:  # pragma: no cover - exercised by the soft-degrade test
        logger.debug("bundle_memory: embedder unreachable (%s); storing no embedding", exc)
        return None
    if not result.vectors or not result.vectors[0]:
        return None
    return list(result.vectors[0]), result.model


def _format_vector(vec: list[float]) -> str:
    """pgvector text literal: ``[0.1,0.2,...]``."""
    return "[" + ",".join(repr(float(x)) for x in vec) + "]"


def _require_scope(scope: str) -> None:
    if not scope or not scope.strip():
        raise ValueError("bundle_memory operations require a non-empty scope (isolation key)")


def _row_to_memory(row: tuple[Any, ...]) -> Memory:
    return Memory(
        memory_id=int(row[0]),
        scope=str(row[1]),
        kind=row[2],
        key=row[3],
        content=str(row[4]),
        metadata=dict(row[5]) if row[5] else {},
        created_at=row[6],
        updated_at=row[7],
    )


_SELECT_COLS = "memory_id, scope, kind, key, content, metadata, created_at, updated_at"


def ensure_schema() -> None:
    """Apply ``032_bundle_memory.sql`` idempotently (self-provision).

    Execs the migration in autocommit so its embedded ``BEGIN/COMMIT`` behaves
    as under psql. Every statement is ``IF NOT EXISTS`` / guarded, so this is
    safe to call repeatedly and concurrently. Mirrors
    :func:`lab.heddle.bundle._pg_store.ensure_schema`.
    """
    import lab.core
    from lab.core.settings import get_settings

    migration = Path(lab.core.__file__).resolve().parent.parent / "migrations" / MIGRATION_FILENAME
    sql_text = migration.read_text()
    with psycopg.connect(get_settings().pg_dsn, autocommit=True) as conn:
        conn.execute(sql_text)  # pyright: ignore[reportArgumentType, reportCallIssue]


# --- The store ------------------------------------------------------------- #


class BundleMemory:
    """Durable long-term memory for one Bundle/agent scope.

    Construct with an explicit ``scope`` string, or from a Bundle::

        mem = BundleMemory.for_bundle(bundle)              # scope = "bundle:<name>"
        mem = BundleMemory.for_bundle(bundle, granularity="digest")
        mem = BundleMemory("bundle:research_assistant")    # explicit

    Every method operates ONLY within ``self.scope`` — the isolation guarantee.
    Pass ``embed_fn`` to override embedding (tests inject deterministic vectors);
    the default embeds via :mod:`lab.rag.embedder` and soft-degrades on failure.
    """

    def __init__(self, scope: str, *, embed_fn: EmbedFn | None = None) -> None:
        _require_scope(scope)
        self.scope = scope
        self._embed_fn: EmbedFn = embed_fn or _default_embed

    @classmethod
    def for_bundle(
        cls,
        bundle: _BundleLike,
        *,
        granularity: Literal["name", "digest"] = "name",
        embed_fn: EmbedFn | None = None,
    ) -> BundleMemory:
        """Build a store scoped to ``bundle`` (see :func:`scope_for_bundle`)."""
        return cls(scope_for_bundle(bundle, granularity=granularity), embed_fn=embed_fn)

    # ----- write ------------------------------------------------------------ #

    def remember(
        self,
        content: str,
        *,
        kind: MemoryKind = "fact",
        key: str | None = None,
        metadata: dict[str, Any] | None = None,
        conn: psycopg.Connection[Any] | None = None,
    ) -> int:
        """Persist a memory and return its ``memory_id``.

        Semantics (both paths are a single atomic statement — safe under
        concurrent writers, no check-then-act race):

        * **Keyed** (``key`` given) — UPSERT via ``INSERT … ON CONFLICT
          (scope, kind, key) DO UPDATE``: an existing live row for
          ``(scope, kind, key)`` is updated in place (content, embedding,
          metadata, ``updated_at``); its id is returned. The natural shape for
          an evolving preference ("tone" → "concise").
        * **Keyless** — exact-content dedup via ``INSERT … ON CONFLICT
          (scope, kind, dedup_hash) DO NOTHING``: a live row with the same
          normalized content is never duplicated (enforced by the partial
          UNIQUE index, so two racing writers still collapse to one row); on
          conflict the existing row's id is re-selected and returned.

        Embedding is computed via the store's ``embed_fn`` and stored at native
        width with its model pinned; on embedder failure the row stores
        ``embedding=NULL`` and is recalled lexically.
        """
        content = content.strip()
        if not content:
            raise ValueError("cannot remember empty content")
        h = dedup_hash(content)
        embedded = self._embed_fn(content)
        emb_param = _format_vector(embedded[0]) if embedded is not None else None
        emb_model = embedded[1] if embedded is not None else None
        meta = Json(metadata or {})

        with _conn_ctx(conn) as (cur, commit):
            if key is not None:
                # Atomic UPSERT keyed on the partial-unique (scope,kind,key) index.
                cur.execute(
                    "INSERT INTO bundle_memory "
                    "(scope, kind, key, content, embedding, embed_model, metadata, dedup_hash) "
                    "VALUES (%s, %s, %s, %s, %s, %s, %s, %s) "
                    "ON CONFLICT (scope, kind, key) WHERE retired_at IS NULL AND key IS NOT NULL "
                    "DO UPDATE SET content=EXCLUDED.content, embedding=EXCLUDED.embedding, "
                    "  embed_model=EXCLUDED.embed_model, metadata=EXCLUDED.metadata, "
                    "  dedup_hash=EXCLUDED.dedup_hash, updated_at=now() "
                    "RETURNING memory_id",
                    (self.scope, kind, key, content, emb_param, emb_model, meta, h),
                )
                row = cur.fetchone()
                assert row is not None
                new_id = int(row[0])
                commit()
                return new_id

            # Keyless: atomic dedup on the partial-unique (scope,kind,dedup_hash) index.
            cur.execute(
                "INSERT INTO bundle_memory "
                "(scope, kind, key, content, embedding, embed_model, metadata, dedup_hash) "
                "VALUES (%s, %s, NULL, %s, %s, %s, %s, %s) "
                "ON CONFLICT (scope, kind, dedup_hash) WHERE retired_at IS NULL AND key IS NULL "
                "DO NOTHING "
                "RETURNING memory_id",
                (self.scope, kind, content, emb_param, emb_model, meta, h),
            )
            row = cur.fetchone()
            if row is not None:
                new_id = int(row[0])
                commit()
                return new_id
            # Lost the dedup race (or a duplicate already existed): re-select it.
            cur.execute(
                "SELECT memory_id FROM bundle_memory "
                "WHERE scope=%s AND kind=%s AND dedup_hash=%s AND key IS NULL "
                "AND retired_at IS NULL "
                "ORDER BY memory_id LIMIT 1",
                (self.scope, kind, h),
            )
            existing = cur.fetchone()
            assert existing is not None
            commit()
            return int(existing[0])

    # ----- read ------------------------------------------------------------- #

    def recall(
        self,
        query: str,
        *,
        k: int = 5,
        kind: MemoryKind | None = None,
        conn: psycopg.Connection[Any] | None = None,
    ) -> RecallResult:
        """Return up to ``k`` memories for this scope most relevant to ``query``.

        When the query embeds successfully, ranks by exact cosine distance over
        rows that share the query's ``embed_model`` (the drift guard). Rows
        written under a *different* (e.g. upgraded) embedder id, or with a NULL
        embedding (written while the embedder was unreachable), are OUTSIDE that
        space and cannot be cosine-ranked — but they are not hidden: any budget
        left after the cosine hits is topped up with those out-of-space rows,
        ranked lexical-match-first then by recency, and appended below the
        cosine hits (R1). The returned :class:`RecallResult` reports
        ``out_of_space_count`` so this degradation is visible, never silent.

        When the query itself does not embed (embedder unreachable), falls back
        to a pure lexical + recency search. Retired rows are always excluded.
        """
        embedded = self._embed_fn(query)
        kind_clause = " AND kind=%s" if kind is not None else ""

        with _conn_ctx(conn) as (cur, _commit):
            if embedded is None:
                like = f"%{query.strip().lower()}%"
                lparams: list[Any] = [self.scope, like]
                if kind is not None:
                    lparams.append(kind)
                lparams.append(k)
                cur.execute(
                    f"SELECT {_SELECT_COLS} FROM bundle_memory "
                    f"WHERE scope=%s AND retired_at IS NULL AND LOWER(content) LIKE %s"
                    f"{kind_clause} "
                    f"ORDER BY updated_at DESC LIMIT %s",
                    tuple(lparams),
                )
                return RecallResult([_row_to_memory(r) for r in cur.fetchall()])

            # Vector path: cosine over the in-space rows (same embed_model).
            vec_text, model = _format_vector(embedded[0]), embedded[1]
            params: list[Any] = [self.scope, model]
            if kind is not None:
                params.append(kind)
            params.extend([vec_text, k])
            cur.execute(
                f"SELECT {_SELECT_COLS} FROM bundle_memory "
                f"WHERE scope=%s AND retired_at IS NULL "
                f"AND embedding IS NOT NULL AND embed_model=%s"
                f"{kind_clause} "
                f"ORDER BY embedding <=> %s LIMIT %s",
                tuple(params),
            )
            cosine = [_row_to_memory(r) for r in cur.fetchall()]

            topup: list[Memory] = []
            remaining = k - len(cosine)
            if remaining > 0:
                # Out-of-space complement: NULL embedding OR a different embed_model.
                # `embed_model IS DISTINCT FROM model` captures both (we always store
                # embedding + embed_model together), so this set is disjoint from the
                # cosine hits — no row is returned twice.
                like = f"%{query.strip().lower()}%"
                tparams: list[Any] = [self.scope, model]
                if kind is not None:
                    tparams.append(kind)
                tparams.extend([like, remaining])
                cur.execute(
                    f"SELECT {_SELECT_COLS} FROM bundle_memory "
                    f"WHERE scope=%s AND retired_at IS NULL "
                    f"AND embed_model IS DISTINCT FROM %s"
                    f"{kind_clause} "
                    f"ORDER BY (LOWER(content) LIKE %s) DESC, updated_at DESC LIMIT %s",
                    tuple(tparams),
                )
                topup = [_row_to_memory(r) for r in cur.fetchall()]

        return RecallResult(cosine + topup, out_of_space_count=len(topup))

    def recent(
        self,
        *,
        k: int = 20,
        kind: MemoryKind | None = None,
        conn: psycopg.Connection[Any] | None = None,
    ) -> list[Memory]:
        """Return this scope's ``k`` most recently updated live memories."""
        kind_clause = " AND kind=%s" if kind is not None else ""
        params: list[Any] = [self.scope]
        if kind is not None:
            params.append(kind)
        params.append(k)
        with _conn_ctx(conn) as (cur, _commit):
            cur.execute(
                f"SELECT {_SELECT_COLS} FROM bundle_memory "
                f"WHERE scope=%s AND retired_at IS NULL"
                f"{kind_clause} "
                f"ORDER BY updated_at DESC LIMIT %s",
                tuple(params),
            )
            rows = cur.fetchall()
        return [_row_to_memory(r) for r in rows]

    def get(
        self,
        key: str,
        *,
        kind: MemoryKind = "preference",
        conn: psycopg.Connection[Any] | None = None,
    ) -> Memory | None:
        """Fetch the single live memory addressed by a stable ``key``."""
        with _conn_ctx(conn) as (cur, _commit):
            cur.execute(
                f"SELECT {_SELECT_COLS} FROM bundle_memory "
                f"WHERE scope=%s AND kind=%s AND key=%s AND retired_at IS NULL "
                f"LIMIT 1",
                (self.scope, kind, key),
            )
            row = cur.fetchone()
        return _row_to_memory(row) if row is not None else None

    # ----- delete ----------------------------------------------------------- #

    def forget(
        self,
        memory_id: int,
        *,
        conn: psycopg.Connection[Any] | None = None,
    ) -> bool:
        """Soft-delete one memory (scoped). Returns True if a row was retired."""
        with _conn_ctx(conn) as (cur, commit):
            cur.execute(
                "UPDATE bundle_memory SET retired_at=now() "
                "WHERE memory_id=%s AND scope=%s AND retired_at IS NULL",
                (memory_id, self.scope),
            )
            n = cur.rowcount
            commit()
        return n > 0

    def forget_key(
        self,
        key: str,
        *,
        kind: MemoryKind = "preference",
        conn: psycopg.Connection[Any] | None = None,
    ) -> bool:
        """Soft-delete the live memory addressed by ``key`` (scoped)."""
        with _conn_ctx(conn) as (cur, commit):
            cur.execute(
                "UPDATE bundle_memory SET retired_at=now() "
                "WHERE scope=%s AND kind=%s AND key=%s AND retired_at IS NULL",
                (self.scope, kind, key),
            )
            n = cur.rowcount
            commit()
        return n > 0


# --- Connection plumbing --------------------------------------------------- #


_Cursor = psycopg.Cursor[Any]
_Commit = Callable[[], None]


@contextmanager
def _conn_ctx(conn: psycopg.Connection[Any] | None) -> Iterator[tuple[_Cursor, _Commit]]:
    """Yield ``(cursor, commit)``.

    With a caller-supplied ``conn`` the caller owns the transaction, so
    ``commit`` is a no-op and the connection is never closed here. Without one,
    a pooled connection is checked out and ``commit`` commits on the write paths
    (mirrors the ``memory_store`` own-conn convention, but pooled).
    """
    if conn is None:
        with pg_connection() as owned, owned.cursor() as cur:
            yield cur, owned.commit
    else:
        with conn.cursor() as cur:
            yield cur, (lambda: None)


__all__ = [
    "BundleMemory",
    "EmbedFn",
    "Memory",
    "MemoryKind",
    "RecallResult",
    "dedup_hash",
    "ensure_schema",
    "scope_for_bundle",
]
