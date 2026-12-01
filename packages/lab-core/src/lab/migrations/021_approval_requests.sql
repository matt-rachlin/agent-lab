-- 021_approval_requests.sql
-- Heddle approval broker: the human-in-the-loop channel for containerized
-- lab bodies (spec-unified-lab-gui-2026-07-14 §5 A2; design-heddle §6; ADR-071).
--
-- run_agent's `approver` callback (lab.platform.authz.ApprovalCallback) already
-- BLOCKS synchronously inside _execute_tool — the yield point exists. What was
-- missing is a durable request/resolution record + a resolver a human can reach.
-- This table is that record; `lab.platform.approvals.BrokerApprover` writes a
-- pending row and blocks on it; the Heddle GUI resolves it (control role only);
-- the decision still flows through the existing ADR-013 gate + record_action.
--
-- Loom/substrate confirmations are NOT here — they already work via
-- ConfirmationRequested/Resolved on the event log. This closes the lab-body lane.
--
-- Additive + idempotent.

CREATE TABLE IF NOT EXISTS approval_requests (
    id            bigserial PRIMARY KEY,
    created_at    timestamptz NOT NULL DEFAULT now(),
    -- correlation: which run/actor/tool asked (run_ref is the Heddle entity ref
    -- or an agent-chosen run label; NULL when the caller has no run identity).
    run_ref       text,
    actor         text NOT NULL,
    tool          text NOT NULL,
    side_effect   text NOT NULL,
    capability    text,
    args          jsonb NOT NULL DEFAULT '{}'::jsonb,
    -- conversation/context snippet the GUI shows to inform the decision.
    context       jsonb NOT NULL DEFAULT '{}'::jsonb,
    -- lifecycle: pending -> approved | denied | timeout. The row is the
    -- request record; the AUTHORITATIVE audit stays agent_action_log via
    -- record_action (this table is the UI/coordination surface).
    status        text NOT NULL DEFAULT 'pending'
                  CHECK (status IN ('pending', 'approved', 'denied', 'timeout')),
    resolved_at   timestamptz,
    resolved_by   text,
    note          text,
    -- 'human' (GUI), 'timeout' (broker default-deny), 'policy' (auto).
    resolution_source text
);

-- The broker polls "my pending row"; the GUI lists "all pending" newest-first.
CREATE INDEX IF NOT EXISTS approval_requests_pending_idx
    ON approval_requests (status, id) WHERE status = 'pending';

-- Least-privilege grants for the containerized agent role (migration 019):
-- the broker (running INSIDE the container as lab_agent_runtime) needs to
-- INSERT its request and SELECT it to observe resolution. It must NOT be able
-- to resolve its own request — UPDATE is withheld from the agent role; only the
-- owner `m` (the Heddle server's control path) resolves. This is the
-- gate-not-bypass rule at the schema level: an agent can ask, never self-approve.
DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'lab_agent_runtime') THEN
        GRANT INSERT, SELECT ON approval_requests TO lab_agent_runtime;
        GRANT USAGE, SELECT ON SEQUENCE approval_requests_id_seq TO lab_agent_runtime;
    END IF;
END
$$;
