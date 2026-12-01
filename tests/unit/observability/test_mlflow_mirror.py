"""Unit tests for the fire-and-forget MLflow mirror (mlflow_mirror.py).

Mocks the mlflow.tracking.MlflowClient at the mirror's boundary (a fake client
recording tags/params/metrics/terminations) and asserts: the disabled mirror is
a total no-op, URI resolution precedence, is_configured, the correct MLflow
payload for upsert/log_run/log_finding, upsert idempotency via the run/exp
caches, and fail-soft (a raising client yields None, never propagates).
"""

from __future__ import annotations

from typing import Any

import pytest

from lab.observability.mlflow_mirror import MlflowMirror, _stringify, is_configured


class _RunInfo:
    def __init__(self, run_id: str) -> None:
        self.run_id = run_id


class _Run:
    def __init__(self, run_id: str) -> None:
        self.info = _RunInfo(run_id)


class FakeClient:
    """Records every MLflow write the mirror performs."""

    def __init__(self) -> None:
        self.experiments: dict[str, str] = {}
        self.exp_tags: list[tuple[str, str, str]] = []
        self.run_tags: list[tuple[str, str, str]] = []
        self.params: list[tuple[str, str, str]] = []
        self.metrics: list[tuple[str, str, float]] = []
        self.terminated: list[tuple[str, str]] = []
        self.created_runs: list[str] = []
        self._next_run = 0

    # -- experiment surface --
    def get_experiment_by_name(self, name: str) -> Any:
        return None  # force create path

    def create_experiment(self, name: str) -> str:
        exp_id = f"exp-{len(self.experiments)}"
        self.experiments[name] = exp_id
        return exp_id

    def set_experiment_tag(self, exp_id: str, k: str, v: str) -> None:
        self.exp_tags.append((exp_id, k, v))

    # -- run surface --
    def search_runs(self, **kwargs: Any) -> list[Any]:
        return []  # force create path (no existing run)

    def create_run(self, *, experiment_id: str, tags: dict[str, str]) -> _Run:
        self._next_run += 1
        rid = f"mlrun-{self._next_run}"
        self.created_runs.append(rid)
        return _Run(rid)

    def set_tag(self, run_id: str, k: str, v: str) -> None:
        self.run_tags.append((run_id, k, v))

    def log_param(self, run_id: str, k: str, v: str) -> None:
        self.params.append((run_id, k, v))

    def log_metric(self, run_id: str, k: str, v: float) -> None:
        self.metrics.append((run_id, k, v))

    def set_terminated(self, run_id: str, *, status: str) -> None:
        self.terminated.append((run_id, status))


def _enabled_mirror(client: FakeClient) -> MlflowMirror:
    m = MlflowMirror(enabled=False)  # cheap ctor, no mlflow import/ping
    m.enabled = True
    m._client = client  # type: ignore[assignment]
    m._mlflow = object()
    return m


# --------------------------------------------------------------------------- #
# disabled = total no-op
# --------------------------------------------------------------------------- #
def test_disabled_mirror_all_methods_noop() -> None:
    m = MlflowMirror(enabled=False)
    assert m.enabled is False
    assert m.upsert_experiment("s", title="t", plan_path="p", hypothesis=None) is None
    assert m.log_run("s", "r", model="x", task="t", seed=0, config={}) is None
    assert m.log_finding("F-1", claim="c", importance=5, confidence=0.9) is None
    assert m.log_model_card("m", publisher="p", variant=None) is None
    assert m.log_scoreboard_tags("s", []) is False


# --------------------------------------------------------------------------- #
# URI resolution + is_configured
# --------------------------------------------------------------------------- #
def test_resolve_uri_explicit_wins(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LAB_MLFLOW_URL", "http://env:5050")
    assert MlflowMirror._resolve_uri("http://explicit:5050") == "http://explicit:5050"


def test_resolve_uri_env_over_settings(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LAB_MLFLOW_URL", "http://env:5050")
    assert MlflowMirror._resolve_uri(None) == "http://env:5050"


def test_no_uri_means_disabled(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("LAB_MLFLOW_URL", raising=False)
    monkeypatch.setattr(MlflowMirror, "_resolve_uri", staticmethod(lambda uri: ""))
    m = MlflowMirror()
    assert m.enabled is False


def test_is_configured_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LAB_MLFLOW_URL", "http://x:5050")
    assert is_configured() is True


def test_is_configured_invalid_url(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("LAB_MLFLOW_URL", raising=False)
    import lab.core.settings as settings_mod

    def _fake_settings() -> Any:
        return type("S", (), {"mlflow_url": "not-a-url"})()

    monkeypatch.setattr(settings_mod, "get_settings", _fake_settings)
    # 'not-a-url' has no scheme/netloc -> not configured.
    assert is_configured() is False


# --------------------------------------------------------------------------- #
# payload correctness
# --------------------------------------------------------------------------- #
def test_upsert_experiment_writes_tags() -> None:
    c = FakeClient()
    m = _enabled_mirror(c)
    exp_id = m.upsert_experiment("EXP-1", title="Trial", plan_path="docs/x.md", hypothesis="H0")
    assert exp_id == "exp-0"
    tag_keys = {k for _, k, _ in c.exp_tags}
    assert {"lab.slug", "lab.title", "lab.plan_path", "lab.hypothesis"} <= tag_keys


def test_upsert_experiment_omits_hypothesis_when_none() -> None:
    c = FakeClient()
    m = _enabled_mirror(c)
    m.upsert_experiment("EXP-1", title="t", plan_path="p", hypothesis=None)
    assert "lab.hypothesis" not in {k for _, k, _ in c.exp_tags}


def test_log_run_creates_run_sets_metrics_and_terminates() -> None:
    c = FakeClient()
    m = _enabled_mirror(c)
    rid = m.log_run(
        "EXP-1",
        "run-123",
        model="qwen3-14b-q4",
        task="swe",
        seed=7,
        config={"temperature": 0.2},
        metrics={"accuracy": 0.85, "skipme": None},  # type: ignore[dict-item]  # None filtered
        status="FINISHED",
    )
    assert rid == "mlrun-1"
    # Core lab tags present.
    run_tag_map = {k: v for _, k, v in c.run_tags}
    assert run_tag_map["lab.run_id"] == "run-123"
    assert run_tag_map["lab.model"] == "qwen3-14b-q4"
    assert run_tag_map["lab.seed"] == "7"
    # None metric filtered out; real metric logged.
    logged = {k: v for _, k, v in c.metrics}
    assert logged == {"accuracy": 0.85}
    # config.temperature flattened into a param.
    assert ("mlrun-1", "config.temperature", "0.2") in c.params
    assert c.terminated == [("mlrun-1", "FINISHED")]


def test_log_run_failed_status_maps_to_failed() -> None:
    c = FakeClient()
    m = _enabled_mirror(c)
    m.log_run("EXP-1", "r", model="x", task="t", seed=0, config={}, status="FAILED")
    assert c.terminated[-1][1] == "FAILED"


def test_log_run_caches_run_id_for_idempotency() -> None:
    c = FakeClient()
    m = _enabled_mirror(c)
    m.log_run("EXP-1", "run-A", model="x", task="t", seed=0, config={})
    n_after_first = len(c.created_runs)
    # Second call for the same run_id hits the _run_cache -> no new create_run.
    m.log_run("EXP-1", "run-A", model="x", task="t", seed=0, config={})
    assert len(c.created_runs) == n_after_first


def test_log_finding_logs_importance_and_confidence_metrics() -> None:
    c = FakeClient()
    m = _enabled_mirror(c)
    rid = m.log_finding(
        "F-42", claim="claim text", importance=8, confidence=0.7, evidence=["EXP-1", "run-9"]
    )
    assert rid == "mlrun-1"
    logged = {k: v for _, k, v in c.metrics}
    assert logged["importance"] == 8.0
    assert logged["confidence"] == 0.7
    tag_map = {k: v for _, k, v in c.run_tags}
    assert tag_map["lab.evidence"] == "EXP-1; run-9"


def test_log_model_card_returns_runs_uri() -> None:
    c = FakeClient()
    m = _enabled_mirror(c)
    uri = m.log_model_card(
        "qwen3-14b-q4", publisher="Alibaba", variant="q4", capabilities=["tools", "code"]
    )
    assert uri == "runs:/mlrun-1"
    tag_map = {k: v for _, k, v in c.run_tags}
    assert tag_map["lab.capabilities"] == "tools,code"


# --------------------------------------------------------------------------- #
# fail-soft
# --------------------------------------------------------------------------- #
def test_log_run_swallows_client_error() -> None:
    class Boom(FakeClient):
        def create_run(self, **kwargs: Any) -> Any:
            raise RuntimeError("mlflow down")

    m = _enabled_mirror(Boom())
    # Must not propagate — returns None.
    assert m.log_run("EXP-1", "r", model="x", task="t", seed=0, config={}) is None


def test_log_scoreboard_tags_writes_status_and_detail() -> None:
    c = FakeClient()
    m = _enabled_mirror(c)

    class Axis:
        def __init__(self, axis: str, status: str) -> None:
            self.axis = axis
            self.status = status
            self.detail = "d"

    class Verdict:
        tier = "H3"
        status = "pass"
        axes = (Axis("latency", "pass"),)

    assert m.log_scoreboard_tags("EXP-1", [Verdict()]) is True
    keys = {k for _, k, _ in c.exp_tags}
    assert "scoreboard.H3.status" in keys
    assert "scoreboard.H3.detail" in keys


# --------------------------------------------------------------------------- #
# _stringify
# --------------------------------------------------------------------------- #
def test_stringify_truncates_long_values() -> None:
    assert _stringify(None) == ""
    long = "a" * 500
    out = _stringify(long)
    assert len(out) == 250
    assert out.endswith("...")
