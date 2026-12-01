-- 026_crew_claim_expiry.sql — expiring claims, for auto-claim (ADR-069 amendment c).
--
-- Auto-claims are recorded by the PreToolUse hook on every Edit/Write, so the
-- board becomes self-sustaining instead of depending on a session remembering
-- to `crew claim`. But "I edited this file" is a statement about *now*, not a
-- reservation: without an expiry, one session touching a file would gate every
-- other session against it for the rest of the session's life, and the board
-- would only ever grow.
--
-- Manual claims keep `expires_at` NULL and behave exactly as before — they live
-- until an explicit release or SessionEnd. Only kind='auto' rows expire.

ALTER TABLE crew_claim ADD COLUMN IF NOT EXISTS expires_at timestamptz;

-- active_claims() filters on (active AND not expired); this index keeps that
-- cheap now that the gate consults it on the write path.
CREATE INDEX IF NOT EXISTS crew_claim_active_expiry_idx
    ON crew_claim (expires_at) WHERE active;

-- Refresh path: the hook bumps an existing auto-claim rather than inserting a
-- new row per edit. Partial-unique so that upsert has something to conflict on,
-- scoped to auto rows only — a manual `crew claim` twice stays legal.
CREATE UNIQUE INDEX IF NOT EXISTS crew_claim_auto_unique_idx
    ON crew_claim (session_id, resource) WHERE active AND kind = 'auto';
