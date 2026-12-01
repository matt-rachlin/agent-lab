-- 025_crew_message_receipts.sql — per-session read receipts for the crew inbox.
--
-- ADR-069 amendment (2026-07-15). `crew_message.read_at` is a single global
-- column, so the first session to read a broadcast/role message marked it read
-- for EVERY recipient — 21 broadcasts had already been consumed exactly once
-- and lost to every other session by the time this was found. Delivery is
-- per-recipient, so the read state must be per-recipient too.
--
-- `read_at` is retained (first-read timestamp) for TUI display and for
-- name-addressed messages, which have exactly one recipient. Authority for
-- "have *I* seen this" now lives here.

CREATE TABLE IF NOT EXISTS crew_message_read (
    message_id  bigint      NOT NULL REFERENCES crew_message(id) ON DELETE CASCADE,
    session_id  text        NOT NULL,
    read_at     timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (message_id, session_id)
);

CREATE INDEX IF NOT EXISTS crew_message_read_session_idx
    ON crew_message_read (session_id);

-- Backfill: sessions that exist right now must not be re-delivered the
-- broadcast/role traffic they already consumed under the old global read_at.
-- A session created AFTER this migration is protected instead by the
-- `created_at >= started_at` filter in store.inbox_for — it never sees history
-- that predates it, so no backfill is needed (or possible) for future rows.
INSERT INTO crew_message_read (message_id, session_id, read_at)
SELECT m.id, s.session_id, COALESCE(m.read_at, now())
FROM crew_message m
CROSS JOIN crew_session s
WHERE m.read_at IS NOT NULL
  AND (m.broadcast OR m.to_role IS NOT NULL)
  AND m.created_at >= s.started_at
ON CONFLICT DO NOTHING;
