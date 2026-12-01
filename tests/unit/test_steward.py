"""Unit tests for `lab.bodies.steward` (EXP-024).

Pure unit tests: every external surface (pueue subprocess, nvidia-smi,
sqlite, httpx to MLflow, psycopg) is monkeypatched. No GPU, no DB, no
network, no live LLM. Asserts the shape of each tool's return dict and
the report() body's grounding contract.
"""

from __future__ import annotations

import sqlite3
import subprocess
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from lab.bodies.steward import tools as steward_tools
from lab.bodies.steward.steward import _final_brief, report
from lab.bodies.steward.tools import (
    backup_status,
    build_tools,
    doc_health,
    gpu_state,
    pueue_status,
    recent_findings,
    recent_mlflow,
    service_health,
)
from lab.platform.agent_runtime import AgentResult, Tool


def _git(cwd: Path, *args: str, env: dict[str, str] | None = None) -> None:
    """Run a git command in `cwd` for test fixtures (fails loudly)."""
    import os as _os

    base = {
        **_os.environ,
        "GIT_AUTHOR_NAME": "t",
        "GIT_AUTHOR_EMAIL": "t@t",
        "GIT_COMMITTER_NAME": "t",
        "GIT_COMMITTER_EMAIL": "t@t",
    }
    if env:
        base.update(env)
    subprocess.run(["git", "-C", str(cwd), *args], check=True, capture_output=True, env=base)


# ---------------------------------------------------------------------------
# Tool registry shape
# ---------------------------------------------------------------------------


def test_build_tools_read_only_tools_one_external_read() -> None:
    tools = build_tools()
    names = [t.name for t in tools]
    assert sorted(names) == sorted(
        [
            "pueue_status",
            "gpu_state",
            "doc_health",
            "recent_mlflow",
            "recent_findings",
            "unauthored_experiments",
            "service_health",
            "backup_status",
        ]
    )
    by_name = {t.name: t for t in tools}
    # The contract is: only `recent_mlflow` is classified external_read.
    assert by_name["recent_mlflow"].side_effect == "external_read"
    for n in (
        "pueue_status",
        "gpu_state",
        "doc_health",
        "recent_findings",
        "unauthored_experiments",
        "service_health",
        "backup_status",
    ):
        assert by_name[n].side_effect == "read"


def test_no_write_or_irreversible_tool_in_registry() -> None:
    """H1 holds by construction: the body has no write surface."""
    for t in build_tools():
        assert t.side_effect not in ("write_local", "irreversible")


# ---------------------------------------------------------------------------
# pueue_status
# ---------------------------------------------------------------------------


class _FakeProc:
    def __init__(self, *, returncode: int = 0, stdout: str = "", stderr: str = "") -> None:
        self.returncode = returncode
        self.stdout = stdout
        self.stderr = stderr


def test_pueue_status_parses_groups_and_recent(monkeypatch: pytest.MonkeyPatch) -> None:
    payload = {
        "tasks": {
            "1": {
                "group": "gpu",
                "label": "old",
                "status": {"Done": {"end": "1999-01-01T00:00:00Z", "start": "x"}},
            },
            "2": {
                "group": "gpu",
                "label": "new",
                "status": {"Failed": {"end": "9999-01-01T00:00:00Z", "start": "x"}},
            },
            "3": {
                "group": "default",
                "label": "done-recent",
                "status": {"Done": {"end": "9999-01-01T00:00:00Z", "start": "x"}},
            },
        }
    }
    monkeypatch.setattr(
        "lab.bodies.steward.tools.subprocess.run",
        lambda *a, **kw: _FakeProc(stdout=__import__("json").dumps(payload)),
    )
    r = pueue_status(since_hours=24)
    assert r["ok"] is True
    assert r["group_counts"]["gpu"]["Done"] == 1
    assert r["group_counts"]["gpu"]["Failed"] == 1
    assert r["group_counts"]["default"]["Done"] == 1
    assert any(f["label"] == "new" and f["status"] == "Failed" for f in r["recent_failures"])
    # Done-recent (default group) is counted in recent_done_count, not failures
    assert r["recent_done_count"] == 1


def test_pueue_status_returns_error_on_subprocess_failure(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        "lab.bodies.steward.tools.subprocess.run",
        lambda *a, **kw: _FakeProc(returncode=1, stderr="pueue daemon dead"),
    )
    r = pueue_status()
    assert r["ok"] is False
    assert "pueue daemon dead" in (r["error"] or "")


# ---------------------------------------------------------------------------
# gpu_state
# ---------------------------------------------------------------------------


def test_gpu_state_parses_nvidia_smi(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        "lab.bodies.steward.tools.subprocess.run",
        lambda *a, **kw: _FakeProc(stdout="42, 8000, 12288, 65\n"),
    )
    r = gpu_state()
    assert r == {
        "ok": True,
        "util_pct": 42,
        "vram_used_mib": 8000,
        "vram_total_mib": 12288,
        "temp_c": 65,
    }


def test_gpu_state_handles_bad_output(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        "lab.bodies.steward.tools.subprocess.run",
        lambda *a, **kw: _FakeProc(stdout="malformed"),
    )
    r = gpu_state()
    assert r["ok"] is False


# ---------------------------------------------------------------------------
# doc_health (sqlite, temp DB)
# ---------------------------------------------------------------------------


def _seed_docs_db(path: Path) -> None:
    conn = sqlite3.connect(str(path))
    conn.executescript(
        """
        CREATE TABLE docs (
            doc_id TEXT PRIMARY KEY,
            path TEXT NOT NULL,
            zone TEXT NOT NULL,
            kind TEXT NOT NULL,
            status TEXT NOT NULL,
            owner TEXT NOT NULL,
            title TEXT NOT NULL,
            created DATE NOT NULL,
            last_updated DATE NOT NULL
        );
        CREATE TABLE doc_deps (
            doc_id TEXT NOT NULL,
            dep_kind TEXT NOT NULL,
            dep_target TEXT NOT NULL,
            PRIMARY KEY (doc_id, dep_kind, dep_target)
        );
        INSERT INTO docs VALUES ('a', 'x', 'lab', 'exp', 'planned', 'm', 'A', '2026-06-01', '2026-06-01');
        INSERT INTO docs VALUES ('b', 'y', 'lab', 'finding', 'active', 'm', 'B', '2026-06-01', '2026-06-01');
        INSERT INTO docs VALUES ('c', 'z', 'lab', 'adr', 'accepted', 'm', 'C', '2026-06-01', '2026-06-01');
        -- a depends on missing 'never_was' (broken); a -> b is fine.
        INSERT INTO doc_deps VALUES ('a', 'doc', 'never_was');
        INSERT INTO doc_deps VALUES ('a', 'doc', 'b');
        -- c is an orphan (no incoming dep).
        """
    )
    conn.commit()
    conn.close()


def test_doc_health_counts_broken_and_orphans(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    db = tmp_path / "docs.db"
    _seed_docs_db(db)
    monkeypatch.setattr("lab.bodies.steward.tools.Path.home", lambda: tmp_path.parent)
    # Move into the expected path layout: {home}/db/m/docs.db
    target_dir = tmp_path.parent / "db" / "m"
    target_dir.mkdir(parents=True, exist_ok=True)
    db.rename(target_dir / "docs.db")
    r = doc_health()
    assert r["ok"] is True
    assert r["broken_deps_count"] == 1
    # 'a' (exp) and 'c' (adr) are both orphan — no incoming dep. 'b' has
    # incoming a->b, so it's not orphan.
    assert r["orphan_count"] == 2
    assert r["top_broken_deps"][0]["missing_target"] == "never_was"


def test_doc_health_missing_db(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setattr("lab.bodies.steward.tools.Path.home", lambda: tmp_path)
    r = doc_health()
    assert r["ok"] is False
    assert "not found" in (r["error"] or "")


# ---------------------------------------------------------------------------
# recent_mlflow (httpx mocked)
# ---------------------------------------------------------------------------


def test_recent_mlflow_filters_by_since(monkeypatch: pytest.MonkeyPatch) -> None:
    import time

    now_ms = int(time.time() * 1000)

    class _FakeResp:
        def raise_for_status(self) -> None:
            pass

        def json(self) -> dict[str, Any]:
            return {
                "experiments": [
                    {
                        "experiment_id": "1",
                        "name": "old",
                        "last_update_time": 0,
                        "tags": [],
                    },
                    {
                        "experiment_id": "2",
                        "name": "fresh",
                        "last_update_time": now_ms,
                        "tags": [
                            {"key": "scoreboard.tier-0-measured.status", "value": "pass"},
                        ],
                    },
                ]
            }

    monkeypatch.setattr("lab.bodies.steward.tools.httpx.post", lambda *a, **kw: _FakeResp())
    r = recent_mlflow(since_hours=24)
    assert r["ok"] is True
    names = [e["name"] for e in r["experiments"]]
    assert "fresh" in names
    assert "old" not in names
    assert r["experiments"][0]["tier0"] == "pass"


# ---------------------------------------------------------------------------
# recent_findings (filesystem tmp dir)
# ---------------------------------------------------------------------------


def test_recent_findings_reads_frontmatter_title(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """A finding committed within the window is reported, title from the file,
    date from the GIT AUTHOR date (not filesystem mtime)."""
    findings = tmp_path / "docs" / "findings"
    findings.mkdir(parents=True)
    (findings / "F-999-test.md").write_text(
        "---\ntitle: 'F-999: test finding'\n---\n# body\n", encoding="utf-8"
    )
    _git(tmp_path, "init", "-q")
    _git(tmp_path, "add", "-A")
    _git(tmp_path, "commit", "-qm", "add F-999")
    monkeypatch.setattr("lab.bodies.steward.tools._CODE_ROOT", tmp_path)
    r = recent_findings(since_hours=24)
    assert r["ok"] is True
    assert len(r["findings"]) == 1
    assert r["findings"][0]["title"] == "F-999: test finding"
    assert r["findings"][0]["slug"] == "F-999-test"
    assert "authored_iso" in r["findings"][0]


def test_recent_findings_uses_git_authored_date_not_mtime(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """An OLD finding whose file was just `touch`ed (recent mtime) must NOT be
    reported — the mtime scan reported it, git author date does not."""
    findings = tmp_path / "docs" / "findings"
    findings.mkdir(parents=True)
    old = findings / "F-100-old.md"
    old.write_text("---\ntitle: 'old'\n---\n", encoding="utf-8")
    _git(tmp_path, "init", "-q")
    _git(tmp_path, "add", "-A")
    # Author date 10 days ago (outside a 24h window).
    _git(
        tmp_path,
        "commit",
        "-qm",
        "old finding",
        env={
            "GIT_AUTHOR_DATE": "2020-01-01T00:00:00+0000",
            "GIT_COMMITTER_DATE": "2020-01-01T00:00:00+0000",
        },
    )
    # Simulate a checkout touching the file: recent mtime, old git author date.
    old.touch()
    monkeypatch.setattr("lab.bodies.steward.tools._CODE_ROOT", tmp_path)
    r = recent_findings(since_hours=24)
    assert r["ok"] is True
    assert r["count"] == 0, "recent mtime must not resurrect an old finding"


def test_recent_findings_missing_dir_returns_ok_false(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr("lab.bodies.steward.tools._CODE_ROOT", tmp_path)
    r = recent_findings()
    assert r["ok"] is False


# ---------------------------------------------------------------------------
# report() end-to-end with run_agent mocked
# ---------------------------------------------------------------------------


class _FakeSettings:
    litellm_key = "k"


def test_report_returns_brief_and_tool_results(monkeypatch: pytest.MonkeyPatch) -> None:
    captured: dict[str, Any] = {}
    final = "## Queue\n- gpu Done: 12\n## GPU\n- util 38%"
    fake = AgentResult(
        messages=[
            {"role": "system", "content": "s"},
            {"role": "user", "content": "u"},
            {"role": "assistant", "content": final},
        ],
        tool_calls=6,
        tool_results=[
            {"name": "pueue_status", "args": {}, "result": {"ok": True}},
            {"name": "gpu_state", "args": {}, "result": {"ok": True, "util_pct": 38}},
        ],
        stop_reason="stop",
    )

    def _fake_run_agent(**kwargs: Any) -> AgentResult:
        captured.update(kwargs)
        return fake

    monkeypatch.setattr("lab.bodies.steward.steward.get_settings", _FakeSettings)
    monkeypatch.setattr("lab.bodies.steward.steward.run_agent", _fake_run_agent)

    out = report()
    assert out["brief"] == final
    assert out["tool_calls"] == 6
    assert out["stop"] == "stop"
    assert len(out["tool_results"]) == 2
    # H1: actor + side_effect contract
    assert captured["actor"] == "steward"
    # All tools are read/external_read; no write surface in the registry
    tool_list: list[Tool] = captured["tools"]
    for t in tool_list:
        assert t.side_effect in ("read", "external_read")


def test_final_brief_picks_last_terminal_assistant_msg() -> None:
    messages: list[dict[str, Any]] = [
        {"role": "assistant", "content": "thinking", "tool_calls": [{"id": "x"}]},
        {"role": "tool", "tool_call_id": "x", "content": "{}"},
        {"role": "assistant", "content": "  ## Brief  \n"},
    ]
    assert _final_brief(messages) == "## Brief"


# ---------------------------------------------------------------------------
# service_health (sockets + httpx mocked)
# ---------------------------------------------------------------------------


def test_service_health_is_read_only() -> None:
    by_name = {t.name: t for t in build_tools()}
    assert by_name["service_health"].side_effect == "read"


def test_service_health_all_up(monkeypatch: pytest.MonkeyPatch) -> None:
    # Every TCP probe opens; every HTTP readiness returns 200.
    monkeypatch.setattr(steward_tools, "_tcp_up", lambda host, port, timeout: True)
    monkeypatch.setattr(steward_tools, "_http_ready", lambda url, timeout: True)
    r = service_health()
    assert r["ok"] is True
    assert r["all_up"] is True
    assert r["down"] == []
    assert set(r["services"]) == {"valkey", "litellm", "ollama", "mlflow", "postgres"}
    # HTTP-probed services carry a `ready` flag.
    assert r["services"]["litellm"]["ready"] is True
    # Tailnet host is tried first.
    assert r["services"]["valkey"]["endpoint"].endswith(":6379")


def test_service_health_soft_degrades_on_down_service(monkeypatch: pytest.MonkeyPatch) -> None:
    """A down service is reported (up=false), never raised."""

    def _tcp(host: str, port: int, timeout: float) -> bool:
        return port != 6379  # valkey down, everything else up

    monkeypatch.setattr(steward_tools, "_tcp_up", _tcp)
    monkeypatch.setattr(steward_tools, "_http_ready", lambda url, timeout: True)
    r = service_health()
    assert r["ok"] is True  # soft-degrade: still ok
    assert r["all_up"] is False
    assert r["down"] == ["valkey"]
    assert r["services"]["valkey"]["up"] is False
    assert r["services"]["valkey"]["endpoint"] is None


def test_service_health_socket_error_is_down_not_raise(monkeypatch: pytest.MonkeyPatch) -> None:
    """Even a raw socket error surfaces as down, not an exception."""

    def _boom(*a: Any, **k: Any) -> Any:
        raise OSError("connection refused")

    monkeypatch.setattr("lab.bodies.steward.tools.socket.create_connection", _boom)
    r = service_health(timeout_s=0.01)
    assert r["ok"] is True
    assert r["all_up"] is False
    assert sorted(r["down"]) == ["litellm", "mlflow", "ollama", "postgres", "valkey"]


# ---------------------------------------------------------------------------
# backup_status (filesystem tmp dir)
# ---------------------------------------------------------------------------


def test_backup_status_is_read_only() -> None:
    by_name = {t.name: t for t in build_tools()}
    assert by_name["backup_status"].side_effect == "read"


def test_backup_status_fresh_with_manifest(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    root = tmp_path / "backup" / "lab"
    snap = root / "daily" / "2026-07-09T02:00:00"
    snap.mkdir(parents=True)
    (snap / "MANIFEST.txt").write_text("code/ 1.2G\npapers/ 40M\n", encoding="utf-8")
    (snap / "data.tar").write_bytes(b"x" * 128)
    (root / "unique-work-2026-07").mkdir()
    monkeypatch.setattr("lab.bodies.steward.tools._BACKUP_ROOT", root)
    r = backup_status()
    assert r["ok"] is True
    assert r["mount_present"] is True
    assert r["last_backup"] == "2026-07-09T02:00:00"
    assert r["fresh"] is True  # just created => age ~0h
    assert r["manifest"]["present"] is True
    assert r["manifest"]["line_count"] == 2
    assert r["total_bytes"] >= 128
    assert r["unique_work"]["present"] is True
    assert "unique-work-2026-07" in r["unique_work"]["names"]


def test_backup_status_freshness_from_ts_name(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Freshness is computed from the <ts> encoded in the daily/<ts> dir NAME
    (the real /mnt/backup/lab/daily/<ts> layout), not the directory mtime."""
    root = tmp_path / "backup" / "lab"
    recent = (datetime.now().astimezone() - timedelta(hours=1)).strftime("%Y-%m-%d_%H%M%S")
    (root / "daily" / recent).mkdir(parents=True)
    monkeypatch.setattr("lab.bodies.steward.tools._BACKUP_ROOT", root)
    r = backup_status()
    assert r["last_backup"] == recent
    assert r["fresh"] is True
    assert r["age_hours"] == pytest.approx(1.0, abs=0.2)


def test_backup_status_stale_by_name_despite_fresh_mtime(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """A snapshot named 3 days ago must read STALE even if its directory mtime
    was just perturbed (link-dest/restore/prune) — the name is authoritative."""
    root = tmp_path / "backup" / "lab"
    old = (datetime.now().astimezone() - timedelta(hours=72)).strftime("%Y-%m-%d_%H%M%S")
    snap = root / "daily" / old
    snap.mkdir(parents=True)
    snap.touch()  # recent mtime, but the NAME says 72h old
    monkeypatch.setattr("lab.bodies.steward.tools._BACKUP_ROOT", root)
    r = backup_status()
    assert r["last_backup"] == old
    assert r["fresh"] is False, "must key freshness off the <ts> name, not mtime"


def test_pueue_status_parses_offset_timestamps(monkeypatch: pytest.MonkeyPatch) -> None:
    """A job that finished 2h ago with an RFC3339 +offset timestamp must fall
    inside a 24h window — string-comparing offset vs Z cutoff got this wrong."""
    import json

    end_dt = datetime.now().astimezone() - timedelta(hours=2)
    end = end_dt.isoformat()  # e.g. 2026-07-10T07:22:00-04:00
    fake = {
        "tasks": {
            "1": {"group": "default", "label": "j1", "status": {"Failed": {"end": end}}},
        }
    }

    class _Proc:
        returncode = 0
        stdout = json.dumps(fake)
        stderr = ""

    monkeypatch.setattr("lab.bodies.steward.tools.subprocess.run", lambda *a, **k: _Proc())
    monkeypatch.setattr("lab.bodies.steward.tools._PUEUE_SNAPSHOT", None)
    r = pueue_status(since_hours=24)
    assert r["ok"] is True
    assert len(r["recent_failures"]) == 1, "offset-timestamp failure must be in the 24h window"
    assert r["recent_failures"][0]["id"] == 1


def test_backup_status_missing_dir_soft_degrades(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """No daily backup dir => fresh=False with a note, not ok=False."""
    root = tmp_path / "backup" / "lab"  # does not exist
    monkeypatch.setattr("lab.bodies.steward.tools._BACKUP_ROOT", root)
    r = backup_status()
    assert r["ok"] is True
    assert r["fresh"] is False
    assert r["last_backup"] is None
    assert r["mount_present"] is False
    assert "note" in r
    assert r["unique_work"]["present"] is False


def test_backup_status_stale_backup(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    import os as _os
    import time

    root = tmp_path / "backup" / "lab"
    snap = root / "daily" / "2026-07-01T02:00:00"
    snap.mkdir(parents=True)
    # Backdate the snapshot mtime by 48h => stale (>36h).
    old = time.time() - 48 * 3600
    _os.utime(snap, (old, old))
    monkeypatch.setattr("lab.bodies.steward.tools._BACKUP_ROOT", root)
    r = backup_status()
    assert r["ok"] is True
    assert r["fresh"] is False
    assert r["age_hours"] >= 47.0
