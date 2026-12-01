import { useCallback, useEffect, useState } from "react";
import { type RunDetail, type RunEvent, api } from "./api";
import { store } from "./store";
import { useHeddle } from "./useStore";

// Live per-run telepresence + steering (spec §5 A1). The event log is the truth
// (Postgres); we re-fetch detail whenever the run's live topic ticks. Every
// steering action renders as published -> observed-fact: the button posts a
// command, the resulting fact appears in the timeline (spec §3.9).

// Loom's 10 command kinds; `query` is read-only and excluded from the button bar.
const STEER: {
  kind: string;
  label: string;
  needsMsg?: boolean;
  whenConfirming?: boolean;
}[] = [
  { kind: "pause", label: "pause" },
  { kind: "resume", label: "resume" },
  { kind: "inject", label: "inject", needsMsg: true },
  { kind: "interrupt", label: "interrupt" },
  { kind: "approve", label: "approve", whenConfirming: true },
  { kind: "deny", label: "deny", whenConfirming: true },
  { kind: "set_model", label: "set model", needsMsg: true },
  { kind: "kill_subtree", label: "kill subtree", needsMsg: true },
];

function eventSummary(ev: RunEvent): string {
  const p = ev.payload ?? {};
  if (ev.type.endsWith("MessageEmitted"))
    return String(p.text ?? "").slice(0, 200);
  if (ev.type.endsWith("ActionProposed") || ev.type.endsWith("ActionExecuted"))
    return `${p.action ?? ""} ${JSON.stringify(p.args ?? {})}`.slice(0, 160);
  if (ev.type.endsWith("ObservationReceived"))
    return String(JSON.stringify(p.observation ?? "")).slice(0, 160);
  if (ev.type.endsWith("LLMResponded"))
    return `${p.model ?? ""} ${p.cached ? "(cached)" : ""}`;
  if (ev.type.endsWith("ConfirmationRequested")) return String(p.prompt ?? "");
  if (ev.type.endsWith("RunErrored")) return String(p.error ?? "");
  if (ev.type.endsWith("RunFinished"))
    return String(JSON.stringify(p.result ?? ""));
  return "";
}

export function RunCockpit({ runId }: { runId: string }) {
  const s = useHeddle();
  const [detail, setDetail] = useState<RunDetail | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [receipt, setReceipt] = useState<string | null>(null);

  const refresh = useCallback(async (): Promise<boolean> => {
    try {
      setDetail(await api.runDetail(runId));
      setError(null);
      return true;
    } catch (e) {
      setError(String(e));
      return false;
    }
  }, [runId]);

  useEffect(() => {
    store.subscribeTopic(`run:${runId}`);
    // A run opened straight after spawn may not be in the log for a moment.
    // Retry a few times before leaving an error up, so the cockpit doesn't
    // strand on a transient "unknown run" the instant after spawning.
    let cancelled = false;
    let attempts = 0;
    const tryFetch = async () => {
      const ok = await refresh();
      if (ok || cancelled) return;
      attempts += 1;
      if (attempts <= 6) setTimeout(() => void tryFetch(), 2000);
    };
    void tryFetch();
    return () => {
      cancelled = true;
    };
  }, [runId, refresh]);

  // Re-fetch when the run's live topic ticks.
  const tick = s.runTick[runId] ?? 0;
  useEffect(() => {
    if (tick > 0) void refresh();
  }, [tick, refresh]);

  const steer = async (kind: string, needsMsg?: boolean) => {
    let message: string | undefined;
    if (needsMsg) {
      const label =
        kind === "set_model"
          ? "model id"
          : kind === "kill_subtree"
            ? "worker id prefix"
            : "message";
      const v = window.prompt(`${kind} — ${label}:`);
      if (v === null) return;
      message = v;
    }
    try {
      const payload =
        kind === "set_model"
          ? { model: message }
          : kind === "kill_subtree"
            ? { root_worker: message }
            : undefined;
      const r = await api.steer(runId, kind, message, payload);
      setReceipt(
        `published ${r.kind} (${r.command_id.slice(0, 8)}) — awaiting fact`,
      );
      setTimeout(refresh, 400);
    } catch (e) {
      setReceipt(`rejected: ${e}`);
    }
  };

  if (error)
    return (
      <div className="stage">
        <h1>Run</h1>
        <div className="empty">{error}</div>
      </div>
    );
  if (!detail)
    return (
      <div className="stage">
        <h1>Run</h1>
        <div className="empty">loading…</div>
      </div>
    );

  const st = detail.state;
  const confirming = !!st.awaiting_confirmation;

  return (
    <div className="stage">
      <h1>
        {st.agent} <span className="mono-dim">· {runId}</span>
      </h1>
      <div className="sub">
        <span className={`status-pill ${st.status}`}>{st.status}</span> ·{" "}
        {st.event_count} events · goal: {st.goal || "—"}
      </div>
      {confirming && (
        <div className="banner-confirm">
          ⚠ AWAITING CONFIRMATION
          {st.confirmation_prompt ? `: ${st.confirmation_prompt}` : ""}
        </div>
      )}
      <div className="steerbar">
        {STEER.filter((b) => !b.whenConfirming || confirming).map((b) => (
          <button
            type="button"
            key={b.kind}
            className={b.whenConfirming ? "steer confirm" : "steer"}
            onClick={() => steer(b.kind, b.needsMsg)}
          >
            {b.label}
          </button>
        ))}
      </div>
      {receipt && <div className="receipt">{receipt}</div>}

      <div className="cockpit">
        <div className="timeline">
          <div className="pane-title">event log</div>
          {detail.events.map((ev) => (
            <div className="ev" key={ev.id}>
              <span className="ev-seq">{ev.seq}</span>
              <span className={`ev-type ${ev.type.split(".").pop()}`}>
                {ev.type.replace("runs.", "")}
              </span>
              <span className="ev-src">{ev.source}</span>
              <span className="ev-sum">{eventSummary(ev)}</span>
            </div>
          ))}
        </div>
        <div className="convo">
          <div className="pane-title">conversation</div>
          {st.messages.map((m, i) => (
            <div className={`msg ${m.role}`} key={`${m.role}-${i}`}>
              <span className="msg-role">{m.role}</span>
              <span className="msg-text">{m.text ?? ""}</span>
            </div>
          ))}
        </div>
      </div>
    </div>
  );
}
