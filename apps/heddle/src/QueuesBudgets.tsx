import { useEffect, useState } from "react";
import { type Queue, api } from "./api";
import type { FleetRow } from "./types";

// Queues & Budgets (spec §5 D7): the queue + spend + kill-switch surface.
// READ-ONLY in this phase — engaging the kill switch is a later control-role
// action (a privileged POST from an operator), deliberately not wired here.
// Polls /api/queue every 5s; a failed pull degrades to the last snapshot
// rather than throwing into render.

const POLL_MS = 5000;

// Pueue statuses arrive as "Done:Success" / "Done:Failed" / "Running" …; the
// shared .status-pill keys off the meaningful tail token (after any ":").
function pillClass(status: string): string {
  const s = status.toLowerCase();
  return s.includes(":") ? (s.split(":").pop() ?? s) : s;
}

// entity is "job:pueue:<id>" — the trailing segment is the pueue task id.
function taskId(entity: string): string {
  return entity.split(":").pop() ?? entity;
}

// usd/cap ratio → bar tint: amber past 70%, red past 90%.
function ratioClass(pct: number): string {
  if (pct > 90) return "hot";
  if (pct > 70) return "amber";
  return "";
}

function QueueRow({ row }: { row: FleetRow }) {
  const status = row.status || "—";
  const group = typeof row.detail.group === "string" ? row.detail.group : "—";
  return (
    <tr>
      <td className="mono-dim">{taskId(row.entity)}</td>
      <td>
        {row.label}
        {row.attention.map((a) => (
          <span key={a} className={`att ${a}`} title={a}>
            ⚠ {a}
          </span>
        ))}
      </td>
      <td>
        <span className={`status-pill ${pillClass(status)}`}>{status}</span>
      </td>
      <td className="mono-dim">{group}</td>
    </tr>
  );
}

export function QueuesBudgets() {
  const [queue, setQueue] = useState<Queue | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let alive = true;
    const pull = async () => {
      try {
        const q = await api.queue();
        if (!alive) return;
        setQueue(q);
        setError(null);
      } catch (e) {
        if (alive) setError(String(e));
      }
    };
    void pull();
    const t = window.setInterval(pull, POLL_MS);
    return () => {
      alive = false;
      window.clearInterval(t);
    };
  }, []);

  const spend = queue?.spend ?? null;
  const kill = queue?.kill_switch ?? null;
  const tasks = queue?.tasks ?? [];
  const total = spend?.total_usd ?? 0;
  const budget = kill?.daily_usd_budget ?? null;

  return (
    <div className="stage">
      <h1>Queues & Budgets</h1>
      <div className="sub">
        Pueue queue, per-actor spend today, and the global kill switch.
        {error ? " — degraded, showing last snapshot." : ""}
      </div>

      {/* Kill switch + budget banner (read-only). */}
      <div className="budget-banner">
        <div className="budget-total">
          spend today <b>${total.toFixed(2)}</b>
          {budget !== null ? (
            <span className="mono-dim"> / ${budget.toFixed(2)} budget</span>
          ) : null}
        </div>
        {kill?.killed ? (
          <div className="kill-engaged">
            ⚠ KILL SWITCH ENGAGED
            {kill.killed_reason ? `: ${kill.killed_reason}` : ""}
          </div>
        ) : (
          <div className="kill-clear">kill switch clear</div>
        )}
      </div>

      {/* Spend by actor — already ordered by spend desc from the server. */}
      <div className="lane-title">spend by actor</div>
      {spend && spend.actors.length > 0 ? (
        <table className="fleet">
          <thead>
            <tr>
              <th>actor</th>
              <th>tier</th>
              <th>spent</th>
              <th>calls</th>
              <th>cap</th>
              <th>usage</th>
            </tr>
          </thead>
          <tbody>
            {spend.actors.map((a) => {
              const pct = a.cap_usd ? (a.usd / a.cap_usd) * 100 : null;
              return (
                <tr key={`${a.actor}:${a.tier}`}>
                  <td>{a.actor}</td>
                  <td className="mono-dim">{a.tier}</td>
                  <td>${a.usd.toFixed(2)}</td>
                  <td className="mono-dim">{a.calls}</td>
                  <td className="mono-dim">
                    {a.cap_usd !== null ? `$${a.cap_usd.toFixed(2)}` : "—"}
                  </td>
                  <td>
                    {pct !== null ? (
                      <div className="spend-bar" title={`${pct.toFixed(0)}%`}>
                        <span
                          className={`fill ${ratioClass(pct)}`}
                          style={{ width: `${Math.min(100, pct)}%` }}
                        />
                      </div>
                    ) : (
                      <span className="mono-dim">—</span>
                    )}
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      ) : (
        <div className="empty">no spend recorded today</div>
      )}

      {/* Queue — pueue tasks (FleetRow shape). */}
      <div className="lane-title">queue · {tasks.length} tasks</div>
      {tasks.length > 0 ? (
        <table className="fleet">
          <thead>
            <tr>
              <th>task</th>
              <th>label</th>
              <th>status</th>
              <th>group</th>
            </tr>
          </thead>
          <tbody>
            {tasks.map((row) => (
              <QueueRow key={row.entity} row={row} />
            ))}
          </tbody>
        </table>
      ) : (
        <div className="empty">queue empty{queue ? "" : " — connecting…"}</div>
      )}
    </div>
  );
}
