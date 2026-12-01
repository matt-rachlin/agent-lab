"""lab.diffusion.backends.cloud — approval broker + cap + RunPod adapter (CPU-only).

The broker's DB is injected as an in-memory fake, so the approval lifecycle
(pending_approval → approved/queued or denied) and the $25/mo cap enforcement are
tested with no live Postgres. RunPod's HTTP is mocked.
"""

from __future__ import annotations

from typing import Any

import pytest
from lab.diffusion.backends.cloud import (
    MONTHLY_CAP_USD,
    CloudBroker,
    CloudBrokerError,
    CloudCapExceeded,
    RunPodAdapter,
)
from lab.diffusion.request import GenerationRequest


# --------------------------------------------------------------------------- #
# In-memory fake Postgres (dispatches on SQL keywords)
# --------------------------------------------------------------------------- #
class _FakeCursor:
    def __init__(self, db: _FakeDB) -> None:
        self.db = db
        self._one: tuple[Any, ...] | None = None
        self._rows: list[tuple[Any, ...]] = []

    def __enter__(self) -> _FakeCursor:
        return self

    def __exit__(self, *_a: Any) -> None:
        return None

    def execute(self, sql: str, params: tuple[Any, ...] = ()) -> None:
        self.db.handle(self, sql, params)

    def fetchone(self) -> tuple[Any, ...] | None:
        return self._one

    def fetchall(self) -> list[tuple[Any, ...]]:
        return self._rows


class _FakeConn:
    def __init__(self, db: _FakeDB) -> None:
        self.db = db

    def __enter__(self) -> _FakeConn:
        return self

    def __exit__(self, *_a: Any) -> None:
        return None

    def cursor(self) -> _FakeCursor:
        return _FakeCursor(self.db)

    def commit(self) -> None:
        pass


class _FakeDB:
    def __init__(self) -> None:
        self.jobs: dict[int, dict[str, Any]] = {}
        self._next = 1

    def factory(self) -> _FakeConn:
        return _FakeConn(self)

    def seed(self, *, cost: float, status: str = "pending_approval") -> int:
        jid = self._next
        self._next += 1
        self.jobs[jid] = {
            "id": jid,
            "request_json": {"provider": "openart"},
            "backend": "cloud",
            "status": status,
            "cost_usd": cost,
        }
        return jid

    def handle(self, cur: _FakeCursor, sql: str, params: tuple[Any, ...]) -> None:
        s = " ".join(sql.split())
        if "SUM(cost_usd)" in s:
            total = sum(
                j["cost_usd"]
                for j in self.jobs.values()
                if j["backend"].startswith("cloud") and j["status"] != "denied"
            )
            cur._one = (total,)
        elif s.startswith("INSERT INTO gen_jobs"):
            req = params[0]
            req = getattr(req, "obj", req)
            jid = self._next
            self._next += 1
            self.jobs[jid] = {
                "id": jid,
                "request_json": req,
                "backend": "cloud",
                "model_id": params[1],
                "seed": params[2],
                "status": params[3],
                "cost_usd": float(params[4]),
            }
            cur._one = (jid,)
        elif "SELECT status, backend, cost_usd, request_json FROM gen_jobs WHERE id" in s:
            j = self.jobs.get(int(params[0]))
            cur._one = (j["status"], j["backend"], j["cost_usd"], j["request_json"]) if j else None
        elif "UPDATE gen_jobs SET status='queued'" in s:
            jid, pending = int(params[0]), params[1]
            j = self.jobs.get(jid)
            if j and j["status"] == pending:
                j["status"] = "queued"
                j["backend"] = "cloud-manual"
                cur._one = (jid,)
            else:
                cur._one = None
        elif "UPDATE gen_jobs SET status=%s" in s:
            denied, jid, pending = params[0], int(params[1]), params[2]
            j = self.jobs.get(jid)
            if j and j["status"] == pending:
                j["status"] = denied
                cur._one = (jid,)
            else:
                cur._one = None
        elif "FROM gen_jobs WHERE backend LIKE" in s:
            cur._rows = [
                (j["id"], j["status"], j["backend"], j["cost_usd"], j["request_json"])
                for j in sorted(self.jobs.values(), key=lambda x: -x["id"])
            ]
        else:  # pragma: no cover - unexpected query in the fake
            raise AssertionError(f"unhandled SQL in fake: {s}")


def _req() -> GenerationRequest:
    return GenerationRequest(prompt="a hero image", seeds=[1])


# --------------------------------------------------------------------------- #
# Broker
# --------------------------------------------------------------------------- #
def test_submit_records_pending_approval_with_cost() -> None:
    db = _FakeDB()
    broker = CloudBroker(conn_factory=db.factory)
    handle = broker.submit(_req(), provider="openart", cost_estimate_usd=3.5)
    assert handle.status == "pending_approval"
    assert handle.cost_usd == 3.5
    row = db.jobs[handle.job_id]
    assert row["status"] == "pending_approval"
    assert row["request_json"]["approval_state"] == "pending_approval"
    assert row["request_json"]["provider"] == "openart"


def test_monthly_cap_blocks_over_budget_submit() -> None:
    db = _FakeDB()
    db.seed(cost=24.0)  # already committed this month
    broker = CloudBroker(conn_factory=db.factory)
    with pytest.raises(CloudCapExceeded):
        broker.submit(_req(), provider="runpod", cost_estimate_usd=2.0)  # 24 + 2 = 26 > 25
    # nothing new was written
    assert len(db.jobs) == 1


def test_cap_uses_the_configured_ceiling() -> None:
    assert MONTHLY_CAP_USD == 25.0
    db = _FakeDB()
    broker = CloudBroker(conn_factory=db.factory)
    # Exactly at the cap is allowed; a cent over is not.
    broker.submit(_req(), provider="runpod", cost_estimate_usd=25.0)
    with pytest.raises(CloudCapExceeded):
        broker.submit(_req(), provider="runpod", cost_estimate_usd=0.01)


def test_approve_flips_pending_to_queued_cloud_manual() -> None:
    db = _FakeDB()
    broker = CloudBroker(conn_factory=db.factory)
    h = broker.submit(_req(), provider="openart", cost_estimate_usd=5.0)
    approved = broker.approve(h.job_id)
    assert approved.status == "queued"
    assert approved.backend == "cloud-manual"
    assert approved.note is not None
    assert "OpenArt MCP" in approved.note
    assert db.jobs[h.job_id]["status"] == "queued"
    # poll reflects it
    assert broker.poll(h.job_id).status == "queued"


def test_deny_flips_pending_to_denied_and_frees_cap() -> None:
    db = _FakeDB()
    broker = CloudBroker(conn_factory=db.factory)
    h = broker.submit(_req(), provider="openart", cost_estimate_usd=20.0)
    assert broker.month_spend() == 20.0
    broker.deny(h.job_id)
    assert db.jobs[h.job_id]["status"] == "denied"
    # denied rows no longer count against the cap
    assert broker.month_spend() == 0.0


def test_approve_nonpending_raises() -> None:
    db = _FakeDB()
    broker = CloudBroker(conn_factory=db.factory)
    h = broker.submit(_req(), provider="openart", cost_estimate_usd=1.0)
    broker.approve(h.job_id)
    with pytest.raises(CloudBrokerError):
        broker.approve(h.job_id)  # already decided


def test_list_pending_returns_cloud_rows() -> None:
    db = _FakeDB()
    broker = CloudBroker(conn_factory=db.factory)
    broker.submit(_req(), provider="openart", cost_estimate_usd=1.0)
    broker.submit(_req(), provider="runpod", cost_estimate_usd=2.0)
    handles = broker.list_pending()
    assert len(handles) == 2
    assert {h.provider for h in handles} == {"openart", "runpod"}


# --------------------------------------------------------------------------- #
# RunPod adapter (mocked HTTP)
# --------------------------------------------------------------------------- #
def test_runpod_estimate_scales_with_seeds() -> None:
    adapter = RunPodAdapter(price_per_image_usd=0.05)
    assert adapter.provider == "runpod"
    assert adapter.estimate_cost(GenerationRequest(prompt="x", seeds=[1, 2, 3])) == 0.15


def test_runpod_execute_posts_and_parses(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("RUNPOD_ENDPOINT_ID", "ep123")
    monkeypatch.setenv("RUNPOD_API_KEY", "k")

    captured: dict[str, Any] = {}

    class _Resp:
        def raise_for_status(self) -> None:
            pass

        def json(self) -> dict[str, Any]:
            return {"status": "COMPLETED", "output": {"images": ["x"]}}

    def _fake_post(url: str, **kw: Any) -> _Resp:
        captured["url"] = url
        captured["json"] = kw["json"]
        captured["headers"] = kw["headers"]
        return _Resp()

    import httpx

    monkeypatch.setattr(httpx, "post", _fake_post)
    adapter = RunPodAdapter()
    out = adapter.execute(GenerationRequest(prompt="a cat", seeds=[9]), job_id=42)
    assert out["status"] == "succeeded"
    assert captured["url"].endswith("/ep123/runsync")
    assert captured["json"]["input"]["prompt"] == "a cat"
    assert captured["headers"]["Authorization"] == "Bearer k"


def test_runpod_execute_without_endpoint_raises(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("RUNPOD_ENDPOINT_ID", raising=False)
    adapter = RunPodAdapter(endpoint_id="")
    with pytest.raises(CloudBrokerError):
        adapter.execute(GenerationRequest(prompt="x"), job_id=1)
