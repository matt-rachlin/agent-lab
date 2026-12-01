# ruff: noqa: SIM105, S110
"""labjobs v2 client — ``Job`` / ``Bar`` / ``TextBox`` with a durable lifecycle.

Write-path split (plan §1.1): **PG on lifecycle** (submit / status transitions /
links / clear + ``labjob_event`` rows via ``_store``), **Valkey on the hot path**
(bars, boxes, heartbeat, ``labjobs:events`` publish via ``_live``). Both stores
are fail-soft: a PG failure degrades the client to Valkey-only with a one-shot
stderr warning and ``degraded=true`` in the hash (``labjobsd`` reconciles); a
Valkey failure silently degrades to PG-only. **Both down ⇒ no-op — the workload
never crashes from labjobs.**

Back-compat: ``Job(label=...)`` / ``Job.attach(...)`` remain importable with v1
call signatures (thin shims onto ``submit`` / ``adopt``); the Valkey wire keys,
channel, and event types stay byte-compatible so Heddle's ``LabjobsAdapter`` reads
it unchanged. New v2 fields (title/kind/description/issuer/links) are additive.
"""

from __future__ import annotations

import contextvars
import json
import os
import socket
import sys
import threading
import time
import traceback
from types import TracebackType
from typing import TYPE_CHECKING, Any, Literal

from lab.platform.labjobs import _protocol as P
from lab.platform.labjobs._live import Live


def _pg_infra_errors() -> tuple[type[BaseException], ...]:
    """Exception types that mean 'Postgres is unreachable' — not 'you passed junk'.

    Anything outside this set is the caller's bug and must not latch the durable
    path off (see Job._pg).
    """
    errs: list[type[BaseException]] = [OSError]
    try:
        import psycopg

        errs.append(psycopg.Error)
    except Exception:  # psycopg absent in a lean install; OSError still applies
        pass
    return tuple(errs)


_PG_INFRA_ERRORS = _pg_infra_errors()

if TYPE_CHECKING:
    from lab.platform.labjobs._callbacks import CallbackSpec


class JobTerminated(BaseException):
    """Raised in the job's main thread when the board signals ``terminate``.

    Subclasses ``BaseException`` (not ``Exception``) so it isn't accidentally
    swallowed by a broad ``except Exception``.
    """


_current_job: contextvars.ContextVar[Job | None] = contextvars.ContextVar(
    "labjobs_current_job", default=None
)


def current_job() -> Job | None:
    return _current_job.get()


def _now() -> float:
    return time.time()


# ── hot-path progress primitives (Valkey-only, v1 wire-compatible) ────────────
class Bar:
    def __init__(self, job: Job, bar_id: str, label: str, total: int) -> None:
        self._job = job
        self.id = bar_id
        self.label = label
        self.total = max(1, int(total))
        self.current = 0
        self.failed = 0
        self.message = ""
        self._completed = False

    def update(self, current: int | None = None, message: str | None = None) -> None:
        if current is not None:
            self.current = max(0, int(current))
        if message is not None:
            self.message = str(message)
        self._job._live.hset(
            P.KEY_BAR_HASH.format(job_id=self._job.id, bar_id=self.id),
            {
                "current": self.current,
                "total": self.total,
                "failed": self.failed,
                "message": self.message,
                "status": P.STATUS_RUNNING,
            },
            ttl=P.JOB_TTL_SECONDS,
        )
        self._job._live.publish(
            P.CHANNEL_EVENTS,
            {
                "type": P.EVT_BAR_UPDATE,
                "job_id": self._job.id,
                "bar_id": self.id,
                "current": self.current,
                "total": self.total,
                "failed": self.failed,
                "message": self.message,
            },
        )

    def advance(self, n: int = 1, message: str | None = None) -> None:
        self.update(self.current + n, message)

    def fail(self, n: int = 1, message: str | None = None) -> None:
        """Record failed unit(s): counts toward ``current`` and surfaces ``failed``."""
        self.failed = max(0, self.failed + int(n))
        self.update(self.current + int(n), message)

    def complete(self) -> None:
        if self._completed:
            return
        self._completed = True
        self.current = self.total
        self._job._live.hset(
            P.KEY_BAR_HASH.format(job_id=self._job.id, bar_id=self.id),
            {
                "current": self.current,
                "total": self.total,
                "failed": self.failed,
                "status": P.STATUS_DONE,
            },
            ttl=P.JOB_TTL_SECONDS,
        )
        self._job._live.publish(
            P.CHANNEL_EVENTS,
            {"type": P.EVT_BAR_COMPLETE, "job_id": self._job.id, "bar_id": self.id},
        )


class TextBox:
    def __init__(self, job: Job, box_id: str, label: str) -> None:
        self._job = job
        self.id = box_id
        self.label = label

    def write(self, line: str) -> None:
        line = str(line).rstrip("\n")
        ts = time.strftime("%H:%M:%S")
        formatted = f"[{ts}] {line}"
        self._job._live.rpush_capped(
            P.KEY_BOX_LOG.format(job_id=self._job.id, box_id=self.id),
            formatted,
            P.LOG_LINES_PER_BOX,
            ttl=P.JOB_TTL_SECONDS,
        )
        self._job._live.publish(
            P.CHANNEL_EVENTS,
            {"type": P.EVT_BOX_LOG, "job_id": self._job.id, "box_id": self.id, "line": formatted},
        )


# ── the job ───────────────────────────────────────────────────────────────────
class Job:
    """Durable, observable job. Context manager over the full v2 lifecycle.

    Preferred entry points::

        with Job.submit(title="EXP-078 sweep", kind="experiment", ...) as job:
            bar = job.bar("cells", total=128)
            for cell in cells:
                job.wait_if_paused()
                ...
                bar.advance(message=cell.slug)

    ``Job.adopt()`` (env ``LABJOBS_JOB_ID``) takes over a job registered at
    dispatch time. ``Job(label)`` / ``Job.attach(...)`` are v1 shims.
    """

    # ── constructors ──────────────────────────────────────────────────────────
    @classmethod
    def submit(
        cls,
        *,
        title: str,
        kind: str = "adhoc",
        description: str | None = None,
        links: dict[str, Any] | None = None,
        est_seconds: int | None = None,
        callback: CallbackSpec | list[CallbackSpec] | None = None,
        resources: dict[str, Any] | None = None,
        issuer: str | None = None,
        job_id: str | None = None,
        meta: dict[str, Any] | None = None,
    ) -> Job:
        """Register a new job (context manager; goes ``running`` on ``__enter__``).

        ``description`` is REQUIRED for kind != adhoc (ADR-077 §2). A card that
        cannot say what the work is was v1's defining defect (§Context 2), and
        leaving it merely "documented" let description-less pipeline/service
        cards drift in (lab-diffusion, fixed by hand months later). Enforced at
        the one chokepoint every Python caller passes through.

        **A server, daemon, or tail MUST pass ``kind="service"``** — anything
        that runs until killed rather than until finished. The board holds work
        that completes, and a service never does, so it can never clear itself
        off: mis-kinded, it becomes a permanent resident of a surface that is
        supposed to mean "these things want attention". Services are recorded but
        excluded from the board (`labjobs list --kind service` to see them);
        watch their liveness with systemd or `m status`, not here.
        """
        if kind != "adhoc" and not (description or "").strip():
            raise ValueError(
                f"labjobs: kind={kind!r} requires a description (ADR-077 §2) — one "
                "sentence saying what this run does and why. Only kind='adhoc' may "
                "omit it."
            )
        return cls(
            title,
            job_id=job_id,
            _kind=kind,
            _description=description,
            _links=links,
            _est_seconds=est_seconds,
            _callback=callback,
            _resources=resources,
            _issuer=issuer,
            _meta=meta,
        )

    @classmethod
    def adopt(cls, job_id: str | None = None, *, listen_terminate: bool = True) -> Job:
        """Adopt a job registered upstream (env ``LABJOBS_JOB_ID`` by default).

        The adopter becomes the lifecycle owner: ``__enter__`` transitions the job
        to ``running`` and ``__exit__`` closes it. If the id can't be resolved a
        fresh adhoc job is submitted so a missing env never breaks the workload.
        """
        jid = job_id or os.environ.get("LABJOBS_JOB_ID") or os.environ.get("JOBS_STATUS_JOB_ID")
        job = cls(
            "(adopted)",
            job_id=jid,
            listen_terminate=listen_terminate,
            _adopt=True,
        )
        return job

    @classmethod
    def attach(cls, job_id: str, label: str = "(attached)") -> Job:
        """v1 shim: attach to a parent-owned job (add bars/logs, no lifecycle)."""
        return cls(label, job_id=job_id, listen_terminate=False, _adopt=True, _own_lifecycle=False)

    def __init__(
        self,
        label: str | None = None,
        host: str | None = None,
        check_alive: bool = False,
        listen_terminate: bool = True,
        job_id: str | None = None,
        *,
        title: str | None = None,
        _kind: str = "adhoc",
        _description: str | None = None,
        _links: dict[str, Any] | None = None,
        _est_seconds: int | None = None,
        _callback: CallbackSpec | list[CallbackSpec] | None = None,
        _resources: dict[str, Any] | None = None,
        _issuer: str | None = None,
        _meta: dict[str, Any] | None = None,
        _adopt: bool = False,
        _own_lifecycle: bool = True,
    ) -> None:
        self.title = title or label or "(job)"
        self.label = self.title  # v1 alias
        self.kind = _kind
        self.description = _description
        self.links = dict(_links or {})
        self.est_seconds = _est_seconds
        self.resources = dict(_resources or {})
        self.meta = dict(_meta or {})
        self.host = host or socket.gethostname()
        self.pid = os.getpid()
        self.started = _now()
        self.status = P.STATUS_QUEUED
        self.degraded = False
        self._pending_job_id = job_id
        self._job_id = job_id or ""

        self._adopt = _adopt
        self._own_lifecycle = _own_lifecycle
        self._issuer, self._issuer_session = self._resolve_issuer(_issuer)
        self._callback_specs = self._normalize_callback(_callback)

        self._bars: dict[str, Bar] = {}
        self._boxes: dict[str, TextBox] = {}
        self._default_box: TextBox | None = None

        self._live = Live()
        self._pg_ok = True
        self._pg_warned = False
        self._payload_warned = False

        if check_alive and self._live.enabled and not self._live.tui_alive():
            # v1 opt-in: don't publish live if nobody is watching.
            pass  # registration is durable regardless — do not disable PG.

        self._stop = threading.Event()
        self._pause_flag = threading.Event()
        self._terminate_requested = threading.Event()
        self._hb_thread: threading.Thread | None = None
        self._ctrl_thread: threading.Thread | None = None
        self._listen_terminate = listen_terminate
        self._token: contextvars.Token[Job | None] | None = None

    @property
    def id(self) -> str:
        return self._job_id

    @property
    def enabled(self) -> bool:
        return self._live.enabled

    @property
    def pause_requested(self) -> bool:
        return self._pause_flag.is_set()

    # ── issuer / callback resolution ──────────────────────────────────────────
    @staticmethod
    def _resolve_issuer(explicit: str | None) -> tuple[str | None, str | None]:
        if explicit:
            return explicit, None
        sid = os.environ.get("CLAUDE_CODE_SESSION_ID")
        if sid:
            name = os.environ.get("CREW_SELF_NAME")
            return (name or f"session:{sid[:8]}"), sid
        unit = os.environ.get("LABJOBS_TIMER_UNIT")
        if unit:
            return f"timer:{unit}", None
        login = os.environ.get("USER") or os.environ.get("LOGNAME")
        return (f"user:{login}" if login else None), None

    def _normalize_callback(
        self, callback: CallbackSpec | list[CallbackSpec] | None
    ) -> list[dict[str, Any]]:
        if callback is None:
            return []
        from lab.platform.labjobs._callbacks import normalize

        # ValueError is a submission-time programming error and a security
        # boundary (command-callback allowlist) — it MUST propagate, not be
        # silently dropped (2026-07-15 verifier Finding B). Only infrastructure
        # failures degrade fail-soft.
        try:
            return normalize(callback)
        except ValueError:
            raise
        except Exception as exc:
            print(f"labjobs: ignoring invalid callback ({exc})", file=sys.stderr)
            return []

    # ── PG fail-soft wrapper ──────────────────────────────────────────────────
    def _pg(self, fn: Any, *a: Any, **kw: Any) -> Any:
        """Run a ``_store`` call fail-soft; degrade to Valkey-only on first error."""
        if not self._pg_ok:
            return None
        try:
            return fn(*a, **kw)
        except _PG_INFRA_ERRORS as exc:
            # Postgres is genuinely unreachable: degrade this job to Valkey-only
            # for its whole life and let labjobsd reconcile on recovery.
            self._pg_ok = False
            self.degraded = True
            if not self._pg_warned:
                self._pg_warned = True
                print(
                    f"labjobs: Postgres unavailable ({exc}); job {self._job_id} runs "
                    "Valkey-only (labjobsd will reconcile).",
                    file=sys.stderr,
                )
            return None
        except Exception as exc:
            # NOT an outage — a bad payload (e.g. a non-JSON-serializable object
            # in links/meta) or a programming error. The old code caught this
            # with the branch above: it blamed "Postgres unavailable" while PG
            # was perfectly healthy, latched the PG path off for the job's whole
            # life, silently skipped its terminal transition, and let the stale
            # reaper mislabel a SUCCESSFUL run as `failed: heartbeat lost` — a
            # lie that actively misdirects debugging. Drop only this write, keep
            # the job durable, and say what actually happened.
            if not self._payload_warned:
                self._payload_warned = True
                print(
                    f"labjobs: dropped a Postgres write for job {self._job_id}: "
                    f"{type(exc).__name__}: {exc} — Postgres is fine; this is a bad "
                    "payload (non-serializable value in links/meta?). The job stays "
                    "durable; fix the caller.",
                    file=sys.stderr,
                )
            return None

    # ── context manager ───────────────────────────────────────────────────────
    def __enter__(self) -> Job:
        self._token = _current_job.set(self)
        if self._adopt:
            self._enter_adopt()
        else:
            self._enter_submit()
        if self._own_lifecycle:
            self._start_threads()
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc_val: BaseException | None,
        exc_tb: TracebackType | None,
    ) -> Literal[False]:
        try:
            if not self._own_lifecycle:
                pass  # parent owns end-of-life (v1 attach)
            elif exc_type is None:
                self._complete()
            elif issubclass(exc_type, JobTerminated) or issubclass(
                exc_type, (KeyboardInterrupt, SystemExit)
            ):
                self._terminate()
            else:
                tb = "".join(traceback.format_exception(exc_type, exc_val, exc_tb))
                self._fail(error=str(exc_val), traceback_text=tb)
        finally:
            self._stop.set()
            if self._token is not None:
                _current_job.reset(self._token)
        return False

    # ── lifecycle write paths ─────────────────────────────────────────────────
    def _enter_submit(self) -> None:
        self._job_id = self._pending_job_id or P.new_job_id()
        self.status = P.STATUS_RUNNING
        self._pg(
            self._store().submit_job,
            job_id=self._job_id,
            title=self.title,
            kind=self.kind,
            description=self.description,
            issuer=self._issuer,
            issuer_session=self._issuer_session,
            host=self.host,
            pid=self.pid,
            status=P.STATUS_RUNNING,
            links=self.links,
            resources=self.resources,
            est_seconds=self.est_seconds,
            callback=self._callback_specs or None,
            degraded=not self._pg_ok,
            meta=self.meta,
        )
        self._pg(self._store().append_event, self._job_id, P.EVT_JOB_START, self._card_payload())
        self._publish_start()

    def _enter_adopt(self) -> None:
        jid = self._pending_job_id or self._job_id
        if not jid:
            # No resolvable upstream id: fall back to a fresh submit.
            self._adopt = False
            self._enter_submit()
            return
        self._job_id = jid
        info = self._pg(self._store().adopt_info, jid)
        if info is not None:
            self.title = info.title
            self.label = info.title
            self.kind = info.kind
            self.links = dict(info.links)
            self.status = info.status
            self._issuer = info.issuer
            self._callback_specs = info.callback or []
        if self._own_lifecycle:
            self._transition(P.STATUS_RUNNING, mark_started=True)
        # Refresh the live hash so the board shows the adopting process.
        self._publish_start(event=P.EVT_JOB_UPDATE)

    def _transition(self, to: str, *, error: str | None = None, mark_started: bool = False) -> None:
        """Move to ``to`` if legal; else record a ``transition.rejected`` event."""
        if to == self.status:
            return
        if not P.can_transition(self.status, to):
            self._pg(
                self._store().append_event,
                self._job_id,
                P.EVT_TRANSITION_REJECTED,
                {"from": self.status, "to": to},
            )
            return
        self.status = to
        self._pg(
            self._store().set_status,
            self._job_id,
            to,
            error=error,
            mark_started=mark_started,
        )
        if to in P.TERMINAL_STATUSES and self._bars:
            # Final progress comes from the client (exact), not the daemon's
            # throttled snapshot — a fast job would otherwise land with a
            # near-empty bars snapshot.
            self._pg(
                self._store().set_progress,
                self._job_id,
                {
                    "bars": {
                        b.id: {
                            "current": b.current,
                            "total": b.total,
                            "failed": b.failed,
                            "message": b.message,
                        }
                        for b in self._bars.values()
                    }
                },
            )
        self._pg(self._store().append_event, self._job_id, P.EVT_JOB_UPDATE, {"status": to})
        self._live.hset(
            P.KEY_JOB_HASH.format(job_id=self._job_id),
            {"status": to, "last_hb": _now()},
            ttl=P.JOB_TTL_SECONDS,
        )
        self._live.publish(
            P.CHANNEL_EVENTS,
            {"type": P.EVT_JOB_UPDATE, "job_id": self._job_id, "status": to, "error": error},
        )

    def _card_payload(self) -> dict[str, Any]:
        return {
            "title": self.title,
            "kind": self.kind,
            "description": self.description,
            "issuer": self._issuer,
            "links": self.links,
            "est_seconds": self.est_seconds,
        }

    def _publish_start(self, *, event: str = P.EVT_JOB_START) -> None:
        self._live.sadd(P.KEY_JOBS_SET, self._job_id)
        self._live.hset(
            P.KEY_JOB_HASH.format(job_id=self._job_id),
            {
                # v1 field `label` kept as an alias of `title` (Heddle reads it).
                "label": self.title,
                "title": self.title,
                "kind": self.kind,
                "descr": self.description or "",
                "issuer": self._issuer or "",
                "host": self.host,
                "pid": self.pid,
                "started": self.started,
                "status": self.status,
                "last_hb": self.started,
                "degraded": "1" if self.degraded else "0",
            },
            ttl=P.JOB_TTL_SECONDS,
        )
        self._live.publish(
            P.CHANNEL_EVENTS,
            {
                "type": event,
                "job_id": self._job_id,
                "label": self.title,
                "title": self.title,
                "kind": self.kind,
                "description": self.description,
                "issuer": self._issuer,
                "links": self.links,
                "est_seconds": self.est_seconds,
                "host": self.host,
                "pid": self.pid,
                "started": self.started,
                "status": self.status,
            },
        )

    # ── threads ───────────────────────────────────────────────────────────────
    def _start_threads(self) -> None:
        self._hb_thread = threading.Thread(target=self._heartbeat_loop, daemon=True)
        self._hb_thread.start()
        if self._listen_terminate:
            self._ctrl_thread = threading.Thread(target=self._control_loop, daemon=True)
            self._ctrl_thread.start()

    def _heartbeat_loop(self) -> None:
        while not self._stop.wait(P.HEARTBEAT_INTERVAL_SECONDS):
            try:
                self._live.hset(
                    P.KEY_JOB_HASH.format(job_id=self._job_id),
                    {"last_hb": _now()},
                    ttl=P.JOB_TTL_SECONDS,
                )
                self._live.publish(
                    P.CHANNEL_EVENTS,
                    {"type": P.EVT_JOB_HEARTBEAT, "job_id": self._job_id, "ts": _now()},
                )
                self._pg(self._store().heartbeat, self._job_id)
            except Exception:
                pass

    def _control_loop(self) -> None:
        ps = self._live.pubsub()
        if ps is None:
            return
        try:
            ps.subscribe(P.CHANNEL_CONTROL.format(job_id=self._job_id))
            for msg in ps.listen():  # type: ignore[no-untyped-call]  # redis leaves PubSub.listen untyped
                if self._stop.is_set():
                    break
                if msg.get("type") != "message":
                    continue
                data = msg.get("data", "")
                if isinstance(data, bytes):
                    data = data.decode("utf-8", "replace")
                try:
                    payload = json.loads(data)
                except Exception:
                    payload = {"action": str(data).strip()}
                action = payload.get("action")
                if action == P.CTRL_TERMINATE:
                    self._terminate_requested.set()
                    self._interrupt_main()
                    break
                if action == P.CTRL_PAUSE:
                    self._pause_flag.set()
                elif action == P.CTRL_RESUME:
                    self._pause_flag.clear()
        except Exception:
            pass
        finally:
            try:
                ps.close()
            except Exception:
                pass

    def _interrupt_main(self) -> None:
        """Inject a ``JobTerminated`` exception into the main thread (ctypes)."""
        try:
            import ctypes

            main_id = threading.main_thread().ident
            if main_id is None:
                return
            ctypes.pythonapi.PyThreadState_SetAsyncExc(
                ctypes.c_ulong(main_id), ctypes.py_object(JobTerminated)
            )
        except Exception:
            pass

    def terminate_requested(self) -> bool:
        return self._terminate_requested.is_set()

    # ── cooperative pause ─────────────────────────────────────────────────────
    def wait_if_paused(self) -> None:
        """Block while a ``pause`` is in effect; publish the paused/running edges.

        Best-effort and cooperative (ADR-077 §3): call it at a natural checkpoint
        (a sweep calls it between cells). Returns immediately when not paused.
        """
        if not self._pause_flag.is_set():
            return
        self._transition(P.STATUS_PAUSED)
        while self._pause_flag.is_set() and not self._stop.is_set():
            self._stop.wait(0.5)
        if not self._stop.is_set():
            self._transition(P.STATUS_RUNNING)

    # ── terminal transitions ──────────────────────────────────────────────────
    def _complete(self) -> None:
        for bar in self._bars.values():
            if not bar._completed:
                bar.complete()
        self._transition(P.STATUS_DONE)
        self._emit_terminal(P.EVT_JOB_COMPLETE, P.STATUS_DONE)

    def _terminate(self) -> None:
        self._transition(P.STATUS_TERMINATED)
        self._emit_terminal(P.EVT_JOB_TERMINATE, P.STATUS_TERMINATED)

    def _fail(self, error: str, traceback_text: str) -> None:
        box = self._ensure_default_box()
        if box is not None:
            for line in traceback_text.rstrip().splitlines():
                box.write(line)
        self._transition(P.STATUS_FAILED, error=(error or "")[:2000])
        self._emit_terminal(P.EVT_JOB_FAIL, P.STATUS_FAILED, {"error": (error or "")[:500]})

    def _emit_terminal(
        self, event_type: str, status: str, extra: dict[str, Any] | None = None
    ) -> None:
        """Publish the v1 terminal event (Heddle/back-compat) beside job.update."""
        mapping: dict[str, Any] = {"status": status, "completed": _now()}
        if extra:
            mapping.update({k: v for k, v in extra.items() if k != "type"})
        self._live.hset(P.KEY_JOB_HASH.format(job_id=self._job_id), mapping)
        payload: dict[str, Any] = {"type": event_type, "job_id": self._job_id}
        if extra:
            payload.update(extra)
        self._live.publish(P.CHANNEL_EVENTS, payload)

    # ── links / bars / boxes ──────────────────────────────────────────────────
    def set_link(self, key: str, value: Any) -> None:
        """Record a cross-link (e.g. ``mlflow_run`` once the run opens)."""
        self.links[key] = value
        self._pg(self._store().set_links, self._job_id, {key: value})
        self._live.hset(
            P.KEY_JOB_HASH.format(job_id=self._job_id),
            {f"link_{key}": value},
            ttl=P.JOB_TTL_SECONDS,
        )
        self._live.publish(
            P.CHANNEL_EVENTS,
            {"type": P.EVT_JOB_UPDATE, "job_id": self._job_id, "links": self.links},
        )

    def bar(self, name: str, total: int) -> Bar:
        if name in self._bars:
            return self._bars[name]
        bar = Bar(self, name, name, total)
        self._bars[name] = bar
        self._live.hset(
            P.KEY_BAR_HASH.format(job_id=self._job_id, bar_id=name),
            {
                "label": name,
                "current": 0,
                "total": bar.total,
                "status": P.STATUS_RUNNING,
                "message": "",
            },
            ttl=P.JOB_TTL_SECONDS,
        )
        self._live.sadd(P.KEY_BARS_SET.format(job_id=self._job_id), name)
        self._live.expire(P.KEY_BARS_SET.format(job_id=self._job_id), P.JOB_TTL_SECONDS)
        self._live.publish(
            P.CHANNEL_EVENTS,
            {
                "type": P.EVT_BAR_CREATE,
                "job_id": self._job_id,
                "bar_id": name,
                "label": name,
                "total": bar.total,
            },
        )
        return bar

    def box(self, name: str = "log") -> TextBox:
        if name in self._boxes:
            return self._boxes[name]
        tb = TextBox(self, name, name)
        self._boxes[name] = tb
        self._live.hset(
            P.KEY_BOX_META.format(job_id=self._job_id, box_id=name),
            {"label": name},
            ttl=P.JOB_TTL_SECONDS,
        )
        self._live.sadd(P.KEY_BOXES_SET.format(job_id=self._job_id), name)
        self._live.expire(P.KEY_BOXES_SET.format(job_id=self._job_id), P.JOB_TTL_SECONDS)
        self._live.publish(
            P.CHANNEL_EVENTS,
            {"type": P.EVT_BOX_CREATE, "job_id": self._job_id, "box_id": name, "label": name},
        )
        if name == "log" and self._default_box is None:
            self._default_box = tb
        return tb

    def _ensure_default_box(self) -> TextBox | None:
        if self._default_box is None:
            try:
                self._default_box = self.box("log")
            except Exception:
                return None
        return self._default_box

    def log(self, line: str) -> None:
        box = self._ensure_default_box()
        if box is not None:
            box.write(line)
        else:
            print(line, file=sys.stderr)

    # ── deferred store import (keeps ``import Job`` light + PG-optional) ───────
    @staticmethod
    def _store() -> Any:
        from lab.platform.labjobs import _store

        return _store
