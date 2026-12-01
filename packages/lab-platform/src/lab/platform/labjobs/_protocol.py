"""labjobs v2 wire constants + connection resolution + job-id minting.

Single source of truth for the ``labjobs:*`` Valkey namespace, the PG-side
status machine and event types, connection URL resolution, and the stdlib ULID
minter. Kept import-light (stdlib only — no ``redis`` / ``psycopg`` / ``lab.core``)
so both the hot-path client and the TUI-island's duplicate can crib from it
without paying a heavy import.

Wire compatibility (ADR-077 §Wire protocol): the Valkey keys, the
``labjobs:events`` channel, and the v1 event types are **unchanged** so Heddle's
``LabjobsAdapter`` keeps working through the migration. v2 additions are
strictly additive: the ``job.update`` event, the ``pause`` / ``resume`` control
actions, and the extra ``job.start`` payload fields.
"""

from __future__ import annotations

import os
import secrets
import threading
import time
from pathlib import Path
from urllib.parse import quote, urlsplit, urlunsplit

# ── Valkey namespace (v1 keys/channel unchanged — Heddle-compatible) ──────────
CHANNEL_EVENTS = "labjobs:events"
KEY_TUI_ALIVE = "labjobs:tui:alive"
KEY_JOBS_SET = "labjobs:jobs"
KEY_JOB_HASH = "labjobs:job:{job_id}"
KEY_BAR_HASH = "labjobs:bar:{job_id}:{bar_id}"
KEY_BARS_SET = "labjobs:job:{job_id}:bars"
KEY_BOX_META = "labjobs:box:{job_id}:{box_id}:meta"
KEY_BOX_LOG = "labjobs:box:{job_id}:{box_id}:log"
KEY_BOXES_SET = "labjobs:job:{job_id}:boxes"
CHANNEL_CONTROL = "labjobs:control:{job_id}"

JOB_TTL_SECONDS = 60
TUI_ALIVE_TTL_SECONDS = 10
TUI_ALIVE_REFRESH_SECONDS = 3
HEARTBEAT_INTERVAL_SECONDS = 5
STALE_AFTER_SECONDS = 30
STALE_REAP_SECONDS = 600  # derived-stale → failed after the process is provably gone
LOG_LINES_PER_BOX = 200
RETENTION_DAYS = 90

# ── event types (published on CHANNEL_EVENTS; mirrored to labjob_event) ────────
EVT_JOB_START = "job.start"
EVT_JOB_UPDATE = "job.update"  # v2: status transitions (replaces overloaded re-start)
EVT_JOB_HEARTBEAT = "job.heartbeat"
EVT_JOB_COMPLETE = "job.complete"
EVT_JOB_FAIL = "job.fail"
EVT_JOB_TERMINATE = "job.terminate"
EVT_BAR_CREATE = "bar.create"
EVT_BAR_UPDATE = "bar.update"
EVT_BAR_COMPLETE = "bar.complete"
EVT_BOX_CREATE = "box.create"
EVT_BOX_LOG = "box.log"

# PG-only event types (labjob_event.type; never on the Valkey firehose).
EVT_TRANSITION_REJECTED = "transition.rejected"
EVT_CALLBACK_DELIVERED = "callback.delivered"
EVT_CALLBACK_ERROR = "callback.error"

# ── control actions (labjobs:control:{job_id}) ────────────────────────────────
CTRL_TERMINATE = "terminate"  # v1
CTRL_PAUSE = "pause"  # v2
CTRL_RESUME = "resume"  # v2

# ── status machine (ADR-077 §3, plan §1.3) ────────────────────────────────────
# ── kinds ─────────────────────────────────────────────────────────────────────
#: A long-lived process (server, daemon, tail) rather than a unit of work.
#: Excluded from the board: the board holds work that finishes, and a service by
#: definition never does — it would sit there permanently, which is the "board as
#: a log" failure in a different shape. Register one only for the record
#: (`labjobs list --kind service`); use systemd / `m status` to watch liveness.
KIND_SERVICE = "service"

STATUS_QUEUED = "queued"
STATUS_STARTING = "starting"
STATUS_RUNNING = "running"
STATUS_PAUSED = "paused"
STATUS_DONE = "done"
STATUS_FAILED = "failed"
STATUS_TERMINATED = "terminated"
STATUS_STALE = "stale"  # DERIVED (heartbeat age), never stored in labjob.status

TERMINAL_STATUSES = frozenset({STATUS_DONE, STATUS_FAILED, STATUS_TERMINATED})

#: Legal ``status`` transitions. Terminal statuses have no outgoing edges.
#: ``stale`` is intentionally absent — it is derived from heartbeat age, not a
#: stored status. Any transition not listed here is ignored by the client and
#: recorded as a ``transition.rejected`` event (never raised into the workload).
LEGAL_TRANSITIONS: dict[str, frozenset[str]] = {
    STATUS_QUEUED: frozenset(
        {STATUS_STARTING, STATUS_RUNNING, STATUS_PAUSED, STATUS_FAILED, STATUS_TERMINATED}
    ),
    STATUS_STARTING: frozenset(
        {STATUS_RUNNING, STATUS_PAUSED, STATUS_DONE, STATUS_FAILED, STATUS_TERMINATED}
    ),
    STATUS_RUNNING: frozenset({STATUS_PAUSED, STATUS_DONE, STATUS_FAILED, STATUS_TERMINATED}),
    STATUS_PAUSED: frozenset({STATUS_RUNNING, STATUS_DONE, STATUS_FAILED, STATUS_TERMINATED}),
    STATUS_DONE: frozenset(),
    STATUS_FAILED: frozenset(),
    STATUS_TERMINATED: frozenset(),
}


def can_transition(frm: str, to: str) -> bool:
    """True if ``frm → to`` is a legal status transition (idempotent self is OK)."""
    if frm == to:
        return True
    return to in LEGAL_TRANSITIONS.get(frm, frozenset())


# ── job-id minting — stdlib monotonic ULID (26-char Crockford, time-ordered) ──
_CROCKFORD = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"
_ULID_LOCK = threading.Lock()
_ULID_LAST_MS = 0
_ULID_LAST_RAND = 0
_RAND_MASK = (1 << 80) - 1


def new_job_id() -> str:
    """Mint a fresh ULID: 48-bit ms timestamp + 80-bit randomness, base32.

    Strictly monotonic within a process (and lexicographically time-ordered):
    two ids minted in the same millisecond increment the random field so a later
    call always sorts after an earlier one. No third-party dependency (the plan
    mandates a stdlib helper); mirrors the ULID spec's monotonic-random rule.
    """
    global _ULID_LAST_MS, _ULID_LAST_RAND  # noqa: PLW0603  # process-monotonic counter
    with _ULID_LOCK:
        now_ms = int(time.time() * 1000)
        if now_ms <= _ULID_LAST_MS:
            now_ms = _ULID_LAST_MS
            rand = (_ULID_LAST_RAND + 1) & _RAND_MASK
        else:
            rand = secrets.randbits(80)
        _ULID_LAST_MS = now_ms
        _ULID_LAST_RAND = rand
    value = ((now_ms & ((1 << 48) - 1)) << 80) | rand
    out = bytearray(26)
    for i in range(25, -1, -1):
        out[i] = ord(_CROCKFORD[value & 0x1F])
        value >>= 5
    return out.decode("ascii")


# ── Postgres ──────────────────────────────────────────────────────────────────
#: The migration file that owns the labjobs schema; ``_store.ensure_schema`` execs it.
MIGRATION_FILENAME = "024_labjobs_durable.sql"
_DEFAULT_PG_DSN = "postgresql://m@/lab"


def pg_dsn() -> str:
    """Resolve the Postgres DSN (stdlib-only fallback path).

    ``LABJOBS_PG_DSN`` / ``LAB_PG_DSN`` override, else the box default db ``lab``.
    The non-hot-path ``_store`` also honors ``lab.core.settings`` when importable;
    this keeps a stdlib caller working even without that import.
    """
    return os.environ.get("LABJOBS_PG_DSN") or os.environ.get("LAB_PG_DSN") or _DEFAULT_PG_DSN


# ── Valkey/Redis URL (auth spliced whenever the URL carries no credentials) ──


def valkey_password() -> str | None:
    """The lab valkey password, or None (SECURITY #3 + 2026-07-11 lockdown).

    Sourced from ``LAB_VALKEY_PASSWORD`` (value) or ``LAB_VALKEY_PASSWORD_FILE``
    (path to a 0600 secret file). Returns None when neither is set — every
    connection then stays password-less. Both the host :6379 valkey and the
    bridge-internal ``lab-valkey`` require AUTH now, so :func:`redis_url`
    splices this for local hosts too.
    """
    pw = os.environ.get("LAB_VALKEY_PASSWORD")
    if pw:
        return pw.strip() or None
    path = os.environ.get("LAB_VALKEY_PASSWORD_FILE")
    if path:
        try:
            return Path(path).read_text().strip() or None
        except OSError:
            return None
    return None


def redis_url() -> str:
    """Resolve the labjobs transport URL, injecting the lab-valkey password.

    The base URL comes from ``LABJOBS_REDIS_URL`` (default: the host valkey).
    When ``LAB_VALKEY_PASSWORD`` is configured and the URL doesn't already
    carry credentials, the password is spliced in — for local hosts too: the
    host :6379 valkey has required AUTH since the 2026-07-11 lockdown, so the
    old localhost exemption silently produced an unauthenticated (dead) client
    for anything env'd only from ``.env`` (labjobsd, dispatch children — the
    2026-07-15 verifier's Finding A). Crew's ``redis_url()`` has the same
    splice-when-credential-less behavior. With no password configured the URL
    is untouched.
    """
    url = os.environ.get("LABJOBS_REDIS_URL", "redis://127.0.0.1:6379/0")
    pw = valkey_password()
    if not pw:
        return url

    parts = urlsplit(url)
    if parts.password:
        return url

    userinfo = f"{parts.username or ''}:{quote(pw, safe='')}"
    hostport = parts.hostname or ""
    if parts.port:
        hostport += f":{parts.port}"
    return urlunsplit(
        (parts.scheme, f"{userinfo}@{hostport}", parts.path, parts.query, parts.fragment)
    )
