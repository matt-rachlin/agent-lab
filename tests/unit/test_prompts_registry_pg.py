"""Tests for ``lab.core.prompts`` — registry, MLflow tag helper.

These are unit tests: ``psycopg.connect`` is monkeypatched to a fake
backed by an in-memory dict so the round-trip semantics are exercised
without a live Postgres. The schema's UNIQUE constraints are emulated
in the fake. The conftest does not depend on lab fixtures.

Test scope:
    * register → get by name → get by sha → retire → get returns None
      for the default-latest lookup (but exact lookups still resolve).
    * sensitivity gate against a mocked evaluator.
    * tag_prompt_sha against a stubbed mlflow module.

This file lives at ``tests/unit/test_prompts_registry_pg.py`` to avoid
collision with the pre-existing ``test_prompts_registry.py`` which
covers the file-based ``lab.eval.prompts.PromptRegistry``.
"""

from __future__ import annotations

import sys
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from types import SimpleNamespace
from typing import Any

import pytest

# ---------------------------------------------------------------------------
# Fake Postgres
# ---------------------------------------------------------------------------


class _FakeCursor:
    def __init__(self, conn: _FakeConn) -> None:
        self._conn = conn
        self._result: list[tuple[Any, ...]] = []
        self.rowcount: int = 0

    def __enter__(self) -> _FakeCursor:
        return self

    def __exit__(self, *exc: object) -> None:
        return None

    # ----- SQL dispatch (tiny ad-hoc parser, just for these statements) ----

    def execute(self, sql: str, params: tuple[Any, ...] | dict[str, Any] = ()) -> None:
        sql_norm = " ".join(sql.split())
        rows = self._conn.rows
        self._result = []
        self.rowcount = 0

        if sql_norm.startswith("SELECT sha256, body FROM prompts WHERE name"):
            name, version = params
            for r in rows:
                if r["name"] == name and r["version"] == version:
                    self._result = [(r["sha256"], r["body"])]
                    return
            return

        if sql_norm.startswith("SELECT name, version FROM prompts WHERE sha256"):
            (sha,) = params
            for r in rows:
                if r["sha256"] == sha:
                    self._result = [(r["name"], r["version"])]
                    return
            return

        if sql_norm.startswith("INSERT INTO prompts"):
            name, version, sha, body, meta_json = params
            import json as _json

            rows.append(
                {
                    "name": name,
                    "version": version,
                    "sha256": sha,
                    "body": body,
                    "metadata": _json.loads(meta_json),
                    "created_at": datetime.now(tz=UTC),
                    "retired_at": None,
                }
            )
            self.rowcount = 1
            return

        if sql_norm.startswith(
            "SELECT name, version, sha256, body, metadata, created_at, retired_at "
            "FROM prompts WHERE sha256"
        ):
            (sha,) = params
            for r in rows:
                if r["sha256"] == sha:
                    self._result = [self._project(r)]
                    return
            return

        if sql_norm.startswith(
            "SELECT name, version, sha256, body, metadata, created_at, retired_at "
            "FROM prompts WHERE name = %s AND version"
        ):
            name, version = params
            for r in rows:
                if r["name"] == name and r["version"] == version:
                    self._result = [self._project(r)]
                    return
            return

        if sql_norm.startswith(
            "SELECT name, version, sha256, body, metadata, created_at, retired_at "
            "FROM prompts WHERE name = %s AND retired_at IS NULL"
        ):
            (name,) = params
            matches = [r for r in rows if r["name"] == name and r["retired_at"] is None]
            matches.sort(key=lambda r: r["created_at"], reverse=True)
            if matches:
                self._result = [self._project(matches[0])]
            return

        if sql_norm.startswith("UPDATE prompts SET retired_at"):
            name, version = params
            for r in rows:
                if r["name"] == name and r["version"] == version and r["retired_at"] is None:
                    r["retired_at"] = datetime.now(tz=UTC)
                    self.rowcount = 1
                    return
            return

        if sql_norm.startswith("SELECT 1 FROM prompts WHERE name"):
            name, version = params
            for r in rows:
                if r["name"] == name and r["version"] == version:
                    self._result = [(1,)]
                    return
            return

        raise AssertionError(f"unhandled SQL in fake: {sql_norm!r}")

    @staticmethod
    def _project(r: dict[str, Any]) -> tuple[Any, ...]:
        return (
            r["name"],
            r["version"],
            r["sha256"],
            r["body"],
            r["metadata"],
            r["created_at"],
            r["retired_at"],
        )

    def fetchone(self) -> tuple[Any, ...] | None:
        return self._result[0] if self._result else None


class _FakeConn:
    def __init__(self) -> None:
        self.rows: list[dict[str, Any]] = []

    def __enter__(self) -> _FakeConn:
        return self

    def __exit__(self, *exc: object) -> None:
        return None

    def cursor(self) -> _FakeCursor:
        return _FakeCursor(self)

    def commit(self) -> None:
        return None


@pytest.fixture
def fake_pg(monkeypatch: pytest.MonkeyPatch) -> _FakeConn:
    """Patch ``psycopg.connect`` inside lab.core.prompts to a shared fake."""
    import lab.core.prompts as prompts_mod

    conn = _FakeConn()
    # Patch the symbol the module imported; settings is read but unused by fake.
    monkeypatch.setattr(
        prompts_mod,
        "psycopg",
        SimpleNamespace(connect=lambda _dsn: conn, OperationalError=Exception),
    )
    # Stub settings — get_settings().pg_dsn just needs to be callable.
    monkeypatch.setattr(
        prompts_mod, "get_settings", lambda: SimpleNamespace(pg_dsn="postgresql://stub")
    )
    return conn


# ---------------------------------------------------------------------------
# Registry round-trip
# ---------------------------------------------------------------------------


def test_register_returns_sha_and_is_idempotent(fake_pg: _FakeConn) -> None:
    from lab.core.prompts import register, sha256_of

    body = "You are a careful drafter.\n"
    sha = register("drafter.synthesize", "v1", body, metadata={"author": "m"})
    assert sha == sha256_of(body)
    assert len(fake_pg.rows) == 1

    # Same body, same (name, version) → idempotent
    again = register("drafter.synthesize", "v1", body)
    assert again == sha
    assert len(fake_pg.rows) == 1


def test_register_conflict_on_body_change(fake_pg: _FakeConn) -> None:
    from lab.core.prompts import PromptConflict, register

    register("drafter", "v1", "body A")
    with pytest.raises(PromptConflict):
        register("drafter", "v1", "body B")


def test_register_conflict_on_sha_collision(fake_pg: _FakeConn) -> None:
    from lab.core.prompts import PromptConflict, register

    body = "same body"
    register("drafter", "v1", body)
    with pytest.raises(PromptConflict):
        register("other.body", "v1", body)


def test_get_by_name_returns_latest_non_retired(fake_pg: _FakeConn) -> None:
    from lab.core.prompts import get, register

    register("drafter", "v1", "body 1")
    register("drafter", "v2", "body 2")
    p = get("drafter")
    assert p.version == "v2"
    assert p.body == "body 2"


def test_get_by_sha(fake_pg: _FakeConn) -> None:
    from lab.core.prompts import get, register

    sha = register("drafter", "v1", "body 1")
    p = get(sha=sha)
    assert p.sha256 == sha
    assert p.name == "drafter"


def test_get_by_name_and_version_returns_exact(fake_pg: _FakeConn) -> None:
    from lab.core.prompts import get, register

    register("drafter", "v1", "body 1")
    register("drafter", "v2", "body 2")
    p = get("drafter", "v1")
    assert p.body == "body 1"


def test_get_raises_promptnotfound_for_missing(fake_pg: _FakeConn) -> None:
    from lab.core.prompts import PromptNotFound, get

    with pytest.raises(PromptNotFound):
        get("nope")
    with pytest.raises(PromptNotFound):
        get(sha="00" * 32)


def test_get_arg_validation(fake_pg: _FakeConn) -> None:
    from lab.core.prompts import get

    with pytest.raises(ValueError, match="must pass name or sha"):
        get()
    with pytest.raises(ValueError, match="not both"):
        get("a", sha="b")


def test_retire_excludes_from_default_latest(fake_pg: _FakeConn) -> None:
    from lab.core.prompts import PromptNotFound, get, register, retire

    register("drafter", "v1", "body 1")
    register("drafter", "v2", "body 2")
    retire("drafter", "v2")

    # Default-latest skips the retired row and falls back to v1.
    p = get("drafter")
    assert p.version == "v1"

    # Exact-version lookup still resolves the retired row.
    p_retired = get("drafter", "v2")
    assert p_retired.retired_at is not None

    # Retiring the only remaining live row leaves get(name) with no answer.
    retire("drafter", "v1")
    with pytest.raises(PromptNotFound):
        get("drafter")


def test_retire_missing_raises(fake_pg: _FakeConn) -> None:
    from lab.core.prompts import PromptNotFound, retire

    with pytest.raises(PromptNotFound):
        retire("nope", "v1")


# ---------------------------------------------------------------------------
# tag_prompt_sha
# ---------------------------------------------------------------------------


@contextmanager
def _patch_mlflow(
    monkeypatch: pytest.MonkeyPatch,
    *,
    active: bool,
) -> Iterator[list[tuple[str, str]]]:
    captured: list[tuple[str, str]] = []

    class _StubMlflow:
        @staticmethod
        def active_run() -> object | None:
            return object() if active else None

        @staticmethod
        def set_tag(key: str, value: str) -> None:
            captured.append((key, value))

    monkeypatch.setitem(sys.modules, "mlflow", _StubMlflow)
    try:
        yield captured
    finally:
        monkeypatch.delitem(sys.modules, "mlflow", raising=False)


def test_tag_prompt_sha_writes_tag(monkeypatch: pytest.MonkeyPatch) -> None:
    from lab.core.prompts import Prompt, tag_prompt_sha

    p = Prompt(
        name="drafter",
        version="v1",
        sha256="abc123",
        body="hi",
        metadata={},
        created_at=datetime.now(tz=UTC),
        retired_at=None,
    )
    with _patch_mlflow(monkeypatch, active=True) as captured:
        assert tag_prompt_sha(p) is True
    assert captured == [("lab.prompt_sha", "abc123")]


def test_tag_prompt_sha_no_active_run_returns_false(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from lab.core.prompts import Prompt, tag_prompt_sha

    p = Prompt(
        name="drafter",
        version="v1",
        sha256="abc123",
        body="hi",
        metadata={},
        created_at=datetime.now(tz=UTC),
        retired_at=None,
    )
    with _patch_mlflow(monkeypatch, active=False) as captured:
        assert tag_prompt_sha(p) is False
    assert captured == []


# ---------------------------------------------------------------------------
# Sensitivity gate (lab.eval.prompt_tests.sensitivity_gate)
# ---------------------------------------------------------------------------


def test_sensitivity_gate_does_not_fire_when_stable() -> None:
    from lab.eval.prompt_tests import sensitivity_gate

    # Evaluator returns the same score regardless of body → sigma = 0.
    res = sensitivity_gate(
        prompt="You are a drafter.",
        paraphrases=[
            "You're a drafter.",
            "You serve as a drafter.",
            "Act as a drafter.",
            "Play the role of a drafter.",
            "Be a drafter.",
        ],
        evaluator=lambda _body: 0.71,
        threshold=0.05,
    )
    assert res.sigma == pytest.approx(0.0)
    assert res.fired is False
    assert len(res.scores) == 6  # canonical + 5 paraphrases


def test_sensitivity_gate_fires_when_brittle() -> None:
    from lab.eval.prompt_tests import sensitivity_gate

    # Each body gets a distinct score → sigma well above threshold.
    bodies_seen: list[str] = []

    def evaluator(body: str) -> float:
        bodies_seen.append(body)
        # Stable mapping body → score so sigma is reproducible.
        return {"canonical": 0.9, "p1": 0.2, "p2": 0.5, "p3": 0.7, "p4": 0.3, "p5": 0.6}[body]

    res = sensitivity_gate(
        prompt="canonical",
        paraphrases=["p1", "p2", "p3", "p4", "p5"],
        evaluator=evaluator,
        threshold=0.05,
    )
    assert res.fired is True
    assert res.sigma > 0.05
    assert bodies_seen == ["canonical", "p1", "p2", "p3", "p4", "p5"]
