"""Episodic memory store — Phase 1 E of the 2026-06-18 agent-build plan.

.. warning::

   **EXPERIMENTAL (CF-09, 2026-07-16).** This module is the *foundation*
   for ADR-030 episodic memory, not a validated production memory. Do not
   describe it as "vector-validated" or ship a deployable claim on top of
   episodic recall. Concretely, relative to the ADR-030 "required from day
   one" promises, the following are **not implemented**:

   * **Semantic dedup** — :func:`remember` does *exact* SHA-256 hash dedup
     only; the cosine-> 0.95 similarity dedup is unimplemented
     (``dedup_threshold`` is inert).
   * **Utility-score eviction** — :func:`evict_older_than` is *age-based*;
     the 10k-row soft cap + lowest-utility-decile (``0.7*recency +
     0.3*retrieval_count``) policy is unimplemented, and ``retrieval_count``
     is not maintained by :func:`recall`.
   * **Private-actor isolation** — there is no ``PRIVATE_ACTORS`` /
     separately-permissioned-schema enforcement; all agents share one table.
   * **Embedding pin** — the default RAG embedder emits a 4096-dim vector
     that does not fit the 1024-dim column, so the **production default
     path stores ``embedding=NULL`` and recall degrades to substring
     ``LIKE``**. Semantic recall only happens when a caller injects a
     dim-matching ``embed_fn``. The embedding-model meta pin is a follow-up.

   Formal validation is EXP-042 (parked; a 5-task integration validation is
   the pre-registered next step). The plumbing is exercised by
   ``scripts/exp042_episodic_validation.py`` on a fixture; the full
   model-backed run is a named pending item. See :data:`EXPERIMENTAL`.

Lands the ADR-030 pgvector-backed trajectory + reflection store.
Long-horizon agents, BDI scaffolds, Voyager-style skill libraries, and
Reflexion (ADR-031) all share one missing primitive: persistent
trajectory memory that outlives a single run and is queryable by
similarity. ``lab.platform.memory_store`` is that primitive.

Contract:

* :class:`EpisodicEntry` — Pydantic envelope for a remembered episode.
* :func:`remember` — insert a new episode. Auto-embeds via the lab's
  existing embedder (``lab.rag.embedder.embed_texts``); soft-degrades
  to ``embedding=NULL`` when the embedder is unreachable or returns a
  wrong-dim vector. SHA-256 dedup against the same ``(agent, role)``.
* :func:`recall` — fetch the top-k entries for ``agent`` by cosine
  similarity to ``query``. Soft-degrades to text-LIKE search when the
  embedder is unreachable.
* :func:`retire` — soft-delete a single episode by id.
* :func:`evict_older_than` — soft-delete every entry for ``agent`` older
  than ``days``; returns the count retired.

Complex reflection/curation logic (utility-score eviction, Reflexion
self-critique loop) lands in Phase 2 / EXP-042. This module is the
foundation those phases build on.

The module is import-side-effect free — no DB connection happens at
import time.
"""

from __future__ import annotations

import hashlib
import logging
import re
from collections.abc import Callable
from datetime import datetime
from typing import Any, Literal

import psycopg
from psycopg.types.json import Json
from pydantic import BaseModel, ConfigDict, Field

from lab.core.settings import get_settings

logger = logging.getLogger(__name__)

#: Maturity marker (CF-09). ``True`` means: foundation only, NOT validated
#: production memory. Semantic dedup, utility-score eviction, private-actor
#: isolation, and the embedding pin are unimplemented; the production default
#: recall path is lexical (substring ``LIKE``), not vector. See the module
#: docstring and ADR-030. A deployable claim MUST NOT rest on episodic recall
#: while this is ``True``.
EXPERIMENTAL = True

EpisodicRole = Literal["observation", "reflection", "plan", "failure"]

#: Vector width expected by the ``episodic.embedding`` column (ADR-030
#: §Decision). The lab's default Ollama embedder produces a wider vector
#: (qwen3-embedding:8b-q8_0 → 4096); we treat a dim mismatch the same as
#: the embedder being unreachable — store NULL, fall back to text search.
EMBEDDING_DIM = 1024

#: Embed-fn signature for soft-degradation. Callers may pass their own
#: (tests do; the production path calls :func:`_default_embed`).
EmbedFn = Callable[[str], list[float] | None]


class EpisodicEntry(BaseModel):
    """A single remembered episode.

    Fields:

    * ``episodic_id`` — DB row id; ``None`` for unwritten entries.
    * ``agent`` — LAR actor name (e.g. ``"scout"``, ``"voyager"``).
    * ``role`` — one of ``observation`` | ``reflection`` | ``plan`` |
      ``failure``. ADR-030 sketches ``action`` / ``skill`` too; the
      Phase 1 E foundation pins the four roles the agent-build plan
      requires, and the column is open for additions.
    * ``content`` — the summarised episode text.
    * ``metadata`` — JSONB bag (trace_id, retrieval_count, reflection
      pointer per ADR-031, …).
    * ``created_at`` — UTC timestamp; populated by the DB on insert.
    """

    model_config = ConfigDict(frozen=False, arbitrary_types_allowed=True)

    episodic_id: int | None = None
    agent: str
    role: EpisodicRole
    content: str
    metadata: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime | None = None


# --- Helpers --------------------------------------------------------------- #


_WHITESPACE_RE = re.compile(r"\s+")


def _normalize_for_hash(content: str) -> str:
    """Whitespace-collapsed, lowercased content. Used for dedup hashing."""
    return _WHITESPACE_RE.sub(" ", content.strip().lower())


def dedup_hash(content: str) -> str:
    """SHA-256 of normalised ``content``. Stable across whitespace edits."""
    return hashlib.sha256(_normalize_for_hash(content).encode("utf-8")).hexdigest()


def _default_embed(text: str) -> list[float] | None:
    """Embed ``text`` via ``lab.rag.embedder``. Returns ``None`` on any
    failure (network, model dim mismatch, import error) so :func:`remember`
    soft-degrades to ``embedding=NULL``.
    """
    try:
        from lab.rag.embedder import embed_texts

        result = embed_texts([text], use_cache=False)
    except Exception as exc:  # pragma: no cover — exercised by the soft-degrade test
        logger.debug("memory_store: embedder unreachable (%s); falling back", exc)
        return None
    if not result.vectors:
        return None
    vec = result.vectors[0]
    if len(vec) != EMBEDDING_DIM:
        logger.debug(
            "memory_store: embedder dim %d != %d; falling back to text search",
            len(vec),
            EMBEDDING_DIM,
        )
        return None
    return list(vec)


def _format_vector(vec: list[float]) -> str:
    """pgvector text format: ``[0.1,0.2,...]``."""
    return "[" + ",".join(repr(float(x)) for x in vec) + "]"


class _MissingExtensionError(RuntimeError):
    """Raised when pgvector is not installed on the connected DB."""


def _wrap_pgvector_error(exc: psycopg.Error) -> Exception:
    msg = str(exc).lower()
    if 'type "vector" does not exist' in msg or 'extension "vector"' in msg:
        return _MissingExtensionError(
            "pgvector extension missing on this DB. Apply migration "
            "014_episodic_memory.sql before using lab.platform.memory_store."
        )
    return exc


# --- Public API ------------------------------------------------------------ #


def remember(
    entry: EpisodicEntry,
    *,
    embed_fn: EmbedFn | None = None,
    dedup_threshold: float = 0.95,
    conn: psycopg.Connection[Any] | None = None,
) -> int:
    """Persist ``entry`` and return its ``episodic_id``.

    Embedding is computed with ``embed_fn`` (defaults to
    :func:`_default_embed`). When the embedder is unreachable or returns
    a wrong-dim vector, the row is stored with ``embedding=NULL`` and
    :func:`recall` falls back to text-LIKE search.

    Dedup: SHA-256 of the whitespace-collapsed, lowercased content. If a
    live row with the same ``(agent, role, dedup_hash)`` already exists,
    the existing row's id is returned and no new row is written.

    ``dedup_threshold`` is reserved for the Phase 2 embedding-similarity
    dedup (ADR-030 §"Dedup — cosine > 0.95"); the foundation lands the
    exact-match path only.
    """
    embed_fn = embed_fn or _default_embed
    h = dedup_hash(entry.content)

    own_conn = conn is None
    if own_conn:
        conn = psycopg.connect(get_settings().pg_dsn)
    assert conn is not None  # for type checkers
    try:
        with conn.cursor() as cur:
            try:
                cur.execute(
                    "SELECT episodic_id FROM episodic "
                    "WHERE agent=%s AND role=%s AND dedup_hash=%s "
                    "AND retired_at IS NULL "
                    "ORDER BY episodic_id LIMIT 1",
                    (entry.agent, entry.role, h),
                )
            except psycopg.Error as exc:
                raise _wrap_pgvector_error(exc) from exc
            existing = cur.fetchone()
            if existing is not None:
                if own_conn:
                    conn.commit()
                return int(existing[0])

            vec = embed_fn(entry.content)
            embedding_param = _format_vector(vec) if vec is not None else None
            try:
                cur.execute(
                    "INSERT INTO episodic "
                    "(agent, role, content, embedding, metadata, dedup_hash) "
                    "VALUES (%s, %s, %s, %s, %s, %s) "
                    "RETURNING episodic_id",
                    (
                        entry.agent,
                        entry.role,
                        entry.content,
                        embedding_param,
                        Json(entry.metadata or {}),
                        h,
                    ),
                )
            except psycopg.Error as exc:
                raise _wrap_pgvector_error(exc) from exc
            row = cur.fetchone()
            assert row is not None
            new_id = int(row[0])
        conn.commit()
        return new_id
    finally:
        if own_conn:
            conn.close()


def recall(
    agent: str,
    query: str,
    *,
    k: int = 5,
    embed_fn: EmbedFn | None = None,
    role_filter: EpisodicRole | list[EpisodicRole] | None = None,
    conn: psycopg.Connection[Any] | None = None,
) -> list[EpisodicEntry]:
    """Return up to ``k`` live entries for ``agent`` ranked by relevance.

    When ``embed_fn`` produces a valid vector, ranks by cosine distance on
    the ``embedding`` column. When it returns ``None``, falls back to a
    case-insensitive substring match on ``content`` (text-LIKE search).

    Retired entries (``retired_at IS NOT NULL``) are excluded.
    """
    embed_fn = embed_fn or _default_embed
    if isinstance(role_filter, str):
        role_filter = [role_filter]

    own_conn = conn is None
    if own_conn:
        conn = psycopg.connect(get_settings().pg_dsn)
    assert conn is not None
    try:
        with conn.cursor() as cur:
            vec = embed_fn(query)
            params: list[Any]
            sql: str
            role_clause = ""
            if role_filter:
                role_clause = " AND role = ANY(%s)"

            if vec is not None:
                vec_text = _format_vector(vec)
                sql = (
                    "SELECT episodic_id, agent, role, content, metadata, created_at "
                    "FROM episodic "
                    "WHERE agent=%s AND retired_at IS NULL"
                    + role_clause
                    + " ORDER BY embedding <=> %s LIMIT %s"
                )
                params = [agent]
                if role_filter:
                    params.append(list(role_filter))
                params.extend([vec_text, k])
            else:
                like = f"%{query.lower()}%"
                sql = (
                    "SELECT episodic_id, agent, role, content, metadata, created_at "
                    "FROM episodic "
                    "WHERE agent=%s AND retired_at IS NULL "
                    "AND LOWER(content) LIKE %s"
                    + role_clause
                    + " ORDER BY created_at DESC LIMIT %s"
                )
                params = [agent, like]
                if role_filter:
                    params.append(list(role_filter))
                params.append(k)

            try:
                cur.execute(sql, tuple(params))
            except psycopg.Error as exc:
                raise _wrap_pgvector_error(exc) from exc
            rows = cur.fetchall()
    finally:
        if own_conn:
            conn.close()

    return [
        EpisodicEntry(
            episodic_id=int(r[0]),
            agent=str(r[1]),
            role=r[2],
            content=str(r[3]),
            metadata=dict(r[4]) if r[4] else {},
            created_at=r[5],
        )
        for r in rows
    ]


def retire(
    episodic_id: int,
    *,
    conn: psycopg.Connection[Any] | None = None,
) -> None:
    """Soft-delete the entry by setting ``retired_at = now()``."""
    own_conn = conn is None
    if own_conn:
        conn = psycopg.connect(get_settings().pg_dsn)
    assert conn is not None
    try:
        with conn.cursor() as cur:
            cur.execute(
                "UPDATE episodic SET retired_at = now() "
                "WHERE episodic_id = %s AND retired_at IS NULL",
                (episodic_id,),
            )
        conn.commit()
    finally:
        if own_conn:
            conn.close()


def evict_older_than(
    agent: str,
    days: int,
    *,
    conn: psycopg.Connection[Any] | None = None,
) -> int:
    """Retire every live entry for ``agent`` created more than ``days`` ago.

    Returns the count of rows retired. Uses soft-delete (retired_at) so
    the row can still be cross-trace-audited; ADR-030 §"Eviction" calls
    out the soft-cap policy explicitly.
    """
    own_conn = conn is None
    if own_conn:
        conn = psycopg.connect(get_settings().pg_dsn)
    assert conn is not None
    try:
        with conn.cursor() as cur:
            cur.execute(
                "UPDATE episodic SET retired_at = now() "
                "WHERE agent = %s AND retired_at IS NULL "
                "AND created_at < (now() - make_interval(days => %s)) "
                "RETURNING episodic_id",
                (agent, days),
            )
            retired = cur.fetchall()
        conn.commit()
        return len(retired)
    finally:
        if own_conn:
            conn.close()
