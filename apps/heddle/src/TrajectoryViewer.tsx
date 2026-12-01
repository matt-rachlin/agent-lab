import { useCallback, useEffect, useState } from "react";
import { type Trajectory, api } from "./api";
import { navigate } from "./router";

// Unified step-through trajectory view (spec §5 B2), reached via
// navigate('trajectory/<run_id>'). Two step shapes discriminated by `source`:
// substrate runs replay Loom events off the event log (Postgres truth);
// exprun-trace runs read arbitrary ExpRun trace.jsonl records. Fetch is
// defensive — any failure degrades to a friendly empty state, never throws
// into render. Wide payloads scroll inside their own <pre>, not the page body.

type Step = Record<string, unknown>;

function asObj(v: unknown): Record<string, unknown> {
  return v && typeof v === "object" && !Array.isArray(v)
    ? (v as Record<string, unknown>)
    : {};
}

// Loom-event summary. Types arrive with or without the "runs." prefix.
function substrateSummary(step: Step): string {
  const p = asObj(step.payload);
  const t = String(step.type ?? "").replace(/^runs\./, "");
  if (t === "LLMRequested") {
    const msgs = Array.isArray(p.messages)
      ? (p.messages as { role?: string; content?: string }[])
      : [];
    const last = msgs.length ? msgs[msgs.length - 1] : undefined;
    return `${p.model ?? ""} · ${last?.content ?? ""}`.slice(0, 220);
  }
  if (t === "LLMResponded") {
    const calls = Array.isArray(p.tool_calls)
      ? (p.tool_calls as { name?: string }[])
      : [];
    if (calls.length)
      return `${p.model ?? ""} → ${calls.map((c) => c.name).join(", ")}`;
    return `${p.model ?? ""} ${p.text ?? ""}`.slice(0, 220);
  }
  if (t === "ToolRequested")
    return `${p.tool ?? p.name ?? ""} ${JSON.stringify(p.args ?? {})}`.slice(
      0,
      220,
    );
  if (t === "ToolResponded")
    return `${p.tool ?? p.name ?? ""} ${JSON.stringify(p.result ?? p.output ?? {})}`.slice(
      0,
      220,
    );
  if (t === "MessageEmitted") return String(p.text ?? "").slice(0, 220);
  if (t === "ActionProposed" || t === "ActionExecuted")
    return `${p.action ?? ""} ${JSON.stringify(p.args ?? {})}`.slice(0, 220);
  if (t === "ConfirmationRequested")
    return String(p.prompt ?? "").slice(0, 220);
  if (t === "RunStarted") return String(p.goal ?? "").slice(0, 220);
  if (t === "RunErrored") return String(p.error ?? "").slice(0, 220);
  if (t === "RunFinished") return JSON.stringify(p.result ?? "").slice(0, 220);
  return "";
}

// Compact key summary for an arbitrary trace record — scalar top-level fields
// joined; nested objects/arrays are left to the expandable full JSON.
function traceSummary(step: Step): string {
  const bits: string[] = [];
  for (const [k, v] of Object.entries(step)) {
    if (k === "_event") continue;
    if (v === null || typeof v !== "object") bits.push(`${k}=${v}`);
  }
  return bits.join(" · ").slice(0, 260);
}

function StepRow({
  step,
  idx,
  source,
  open,
  onToggle,
}: {
  step: Step;
  idx: number;
  source: Trajectory["source"];
  open: boolean;
  onToggle: () => void;
}) {
  const substrate = source === "substrate";
  const type = substrate
    ? String(step.type ?? "").replace(/^runs\./, "")
    : String(step._event ?? "record");
  const label = substrate ? String(step.seq ?? idx) : String(idx);
  const src = substrate ? String(step.source ?? "") : "";
  const summary = substrate ? substrateSummary(step) : traceSummary(step);

  return (
    <div className="traj-step">
      <button
        type="button"
        className="traj-head"
        aria-expanded={open}
        onClick={onToggle}
      >
        <span className="traj-caret">{open ? "▾" : "▸"}</span>
        <span className="traj-seq">{label}</span>
        <span className="traj-type">{type}</span>
        {src && <span className="traj-src">{src}</span>}
        <span className="traj-sum">{summary}</span>
      </button>
      {open && <pre className="traj-json">{JSON.stringify(step, null, 2)}</pre>}
    </div>
  );
}

export function TrajectoryViewer({ runId }: { runId: string }) {
  const [traj, setTraj] = useState<Trajectory | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [open, setOpen] = useState<Set<number>>(new Set());

  const refresh = useCallback(async () => {
    try {
      setTraj(await api.trajectory(runId));
      setError(null);
    } catch (e) {
      setError(String(e));
    }
  }, [runId]);

  useEffect(() => {
    setOpen(new Set());
    void refresh();
  }, [refresh]);

  const toggle = (i: number) =>
    setOpen((prev) => {
      const next = new Set(prev);
      if (next.has(i)) next.delete(i);
      else next.add(i);
      return next;
    });

  if (error)
    return (
      <div className="stage">
        <h1>Trajectory</h1>
        <div className="sub mono-dim">{runId}</div>
        <div className="empty">{error}</div>
      </div>
    );
  if (!traj)
    return (
      <div className="stage">
        <h1>Trajectory</h1>
        <div className="sub mono-dim">{runId}</div>
        <div className="empty">loading…</div>
      </div>
    );

  const substrate = traj.source === "substrate";
  const steps = traj.steps ?? [];

  return (
    <div className="stage">
      <h1>
        Trajectory <span className="mono-dim">· {traj.run_id}</span>
      </h1>
      <div className="sub">
        <span className={`status-pill ${traj.source}`}>{traj.source}</span> ·{" "}
        {steps.length} step{steps.length === 1 ? "" : "s"}
        {substrate && (
          <>
            {" · "}
            <button
              type="button"
              className="traj-link"
              onClick={() => navigate(`run/${runId}`)}
            >
              open in cockpit →
            </button>
          </>
        )}
      </div>

      {steps.length === 0 ? (
        <div className="empty">
          no trajectory found — the run may be a substrate run (open its
          cockpit) or have no trace file
          {substrate && (
            <>
              {" · "}
              <button
                type="button"
                className="traj-link"
                onClick={() => navigate(`run/${runId}`)}
              >
                open in cockpit →
              </button>
            </>
          )}
        </div>
      ) : (
        <div className="traj-list">
          {steps.map((step, i) => (
            <StepRow
              key={String(step.id ?? step.seq ?? i)}
              step={step}
              idx={i}
              source={traj.source}
              open={open.has(i)}
              onToggle={() => toggle(i)}
            />
          ))}
        </div>
      )}
    </div>
  );
}
