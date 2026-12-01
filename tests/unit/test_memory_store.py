"""Tests for ``lab.platform.memory_store`` — episodic memory store (ADR-030).

Phase 1 E of the 2026-06-18 agent-build plan. Covers:

1. Round-trip: remember → recall by query returns the entry.
2. Dedup: same content twice → second remember returns the first id;
   no second row is written.
3. Retire: retired entries don't appear in recall.
4. Eviction: ``evict_older_than(agent, days=30)`` retires N rows and
   returns N.
5. Soft-degrade: embedder returning ``None`` falls back to text-LIKE
   recall.
6. ``EpisodicBody`` wrapper: inner body receives a ``prior_memory``
   kwarg and its output is recorded.

Pure in-process; no live DB, no embedder calls, no network.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from lab.bodies.episodic import EpisodicBody
from lab.platform.memory_store import (
    EpisodicEntry,
    dedup_hash,
    evict_older_than,
    recall,
    remember,
    retire,
)

# --- Fake psycopg conn that emulates the episodic table ------------------- #


class _Row:
    """Minimal episodic row record used by the fake cursor."""

    __slots__ = (
        "agent",
        "content",
        "created_at",
        "dedup_hash",
        "embedding",
        "episodic_id",
        "metadata",
        "retired_at",
        "role",
    )

    def __init__(
        self,
        episodic_id: int,
        agent: str,
        role: str,
        content: str,
        embedding: str | None,
        metadata: dict[str, Any],
        created_at: datetime,
        retired_at: datetime | None,
        dedup_hash: str,
    ) -> None:
        self.episodic_id = episodic_id
        self.agent = agent
        self.role = role
        self.content = content
        self.embedding = embedding
        self.metadata = metadata
        self.created_at = created_at
        self.retired_at = retired_at
        self.dedup_hash = dedup_hash


class _FakeCursor:
    def __init__(self, conn: _FakeConn) -> None:
        self._conn = conn
        self._result: list[tuple[Any, ...]] = []

    def __enter__(self) -> _FakeCursor:
        return self

    def __exit__(self, *exc: object) -> None:
        return None

    def execute(self, sql: str, params: tuple[Any, ...] = ()) -> None:
        sql_norm = " ".join(sql.split())
        # --- dedup lookup ------------------------------------------------ #
        if sql_norm.startswith("SELECT episodic_id FROM episodic WHERE agent="):
            agent, role, h = params
            self._result = [
                (r.episodic_id,)
                for r in self._conn.rows
                if r.agent == agent
                and r.role == role
                and r.dedup_hash == h
                and r.retired_at is None
            ][:1]
            return
        # --- insert ------------------------------------------------------ #
        if sql_norm.startswith("INSERT INTO episodic"):
            agent, role, content, embedding, metadata, h = params
            new_id = len(self._conn.rows) + 1
            row = _Row(
                episodic_id=new_id,
                agent=agent,
                role=role,
                content=content,
                embedding=embedding,
                metadata=getattr(metadata, "obj", metadata) or {},
                created_at=datetime.now(tz=UTC),
                retired_at=None,
                dedup_hash=h,
            )
            self._conn.rows.append(row)
            self._result = [(new_id,)]
            return
        # --- vector recall ---------------------------------------------- #
        if sql_norm.startswith(
            "SELECT episodic_id, agent, role, content, metadata, created_at "
            "FROM episodic WHERE agent="
        ):
            # Two flavours: vector (ORDER BY embedding <=>) and text LIKE.
            if "embedding <=>" in sql_norm and "ANY(%s)" in sql_norm:
                agent, role_list, _vec, k = params
                candidates = [
                    r
                    for r in self._conn.rows
                    if r.agent == agent and r.retired_at is None and r.role in set(role_list)
                ]
            elif "embedding <=>" in sql_norm:
                agent, _vec, k = params
                candidates = [
                    r for r in self._conn.rows if r.agent == agent and r.retired_at is None
                ]
            elif "LIKE %s" in sql_norm and "ANY(%s)" in sql_norm:
                agent, like, role_list, k = params
                needle = like.strip("%")
                candidates = [
                    r
                    for r in self._conn.rows
                    if r.agent == agent
                    and r.retired_at is None
                    and needle in r.content.lower()
                    and r.role in set(role_list)
                ]
                candidates.sort(key=lambda r: r.created_at, reverse=True)
            else:  # LIKE without role filter
                agent, like, k = params
                needle = like.strip("%")
                candidates = [
                    r
                    for r in self._conn.rows
                    if r.agent == agent and r.retired_at is None and needle in r.content.lower()
                ]
                candidates.sort(key=lambda r: r.created_at, reverse=True)
            self._result = [
                (
                    r.episodic_id,
                    r.agent,
                    r.role,
                    r.content,
                    r.metadata,
                    r.created_at,
                )
                for r in candidates[:k]
            ]
            return
        # --- retire (by id) --------------------------------------------- #
        if sql_norm.startswith("UPDATE episodic SET retired_at = now() WHERE episodic_id ="):
            (episodic_id,) = params
            for r in self._conn.rows:
                if r.episodic_id == episodic_id and r.retired_at is None:
                    r.retired_at = datetime.now(tz=UTC)
            self._result = []
            return
        # --- evict_older_than ------------------------------------------- #
        if sql_norm.startswith("UPDATE episodic SET retired_at = now() WHERE agent ="):
            agent, days = params
            cutoff = datetime.now(tz=UTC) - timedelta(days=days)
            retired_ids: list[tuple[int]] = []
            for r in self._conn.rows:
                if r.agent == agent and r.retired_at is None and r.created_at < cutoff:
                    r.retired_at = datetime.now(tz=UTC)
                    retired_ids.append((r.episodic_id,))
            self._result = retired_ids
            return
        raise AssertionError(f"unexpected SQL: {sql_norm}")

    def fetchone(self) -> tuple[Any, ...] | None:
        return self._result[0] if self._result else None

    def fetchall(self) -> list[tuple[Any, ...]]:
        return list(self._result)


class _FakeConn:
    def __init__(self) -> None:
        self.rows: list[_Row] = []
        self.commits = 0

    def cursor(self) -> _FakeCursor:
        return _FakeCursor(self)

    def commit(self) -> None:
        self.commits += 1

    def close(self) -> None:
        return None

    def __enter__(self) -> _FakeConn:
        return self

    def __exit__(self, *exc: object) -> None:
        return None


@pytest.fixture
def fake_conn(monkeypatch: pytest.MonkeyPatch) -> _FakeConn:
    conn = _FakeConn()

    def _connect(*_a: Any, **_kw: Any) -> _FakeConn:
        return conn

    monkeypatch.setattr("lab.platform.memory_store.psycopg.connect", _connect)
    return conn


# --- 1. round-trip: remember → recall ------------------------------------ #


def test_remember_then_recall_returns_entry(fake_conn: _FakeConn) -> None:
    def stub_embed(_text: str) -> list[float]:
        return [0.1] * 1024

    entry = EpisodicEntry(
        agent="scout",
        role="observation",
        content="found long-horizon planning paper",
        metadata={"trace_id": "abc"},
    )
    rid = remember(entry, embed_fn=stub_embed)
    assert rid == 1

    hits = recall("scout", "long-horizon planning", k=5, embed_fn=stub_embed)
    assert len(hits) == 1
    assert hits[0].episodic_id == 1
    assert hits[0].content == "found long-horizon planning paper"
    assert hits[0].metadata == {"trace_id": "abc"}
    assert hits[0].agent == "scout"
    assert hits[0].role == "observation"


# --- 2. dedup ------------------------------------------------------------- #


def test_dedup_returns_existing_id_no_second_row(fake_conn: _FakeConn) -> None:
    def stub_embed(_text: str) -> list[float]:
        return [0.2] * 1024

    e = EpisodicEntry(agent="scout", role="observation", content="dedup me please")
    id1 = remember(e, embed_fn=stub_embed)
    id2 = remember(e, embed_fn=stub_embed)

    # Same content → same id, no new row.
    assert id1 == id2
    assert len(fake_conn.rows) == 1


def test_dedup_normalizes_whitespace_and_case() -> None:
    h1 = dedup_hash("Hello   World")
    h2 = dedup_hash("hello world")
    h3 = dedup_hash("  HELLO\tWORLD\n")
    assert h1 == h2 == h3


def test_dedup_distinguishes_different_roles(fake_conn: _FakeConn) -> None:
    def stub_embed(_text: str) -> list[float]:
        return [0.3] * 1024

    obs = EpisodicEntry(agent="scout", role="observation", content="same body different role")
    refl = EpisodicEntry(agent="scout", role="reflection", content="same body different role")
    id_obs = remember(obs, embed_fn=stub_embed)
    id_refl = remember(refl, embed_fn=stub_embed)
    assert id_obs != id_refl
    assert len(fake_conn.rows) == 2


# --- 3. retire ------------------------------------------------------------ #


def test_retire_hides_entry_from_recall(fake_conn: _FakeConn) -> None:
    def stub_embed(_text: str) -> list[float]:
        return [0.4] * 1024

    rid = remember(
        EpisodicEntry(agent="scout", role="observation", content="retire me"),
        embed_fn=stub_embed,
    )
    # Visible before retire.
    assert len(recall("scout", "retire", embed_fn=stub_embed)) == 1
    retire(rid)
    # Gone after retire.
    assert recall("scout", "retire", embed_fn=stub_embed) == []


# --- 4. eviction ---------------------------------------------------------- #


def test_evict_older_than_retires_old_rows(fake_conn: _FakeConn) -> None:
    def stub_embed(_text: str) -> list[float]:
        return [0.5] * 1024

    # Three rows: two old (45 days), one fresh.
    for i in range(3):
        remember(
            EpisodicEntry(agent="ops", role="observation", content=f"row-{i}"),
            embed_fn=stub_embed,
        )
    # Age the first two manually.
    fake_conn.rows[0].created_at = datetime.now(tz=UTC) - timedelta(days=45)
    fake_conn.rows[1].created_at = datetime.now(tz=UTC) - timedelta(days=45)

    n = evict_older_than("ops", days=30)
    assert n == 2

    # Only the fresh row survives.
    survivors = recall("ops", "row", embed_fn=stub_embed)
    assert len(survivors) == 1
    assert survivors[0].content == "row-2"


def test_evict_older_than_other_agent_unaffected(fake_conn: _FakeConn) -> None:
    def stub_embed(_text: str) -> list[float]:
        return [0.6] * 1024

    remember(
        EpisodicEntry(agent="ops", role="observation", content="ops row"),
        embed_fn=stub_embed,
    )
    remember(
        EpisodicEntry(agent="scout", role="observation", content="scout row"),
        embed_fn=stub_embed,
    )
    for r in fake_conn.rows:
        r.created_at = datetime.now(tz=UTC) - timedelta(days=99)

    n = evict_older_than("ops", days=30)
    assert n == 1
    # scout still alive
    assert len(recall("scout", "scout row", embed_fn=stub_embed)) == 1


# --- 5. soft-degrade: embedder returns None ------------------------------- #


def test_soft_degrade_falls_back_to_text_search(fake_conn: _FakeConn) -> None:
    def no_embed(_text: str) -> None:
        return None

    rid = remember(
        EpisodicEntry(
            agent="scout",
            role="observation",
            content="A unique observation about pgvector",
        ),
        embed_fn=no_embed,
    )
    assert rid == 1
    # Embedding stored as NULL.
    assert fake_conn.rows[0].embedding is None

    # Recall by substring works.
    hits = recall("scout", "pgvector", embed_fn=no_embed)
    assert len(hits) == 1
    assert hits[0].episodic_id == rid

    # Substring miss returns empty.
    assert recall("scout", "totally-different-term", embed_fn=no_embed) == []


def test_recall_role_filter(fake_conn: _FakeConn) -> None:
    def stub_embed(_text: str) -> list[float]:
        return [0.7] * 1024

    remember(
        EpisodicEntry(agent="scout", role="observation", content="obs body"),
        embed_fn=stub_embed,
    )
    remember(
        EpisodicEntry(agent="scout", role="reflection", content="refl body"),
        embed_fn=stub_embed,
    )
    only_refl = recall("scout", "body", embed_fn=stub_embed, role_filter="reflection")
    assert len(only_refl) == 1
    assert only_refl[0].role == "reflection"


# --- 6. EpisodicBody wrapper --------------------------------------------- #


def test_episodic_body_injects_prior_memory_and_records_output(
    fake_conn: _FakeConn,
) -> None:
    def stub_embed(_text: str) -> list[float]:
        return [0.8] * 1024

    # Seed one prior episode.
    remember(
        EpisodicEntry(
            agent="scout",
            role="observation",
            content="prior knowledge about Voyager",
        ),
        embed_fn=stub_embed,
    )

    seen: dict[str, Any] = {}

    def inner(prompt: str, *, prior_memory: list[EpisodicEntry]) -> str:
        seen["prompt"] = prompt
        seen["prior_memory"] = prior_memory
        return f"inner-response for {prompt}"

    body = EpisodicBody(
        agent="scout",
        inner=inner,
        k=5,
        embed_fn=stub_embed,
    )
    out = body("Voyager")

    # Inner saw the prompt + a non-empty prior_memory list.
    assert seen["prompt"] == "Voyager"
    assert len(seen["prior_memory"]) == 1
    assert seen["prior_memory"][0].content == "prior knowledge about Voyager"

    # Inner's output was recorded as a new observation episode.
    assert out == "inner-response for Voyager"
    contents = [r.content for r in fake_conn.rows]
    assert "inner-response for Voyager" in contents


# ---------------------------------------------------------------------------
# CF-09 — honest experimental scoping
# ---------------------------------------------------------------------------


def test_memory_store_is_marked_experimental() -> None:
    """The store must advertise EXPERIMENTAL so no deployable claim rests on it."""
    import lab.platform.memory_store as ms

    assert ms.EXPERIMENTAL is True


def test_episodic_body_is_marked_experimental() -> None:
    import lab.bodies.episodic as eb

    assert eb.EXPERIMENTAL is True


def test_default_embed_degrades_to_none_without_embedder() -> None:
    """The production default path: the 4096-dim RAG embedder does not fit the
    1024-dim column, so _default_embed returns None and recall goes lexical.

    We assert the dim-guard directly: a wrong-width vector yields None (the
    lexical-fallback trigger), which is the current production-default reality.
    """
    from types import SimpleNamespace
    from unittest.mock import patch

    import lab.platform.memory_store as ms

    res = SimpleNamespace(vectors=[[0.1] * 4096])  # 4096 != EMBEDDING_DIM (1024)
    with patch("lab.rag.embedder.embed_texts", return_value=res):
        assert ms._default_embed("anything") is None
