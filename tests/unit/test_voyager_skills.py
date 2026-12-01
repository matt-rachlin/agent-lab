"""Tests for ``lab.bodies.voyager_skills`` — learned procedural memory.

Phase 2 of the 2026-06-18 agent-build plan. Covers:

1. Remember + recall by task description (skill round-trip).
2. Dedup: same name + description → returns the existing row id.
3. Evolve: 3 failures below threshold → skill is left retired (no new row).
4. Evict stale: delegates to ``evict_older_than`` and counts retirements.
5. ``voyager_step`` end-to-end with a mocked ``llm_propose``.

Pure in-process; no live DB, no embedder, no network. Reuses the same
fake-psycopg conn shape as ``test_memory_store``.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from lab.bodies.voyager_skills import (
    Skill,
    SkillExecutionResult,
    VoyagerConfig,
    evict_stale,
    evolve_skill,
    recall_skills,
    remember_skill,
    voyager_step,
)

# --- Fake psycopg conn — mirrors tests/unit/test_memory_store.py --------- #


class _Row:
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
        if sql_norm.startswith("INSERT INTO episodic"):
            agent, role, content, embedding, metadata, h = params
            new_id = len(self._conn.rows) + 1
            self._conn.rows.append(
                _Row(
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
            )
            self._result = [(new_id,)]
            return
        if sql_norm.startswith(
            "SELECT episodic_id, agent, role, content, metadata, created_at "
            "FROM episodic WHERE agent="
        ):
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
            else:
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
        if sql_norm.startswith("UPDATE episodic SET retired_at = now() WHERE episodic_id ="):
            (episodic_id,) = params
            for r in self._conn.rows:
                if r.episodic_id == episodic_id and r.retired_at is None:
                    r.retired_at = datetime.now(tz=UTC)
            self._result = []
            return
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


def _stub_embed(_text: str) -> list[float]:
    """1024-dim ones; matches memory_store.EMBEDDING_DIM."""
    return [1.0] * 1024


# --- 1. remember + recall by task description --------------------------- #


def test_remember_then_recall_by_task_description(fake_conn: _FakeConn) -> None:
    skill = Skill(
        name="craft_pickaxe",
        description="Craft a pickaxe from sticks and stone in Minecraft",
        code="def craft_pickaxe(inv): ...",
    )
    rid = remember_skill(skill, agent="voyager", embed_fn=_stub_embed)
    assert rid == 1

    hits = recall_skills("craft a pickaxe", agent="voyager", k=5, embed_fn=_stub_embed)
    assert len(hits) == 1
    got = hits[0]
    assert got.name == "craft_pickaxe"
    assert got.description == "Craft a pickaxe from sticks and stone in Minecraft"
    assert got.code == "def craft_pickaxe(inv): ..."
    assert got.version == 1


# --- 2. dedup: same name + description -> existing row id -------------- #


def test_remember_skill_dedups_on_repeat(fake_conn: _FakeConn) -> None:
    skill = Skill(
        name="mine_wood",
        description="Chop a tree to get wood logs",
        code="def mine_wood(): ...",
    )
    id1 = remember_skill(skill, agent="voyager", embed_fn=_stub_embed)
    id2 = remember_skill(skill, agent="voyager", embed_fn=_stub_embed)
    assert id1 == id2
    assert len(fake_conn.rows) == 1


def test_recall_skips_non_skill_reflections(fake_conn: _FakeConn) -> None:
    """A plain reflection row (no ``metadata.type == 'voyager_skill'``)
    must not surface from ``recall_skills``."""
    from lab.platform.memory_store import EpisodicEntry, remember

    remember(
        EpisodicEntry(
            agent="voyager",
            role="reflection",
            content="plain reflection: today I learned",
            metadata={},
        ),
        embed_fn=_stub_embed,
    )
    remember_skill(
        Skill(
            name="mine_stone",
            description="plain reflection: but actually a skill",
            code="...",
        ),
        agent="voyager",
        embed_fn=_stub_embed,
    )

    hits = recall_skills("plain reflection", agent="voyager", embed_fn=_stub_embed)
    # Only the actual skill comes back; the bare reflection is filtered.
    assert len(hits) == 1
    assert hits[0].name == "mine_stone"


# --- 3. evolve: 3 failures below threshold -> retired ------------------ #


def test_evolve_skill_retires_after_three_failures_below_threshold(
    fake_conn: _FakeConn,
) -> None:
    skill = Skill(
        name="fight_zombie",
        description="Defeat a zombie with a sword",
        code="def fight(): ...",
    )
    rid = remember_skill(skill, agent="voyager", embed_fn=_stub_embed)

    cfg = VoyagerConfig(success_threshold=0.8)

    # Two failures: only 2 attempts, not yet enough for curation.
    current_id = rid
    for i in range(2):
        updated = evolve_skill(
            current_id,
            success=False,
            task_id=f"task-{i}",
            agent="voyager",
            config=cfg,
            embed_fn=_stub_embed,
        )
        # New row should exist (curation hasn't kicked in).
        live = recall_skills("fight zombie", agent="voyager", embed_fn=_stub_embed)
        assert len(live) == 1
        assert live[0].version == updated.version
        # Track the latest live id for the next iteration.
        current_id = next(r.episodic_id for r in fake_conn.rows if r.retired_at is None)

    # Third failure: 0/3 success, below 0.8 → retired (no new row).
    final = evolve_skill(
        current_id,
        success=False,
        task_id="task-2",
        agent="voyager",
        config=cfg,
        embed_fn=_stub_embed,
    )
    assert final.success_rate() == 0.0
    assert final.attempts() == 3
    # Nothing live remains.
    live = recall_skills("fight zombie", agent="voyager", embed_fn=_stub_embed)
    assert live == []


def test_evolve_skill_keeps_skill_above_threshold(fake_conn: _FakeConn) -> None:
    skill = Skill(
        name="cook_steak",
        description="Cook raw beef in a furnace",
        code="def cook(): ...",
    )
    rid = remember_skill(skill, agent="voyager", embed_fn=_stub_embed)
    cfg = VoyagerConfig(success_threshold=0.8)

    current_id = rid
    for i in range(3):
        evolve_skill(
            current_id,
            success=True,
            task_id=f"task-{i}",
            agent="voyager",
            config=cfg,
            embed_fn=_stub_embed,
        )
        current_id = next(r.episodic_id for r in fake_conn.rows if r.retired_at is None)

    live = recall_skills("cook steak", agent="voyager", embed_fn=_stub_embed)
    assert len(live) == 1
    assert live[0].success_rate() == 1.0
    assert live[0].attempts() == 3
    assert live[0].version == 4  # bumped once per evolve call


# --- 4. evict_stale: delegates to evict_older_than ---------------------- #


def test_evict_stale_calls_evict_older_than_with_age(
    fake_conn: _FakeConn,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Seed three skills, age two of them past the cutoff.
    for i in range(3):
        remember_skill(
            Skill(name=f"s{i}", description=f"skill {i}", code="..."),
            agent="voyager",
            embed_fn=_stub_embed,
        )
    fake_conn.rows[0].created_at = datetime.now(tz=UTC) - timedelta(days=45)
    fake_conn.rows[1].created_at = datetime.now(tz=UTC) - timedelta(days=45)

    # Spy on the underlying memory_store.evict_older_than to confirm
    # we forward the configured day count, not something else.
    seen: dict[str, Any] = {}
    from lab.bodies.voyager_skills import body as voyager_body

    real = voyager_body.evict_older_than

    def _spy(agent: str, days: int) -> int:
        seen["agent"] = agent
        seen["days"] = days
        return real(agent, days)

    monkeypatch.setattr(voyager_body, "evict_older_than", _spy)

    n = evict_stale(agent="voyager", config=VoyagerConfig(eviction_age_days=30))
    assert n == 2
    assert seen == {"agent": "voyager", "days": 30}


# --- 5. voyager_step end-to-end with mocked llm_propose ---------------- #


def test_voyager_step_recalls_proposes_and_persists(fake_conn: _FakeConn) -> None:
    # Seed two prior skills.
    remember_skill(
        Skill(
            name="mine_wood",
            description="Chop a tree to get wood logs",
            code="def mine_wood(): ...",
        ),
        agent="voyager",
        embed_fn=_stub_embed,
    )
    remember_skill(
        Skill(
            name="craft_planks",
            description="Convert wood logs to planks",
            code="def craft_planks(): ...",
        ),
        agent="voyager",
        embed_fn=_stub_embed,
    )

    captured: dict[str, Any] = {}

    def llm_propose(task: str, prior: list[Skill]) -> Skill:
        captured["task"] = task
        captured["prior"] = prior
        return Skill(
            name="craft_crafting_table",
            description="Combine 4 planks into a crafting table",
            code="def craft_crafting_table(): ...",
        )

    result = voyager_step(
        task="craft a crafting table from wood",
        agent="voyager",
        config=VoyagerConfig(max_skills_per_recall=5),
        llm_propose=llm_propose,
        embed_fn=_stub_embed,
    )

    assert isinstance(result, SkillExecutionResult)
    assert result.task == "craft a crafting table from wood"
    # llm_propose received the task verbatim + the prior skills.
    assert captured["task"] == "craft a crafting table from wood"
    assert len(captured["prior"]) >= 1
    assert all(isinstance(s, Skill) for s in captured["prior"])
    # The proposed skill was persisted (skill_id is the row id, executed
    # is False because the body does not run skill code).
    assert result.proposed.name == "craft_crafting_table"
    assert result.skill_id > 0
    assert result.executed is False
    assert result.success is None
    # Recall now surfaces the newly-remembered skill too.
    all_hits = recall_skills("craft a crafting table", agent="voyager", embed_fn=_stub_embed)
    assert any(s.name == "craft_crafting_table" for s in all_hits)
