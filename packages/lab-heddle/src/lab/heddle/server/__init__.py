"""Heddle GUI backend — the lab's unified data plane + action plane.

One asyncio FastAPI service (``heddle serve``, :8180) that federates every lab
state source behind a normalized event envelope (:mod:`envelope`), fans it out
over one WebSocket with per-topic subscriptions (:mod:`ws`), and serves the
built ``apps/heddle`` frontend. Spec: ``docs/plans/spec-unified-lab-gui-2026-07-14.md``
§4; design: ``design-heddle-2026-07-14`` §4-5.

Principles enforced here (spec §3): Postgres is truth / Valkey is now; every
adapter degrades independently with a typed freshness verdict; commands render
as *published → observed fact*, never optimistic success; the EXP-030b shadow
fence is a hard adapter denylist.
"""
