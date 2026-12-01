"""labjobsd pueue-status-shape normalization (both pueue≥3 shapes).

Pure helpers — no subprocess, no Postgres, no Valkey.
"""

from __future__ import annotations

from lab.platform.labjobs import _protocol as P
from lab.platform.labjobs._daemon import (
    extract_pueue_result,
    extract_pueue_status,
    pueue_to_labjob_status,
    task_map,
)


def test_extract_status_string_shape() -> None:
    # Older/simple pueue: status is a bare string.
    assert extract_pueue_status({"status": "Running"}) == "Running"
    assert extract_pueue_status({"status": "Queued"}) == "Queued"
    assert extract_pueue_status({}) == ""


def test_extract_status_object_shape() -> None:
    # pueue≥3: single-key object, the key is the status name.
    assert (
        extract_pueue_status({"status": {"Running": {"start": "2026-07-15T00:00:00Z"}}})
        == "Running"
    )
    assert extract_pueue_status({"status": {"Done": {"result": "Success"}}}) == "Done"
    assert extract_pueue_status({"status": {"Queued": {"enqueued_at": "..."}}}) == "Queued"


def test_extract_result_object_shape() -> None:
    assert extract_pueue_result({"status": {"Done": {"result": "Success"}}}) == "Success"
    # result can itself be an object ({"Failed": {...}}); take its key.
    assert (
        extract_pueue_result({"status": {"Done": {"result": {"Failed": {"code": 1}}}}}) == "Failed"
    )
    assert extract_pueue_result({"status": "Running"}) is None
    assert extract_pueue_result({"status": {"Running": {}}}) is None


def test_pueue_to_labjob_status() -> None:
    assert pueue_to_labjob_status("Queued", None) == P.STATUS_QUEUED
    assert pueue_to_labjob_status("Stashed", None) == P.STATUS_QUEUED
    assert pueue_to_labjob_status("Paused", None) == P.STATUS_PAUSED
    assert pueue_to_labjob_status("Running", None) == P.STATUS_RUNNING
    assert pueue_to_labjob_status("Done", "Success") == P.STATUS_DONE
    assert pueue_to_labjob_status("Done", None) == P.STATUS_DONE
    assert pueue_to_labjob_status("Done", "Failed") == P.STATUS_FAILED
    assert pueue_to_labjob_status("Failed", None) == P.STATUS_FAILED
    assert pueue_to_labjob_status("Killed", None) == P.STATUS_FAILED


def test_task_map_object_shape() -> None:
    tm = task_map({"tasks": {"3": {"id": 3, "status": "Running"}, "5": {"id": 5}}})
    assert set(tm) == {3, 5}
    assert tm[3]["status"] == "Running"


def test_task_map_list_shape() -> None:
    tm = task_map({"tasks": [{"id": 7, "status": "Queued"}, {"id": 9, "status": "Done"}]})
    assert set(tm) == {7, 9}
    assert tm[9]["status"] == "Done"


def test_task_map_empty() -> None:
    assert task_map({}) == {}
    assert task_map({"tasks": {}}) == {}


def test_hash_provably_gone_liveness() -> None:
    """Reconcile must not resurrect a dead job's leaked Valkey hash.

    A leaked v1 heartbeat subshell keeps a dead job's hash warm forever; the
    old reconciler imported any hash as a `running` card, which the heartbeat
    mirror then kept fresh — 37 immortal zombies on the board (2026-07-15).
    Liveness is resource-existence (pid), not timestamp freshness.
    """
    import os

    from lab.platform.labjobs._daemon import Daemon

    d = Daemon.__new__(Daemon)  # no Valkey/PG connection needed for the probe
    host = os.uname().nodename

    # Dead pid on this host → provably gone.
    assert d._hash_provably_gone({"host": host, "pid": "999999999"}) is True
    # Our own live pid → alive.
    assert d._hash_provably_gone({"host": host, "pid": str(os.getpid())}) is False
    # Unknown (no pid / other host) is NOT death — never reap on a guess.
    assert d._hash_provably_gone({"host": host}) is False
    assert d._hash_provably_gone({"host": "other-box", "pid": "999999999"}) is False
    assert d._hash_provably_gone({"host": host, "pid": "not-a-pid"}) is False


def test_pre_boot_job_is_gone_even_if_its_pid_is_alive() -> None:
    """A job that started before this boot is dead — its pid is an impostor.

    No process survives a reboot, but the kernel reissues pid numbers freely.
    Right after the 2026-07-15 reboot a pre-boot "heddle serve" card held pid
    13099 — by then a live, unrelated `claude` — so the pid probe read the
    impostor as life and the card was immortal. Crew hit the identical trap
    (ADR-069 §Amendment); this is the labjobs boot guard.
    """
    import os
    from datetime import UTC, datetime, timedelta
    from types import SimpleNamespace

    from lab.platform.labjobs._daemon import Daemon, _boot_time

    boot = _boot_time()
    assert boot is not None, "no /proc/stat btime on this box"
    d = Daemon.__new__(Daemon)
    host = os.uname().nodename
    before_boot = datetime.fromtimestamp(boot, UTC) - timedelta(minutes=5)
    after_boot = datetime.fromtimestamp(boot, UTC) + timedelta(minutes=5)

    # Pre-boot job whose pid is very much alive (our own) → still provably gone.
    stale = SimpleNamespace(
        host=host, pid=os.getpid(), started_at=before_boot, created_at=before_boot
    )
    assert d._provably_gone(stale) is True

    # Post-boot job with a live pid → alive, untouched.
    live = SimpleNamespace(host=host, pid=os.getpid(), started_at=after_boot, created_at=after_boot)
    assert d._provably_gone(live) is False

    # Post-boot job with a dead pid → gone (unchanged behavior).
    dead = SimpleNamespace(host=host, pid=999999999, started_at=after_boot, created_at=after_boot)
    assert d._provably_gone(dead) is True

    # Another host is never judged by our /proc.
    remote = SimpleNamespace(
        host="other-box", pid=999999999, started_at=before_boot, created_at=before_boot
    )
    assert d._provably_gone(remote) is False
