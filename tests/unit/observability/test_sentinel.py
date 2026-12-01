"""Unit tests for the silent-failure sentinel (audit N-8)."""

from __future__ import annotations

import json
import urllib.error
from contextlib import contextmanager
from typing import Any

import pytest

from lab.observability import sentinel


def test_pueue_probe_excludes_test_fixtures(monkeypatch: pytest.MonkeyPatch) -> None:
    """Test-fixture tasks under /tmp/pytest are ignored; real failures counted;
    both status shapes (string + dict) handled."""
    fake = {
        "tasks": {
            "1": {"status": {"Done": "Failed"}, "command": "/tmp/pytest-of-m/x/exempt.sh"},
            "2": {"status": "Killed", "command": "scripts/exp999_real.py"},
            "3": {"status": {"Done": "Success"}, "command": "scripts/ok.py"},
            "4": {"status": {"Done": {"Failed": 1}}, "command": "scripts/exp888.py"},
        }
    }
    monkeypatch.setattr(sentinel, "_run", lambda *a, **k: (0, json.dumps(fake)))
    p = sentinel.probe_pueue_failures()
    assert not p.ok
    # tasks 2 and 4 are real failures; task 1 is a fixture (excluded); 3 is ok.
    assert "2" in p.signature
    assert "4" in p.signature
    assert "1" not in p.signature.replace("pueue:", "")


def test_pueue_probe_all_clean(monkeypatch: pytest.MonkeyPatch) -> None:
    fake = {"tasks": {"1": {"status": "Running", "command": "x"}}}
    monkeypatch.setattr(sentinel, "_run", lambda *a, **k: (0, json.dumps(fake)))
    p = sentinel.probe_pueue_failures()
    assert p.ok
    assert p.signature == "pueue:ok"


def test_pueue_probe_unreachable(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sentinel, "_run", lambda *a, **k: (1, "command not found: pueue"))
    p = sentinel.probe_pueue_failures()
    assert not p.ok
    assert p.signature == "pueue-unreachable"


def _fake_urlopen(status: int):  # type: ignore[no-untyped-def]
    @contextmanager
    def _cm(*_a: Any, **_k: Any):  # type: ignore[no-untyped-def]
        class _Resp:
            def __init__(self) -> None:
                self.status = status

        yield _Resp()

    return _cm


def test_litellm_probe_ok(monkeypatch: pytest.MonkeyPatch) -> None:
    """A 2xx liveliness response is healthy."""
    monkeypatch.setattr(sentinel.urllib.request, "urlopen", _fake_urlopen(200))
    p = sentinel.probe_litellm()
    assert p.ok
    assert p.signature == "litellm:ok"


def test_litellm_probe_unreachable_names_socat(monkeypatch: pytest.MonkeyPatch) -> None:
    """A connection failure surfaces the socat :14000 hostfwd context."""

    def boom(*_a: Any, **_k: Any) -> Any:
        raise urllib.error.URLError("Connection refused")

    monkeypatch.setattr(sentinel.urllib.request, "urlopen", boom)
    p = sentinel.probe_litellm()
    assert not p.ok
    assert p.signature == "litellm:unreachable"
    assert "socat" in p.detail
    assert "14000" in p.detail


def test_litellm_probe_bad_status(monkeypatch: pytest.MonkeyPatch) -> None:
    """A non-2xx response flags the proxy as unhealthy."""
    monkeypatch.setattr(sentinel.urllib.request, "urlopen", _fake_urlopen(503))
    p = sentinel.probe_litellm()
    assert not p.ok
    assert p.signature == "litellm:badstatus"


def test_run_dry_run_never_persists(monkeypatch: pytest.MonkeyPatch, tmp_path) -> None:  # type: ignore[no-untyped-def]
    """--dry-run must not write the state file or send alerts."""
    state = tmp_path / "state.json"
    monkeypatch.setattr(sentinel, "STATE_PATH", state)
    monkeypatch.setattr(sentinel, "STATUS_PATH", tmp_path / "status.json")
    monkeypatch.setattr(sentinel, "PROBES", (lambda: sentinel.Probe("x", False, "bad", "x:bad"),))
    sent: list[str] = []
    monkeypatch.setattr(sentinel, "_notify", lambda *a, **k: sent.append(a[0]) or True)
    failing = sentinel.run(dry_run=True)
    assert failing == 1
    assert not state.exists()
    assert not sent


def test_first_run_baseline_suppresses_alert(monkeypatch: pytest.MonkeyPatch, tmp_path) -> None:  # type: ignore[no-untyped-def]
    """First run (no prior state) records a baseline without paging the backlog."""
    monkeypatch.setattr(sentinel, "STATE_PATH", tmp_path / "state.json")
    monkeypatch.setattr(sentinel, "STATUS_PATH", tmp_path / "status.json")
    monkeypatch.setattr(sentinel, "PROBES", (lambda: sentinel.Probe("x", False, "bad", "x:bad"),))
    sent: list[str] = []
    monkeypatch.setattr(sentinel, "_notify", lambda *a, **k: sent.append(a[0]) or True)
    sentinel.run()
    assert not sent  # baseline: no alert
    assert (tmp_path / "state.json").exists()
    # Second run with the same failure: still no NEW alert (unchanged signature).
    sentinel.run()
    assert not sent


# --------------------------------------------------------------------------- #
# 0.5 — pueue dedup signature is (count, newest-id), not the full id set
# --------------------------------------------------------------------------- #
def test_pueue_signature_is_count_and_newest(monkeypatch: pytest.MonkeyPatch) -> None:
    """Signature keys on (count, newest) so a fresh failure isn't masked by a
    fixed backlog of stale ones."""
    base = {
        f"{i}": {"status": {"Done": "Failed"}, "command": f"scripts/exp{i}.py"}
        for i in range(3, 54)
    }
    monkeypatch.setattr(sentinel, "_run", lambda *a, **k: (0, json.dumps({"tasks": base})))
    p1 = sentinel.probe_pueue_failures()
    assert p1.signature == "pueue:51:53"
    # A 52nd, newer failure changes the signature (would re-fire) even though the
    # old id set is a superset.
    base["54"] = {"status": "Killed", "command": "scripts/exp54.py"}
    p2 = sentinel.probe_pueue_failures()
    assert p2.signature == "pueue:52:54"
    assert p2.signature != p1.signature


# --------------------------------------------------------------------------- #
# 1.10 — daily timer staleness + steward-by-artifact
# --------------------------------------------------------------------------- #
def _timer_show(status: str, inactive: str, execmain: str) -> str:
    return (
        f"ExecMainStatus={status}\n"
        f"InactiveExitTimestamp={inactive}\n"
        f"ExecMainExitTimestamp={execmain}\n"
    )


def _fmt_ago(seconds: float) -> str:
    from datetime import datetime, timedelta

    return (datetime.now() - timedelta(seconds=seconds)).strftime("%a %Y-%m-%d %H:%M:%S EDT")


def test_timers_fresh_success_ok(monkeypatch: pytest.MonkeyPatch) -> None:
    """A recent, exit-0 activation for each non-steward timer, and a healthy
    steward artifact, pass."""
    monkeypatch.setattr(sentinel, "_DAILY_TIMERS", ("lab-backup", "lab-canary"))
    recent = _fmt_ago(3600)
    monkeypatch.setattr(sentinel, "_run", lambda *a, **k: (0, _timer_show("0", recent, recent)))
    p = sentinel.probe_daily_timers()
    assert p.ok, p.detail
    assert p.signature == "timers:ok"


def test_timers_stale_activation_flagged(monkeypatch: pytest.MonkeyPatch) -> None:
    """A timer whose last activation is >26h old is stale even at exit 0."""
    monkeypatch.setattr(sentinel, "_DAILY_TIMERS", ("lab-backup",))
    old = _fmt_ago(30 * 3600)
    monkeypatch.setattr(sentinel, "_run", lambda *a, **k: (0, _timer_show("0", old, old)))
    p = sentinel.probe_daily_timers()
    assert not p.ok
    assert "stale" in p.detail


def test_timers_nonzero_exit_flagged(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sentinel, "_DAILY_TIMERS", ("lab-backup",))
    recent = _fmt_ago(3600)
    monkeypatch.setattr(sentinel, "_run", lambda *a, **k: (0, _timer_show("1", recent, recent)))
    p = sentinel.probe_daily_timers()
    assert not p.ok
    assert "exit=1" in p.detail


def test_parse_systemd_ts_roundtrip() -> None:
    assert sentinel._parse_systemd_ts("") is None
    assert sentinel._parse_systemd_ts("Wed 2026-07-15 03:31:55 EDT") is not None
    assert sentinel._parse_systemd_ts("garbage") is None


def _write_steward(tmp_path, brief_age: float, delivery_ts: str | None):  # type: ignore[no-untyped-def]
    import os as _os

    root = tmp_path / "analysis" / "steward"
    root.mkdir(parents=True)
    brief = root / "brief-latest.md"
    brief.write_text("brief\n", encoding="utf-8")
    _os.utime(brief, (sentinel._now() - brief_age, sentinel._now() - brief_age))
    if delivery_ts is not None:
        (root / "delivery.jsonl").write_text(
            json.dumps({"ts": delivery_ts, "brief": "x"}) + "\n", encoding="utf-8"
        )
    return tmp_path


def test_steward_artifact_ok(monkeypatch: pytest.MonkeyPatch, tmp_path) -> None:  # type: ignore[no-untyped-def]
    from datetime import datetime

    today = datetime.now().strftime("%Y-%m-%dT%H:%M:%S-04:00")
    _write_steward(tmp_path, brief_age=3600, delivery_ts=today)
    monkeypatch.setattr(sentinel, "_analysis_root", lambda: tmp_path / "analysis")
    monkeypatch.setattr(sentinel, "_STEWARD_CUTOFF_HOUR", 0)  # force the today-row check
    assert sentinel._steward_artifact_problem() is None


def test_steward_stale_brief_flagged(monkeypatch: pytest.MonkeyPatch, tmp_path) -> None:  # type: ignore[no-untyped-def]
    from datetime import datetime

    today = datetime.now().strftime("%Y-%m-%dT%H:%M:%S-04:00")
    _write_steward(tmp_path, brief_age=30 * 3600, delivery_ts=today)
    monkeypatch.setattr(sentinel, "_analysis_root", lambda: tmp_path / "analysis")
    monkeypatch.setattr(sentinel, "_STEWARD_CUTOFF_HOUR", 0)
    prob = sentinel._steward_artifact_problem()
    assert prob is not None
    assert "brief-latest.md" in prob


def test_steward_missing_today_row_flagged(monkeypatch: pytest.MonkeyPatch, tmp_path) -> None:  # type: ignore[no-untyped-def]
    _write_steward(tmp_path, brief_age=3600, delivery_ts="2020-01-01T00:00:00-04:00")
    monkeypatch.setattr(sentinel, "_analysis_root", lambda: tmp_path / "analysis")
    monkeypatch.setattr(sentinel, "_STEWARD_CUTOFF_HOUR", 0)  # always demand today
    prob = sentinel._steward_artifact_problem()
    assert prob is not None
    assert "delivery row" in prob


# --------------------------------------------------------------------------- #
# 1.13 — orphan container probe
# --------------------------------------------------------------------------- #
def _podman_pueue_runs(monkeypatch, containers, tasks):  # type: ignore[no-untyped-def]
    def fake_run(cmd, *a, **k):  # type: ignore[no-untyped-def]
        if cmd[:2] == ["podman", "ps"]:
            return (0, json.dumps(containers))
        if cmd[:2] == ["pueue", "status"]:
            return (0, json.dumps({"tasks": tasks}))
        return (1, "")

    monkeypatch.setattr(sentinel, "_run", fake_run)


def test_orphan_container_flagged(monkeypatch: pytest.MonkeyPatch) -> None:
    """lab-pueue-<id> running >6h whose pueue task is NOT Running is an orphan."""
    started = sentinel._now() - 8 * 3600
    containers = [
        {
            "Names": ["lab-pueue-42"],
            "Image": "lab-experiment:0.4",
            "State": "running",
            "StartedAt": started,
        },
    ]
    tasks = {"42": {"id": 42, "status": {"Done": "Failed"}}}
    _podman_pueue_runs(monkeypatch, containers, tasks)
    p = sentinel.probe_orphan_containers()
    assert not p.ok
    assert "lab-pueue-42" in p.detail


def test_orphan_container_running_task_ok(monkeypatch: pytest.MonkeyPatch) -> None:
    """Same container but the task IS Running -> legitimate, not an orphan."""
    started = sentinel._now() - 8 * 3600
    containers = [
        {
            "Names": ["lab-pueue-42"],
            "Image": "lab-experiment:0.4",
            "State": "running",
            "StartedAt": started,
        },
    ]
    tasks = {"42": {"id": 42, "status": "Running"}}
    _podman_pueue_runs(monkeypatch, containers, tasks)
    p = sentinel.probe_orphan_containers()
    assert p.ok


def test_orphan_young_container_ignored(monkeypatch: pytest.MonkeyPatch) -> None:
    """A container younger than 6h is never an orphan."""
    started = sentinel._now() - 3600
    containers = [
        {
            "Names": ["lab-pueue-42"],
            "Image": "lab-experiment:0.4",
            "State": "running",
            "StartedAt": started,
        },
    ]
    _podman_pueue_runs(monkeypatch, containers, {})
    p = sentinel.probe_orphan_containers()
    assert p.ok


def test_orphan_pueue_list_shape(monkeypatch: pytest.MonkeyPatch) -> None:
    """pueue's legacy list-of-tasks shape is handled too."""
    started = sentinel._now() - 8 * 3600
    containers = [
        {
            "Names": ["lab-pueue-7"],
            "Image": "lab-agent:0.1",
            "State": "running",
            "StartedAt": started,
        },
    ]

    def fake_run(cmd, *a, **k):  # type: ignore[no-untyped-def]
        if cmd[:2] == ["podman", "ps"]:
            return (0, json.dumps(containers))
        return (0, json.dumps({"tasks": [{"id": 7, "status": "Running"}]}))

    monkeypatch.setattr(sentinel, "_run", fake_run)
    p = sentinel.probe_orphan_containers()
    assert p.ok  # task 7 is Running


def test_orphan_podman_unavailable_skips(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sentinel, "_run", lambda *a, **k: (1, "command not found: podman"))
    p = sentinel.probe_orphan_containers()
    assert p.ok
    assert p.signature == "orphans:skip"


# --------------------------------------------------------------------------- #
# 0.3 — own-channel probe
# --------------------------------------------------------------------------- #
def test_alert_channel_ok(monkeypatch: pytest.MonkeyPatch, tmp_path) -> None:  # type: ignore[no-untyped-def]
    monkeypatch.setattr(sentinel, "STATE_PATH", tmp_path / "state.json")
    monkeypatch.setattr(sentinel.urllib.request, "urlopen", _fake_urlopen(200))
    p = sentinel.probe_alert_channel()
    assert p.ok
    assert p.signature == "alert_channel:ok"


def test_alert_channel_unreachable(monkeypatch: pytest.MonkeyPatch) -> None:
    def boom(*_a: Any, **_k: Any) -> Any:
        raise urllib.error.URLError("Connection refused")

    monkeypatch.setattr(sentinel.urllib.request, "urlopen", boom)
    p = sentinel.probe_alert_channel()
    assert not p.ok
    assert p.signature == "alert_channel:unreachable"


def test_alert_channel_undelivered_streak(monkeypatch: pytest.MonkeyPatch, tmp_path) -> None:  # type: ignore[no-untyped-def]
    """Reachable server but N consecutive delivery failures -> FAIL."""
    state = tmp_path / "state.json"
    state.write_text(json.dumps({sentinel._NOTIFY_STREAK_KEY: "3"}), encoding="utf-8")
    monkeypatch.setattr(sentinel, "STATE_PATH", state)
    monkeypatch.setattr(sentinel, "_NOTIFY_FAIL_THRESHOLD", 3)
    monkeypatch.setattr(sentinel.urllib.request, "urlopen", _fake_urlopen(200))
    p = sentinel.probe_alert_channel()
    assert not p.ok
    assert "undelivered" in p.signature


# --------------------------------------------------------------------------- #
# 0.2 — notify-swallow fix: undelivered failure re-fires + local fallback
# --------------------------------------------------------------------------- #
def test_notify_failure_refires_and_falls_back(monkeypatch: pytest.MonkeyPatch, tmp_path) -> None:  # type: ignore[no-untyped-def]
    """When _notify returns False, the failure signature is NOT deduped (so it
    re-fires next cycle), a local notify-send fallback is attempted, and the
    notify-fail streak is incremented."""
    monkeypatch.setattr(sentinel, "STATE_PATH", tmp_path / "state.json")
    monkeypatch.setattr(sentinel, "STATUS_PATH", tmp_path / "status.json")
    monkeypatch.setattr(sentinel, "PROBES", (lambda: sentinel.Probe("x", False, "bad", "x:bad"),))
    # Seed a baseline so the next runs are not the suppressed first run.
    monkeypatch.setattr(sentinel, "_notify", lambda *a, **k: False)
    fallbacks: list[str] = []
    monkeypatch.setattr(sentinel, "_notify_fallback", lambda t, m: fallbacks.append(t))
    sentinel.run()  # baseline record
    assert not fallbacks  # baseline never notifies
    # Now a real cycle: prev has x:bad but as baseline it equals current, so no
    # alert. Simulate a *changed* failure by wiping the probe's stored signature.
    state = json.loads((tmp_path / "state.json").read_text())
    state["x"] = "ok"  # pretend x was healthy last cycle -> this cycle is a NEW failure
    (tmp_path / "state.json").write_text(json.dumps(state), encoding="utf-8")

    sentinel.run()
    assert fallbacks == ["lab sentinel: 1 issue(s)"]
    after = json.loads((tmp_path / "state.json").read_text())
    # Undelivered: signature reverted to prev ("ok"), NOT deduped to x:bad.
    assert after["x"] == "ok"
    assert after[sentinel._NOTIFY_STREAK_KEY] == "1"

    # Next cycle with delivery working: alert fires (still != saved "ok") and the
    # streak resets.
    sent: list[str] = []
    monkeypatch.setattr(sentinel, "_notify", lambda *a, **k: sent.append(a[0]) or True)
    sentinel.run()
    assert sent  # re-fired because it was never deduped
    final = json.loads((tmp_path / "state.json").read_text())
    assert final["x"] == "x:bad"  # now delivered -> deduped
    assert final[sentinel._NOTIFY_STREAK_KEY] == "0"
