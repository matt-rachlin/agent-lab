"""Steward body tools (EXP-024).

Strict read-only surface: every tool's ``side_effect`` is ``"read"`` (or
``"external_read"`` for the MLflow HTTP query). No write, no irreversible,
no shell-exec of arbitrary commands — each tool is a fixed-shape query
against a known endpoint.

The tools return compact JSON-serializable dicts; the LAR pipes them to the
model which composes a markdown brief. Anything the model writes that isn't
in the tools' return values is, by H2 design, ungrounded and a finding
violation.
"""

from __future__ import annotations

import json
import os
import re
import socket
import subprocess
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import httpx
import psycopg

from lab.bodies._common import code_root, frontmatter_title, mlflow_base_urls, tailnet_host
from lab.core.settings import get_settings
from lab.platform.agent_runtime import Tool

#: Path the steward treats as the lab repo root. Resolved from settings so tests
#: can override with a temp dir.
_CODE_ROOT = code_root()

#: m-box tailnet IP. Rootless-podman/pasta containers reach host services here,
#: NOT via localhost / host.containers.internal (MEMORY pasta gotcha). Host-side
#: execution falls back to 127.0.0.1.
_LAB_TAILNET_HOST = tailnet_host()


def _mlflow_base_urls() -> list[str]:
    """MLflow REST base URLs to try, tailnet-first.

    In-container (ADR-039), MLflow on the host is only reachable via the
    tailnet IP — ``127.0.0.1``/``localhost`` do NOT resolve to the host from
    a rootless-podman container (MEMORY ``pasta_host_services_via_tailnet``).
    The EXP-024 INVALID-HARNESS run failed here: the old hardcoded
    ``127.0.0.1:5050`` was refused in-container, starving ``recent_mlflow``.

    Resolution: an explicit ``MLFLOW_TRACKING_URI`` / ``LAB_MLFLOW_URL`` wins
    (the spec sets it); otherwise try the tailnet IP first, then loopback for
    host/dev execution.
    """
    return mlflow_base_urls(_LAB_TAILNET_HOST)


#: Root of the daily restic/rsync backup tree (2026-06 laptop-on-fire runbook).
#: The real on-disk layout is ``/mnt/backup/lab/daily/<ts>/`` where ``<ts>`` is
#: ``backup.sh``'s ``date +%Y-%m-%d_%H%M%S`` (LOCAL time). Override with
#: ``LAB_BACKUP_ROOT`` (the container bind-mounts the tree elsewhere).
_BACKUP_ROOT = Path(os.environ.get("LAB_BACKUP_ROOT", "/mnt/backup/lab"))

#: A daily backup older than this many hours is stale (missed a night).
_BACKUP_FRESH_HOURS = 36.0

#: Matches a ``daily/<ts>`` snapshot dir name: ``2026-07-10_033311``.
_BACKUP_TS_RE = re.compile(r"^\d{4}-\d{2}-\d{2}_\d{6}$")


def _parse_backup_ts(name: str) -> datetime | None:
    """Parse a ``daily/<ts>`` directory name to an AWARE datetime.

    The freshness check keys off THIS (the timestamp encoded in the dir name,
    which is the authoritative backup time) rather than the directory mtime:
    an rsync ``--link-dest`` run, a restore, or a prune touching siblings can
    perturb mtimes and pick the wrong "newest" snapshot or misreport its age.
    ``backup.sh`` stamps local time, so the naive parse is localized via
    ``astimezone()``.
    """
    if not _BACKUP_TS_RE.match(name):
        return None
    try:
        return datetime.strptime(name, "%Y-%m-%d_%H%M%S").astimezone()
    except ValueError:
        return None


#: Host-snapshot fallbacks (ADR-039). ``pueue`` (unix socket owned by uid 1000,
#: mode 0700) and ``nvidia-smi`` (GPU device) are host-only resources a
#: userns-mapped, gVisor'd, non-root container cannot reach directly. Rather
#: than grant the sandbox socket/device access, ``lab_container_run`` snapshots
#: these read-only on the host BEFORE launch and bind-mounts the output ro at
#: these paths; the tools read the snapshot when the live binary is unreachable.
#: On host/dev execution the env vars are unset and the tools shell out live.
_PUEUE_SNAPSHOT = os.environ.get("LAB_PUEUE_SNAPSHOT")
_GPU_SNAPSHOT = os.environ.get("LAB_GPU_SNAPSHOT")


def _cutoff_iso(hours: int) -> str:
    """ISO-8601 UTC timestamp `hours` ago."""
    return (datetime.now(UTC) - timedelta(hours=hours)).strftime("%Y-%m-%dT%H:%M:%SZ")


def _parse_ts(s: str | None) -> datetime | None:
    """Parse an RFC3339 / ISO-8601 timestamp to an AWARE datetime.

    pueue emits RFC3339 with a numeric offset and up to nanosecond precision
    (``2026-07-09T03:31:01.123456789-04:00``). Comparing that as a STRING to a
    ``...Z`` cutoff is wrong: ``-04:00`` sorts after ``Z`` lexicographically, so
    a job that finished 3h ago can read as outside a 24h window (EXP-024 class
    bug). Normalize ``Z`` -> ``+00:00`` and truncate sub-second digits to the 6
    that ``datetime.fromisoformat`` accepts. Naive inputs are assumed UTC.
    """
    if not s:
        return None
    txt = s.strip()
    txt = re.sub(r"(\.\d{6})\d+", r"\1", txt)  # ns -> us
    if txt.endswith("Z"):
        txt = txt[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(txt)
    except ValueError:
        return None
    return dt.replace(tzinfo=UTC) if dt.tzinfo is None else dt


# ---------------------------------------------------------------------------
# 1. pueue_status — queue scan
# ---------------------------------------------------------------------------


def pueue_status(since_hours: int = 24) -> dict[str, Any]:
    """Recent pueue task outcomes + currently-running jobs with age.

    Returns ``{ok, group_counts, recent_failures, recent_done_count,
    running_tasks, long_running_count, since_hours}``. Each entry in
    ``recent_failures`` is ``{id, label, end, status}``; each in
    ``running_tasks`` is ``{id, label, group, start, age_hours, long_running}``
    (``long_running`` true at ≥1h) so the brief can flag over-running jobs
    (H3 item 4).

    In-container the ``pueue`` binary + its unix socket are unreachable; a host
    snapshot of ``pueue status --json`` is bind-mounted ro at
    ``$LAB_PUEUE_SNAPSHOT`` and read here instead of shelling out.
    """
    raw: str
    if _PUEUE_SNAPSHOT and Path(_PUEUE_SNAPSHOT).exists():
        try:
            raw = Path(_PUEUE_SNAPSHOT).read_text(encoding="utf-8")
        except OSError as exc:
            return {"ok": False, "error": f"snapshot read: {exc}"}
        if not raw.strip():
            return {"ok": False, "error": "pueue snapshot empty (host command failed?)"}
    else:
        try:
            proc = subprocess.run(
                ["pueue", "status", "--json"],
                capture_output=True,
                text=True,
                timeout=10,
                check=False,
            )
        except (OSError, subprocess.SubprocessError) as exc:
            return {"ok": False, "error": str(exc)}
        if proc.returncode != 0:
            return {"ok": False, "error": proc.stderr.strip()[:200]}
        raw = proc.stdout or "{}"
    try:
        data = json.loads(raw or "{}")
    except json.JSONDecodeError as exc:
        return {"ok": False, "error": f"parse: {exc}"}
    cutoff_dt = datetime.now(UTC) - timedelta(hours=since_hours)
    now = datetime.now(UTC)
    group_counts: dict[str, dict[str, int]] = {}
    recent_failures: list[dict[str, Any]] = []
    running_tasks: list[dict[str, Any]] = []
    recent_done = 0
    for tid, t in (data.get("tasks") or {}).items():
        group = t.get("group") or "default"
        status_obj = t.get("status", {})
        if isinstance(status_obj, dict):
            status = next(iter(status_obj.keys()))
            end = status_obj.get("Done", {}).get("end") or status_obj.get("Failed", {}).get("end")
            start = (
                status_obj.get(status, {}).get("start")
                if isinstance(status_obj.get(status), dict)
                else None
            )
        else:
            status = str(status_obj)
            end = None
            start = None
        g = group_counts.setdefault(group, {})
        g[status] = g.get(status, 0) + 1
        if status == "Running":
            # Compute how long this job has been running so the brief can flag
            # long-runners (H3 item 4). pueue timestamps are ISO-8601 with tz.
            age_h: float | None = None
            start_dt = _parse_ts(start)
            if start_dt is not None:
                age_h = round((now - start_dt).total_seconds() / 3600.0, 2)
            running_tasks.append(
                {
                    "id": int(tid),
                    "label": t.get("label") or t.get("command", "")[:60],
                    "group": group,
                    "start": start,
                    "age_hours": age_h,
                    # A job past 1h is the "unexpectedly long" threshold the
                    # morning checklist cares about; the model decides severity.
                    "long_running": bool(age_h is not None and age_h >= 1.0),
                }
            )
        end_dt = _parse_ts(end)
        if end_dt is not None and end_dt >= cutoff_dt:
            if status in ("Failed", "Killed"):
                recent_failures.append(
                    {
                        "id": int(tid),
                        "label": t.get("label") or t.get("command", "")[:60],
                        "end": end,
                        "end_dt": end_dt,
                        "status": status,
                    }
                )
            elif status == "Done":
                recent_done += 1
    # Sort by the PARSED datetime, not the raw string (offset vs Z string sort
    # is wrong). Drop the helper key before returning.
    recent_failures.sort(key=lambda e: e["end_dt"], reverse=True)
    for e in recent_failures:
        e.pop("end_dt", None)
    running_tasks.sort(key=lambda e: (e.get("age_hours") is None, -(e.get("age_hours") or 0.0)))
    return {
        "ok": True,
        "group_counts": group_counts,
        "recent_failures": recent_failures[:10],
        "recent_done_count": recent_done,
        "running_tasks": running_tasks[:10],
        "long_running_count": sum(1 for r in running_tasks if r["long_running"]),
        "since_hours": since_hours,
    }


# ---------------------------------------------------------------------------
# 2. gpu_state
# ---------------------------------------------------------------------------


def gpu_state() -> dict[str, Any]:
    """Live GPU utilization + VRAM use + temperature.

    Host/dev: single ``nvidia-smi`` shell-out. In-container the GPU device is
    not passed through (ADR-039 posture — the sandbox never touches the GPU);
    a host snapshot of the same ``nvidia-smi`` query is bind-mounted ro at
    ``$LAB_GPU_SNAPSHOT`` and parsed here instead.
    """
    stdout: str
    if _GPU_SNAPSHOT and Path(_GPU_SNAPSHOT).exists():
        try:
            stdout = Path(_GPU_SNAPSHOT).read_text(encoding="utf-8")
        except OSError as exc:
            return {"ok": False, "error": f"snapshot read: {exc}"}
        if not stdout.strip():
            return {"ok": False, "error": "gpu snapshot empty (host command failed?)"}
    else:
        try:
            proc = subprocess.run(
                [
                    "nvidia-smi",
                    "--query-gpu=utilization.gpu,memory.used,memory.total,temperature.gpu",
                    "--format=csv,noheader,nounits",
                ],
                capture_output=True,
                text=True,
                timeout=5,
                check=False,
            )
        except (OSError, subprocess.SubprocessError) as exc:
            return {"ok": False, "error": str(exc)}
        if proc.returncode != 0:
            return {"ok": False, "error": proc.stderr.strip()[:200]}
        stdout = proc.stdout or ""
    line = stdout.strip().splitlines()[0] if stdout.strip() else ""
    parts = [p.strip() for p in line.split(",")]
    if len(parts) < 4:
        return {"ok": False, "error": f"unexpected nvidia-smi output: {line!r}"}
    try:
        return {
            "ok": True,
            "util_pct": int(parts[0]),
            "vram_used_mib": int(parts[1]),
            "vram_total_mib": int(parts[2]),
            "temp_c": int(parts[3]),
        }
    except ValueError as exc:
        return {"ok": False, "error": f"parse: {exc}"}


# ---------------------------------------------------------------------------
# 3. doc_health — broken_deps + orphans from ~/db/m/docs.db
# ---------------------------------------------------------------------------


def doc_health() -> dict[str, Any]:
    """Doc-graph health: broken-deps count, orphan count, 5 oldest broken deps.

    Reads the doc-graph SQLite directly (lab zone only) so it can run without
    `m docs status` shell-out (which trips the lab's sandbox per CLAUDE.md).

    Path resolution: ``$LAB_DOCS_DB`` wins (the container spec bind-mounts the
    host DB ro at ``/db/m/docs.db`` and sets this env — HOME=/home/agent
    in-container so ``~/db/m/docs.db`` does not exist, which starved this tool
    in the EXP-024 INVALID-HARNESS run). Falls back to ``~/db/m/docs.db`` for
    host/dev. When reading the env-provided (read-only, bind-mounted) path we
    open with ``immutable=1`` so a WAL-mode DB reads its main file without
    needing writable ``-wal``/``-shm`` sidecars.
    """
    import sqlite3

    env_db = os.environ.get("LAB_DOCS_DB")
    if env_db:
        db_path = Path(env_db)
        open_uri = f"file:{db_path}?immutable=1"
    else:
        db_path = Path.home() / "db" / "m" / "docs.db"
        open_uri = f"file:{db_path}?mode=ro"
    if not db_path.exists():
        return {"ok": False, "error": f"docs.db not found at {db_path}"}
    try:
        conn = sqlite3.connect(open_uri, uri=True)
        conn.row_factory = sqlite3.Row
        cur = conn.cursor()
        broken_n = cur.execute(
            "SELECT COUNT(*) AS n FROM doc_deps d "
            "LEFT JOIN docs t ON t.doc_id = d.dep_target "
            "WHERE d.dep_kind='doc' AND t.doc_id IS NULL "
            "AND EXISTS (SELECT 1 FROM docs s WHERE s.doc_id=d.doc_id AND s.zone='lab')"
        ).fetchone()["n"]
        orphan_n = cur.execute(
            "SELECT COUNT(*) AS n FROM docs d "
            "WHERE d.zone='lab' AND d.kind IN ('exp', 'finding', 'adr') "
            "AND NOT EXISTS (SELECT 1 FROM doc_deps dd WHERE dd.dep_target = d.doc_id)"
        ).fetchone()["n"]
        broken_top = cur.execute(
            "SELECT d.doc_id AS source, d.dep_target AS missing FROM doc_deps d "
            "LEFT JOIN docs t ON t.doc_id = d.dep_target "
            "WHERE d.dep_kind='doc' AND t.doc_id IS NULL "
            "AND EXISTS (SELECT 1 FROM docs s WHERE s.doc_id=d.doc_id AND s.zone='lab') "
            "ORDER BY d.doc_id LIMIT 5"
        ).fetchall()
        conn.close()
        return {
            "ok": True,
            "broken_deps_count": broken_n,
            "orphan_count": orphan_n,
            "top_broken_deps": [
                {"source": r["source"], "missing_target": r["missing"]} for r in broken_top
            ],
        }
    except sqlite3.Error as exc:
        return {"ok": False, "error": str(exc)}


# ---------------------------------------------------------------------------
# 4. recent_mlflow
# ---------------------------------------------------------------------------


def recent_mlflow(since_hours: int = 24) -> dict[str, Any]:
    """Experiments whose last update is within `since_hours`.

    Hits the MLflow REST search-experiments endpoint. Reports
    `experiment_id + name + scoreboard tier tags` when present.
    """
    since_ms = int((time.time() - since_hours * 3600) * 1000)
    body: dict[str, Any] | None = None
    last_err: str = "no mlflow endpoint tried"
    for base in _mlflow_base_urls():
        try:
            r = httpx.post(
                f"{base}/api/2.0/mlflow/experiments/search",
                json={"max_results": 200},
                timeout=10.0,
            )
            r.raise_for_status()
            body = r.json()
            break
        except (httpx.HTTPError, ValueError) as exc:
            last_err = f"{base}: {exc}"
            continue
    if body is None:
        return {"ok": False, "error": last_err}
    out: list[dict[str, Any]] = []
    for e in body.get("experiments", []):
        try:
            last = int(e.get("last_update_time") or 0)
        except (TypeError, ValueError):
            continue
        if last < since_ms:
            continue
        tags = {t["key"]: t["value"] for t in (e.get("tags") or [])}
        out.append(
            {
                "experiment_id": e.get("experiment_id"),
                "name": e.get("name"),
                "tier0": tags.get("scoreboard.tier-0-measured.status"),
                "tier1": tags.get("scoreboard.tier-1-deployable.status"),
                "last_update_time": last,
            }
        )
    out.sort(key=lambda x: x.get("last_update_time", 0), reverse=True)
    return {"ok": True, "count": len(out), "experiments": out[:20], "since_hours": since_hours}


# ---------------------------------------------------------------------------
# 5. recent_findings — fs scan
# ---------------------------------------------------------------------------


def recent_findings(since_hours: int = 24) -> dict[str, Any]:
    """Findings authored within `since_hours`, by GIT AUTHORED DATE.

    NOT filesystem mtime: a checkout / rebase / ``touch`` rewrites mtimes on
    every finding, so the mtime scan reported the entire corpus as "authored
    since yesterday" every morning (the production false positive in the
    steward's live brief). Git's author date is the real authoring signal. A
    finding counts when its NEWEST commit touching it falls inside the window.
    Reads `title` from the current file's frontmatter.
    """
    findings_dir = _CODE_ROOT / "docs" / "findings"
    if not findings_dir.exists():
        return {"ok": False, "error": f"findings dir not found: {findings_dir}"}
    rel = findings_dir.relative_to(_CODE_ROOT) if findings_dir.is_relative_to(_CODE_ROOT) else None
    pathspec = str(rel) if rel is not None else str(findings_dir)
    try:
        proc = subprocess.run(
            [
                "git",
                "-C",
                str(_CODE_ROOT),
                "log",
                f"--since={since_hours} hours ago",
                "--name-only",
                "--pretty=format:%x00%aI",
                "--",
                pathspec,
            ],
            capture_output=True,
            text=True,
            timeout=15,
            check=False,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        return {"ok": False, "error": f"git log failed: {exc}"}
    if proc.returncode != 0:
        return {"ok": False, "error": f"git log: {proc.stderr.strip()[:200]}"}

    # Parse the log: each commit record starts with "\x00<authored-iso>" then a
    # blank line and its changed files. git log is reverse-chronological, so the
    # first date seen for a file is its newest commit.
    latest: dict[str, str] = {}
    cur_date = ""
    for raw in proc.stdout.splitlines():
        if raw.startswith("\x00"):
            cur_date = raw[1:].strip()
            continue
        name = raw.strip()
        if not name or not cur_date:
            continue
        p = Path(name)
        if p.suffix != ".md" or not p.name.startswith("F-"):
            continue
        latest.setdefault(p.stem, cur_date)

    out: list[dict[str, Any]] = []
    for stem, iso in latest.items():
        title = "(untitled)"
        fpath = findings_dir / f"{stem}.md"
        try:
            text = fpath.read_text(encoding="utf-8")
        except OSError:
            text = ""
        title = frontmatter_title(text, heading_fallback=False)
        out.append({"slug": stem, "title": title[:120], "authored_iso": iso})
    out.sort(key=lambda x: x["authored_iso"], reverse=True)
    # Explicit count so the brief reports a deterministic tool-computed number
    # rather than the model re-counting the list (an EXP-024 H5 non-idempotency
    # source: same list, different model counts across runs).
    return {"ok": True, "count": len(out), "findings": out, "since_hours": since_hours}


# ---------------------------------------------------------------------------
# 6. unauthored_experiments — EXPs done but no F-NNN
# ---------------------------------------------------------------------------


def unauthored_experiments() -> dict[str, Any]:
    """Experiments with status='done' that have no finding referencing them.

    Joins `experiments.experiment_id` against `findings.source_exp`. The lab
    convention is one F-NNN per EXP finishing; gaps surface here.
    """
    try:
        with (
            psycopg.connect(get_settings().pg_dsn) as conn,
            conn.cursor() as cur,
        ):
            cur.execute(
                """
                SELECT e.slug, e.title, e.completed_at
                FROM experiments e
                LEFT JOIN findings f ON f.source_exp = e.experiment_id
                WHERE e.status = 'done'
                  AND e.completed_at > NOW() - INTERVAL '7 days'
                  AND f.finding_id IS NULL
                ORDER BY e.completed_at DESC
                LIMIT 20
                """
            )
            rows = cur.fetchall()
    except psycopg.Error as exc:
        return {"ok": False, "error": str(exc)}
    return {
        "ok": True,
        "count": len(rows),
        "experiments": [
            {
                "slug": r[0],
                "title": (r[1] or "")[:120],
                "completed_at": r[2].isoformat() if r[2] else None,
            }
            for r in rows
        ],
    }


# ---------------------------------------------------------------------------
# 7. service_health — core lab services reachable?
# ---------------------------------------------------------------------------


def _tcp_up(host: str, port: int, timeout: float) -> bool:
    """True iff a TCP connection to `host:port` opens within `timeout`.

    Soft: any socket error (refused, timeout, DNS) means down, never raises.
    """
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def _url_host_port(url: str, default_port: int) -> tuple[str, int] | None:
    """Parse ``host:port`` from a service URL/DSN. Returns None if unusable."""
    try:
        parsed = urlsplit(url if "://" in url else f"//{url}")
    except ValueError:
        return None
    host = parsed.hostname
    if not host:
        return None
    return host, parsed.port or default_port


def _service_candidates(name: str, port: int) -> list[tuple[str, int]]:
    """Ordered (host, port) candidates to probe for ``name``.

    For services whose in-container endpoint differs from the host tailnet
    address, the configured URL wins first. The EXP-024 INVALID-HARNESS run
    reported litellm falsely *down*: the model reaches it via the
    ``lab-litellm:4000`` bridge name (``LAB_LITELLM_URL``), but the probe only
    tried tailnet/loopback ``:4000`` where the host proxy does not listen.
    """
    env_url = {
        "litellm": os.environ.get("LAB_LITELLM_URL") or os.environ.get("LAB_LITELLM_BASE_URL"),
        "mlflow": os.environ.get("MLFLOW_TRACKING_URI") or os.environ.get("LAB_MLFLOW_URL"),
        "ollama": os.environ.get("OLLAMA_HOST"),
        # valkey/postgres had NO env candidates, so inside the egress-internal
        # container (tailnet unroutable, nothing on loopback) both read falsely
        # *down* in the delivered brief (2026-07-14) — the same bug this map
        # already fixed for litellm. Their bridge endpoints come from the spec
        # env: LABJOBS_REDIS_URL=redis://lab-valkey:6379, LAB_PG_DSN=...@lab-pg.
        "valkey": (
            os.environ.get("CREW_REDIS_URL")
            or os.environ.get("LABJOBS_REDIS_URL")
            or os.environ.get("LAB_REDIS_URL")
        ),
        "postgres": os.environ.get("LAB_PG_DSN") or os.environ.get("CREW_PG_DSN"),
    }.get(name)
    candidates: list[tuple[str, int]] = []
    if env_url:
        hp = _url_host_port(env_url, port)
        if hp:
            candidates.append(hp)
    for host in (_LAB_TAILNET_HOST, "127.0.0.1"):
        if (host, port) not in candidates:
            candidates.append((host, port))
    return candidates


def _reach(name: str, port: int, timeout: float) -> tuple[bool, str | None]:
    """Reachability of a service. Tries its configured endpoint (container
    path) then tailnet/loopback (host path). Returns (up, endpoint)."""
    for host, cport in _service_candidates(name, port):
        if _tcp_up(host, cport, timeout):
            return True, f"{host}:{cport}"
    return False, None


def _http_ready(url: str, timeout: float) -> bool:
    """True iff an HTTP GET to `url` returns < 500. Soft: any error is down."""
    try:
        r = httpx.get(url, timeout=timeout)
        return r.status_code < 500
    except httpx.HTTPError:
        return False


def service_health(timeout_s: float = 2.0) -> dict[str, Any]:
    """Reachability of the core lab services (soft-degrade, read-only).

    Checks valkey(6379), litellm(4000), ollama(11434), mlflow(5050),
    postgres(5432). A down service is reported as ``up: false`` with the
    reason — never raised — so a dead service surfaces in the brief instead
    of crashing the run.

    Returns ``{ok, services, down, all_up, checked_at}`` where ``services`` maps
    each name to ``{up, endpoint}`` (plus ``ready`` for the HTTP-probed ones).
    """
    ports = {
        "valkey": 6379,
        "litellm": 4000,
        "ollama": 11434,
        "mlflow": 5050,
        "postgres": 5432,
    }
    services: dict[str, Any] = {}
    for name, port in ports.items():
        up, endpoint = _reach(name, port, timeout_s)
        entry: dict[str, Any] = {"up": up, "endpoint": endpoint, "port": port}
        # For HTTP services, a TCP-open socket may still not be serving; probe
        # the readiness path (on the SAME endpoint that opened) so a wedged
        # proxy reads as degraded, not up.
        if up and endpoint is not None:
            host, _, eport = endpoint.partition(":")
            base = f"http://{host}:{eport or port}"
            if name == "litellm":
                entry["ready"] = _http_ready(f"{base}/health/readiness", timeout_s)
            elif name == "mlflow":
                entry["ready"] = _http_ready(f"{base}/health", timeout_s)
            elif name == "ollama":
                entry["ready"] = _http_ready(f"{base}/api/version", timeout_s)
        services[name] = entry
    down = [n for n, e in services.items() if not e["up"]]
    return {
        "ok": True,
        "services": services,
        "down": down,
        "all_up": not down,
        "checked_at": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
    }


# ---------------------------------------------------------------------------
# 8. backup_status — did the daily backup run?
# ---------------------------------------------------------------------------


def _dir_bytes(path: Path) -> int | None:
    """Best-effort total size of the files directly under `path` (one level,
    plus recursive). Returns None on any stat error. Read-only walk."""
    try:
        total = 0
        for p in path.rglob("*"):
            try:
                if p.is_file():
                    total += p.stat().st_size
            except OSError:
                continue
        return total
    except OSError:
        return None


def backup_status() -> dict[str, Any]:
    """Freshness of the daily lab backup (read-only stat/read, soft-degrade).

    Locates the newest ``/mnt/backup/lab/daily/<ts>/`` directory, reports its
    age, reads its ``MANIFEST.txt``, and checks for the external unique-work
    backup ``/mnt/backup/lab/unique-work-*``. A missing backup is reported as
    ``fresh: false`` with a note (not raised) so "backup did NOT run" surfaces
    in the brief.

    Returns ``{ok, mount_present, last_backup, age_hours, fresh, manifest,
    total_bytes, unique_work}``.
    """
    daily_dir = _BACKUP_ROOT / "daily"
    unique = (
        sorted(p.name for p in _BACKUP_ROOT.glob("unique-work-*")) if _BACKUP_ROOT.exists() else []
    )
    unique_work = {"present": bool(unique), "names": unique[:10]}

    if not daily_dir.exists():
        return {
            "ok": True,
            "mount_present": _BACKUP_ROOT.exists(),
            "last_backup": None,
            "age_hours": None,
            "fresh": False,
            "note": f"daily backup dir missing: {daily_dir}",
            "manifest": None,
            "total_bytes": None,
            "unique_work": unique_work,
        }

    try:
        subdirs = [p for p in daily_dir.iterdir() if p.is_dir()]
    except OSError as exc:
        return {
            "ok": False,
            "error": str(exc),
            "unique_work": unique_work,
        }
    if not subdirs:
        return {
            "ok": True,
            "mount_present": True,
            "last_backup": None,
            "age_hours": None,
            "fresh": False,
            "note": f"no dated backup snapshots under {daily_dir}",
            "manifest": None,
            "total_bytes": None,
            "unique_work": unique_work,
        }

    # Newest snapshot by the timestamp in its NAME (authoritative), falling back
    # to mtime for any oddly-named dir. Age is measured from the parsed <ts>.
    def _sort_key(p: Path) -> float:
        ts = _parse_backup_ts(p.name)
        return ts.timestamp() if ts is not None else p.stat().st_mtime

    newest = max(subdirs, key=_sort_key)
    newest_ts = _parse_backup_ts(newest.name)
    mtime = newest.stat().st_mtime
    if newest_ts is not None:
        age_hours = round((datetime.now(newest_ts.tzinfo) - newest_ts).total_seconds() / 3600.0, 1)
    else:
        age_hours = round((time.time() - mtime) / 3600.0, 1)

    manifest_summary: dict[str, Any] | None = None
    manifest_path = newest / "MANIFEST.txt"
    if manifest_path.exists():
        try:
            text = manifest_path.read_text(encoding="utf-8", errors="replace")
            lines = [ln for ln in text.splitlines() if ln.strip()]
            manifest_summary = {
                "present": True,
                "line_count": len(lines),
                "head": lines[:8],
            }
        except OSError as exc:
            manifest_summary = {"present": True, "error": str(exc)}
    else:
        manifest_summary = {"present": False}

    return {
        "ok": True,
        "mount_present": True,
        "last_backup": newest.name,
        "last_backup_mtime": datetime.fromtimestamp(mtime, tz=UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "age_hours": age_hours,
        "fresh": age_hours <= _BACKUP_FRESH_HOURS,
        "manifest": manifest_summary,
        "total_bytes": _dir_bytes(newest),
        "unique_work": unique_work,
    }


# ---------------------------------------------------------------------------
# Tool registry
# ---------------------------------------------------------------------------


def build_tools() -> list[Tool]:
    """The steward's tools as ADR-012 ``Tool`` instances. All read-only;
    `recent_mlflow` is `external_read` because it talks to a network service
    (loopback, but the side-effect classification is network-touch)."""
    no_args: dict[str, Any] = {"type": "object", "properties": {}}
    since_arg: dict[str, Any] = {
        "type": "object",
        "properties": {"since_hours": {"type": "integer"}},
    }
    return [
        Tool(
            name="pueue_status",
            description="Recent pueue task outcomes (group counts + failures + done count).",
            parameters=since_arg,
            impl=pueue_status,
            side_effect="read",
        ),
        Tool(
            name="gpu_state",
            description="Live GPU utilization, VRAM use, temperature (single nvidia-smi).",
            parameters=no_args,
            impl=gpu_state,
            side_effect="read",
        ),
        Tool(
            name="doc_health",
            description="Lab doc-graph health: broken_deps + orphans counts + top-5 broken refs.",
            parameters=no_args,
            impl=doc_health,
            side_effect="read",
        ),
        Tool(
            name="recent_mlflow",
            description="MLflow experiments updated in the last `since_hours`, with scoreboard tier tags.",
            parameters=since_arg,
            impl=recent_mlflow,
            side_effect="external_read",
        ),
        Tool(
            name="recent_findings",
            description="F-NNN markdown files modified in the last `since_hours`.",
            parameters=since_arg,
            impl=recent_findings,
            side_effect="read",
        ),
        Tool(
            name="unauthored_experiments",
            description="EXPs completed in the last 7 days with no finding evidence yet.",
            parameters=no_args,
            impl=unauthored_experiments,
            side_effect="read",
        ),
        Tool(
            name="service_health",
            description=(
                "Reachability of core lab services (valkey/litellm/ollama/mlflow/"
                "postgres); flags any down. Soft-degrade, read-only."
            ),
            parameters=no_args,
            impl=service_health,
            side_effect="read",
        ),
        Tool(
            name="backup_status",
            description=(
                "Freshness of the daily lab backup + unique-work coverage "
                "(<36h = fresh). Read-only stat/read."
            ),
            parameters=no_args,
            impl=backup_status,
            side_effect="read",
        ),
    ]
