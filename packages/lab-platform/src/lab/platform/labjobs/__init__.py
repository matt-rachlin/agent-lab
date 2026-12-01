"""lab.platform.labjobs — durable semantic job registry + board (ADR-077 v2).

Postgres db ``lab`` is the source of truth for job identity and lifecycle
(tables ``labjob`` + ``labjob_event``); Valkey (``labjobs:*``) is the fail-soft
live layer for bar/box updates, heartbeats, and the ``labjobs:events`` firehose
that Heddle's ``LabjobsAdapter`` reads. Both stores are fail-soft — the workload
never crashes from labjobs.

Public API::

    from lab.platform.labjobs import Job, CrewMsg

    with Job.submit(
        title="EXP-078 fault-injection sweep",
        kind="experiment",
        description="128-cell fault sweep; grounds H2/H3.",
        links={"exp": "EXP-078"},
        callback=[CrewMsg("opal-walrus")],
    ) as job:
        bar = job.bar("cells", total=128)
        for cell in cells:
            job.wait_if_paused()
            ...
            bar.advance(message=cell.slug)

Back-compat shims (retired at ADR-077 migration phase 5): ``Job(label=...)`` →
``submit(title=label, kind="adhoc")``; ``Job.attach(job_id, label)`` → adopt
without lifecycle ownership. ``current_job()`` returns the active job (contextvar).
"""

from lab.platform.labjobs._callbacks import Command, CrewMsg, Ntfy, Publish
from lab.platform.labjobs._client import (
    Bar,
    Job,
    JobTerminated,
    TextBox,
    current_job,
)

__all__ = [
    "Bar",
    "Command",
    "CrewMsg",
    "Job",
    "JobTerminated",
    "Ntfy",
    "Publish",
    "TextBox",
    "current_job",
]
