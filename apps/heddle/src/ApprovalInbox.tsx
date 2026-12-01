import { useCallback, useEffect, useState } from "react";
import { type Approvals, type LabApproval, api } from "./api";
import { navigate } from "./router";
import { store } from "./store";
import { useHeddle } from "./useStore";

// The human-in-the-loop channel (spec §5 A2). Two lanes: lab-body approvals
// (the new BrokerApprover — an agent is BLOCKED right now waiting on this) and
// Loom confirmations (substrate ConfirmationRequested). Approving the lab lane
// unblocks a live containerized agent; the decision still passes the ADR-013
// gate downstream (gate-not-bypass).

// Plain-English gloss of the declared side-effect class (what the action does).
const SIDE_EFFECT_PLAIN: Record<string, string> = {
  read: "reads data",
  external_read: "reads from an external/network source",
  write_local: "writes to the local workspace",
  exec: "executes code in the sandbox",
  irreversible:
    "an irreversible action (e.g. a shell command or an outbound send)",
};

interface ApprovalExplain {
  // A one-line, human-first description of WHAT is being requested.
  what: React.ReactNode;
  // What clicking approve vs deny actually does.
  grant: React.ReactNode;
}

// Translate a raw broker request into something a human can decide on without
// reading JSON. Special-cases the known capabilities; falls back to a generic
// "agent X wants to do Y" sentence.
function explainApproval(a: LabApproval): ApprovalExplain {
  const args = (a.args ?? {}) as Record<string, unknown>;
  const isRatchet =
    a.tool === "authz_ratchet_promote" ||
    a.capability === "authz.ratchet.promote";
  if (isRatchet) {
    const streak = args.clean_streak;
    const se = a.side_effect || "write_local";
    return {
      what: (
        <>
          <b>{a.actor}</b> has completed{" "}
          <b>
            {typeof streak === "number"
              ? `${streak} actions in a row`
              : "a clean streak"}
          </b>{" "}
          with no incidents and is requesting an <b>autonomy promotion</b> for{" "}
          <code>{se}</code> actions (earned-autonomy ratchet).
        </>
      ),
      grant: (
        <>
          <span className="grant-yes">Approve →</span> its autonomy ratchet
          advances, so future <code>{se}</code> actions by <b>{a.actor}</b> can
          run with less human gating. <span className="grant-no">Deny →</span>{" "}
          it keeps asking for approval each time.
        </>
      ),
    };
  }
  const plain = SIDE_EFFECT_PLAIN[a.side_effect] ?? `a ${a.side_effect} action`;
  return {
    what: (
      <>
        Agent <b>{a.actor}</b> is blocked, waiting to run <b>{a.tool}</b> —{" "}
        {plain}.
      </>
    ),
    grant: (
      <>
        <span className="grant-yes">Approve →</span> the agent performs this one
        action and continues. <span className="grant-no">Deny →</span> the
        action is blocked (the agent is told no).
      </>
    ),
  };
}

function LabApprovalCard({
  a,
  busy,
  onResolve,
}: {
  a: LabApproval;
  busy: boolean;
  onResolve: (id: number, approved: boolean) => void;
}) {
  const { what, grant } = explainApproval(a);
  return (
    <div className="approval">
      <div className="approval-head">
        <span className={`side-effect ${a.side_effect}`}>{a.side_effect}</span>
        <b>{a.tool}</b>
        <span className="mono-dim">{a.actor}</span>
        {a.capability && (
          <span className="mono-dim" title="capability">
            {a.capability}
          </span>
        )}
      </div>
      <div className="approval-what">{what}</div>
      <div className="approval-grant">{grant}</div>
      <details className="approval-details">
        <summary>raw request</summary>
        <pre className="approval-args">
          {JSON.stringify({ run_ref: a.run_ref, args: a.args }, null, 1)}
        </pre>
      </details>
      <div className="approval-actions">
        <button
          type="button"
          className="steer confirm"
          disabled={busy}
          onClick={() => onResolve(a.id, true)}
        >
          approve
        </button>
        <button
          type="button"
          className="steer"
          disabled={busy}
          onClick={() => onResolve(a.id, false)}
        >
          deny
        </button>
      </div>
    </div>
  );
}

export function ApprovalInbox() {
  const s = useHeddle();
  const [data, setData] = useState<Approvals>({ lab: [], loom: [] });
  const [busy, setBusy] = useState<string | null>(null);

  const refresh = useCallback(async () => {
    try {
      setData(await api.approvals());
    } catch {
      /* degraded */
    }
  }, []);

  useEffect(() => {
    store.subscribeTopic("approvals");
    void refresh();
    const iv = window.setInterval(refresh, 4000);
    return () => window.clearInterval(iv);
  }, [refresh]);

  // Re-fetch whenever the approvals topic ticks (reading the tick is what makes
  // it a genuine dependency; the value itself is just an edge signal).
  const approvalsTick = s.approvalsTick;
  useEffect(() => {
    if (approvalsTick >= 0) void refresh();
  }, [approvalsTick, refresh]);

  const resolveLab = async (id: number, approved: boolean) => {
    setBusy(`lab-${id}`);
    let note: string | undefined;
    if (!approved) note = window.prompt("deny note (optional):") ?? undefined;
    try {
      await api.resolveApproval(id, approved, note);
      await refresh();
    } finally {
      setBusy(null);
    }
  };

  const resolveLoom = async (runId: string, approved: boolean) => {
    setBusy(`loom-${runId}`);
    try {
      await api.steer(runId, approved ? "approve" : "deny");
      setTimeout(refresh, 500);
    } finally {
      setBusy(null);
    }
  };

  const total = data.lab.length + data.loom.length;

  return (
    <div className="stage">
      <h1>Approvals</h1>
      <div className="sub">
        {total === 0
          ? "no agent is waiting on a human right now."
          : `${total} pending — an agent is blocked on each of these.`}
      </div>

      {data.lab.length > 0 && (
        <>
          <div className="lane-title">
            lab bodies (broker) — a containerized agent is blocked
          </div>
          {data.lab.map((a) => (
            <LabApprovalCard
              key={`lab-${a.id}`}
              a={a}
              busy={busy === `lab-${a.id}`}
              onResolve={resolveLab}
            />
          ))}
        </>
      )}

      {data.loom.length > 0 && (
        <>
          <div className="lane-title">substrate runs (confirmation gate)</div>
          {data.loom.map((a) => (
            <div className="approval" key={`loom-${a.run_id}`}>
              <div className="approval-head">
                <b>{a.agent}</b>
                <button
                  type="button"
                  className="link"
                  onClick={() => navigate(`run/${a.run_id}`)}
                >
                  {a.run_id}
                </button>
              </div>
              {a.prompt && <div className="approval-prompt">{a.prompt}</div>}
              <div className="approval-actions">
                <button
                  type="button"
                  className="steer confirm"
                  onClick={() => resolveLoom(a.run_id, true)}
                >
                  approve
                </button>
                <button
                  type="button"
                  className="steer"
                  onClick={() => resolveLoom(a.run_id, false)}
                >
                  deny
                </button>
              </div>
            </div>
          ))}
        </>
      )}
    </div>
  );
}
