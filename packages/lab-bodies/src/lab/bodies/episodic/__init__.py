"""Episodic memory body wrapper (ADR-030, Phase 1 E).

.. warning::

   **EXPERIMENTAL (CF-09, 2026-07-16).** This wrapper has never run inside a
   real composition (EXP-042 is parked). It inherits every unmet ADR-030
   production requirement from :mod:`lab.platform.memory_store` (see
   :data:`lab.platform.memory_store.EXPERIMENTAL`): semantic dedup,
   utility-score eviction, private-actor isolation, and the embedding pin are
   unimplemented, so the default recall path is lexical, not vector. Do not
   ship a deployable claim on episodic recall. The recall->run->record
   plumbing is validated on a fixture by
   ``scripts/exp042_episodic_validation.py``; the full model-backed 5-task
   integration run is a named pending item.

A thin wrapper around any inner body that:

1. Pulls the top-k relevant past episodes for the current ``(agent, prompt)``
   from ``lab.platform.memory_store`` before the inner body runs, and
2. Records the inner body's output as a new ``observation`` episode after
   it returns.

This is the **foundation** wrapper — no Reflexion self-critique loop, no
Voyager skill curation, no utility-score eviction. Those are Phase 2 / EXP-042.

Usage::

    from lab.bodies.episodic import EpisodicBody

    body = EpisodicBody(
        agent="scout",
        inner=lambda prompt, *, prior_memory: my_inner_body(prompt, prior_memory),
        k=5,
    )
    result = body("Find papers on long-horizon planning")

The wrapper does not refactor or replace ``inner``. ``inner`` receives the
prompt and a ``prior_memory`` kwarg (a list of :class:`EpisodicEntry`); it
returns any value with a ``str(result)`` representation that is meaningful
as a memory observation.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from typing import Any

from lab.platform.memory_store import (
    EmbedFn,
    EpisodicEntry,
    EpisodicRole,
    recall,
    remember,
)

logger = logging.getLogger(__name__)

InnerBody = Callable[..., Any]

#: Maturity marker (CF-09) — foundation wrapper, not validated production
#: memory. Mirrors :data:`lab.platform.memory_store.EXPERIMENTAL`.
EXPERIMENTAL = True


class EpisodicBody:
    """Wrap any inner body with episodic memory recall + record.

    Parameters:

    * ``agent`` — actor name written to the ``episodic.agent`` column.
    * ``inner`` — the inner body. Must accept ``prompt`` positionally and
      a ``prior_memory`` keyword argument (list of :class:`EpisodicEntry`).
      Return value is recorded as an ``observation`` episode via its
      ``str()`` representation.
    * ``k`` — how many prior episodes to recall (default 5).
    * ``role_for_record`` — role to write recorded outputs under (default
      ``"observation"``). The spec for Phase 1 E pins this to observation;
      callers building Reflexion etc. (Phase 2 / ADR-031) override to
      ``"reflection"``.
    * ``role_filter`` — restrict recall to specific role(s); defaults to
      no filter (any role).
    * ``embed_fn`` — soft-degrade hook forwarded to memory_store helpers.
    """

    def __init__(
        self,
        *,
        agent: str,
        inner: InnerBody,
        k: int = 5,
        role_for_record: EpisodicRole = "observation",
        role_filter: EpisodicRole | list[EpisodicRole] | None = None,
        embed_fn: EmbedFn | None = None,
    ) -> None:
        self.agent = agent
        self.inner = inner
        self.k = k
        self.role_for_record: EpisodicRole = role_for_record
        self.role_filter: EpisodicRole | list[EpisodicRole] | None = role_filter
        self.embed_fn = embed_fn

    def __call__(self, prompt: str, /, **kwargs: Any) -> Any:
        """Recall top-k, run inner, record output. Returns whatever ``inner`` returns."""
        prior: list[EpisodicEntry] = []
        try:
            prior = recall(
                self.agent,
                prompt,
                k=self.k,
                embed_fn=self.embed_fn,
                role_filter=self.role_filter,
            )
        except Exception as exc:  # pragma: no cover — soft-degrade safety net
            logger.warning("EpisodicBody recall failed; running without prior_memory: %s", exc)

        result = self.inner(prompt, prior_memory=prior, **kwargs)

        try:
            remember(
                EpisodicEntry(
                    agent=self.agent,
                    role=self.role_for_record,
                    content=str(result),
                    metadata={"prompt": prompt},
                ),
                embed_fn=self.embed_fn,
            )
        except Exception as exc:  # pragma: no cover — soft-degrade safety net
            logger.warning("EpisodicBody record failed; output not persisted: %s", exc)

        return result


__all__ = ["EXPERIMENTAL", "EpisodicBody"]
