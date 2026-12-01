"""crew wire constants + connection resolution (stdlib only).

Kept import-light (no ``redis`` / ``psycopg`` / ``lab.core``) so the hot-path
``crew-hook`` can import it without paying a heavy import. Everything here is a
constant or a pure string helper.
"""

from __future__ import annotations

import fnmatch
import os
from urllib.parse import quote, urlsplit, urlunsplit

SYSTEM_NAME = "crew"

# ── Valkey/Redis namespace (design ADR-069 §4) ─────────────────────────────
NS = "crew"
CHANNEL_EVENTS = "crew:events"
KEY_HEARTBEAT = "crew:hb:{session_id}"  # SETEX liveness key, refreshed per turn
HEARTBEAT_TTL_SECONDS = 90

# ── mid-session delivery (ADR-069 amendment) ───────────────────────────────
#: Set by the sender for each live recipient; probed by the UserPromptSubmit
#: hook. The flag exists so the hot path can answer "any mail for me?" with one
#: raw-socket EXISTS instead of importing psycopg on every single turn — the
#: Postgres fetch happens only when this is hot, which is rare.
KEY_UNREAD = "crew:unread:{session_id}"
#: Generous self-clean TTL. The flag is normally DEL'd on consume; the TTL only
#: stops a key leaking forever when a session dies with mail pending (crew has
#: been bitten by immortal Valkey keys before — labjobs' leaked heartbeats).
UNREAD_TTL_SECONDS = 86_400
#: SET of every active claim's resource string. A pre-write fast filter only:
#: Postgres remains the authority on *who* owns a claim, and a missing key means
#: "unknown → ask Postgres", never "no claims".
KEY_CLAIM_INDEX = "crew:claims:res"
CLAIM_INDEX_TTL_SECONDS = 86_400
#: Paths this session has already auto-claimed. Purely a dedup cache: without it
#: every Edit would spawn a Postgres-writing child, and an agent doing a hundred
#: edits would spawn a hundred.
KEY_MY_CLAIMS = "crew:claims:mine:{session_id}"
#: How long an auto-claim reserves a path. It says "I am working here now", not
#: "I have reserved this" — an un-expiring auto-claim would gate every other
#: session against a file someone touched once, forever.
AUTO_CLAIM_TTL_SECONDS = 2_700  # 45 min
#: Deliberately shorter than AUTO_CLAIM_TTL_SECONDS. The dedup cache suppresses
#: re-claims, so if it outlived the claim itself there would be a window where
#: the Postgres claim had expired but this cache still said "already claimed" —
#: and an actively-edited file would sit unprotected. Expiring first means
#: sustained work refreshes the claim roughly every MY_CLAIMS_TTL.
MY_CLAIMS_TTL_SECONDS = 900  # 15 min
#: Always-present member proving the index was actually built. Redis cannot hold
#: an empty set (zero members == no key), so without this "the board is empty"
#: and "nobody has published an index" are indistinguishable — and a cold Valkey
#: would wave every write past the gate.
CLAIM_INDEX_SENTINEL = "\x00crew-index-built"

# ── session status lifecycle ───────────────────────────────────────────────
STATUS_BUSY = "busy"
STATUS_IDLE = "idle"
STATUS_WAITING = "waiting-input"
STATUS_GONE = "gone"
STATUS_STALE = "stale"
LIVE_STATUSES = (STATUS_BUSY, STATUS_IDLE, STATUS_WAITING)

# ── event kinds (published on CHANNEL_EVENTS, mirrored to crew_event) ───────
EV_JOIN = "session.join"
EV_STATUS = "session.status"
EV_LEAVE = "session.leave"
EV_RENAME = "session.rename"
EV_CLAIM = "claim.add"
EV_CLAIM_RELEASE = "claim.release"
EV_CLAIM_COLLISION = "claim.collision"
EV_MESSAGE = "message.new"

# ── liveness thresholds (reaper) ───────────────────────────────────────────
# Legacy timestamp-TTL threshold. Kept as the *display* staleness hint and the
# short transcript window, but liveness is no longer decided on ``last_seen``
# alone — see ``lab.crew.reaper``, which judges resource-existence anchors (tmux
# pane / live pid / fresh transcript) so long autonomous turns are never
# false-reaped.
STALE_AFTER_SECONDS = 600
# Generous grace for the transcript-mtime anchor. Longer than STALE_AFTER so a
# session doing a long single turn (GPU wait, overnight idle) is not reaped just
# because its heartbeat TTL lapsed. Configurable via ``CREW_TRANSCRIPT_GRACE``.
TRANSCRIPT_GRACE_SECONDS = 1800

# ── Postgres ───────────────────────────────────────────────────────────────
# The migration file that owns the crew schema; ``store.ensure_schema`` execs it.
MIGRATION_FILENAME = "020_crew_coordination.sql"
_DEFAULT_PG_DSN = "postgresql://m@/lab"
_DEFAULT_REDIS_URL = "redis://127.0.0.1:6379/0"


def redis_url() -> str:
    """Resolve the Valkey/Redis URL (stdlib only, no settings import).

    ``CREW_REDIS_URL`` first, then ``LAB_REDIS_URL`` (the lab-core settings
    field — on this box it carries the lab-valkey credentials, so crew rides
    the exact URL gpu_lease/settings use), then the shared ``LABJOBS_REDIS_URL``,
    then the box default. If the resolved URL carries no credentials and
    ``LAB_VALKEY_PASSWORD`` is set, the password is spliced in — the :6379
    listener on this box is the *authed* lab-valkey container, so an unauthed
    URL would fail NOAUTH and (fail-soft) silently disable the live layer,
    which is exactly the bug this splice prevents.
    """
    url = (
        os.environ.get("CREW_REDIS_URL")
        or os.environ.get("LAB_REDIS_URL")
        or os.environ.get("LABJOBS_REDIS_URL")
        or _DEFAULT_REDIS_URL
    )
    pw = _valkey_password()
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


def _valkey_password() -> str | None:
    """``LAB_VALKEY_PASSWORD`` (value) or ``LAB_VALKEY_PASSWORD_FILE`` (0600 file).

    Mirrors ``lab.platform.labjobs._protocol.valkey_password`` (stdlib re-impl
    so the hook hot path never imports lab.platform).
    """
    pw = os.environ.get("LAB_VALKEY_PASSWORD")
    if pw:
        return pw.strip() or None
    path = os.environ.get("LAB_VALKEY_PASSWORD_FILE")
    if path:
        try:
            with open(path, encoding="utf-8") as fh:
                return fh.read().strip() or None
        except OSError:
            return None
    return None


def pg_dsn() -> str:
    """Resolve the Postgres DSN.

    ``CREW_PG_DSN`` / ``LAB_PG_DSN`` env override, else the box default db
    ``lab``. The non-hot-path store also honors ``lab.core.settings`` when it is
    importable; this stdlib fallback keeps the hook's register/unregister branch
    working even if that import is unavailable.
    """
    return os.environ.get("CREW_PG_DSN") or os.environ.get("LAB_PG_DSN") or _DEFAULT_PG_DSN


# ── claim gate (ADR-069 amendment) ─────────────────────────────────────────
GATE_OFF = "off"
GATE_ASK = "ask"
GATE_DENY = "deny"
_GATE_MODES = (GATE_OFF, GATE_ASK, GATE_DENY)


def auto_claim_enabled() -> bool:
    """``CREW_AUTO_CLAIM`` — on by default; ``0``/``off``/``false`` disables.

    Independent of ``CREW_CLAIM_GATE``: recording what you are working on and
    being prompted about someone else's work are separate concerns, and it is
    reasonable to publish claims while leaving the gate off (or vice versa).
    """
    val = os.environ.get("CREW_AUTO_CLAIM", "on").strip().lower()
    return val not in ("0", "off", "false", "no")


def claim_gate_mode() -> str:
    """``CREW_CLAIM_GATE`` — ``ask`` (default) / ``deny`` / ``off``.

    ``ask`` surfaces a colliding write to the human and lets them decide; it is
    the default because a hard block on a false positive is far more expensive
    than one extra prompt. An unrecognized value degrades to ``ask`` rather than
    silently disabling the gate.
    """
    mode = os.environ.get("CREW_CLAIM_GATE", GATE_ASK).strip().lower()
    return mode if mode in _GATE_MODES else GATE_ASK


# ── pure resource-overlap algebra ──────────────────────────────────────────
# Lives here, not in ``claims``, because the PreToolUse hot path must reason
# about overlap *without* importing ``store`` (and therefore psycopg) on every
# file write. ``claims`` re-exports these, so the public API is unchanged.
_GLOB_CHARS = set("*?[")


def normalize_resource(resource: str) -> str:
    """Normalize a path-like resource; leave non-path tokens (EXP ids) as-is."""
    if "/" in resource:
        # Preserve a leading slash; collapse ``..``/``.`` and trailing slashes.
        return os.path.normpath(resource)
    return resource.strip()


def has_glob(resource: str) -> bool:
    return any(c in _GLOB_CHARS for c in resource)


def canonicalize_resource(resource: str, cwd: str | None = None) -> str:
    """Absolute, symlink-resolved form of a path-like resource.

    Both sides of an overlap test must be canonical or the comparison is a lie.
    ``crew claim`` records what the operator typed — usually a repo-relative glob
    like ``packages/lab-crew/**`` — while a ``PreToolUse`` payload carries an
    absolute ``file_path``. Those never compare equal, so the claim gate matched
    nothing at all until both sides were canonicalized (2026-07-15). The lab
    spine compounds it: ``/home/user/lab/code`` and ``/data/lab/code`` are the same
    tree through a symlink, so realpath is required, not just abspath.

    Only the fixed prefix can be resolved — the globbed tail is re-appended
    verbatim. Non-path tokens (an EXP id) are logical names and pass through.
    """
    r = resource.strip()
    if "/" not in r:
        return r
    fixed: list[str] = []
    rest: list[str] = []
    for i, part in enumerate(r.split("/")):
        if has_glob(part):
            rest = r.split("/")[i:]
            break
        fixed.append(part)
    prefix = "/".join(fixed)
    if r.startswith("/") and not prefix:
        prefix = "/"
    base = os.path.realpath(os.path.join(cwd or os.getcwd(), prefix))
    return base if not rest else base.rstrip("/") + "/" + "/".join(rest)


def resources_overlap(a: str, b: str) -> bool:
    """True if two claimed resources refer to overlapping filesystem/logical scope.

    Overlap holds when they are equal, when either is a glob matching the other,
    or when one path is an ancestor directory of the other (a claim on a dir
    covers writes to files beneath it).

    Callers comparing an operator-supplied resource against a tool payload must
    ``canonicalize_resource`` both sides first; this function is pure string
    algebra and will happily report False for two spellings of one file.
    """
    a, b = normalize_resource(a), normalize_resource(b)
    if a == b:
        return True
    if has_glob(a) and fnmatch.fnmatch(b, a):
        return True
    if has_glob(b) and fnmatch.fnmatch(a, b):
        return True
    # Directory-prefix containment (path resources only).
    return (
        "/" in a
        and "/" in b
        and (a.startswith(b.rstrip("/") + "/") or b.startswith(a.rstrip("/") + "/"))
    )
