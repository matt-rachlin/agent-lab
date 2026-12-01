"""lab.bodies.session_briefer — "what's new since you were last here".

Fourteenth deployable body. Collects three deterministic signals from
the lab repo + a single summarization LAR call:

1. ``git log --since=<ts>`` — commits landed since the user was last
   active (default: last 8 hours).
2. The tail of today's daily log under ``docs/log/`` (most recent
   session-state notes).
3. The ``[Unreleased]`` section of ``CHANGELOG.md`` (what's queued for
   the next release).

A summarization LAR (no tools) writes a 4-5 sentence brief: what
shipped, what's blocked, what to look at next. Useful when the user
returns after time away — instead of reading three files, they read
one paragraph plus the brief's pointers.

Actor name is ``session_briefer``; not in PRIVATE_ACTORS. Tier-0 by
default. Pass a tier-1 model for the summarization step if the user
wants better prose, but the source signals are deterministic so the
cost gain is small.
"""

from lab.bodies._archive.session_briefer.body import (
    SessionBrief,
    brief_session,
)

__all__ = ["SessionBrief", "brief_session"]
