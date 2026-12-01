"""Silent-failure sentinel — makes "systemd-green ≠ healthy" failures visible.

The 2026-07-11 state-of-the-lab audit found three live breakages (the
pueue->labjobs mirror auth, the nightly canary, the redis-in-backup NOAUTH)
that were ALL invisible to systemd and to the alerting stack, because the real
work fails *inside* an always-exit-0 wrapper or a pueue task while the unit
stays "active". This sentinel probes the things that actually break and pushes
an ntfy alert through the same token+topic the verified alertmanager relay uses.

Runs from a 15-minute user timer (``lab-sentinel.timer``). State-deduped: each
probe only alerts on a *changed* signature (new failure, or recovery), so a
persistent problem pings once, not every 15 minutes.

Run manually::

    python -m lab.observability.sentinel            # probe + alert on changes
    python -m lab.observability.sentinel --dry-run   # probe + print, never alert
    python -m lab.observability.sentinel --force      # alert even if unchanged
"""

from __future__ import annotations

# LABJOBS_EXEMPT: sub-second periodic probe, not a tracked job
# LAB_COMPLETION_EXEMPT: no LLM calls
import argparse
import contextlib
import json
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from typing import Any


def _data_home() -> Path:
    from lab.core.settings import get_settings

    return get_settings().data_home


def _services_root() -> Path:
    from lab.core.settings import get_settings

    return get_settings().services_root


def _analysis_root() -> Path:
    """Repo-root ``analysis/`` dir (steward + other pipeline artifacts)."""
    from lab.core.settings import get_settings

    return get_settings().code_root / "analysis"


STATE_PATH = Path(
    os.environ.get("LAB_SENTINEL_STATE", str(_data_home() / "logs" / "sentinel-state.json"))
)
STATUS_PATH = Path(
    os.environ.get("LAB_SENTINEL_STATUS", str(_data_home() / "logs" / "sentinel-status.json"))
)

# Daily-cadence user timers whose last run must be recent + successful.
_DAILY_TIMERS = ("lab-backup", "lab-canary", "steward")
# A daily job is "stale" if its last successful activation is older than this.
_DAILY_STALE_SEC = 26 * 3600
_CANARY_STATUS = _data_home() / "canary" / "status.json"
_VALKEY_PW_FILE = _services_root() / "valkey-password"
_BACKUP_DAILY_DIR = Path(os.environ.get("LAB_BACKUP_ROOT", "/mnt/backup/lab")) / "daily"

# steward.service only runs `pueue add`, so its ExecMainStatus is 0 even when the
# dispatched run fails — probe it by ARTIFACT instead (delivery.jsonl + brief mtime).
# Once past this local hour, a missing today-row in delivery.jsonl is a failure.
_STEWARD_CUTOFF_HOUR = int(os.environ.get("LAB_STEWARD_CUTOFF_HOUR", "9"))

# A container is an orphan candidate only once it has outlived a real sweep cell.
_ORPHAN_MIN_AGE_SEC = 6 * 3600

# State key: consecutive failed ntfy delivery attempts. Own-channel probe fails
# once this reaches the threshold ("a watchdog that can't reach a human is not a
# watchdog"). Kept out of the probe-name namespace with a reserved prefix.
_NOTIFY_STREAK_KEY = "__notify_fail_streak"
_NOTIFY_FAIL_THRESHOLD = int(os.environ.get("LAB_SENTINEL_NOTIFY_FAIL_THRESHOLD", "3"))


@dataclass(frozen=True)
class Probe:
    """One health probe outcome. ``signature`` is what dedup compares on."""

    name: str
    ok: bool
    detail: str
    signature: str


def _run(cmd: list[str], timeout: int = 15) -> tuple[int, str]:
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, check=False)
        return p.returncode, (p.stdout or "") + (p.stderr or "")
    except (OSError, subprocess.SubprocessError) as exc:
        return 1, str(exc)


def _now() -> float:
    return time.time()


# --------------------------------------------------------------------------- #
# Probes
# --------------------------------------------------------------------------- #
def probe_pueue_failures() -> Probe:
    """Real (non-test-fixture) failed/killed pueue tasks.

    Handles both pueue JSON shapes: status as a bare string ("Running") or a
    dict ({"Done": "Failed"} / {"Done": {"Failed": 1}}). Test-fixture tasks
    (paths under /tmp/pytest or /tmp/definitely-empty) are excluded — they
    pollute the real daemon but are benign.
    """
    rc, out = _run(["pueue", "status", "--json"])
    if rc != 0:
        return Probe(
            "pueue", False, f"pueue status failed: {out.strip()[:120]}", "pueue-unreachable"
        )
    try:
        data = json.loads(out)
    except json.JSONDecodeError as exc:
        return Probe("pueue", False, f"pueue json parse: {exc}", "pueue-badjson")
    tasks = data.get("tasks", {})
    bad: list[str] = []
    for tid, task in tasks.items():
        status = task.get("status")
        text = json.dumps(status)
        if "Failed" not in text and "Killed" not in text:
            continue
        cmd = str(task.get("command", ""))
        # INTENTIONAL exclusion (2026-07-14 audit, platform-ops rec 5): pytest
        # dispatches transient tasks into the real daemon (paths under
        # /tmp/pytest-of-*/ or /tmp/definitely-empty); they are test debris, not
        # real lab failures, so they must not page the sentinel. Kept as a
        # substring filter, not a temp-path constant.
        if "/tmp/pytest" in cmd or "/tmp/definitely-empty" in cmd:  # noqa: S108  # substring filter, not a temp path
            continue
        bad.append(str(tid))
    if bad:
        ordered = sorted(bad, key=lambda x: int(x) if x.isdigit() else 0)
        ids = ",".join(ordered)
        newest = ordered[-1]
        # Signature is (count, newest-id) — NOT the full id set (0.5): a fixed
        # backlog of stale failures must not mask a fresh one. When a new task
        # fails, count or newest changes, so the alert re-fires.
        return Probe(
            "pueue",
            False,
            f"{len(bad)} real failed/killed task(s): {ids}",
            f"pueue:{len(bad)}:{newest}",
        )
    return Probe("pueue", True, "no real failed tasks", "pueue:ok")


def probe_canary() -> Probe:
    """Nightly stack canary: must be recent (<26h) and ok:true."""
    if not _CANARY_STATUS.exists():
        return Probe("canary", False, "canary status.json missing", "canary:missing")
    try:
        st = json.loads(_CANARY_STATUS.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        return Probe("canary", False, f"canary status unreadable: {exc}", "canary:unreadable")
    age = _now() - _CANARY_STATUS.stat().st_mtime
    if age > _DAILY_STALE_SEC:
        hrs = int(age // 3600)
        return Probe(
            "canary",
            False,
            f"canary stale ({hrs}h old; last {st.get('date')})",
            f"canary:stale:{st.get('date')}",
        )
    if not st.get("ok", False):
        return Probe(
            "canary",
            False,
            f"canary FAILED {st.get('date')}: {st.get('health')}",
            f"canary:failed:{st.get('date')}",
        )
    return Probe("canary", True, f"canary ok {st.get('date')}", "canary:ok")


def _parse_systemd_ts(value: str) -> float | None:
    """Parse a ``systemctl show`` wall-clock timestamp to epoch seconds.

    Format is ``Wed 2026-07-15 03:31:55 EDT`` (weekday + date + time + tz abbr).
    We drop the weekday and the tz abbreviation (``%Z`` is unreliable in Python)
    and parse the middle as local time. Empty / unparseable -> ``None``.
    """
    value = value.strip()
    if not value:
        return None
    parts = value.split()
    core = f"{parts[1]} {parts[2]}" if len(parts) >= 3 else value
    try:
        return datetime.strptime(core, "%Y-%m-%d %H:%M:%S").timestamp()
    except (ValueError, OverflowError):
        return None


def _delivery_has_today(path: Path, today: str) -> bool:
    """True if ``delivery.jsonl`` has a row whose ``ts`` date == ``today``."""
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return False
    for line in reversed(lines):
        line = line.strip()
        if not line:
            continue
        try:
            rec = json.loads(line)
        except json.JSONDecodeError:
            continue
        if str(rec.get("ts", ""))[:10] == today:
            return True
    return False


def _steward_artifact_problem() -> str | None:
    """steward.service exit code is meaningless (it only ``pueue add``s the run),
    so verify the ARTIFACT: a fresh brief + a delivery row dated today."""
    root = _analysis_root() / "steward"
    brief = root / "brief-latest.md"
    delivery = root / "delivery.jsonl"
    probs: list[str] = []
    if not brief.exists():
        probs.append("brief-latest.md missing")
    else:
        age = _now() - brief.stat().st_mtime
        if age > _DAILY_STALE_SEC:
            probs.append(f"brief-latest.md {int(age // 3600)}h old")
    # Only demand a today-row once we are past the cutoff hour (steward runs in
    # the early morning); before then, absence is expected, not a failure.
    if datetime.now().hour >= _STEWARD_CUTOFF_HOUR:
        today = date.today().isoformat()
        if not _delivery_has_today(delivery, today):
            probs.append(f"no delivery row for {today}")
    if probs:
        return "steward(" + "; ".join(probs) + ")"
    return None


def probe_daily_timers() -> Probe:
    """Each daily user timer must have a recent *successful* activation.

    Two failure modes the naive exit-code check missed:
    (1) a timer that stopped firing — the last activation is stale even though
    the last exit was 0 — caught via ``InactiveExitTimestamp`` /
    ``ExecMainExitTimestamp`` wall-clock age; (2) steward, whose unit only runs
    ``pueue add`` (always exit 0), probed by artifact instead.
    """
    problems: list[str] = []
    for unit in _DAILY_TIMERS:
        if unit == "steward":
            prob = _steward_artifact_problem()
            if prob:
                problems.append(prob)
            continue
        rc, out = _run(
            [
                "systemctl",
                "--user",
                "show",
                f"{unit}.service",
                "-p",
                "ExecMainStatus",
                "-p",
                "InactiveExitTimestamp",
                "-p",
                "ExecMainExitTimestamp",
            ],
        )
        if rc != 0:
            problems.append(f"{unit}(no-unit)")
            continue
        props = dict(line.split("=", 1) for line in out.splitlines() if "=" in line)
        status = props.get("ExecMainStatus", "0")
        if status not in ("0", ""):
            problems.append(f"{unit}(exit={status})")
            continue
        # Staleness: newest of the two exit timestamps must be within 26h.
        candidates = [
            _parse_systemd_ts(props.get("InactiveExitTimestamp", "")),
            _parse_systemd_ts(props.get("ExecMainExitTimestamp", "")),
        ]
        ts = max((t for t in candidates if t is not None), default=None)
        if ts is None:
            problems.append(f"{unit}(never-activated)")
            continue
        age = _now() - ts
        if age > _DAILY_STALE_SEC:
            problems.append(f"{unit}(stale {int(age // 3600)}h)")
    if problems:
        return Probe(
            "timers",
            False,
            "daily timer problems: " + ", ".join(problems),
            "timers:" + ",".join(sorted(problems)),
        )
    return Probe("timers", True, "daily timers ok", "timers:ok")


def probe_backup_fresh() -> Probe:
    """The lab-backup daily snapshot dir must be <26h old."""
    if not _BACKUP_DAILY_DIR.exists():
        return Probe("backup", False, "backup daily dir missing", "backup:missing")
    snaps = [p for p in _BACKUP_DAILY_DIR.iterdir() if p.is_dir()]
    if not snaps:
        return Probe("backup", False, "no daily snapshots", "backup:empty")
    newest = max(snaps, key=lambda p: p.stat().st_mtime)
    age = _now() - newest.stat().st_mtime
    if age > _DAILY_STALE_SEC:
        hrs = int(age // 3600)
        return Probe(
            "backup",
            False,
            f"newest backup {hrs}h old ({newest.name})",
            f"backup:stale:{newest.name}",
        )
    return Probe("backup", True, f"backup fresh ({newest.name})", "backup:ok")


def probe_valkey() -> Probe:
    """Host valkey must answer an authenticated PING (regression that broke the
    labjobs mirror on 2026-07-11)."""
    pw = os.environ.get("LAB_VALKEY_PASSWORD", "")
    if not pw and _VALKEY_PW_FILE.exists():
        try:
            pw = _VALKEY_PW_FILE.read_text(encoding="utf-8").strip()
        except OSError:
            pw = ""
    env = dict(os.environ)
    if pw:
        env["REDISCLI_AUTH"] = pw
    try:
        p = subprocess.run(
            ["redis-cli", "-h", "127.0.0.1", "-p", "6379", "PING"],
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
            env=env,
        )
        out = (p.stdout or "").strip()
    except (OSError, subprocess.SubprocessError) as exc:
        return Probe("valkey", False, f"redis-cli error: {exc}", "valkey:error")
    if out != "PONG":
        return Probe(
            "valkey", False, f"valkey PING -> {out or '(no reply)'}", f"valkey:{out or 'noauth'}"
        )
    return Probe("valkey", True, "valkey PONG", "valkey:ok")


def probe_litellm() -> Probe:
    """Host LiteLLM proxy must answer its liveliness endpoint.

    The canonical host endpoint is the socat hostfwd on :14000 (see
    ``settings.litellm_url``); the direct ``:4000`` publish silently dies after
    a ``lab-litellm`` container restart under rootless podman/pasta while the
    container-internal ``lab-litellm:4000`` stays green — so a systemd-green
    stack can still be unreachable from the host. This probe catches exactly
    that: if it fails, check the socat forwarder sidecar first, not the model
    config.
    """
    from lab.core.settings import get_settings

    base = get_settings().litellm_url.rstrip("/")
    url = f"{base}/health/liveliness"
    try:
        req = urllib.request.Request(url, method="GET")  # noqa: S310  # loopback socat hostfwd
        with urllib.request.urlopen(req, timeout=5) as resp:  # noqa: S310
            ok = 200 <= resp.status < 300
    except (urllib.error.URLError, OSError) as exc:
        return Probe(
            "litellm",
            False,
            f"litellm liveliness unreachable at {url} "
            f"(check the socat :14000 hostfwd sidecar — host port dies after a "
            f"lab-litellm restart): {exc}",
            "litellm:unreachable",
        )
    if not ok:
        return Probe(
            "litellm",
            False,
            f"litellm liveliness at {url} returned non-2xx "
            f"(check the socat :14000 hostfwd sidecar)",
            "litellm:badstatus",
        )
    return Probe("litellm", True, "litellm liveliness ok", "litellm:ok")


def _pueue_running_ids() -> set[str] | None:
    """Set of pueue task ids currently in Running state, or ``None`` if pueue is
    unavailable. Handles both pueue JSON shapes: ``tasks`` as an id->task object
    map (pueue >=3) or a bare list."""
    rc, out = _run(["pueue", "status", "--json"])
    if rc != 0:
        return None
    try:
        data = json.loads(out)
    except json.JSONDecodeError:
        return None
    tasks = data.get("tasks", {})
    items = tasks.values() if isinstance(tasks, dict) else tasks
    running: set[str] = set()
    for task in items:
        if not isinstance(task, dict):
            continue
        if "Running" in json.dumps(task.get("status")):
            running.add(str(task.get("id", "")))
    return running


def probe_orphan_containers() -> Probe:
    """Containers that outlived their pueue task — a `pueue kill` stops the
    wrapper but leaves the podman container writing for hours (MEMORY: "pueue
    kill doesn't kill the container").

    Flags a container that has run >6h and is either named ``lab-pueue-<id>``
    (mapping to a pueue task that is NOT Running) or built from a
    lab-experiment / lab-agent image (a sweep/agent container with no live
    pueue task). Degrades to OK-with-note if podman or pueue is unavailable.
    """
    rc, out = _run(["podman", "ps", "--format", "json"])
    if rc != 0:
        return Probe("orphans", True, "podman unavailable (skipped)", "orphans:skip")
    try:
        containers = json.loads(out) or []
    except json.JSONDecodeError as exc:
        return Probe("orphans", True, f"podman json parse skipped: {exc}", "orphans:skip")
    running_ids = _pueue_running_ids()
    if running_ids is None:
        return Probe("orphans", True, "pueue unavailable (skipped)", "orphans:skip")

    now = _now()
    details: list[str] = []
    sig_ids: list[str] = []
    for c in containers:
        if str(c.get("State", "")).lower() != "running":
            continue
        names = c.get("Names") or []
        name = names[0] if isinstance(names, list) and names else str(c.get("Names", ""))
        image = str(c.get("Image", ""))
        try:
            age = now - float(c.get("StartedAt", 0))
        except (TypeError, ValueError):
            age = 0.0
        if age <= _ORPHAN_MIN_AGE_SEC:
            continue
        m = re.match(r"lab-pueue-(\d+)$", name)
        image_match = "lab-experiment" in image or "lab-agent" in image
        if not (m or image_match):
            continue
        hrs = int(age // 3600)
        if m:
            tid = m.group(1)
            if tid in running_ids:
                continue  # legitimate long-running task
            details.append(f"{name}(task {tid} not Running, {hrs}h)")
            sig_ids.append(name)
        else:
            details.append(f"{name}({image.split('/')[-1]} {hrs}h, no pueue task)")
            sig_ids.append(name)
    if details:
        return Probe(
            "orphans",
            False,
            f"{len(details)} orphan container(s): " + "; ".join(details),
            "orphans:" + ",".join(sorted(sig_ids)),
        )
    return Probe("orphans", True, "no orphan containers", "orphans:ok")


def probe_alert_channel() -> Probe:
    """Own-channel watchdog: the sentinel must be able to reach a human.

    Two failure modes: (1) the ntfy server is unreachable (GET its ``/v1/health``
    on the same base the alert POSTs use); (2) the last N alert deliveries all
    failed (tracked in state by ``_notify``). Either -> FAIL. "A watchdog that
    can't reach a human is not a watchdog."
    """
    base = os.environ.get("NTFY_URL", "http://127.0.0.1:8090").rstrip("/")
    health_url = f"{base}/v1/health"
    try:
        req = urllib.request.Request(health_url, method="GET")  # noqa: S310  # loopback ntfy
        with urllib.request.urlopen(req, timeout=5) as resp:  # noqa: S310
            reachable = 200 <= resp.status < 300
    except (urllib.error.URLError, OSError) as exc:
        return Probe(
            "alert_channel",
            False,
            f"ntfy unreachable at {health_url} — alerts cannot be delivered: {exc}",
            "alert_channel:unreachable",
        )
    if not reachable:
        return Probe(
            "alert_channel",
            False,
            f"ntfy health non-2xx at {health_url}",
            "alert_channel:badstatus",
        )
    streak = int(_load_state().get(_NOTIFY_STREAK_KEY, "0") or "0")
    if streak >= _NOTIFY_FAIL_THRESHOLD:
        return Probe(
            "alert_channel",
            False,
            f"last {streak} alert delivery attempt(s) failed despite reachable server",
            f"alert_channel:undelivered:{streak}",
        )
    return Probe("alert_channel", True, "alert channel reachable", "alert_channel:ok")


PROBES = (
    probe_pueue_failures,
    probe_canary,
    probe_daily_timers,
    probe_backup_fresh,
    probe_valkey,
    probe_litellm,
    probe_orphan_containers,
    probe_alert_channel,
)


# --------------------------------------------------------------------------- #
# Notification (same token+topic as the verified alertmanager relay)
# --------------------------------------------------------------------------- #
def _notify(title: str, message: str, *, priority: str = "high", tags: str = "warning") -> bool:
    url = os.environ.get("NTFY_URL", "http://127.0.0.1:8090").rstrip("/")
    topic = os.environ.get("NTFY_TOPIC", "lab-alerts")
    token = os.environ.get("NTFY_TOKEN", "")
    headers = {"Title": title, "Priority": priority, "Tags": tags}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    req = urllib.request.Request(  # noqa: S310  # fixed loopback ntfy URL
        f"{url}/{topic}", data=message.encode("utf-8"), headers=headers, method="POST"
    )
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:  # noqa: S310
            return bool(200 <= resp.status < 300)
    except (urllib.error.URLError, OSError):
        return False


def _notify_fallback(title: str, message: str) -> None:
    """Best-effort on-box notification when ntfy delivery fails, so the human
    still gets *something* locally. Swallows every error — never raises."""
    with contextlib.suppress(OSError, subprocess.SubprocessError):
        subprocess.run(
            ["notify-send", "-u", "critical", title, message],
            capture_output=True,
            timeout=5,
            check=False,
        )


def _load_state() -> dict[str, str]:
    try:
        return json.loads(STATE_PATH.read_text(encoding="utf-8"))  # type: ignore[no-any-return]
    except (OSError, json.JSONDecodeError):
        return {}


def _save(path: Path, obj: Any) -> None:
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(obj, indent=2) + "\n", encoding="utf-8")
    except OSError:
        pass


def run(*, dry_run: bool = False, force: bool = False) -> int:
    """Probe everything; alert on changed failures + recoveries. Returns the
    number of currently-failing probes."""
    results = [p() for p in PROBES]
    prev = _load_state()
    # First-ever run (no state file): record a baseline without alerting, so the
    # historical backlog of old failed pueue tasks doesn't page on install.
    baseline = not prev and not force
    new_state: dict[str, str] = {}
    alerts: list[str] = []
    alert_names: list[str] = []
    recoveries: list[str] = []
    # Carry the notify-failure streak (own-channel probe reads it) across cycles.
    streak = int(prev.get(_NOTIFY_STREAK_KEY, "0") or "0")

    for r in results:
        # State value: the failure signature while failing, "ok" while healthy.
        cur = "ok" if r.ok else r.signature
        new_state[r.name] = cur
        was = prev.get(r.name, "ok")
        if not r.ok and (cur != was or force):
            alerts.append(f"[{r.name}] {r.detail}")
            alert_names.append(r.name)
        elif r.ok and was != "ok":
            recoveries.append(f"[{r.name}] recovered: {r.detail}")

    failing = [r for r in results if not r.ok]
    _save(
        STATUS_PATH,
        {
            "ts": int(_now()),
            "failing": [r.name for r in failing],
            "probes": {r.name: {"ok": r.ok, "detail": r.detail} for r in results},
        },
    )

    for line in results:
        marker = "ok " if line.ok else "FAIL"
        print(f"  {marker} {line.name}: {line.detail}")

    if not dry_run:
        if baseline:
            new_state[_NOTIFY_STREAK_KEY] = str(streak)
            _save(STATE_PATH, new_state)
            print("sentinel: baseline recorded (first run — no alerts)")
            return len(failing)
        if alerts:
            title = f"lab sentinel: {len(alerts)} issue(s)"
            body = "\n".join(alerts)
            delivered = _notify(title, body, priority="high", tags="rotating_light")
            if delivered:
                streak = 0
            else:
                # Delivery failed. (1) DON'T dedup: revert the alerted probes'
                # saved signatures to their previous value so the alert re-fires
                # next cycle instead of being suppressed forever. (2) Fall back
                # to a local on-box notification so the human still gets pinged.
                streak += 1
                for name in alert_names:
                    new_state[name] = prev.get(name, "ok")
                _notify_fallback(title, body)
        if recoveries:
            _notify(
                "lab sentinel: recovered",
                "\n".join(recoveries),
                priority="default",
                tags="white_check_mark",
            )
        new_state[_NOTIFY_STREAK_KEY] = str(streak)
        _save(STATE_PATH, new_state)

    return len(failing)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument(
        "--dry-run", action="store_true", help="probe + print, never alert or persist state"
    )
    ap.add_argument(
        "--force", action="store_true", help="alert even if the failure signature is unchanged"
    )
    args = ap.parse_args(argv)
    failing = run(dry_run=args.dry_run, force=args.force)
    # Exit 0 always: the sentinel's job is to alert, not to fail its own timer.
    print(f"sentinel: {failing} failing probe(s)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
