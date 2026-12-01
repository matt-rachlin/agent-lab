import { useMemo, useState } from "react";
import { navigate } from "./router";
import type { FleetRow } from "./types";
import { useHeddle } from "./useStore";

const KIND_LABEL: Record<string, string> = {
  run: "run",
  labjob: "job",
  "pueue-task": "queue",
  container: "container",
  "crew-session": "session",
  experiment: "exp",
  "gen-job": "gen",
  approval: "approval",
  other: "misc",
};

function age(updatedAt: number): string {
  if (!updatedAt) return "";
  const s = Math.max(0, Date.now() / 1000 - updatedAt);
  if (s < 60) return `${Math.floor(s)}s`;
  if (s < 3600) return `${Math.floor(s / 60)}m`;
  return `${Math.floor(s / 3600)}h`;
}

function Row({ row }: { row: FleetRow }) {
  const status = row.status || "—";
  const isRun = row.kind === "run";
  const open = isRun ? () => navigate(`run/${row.entity.slice(4)}`) : undefined;
  return (
    <tr
      className={isRun ? "clickable-row" : ""}
      onClick={open}
      onKeyDown={open ? (e) => e.key === "Enter" && open() : undefined}
      tabIndex={isRun ? 0 : undefined}
      title={isRun ? "Open run detail" : undefined}
      aria-label={isRun ? `Open run ${row.label}` : undefined}
    >
      <td>
        <span className="kind" title={row.kind}>
          {KIND_LABEL[row.kind] ?? row.kind}
        </span>
      </td>
      <td>
        {row.label}
        {row.attention.map((a) => (
          <span key={a} className={`att ${a}`} title={`needs attention: ${a}`}>
            ⚠ {a}
          </span>
        ))}
      </td>
      <td>
        <span className={`status-pill ${status.toLowerCase().split(":")[0]}`}>
          {status}
        </span>
      </td>
      <td className="mono-dim">{age(row.updated_at)}</td>
    </tr>
  );
}

export function FleetBoard() {
  const s = useHeddle();
  const [kind, setKind] = useState<string>("all");
  const [attentionOnly, setAttentionOnly] = useState(false);

  const kinds = useMemo(
    () => Object.keys(s.fleet.counts).sort(),
    [s.fleet.counts],
  );
  const rows = useMemo(() => {
    let r = s.fleet.entities;
    if (kind !== "all") r = r.filter((x) => x.kind === kind);
    if (attentionOnly) r = r.filter((x) => x.attention.length > 0);
    return r;
  }, [s.fleet.entities, kind, attentionOnly]);

  return (
    <div className="stage fleet-page">
      <h1>Fleet</h1>
      <div className="sub">
        Everything alive in the lab — {s.fleet.entities.length} entities,{" "}
        {s.fleet.attention_total} needing attention.
      </div>
      <div className="filters">
        <button
          type="button"
          className={kind === "all" ? "active" : ""}
          aria-pressed={kind === "all"}
          title="Show every entity"
          onClick={() => setKind("all")}
        >
          all
        </button>
        {kinds.map((k) => (
          <button
            type="button"
            key={k}
            className={kind === k ? "active" : ""}
            aria-pressed={kind === k}
            title={`Show only ${KIND_LABEL[k] ?? k} entities`}
            onClick={() => setKind(k)}
          >
            {KIND_LABEL[k] ?? k} · {s.fleet.counts[k]}
          </button>
        ))}
        <button
          type="button"
          className={attentionOnly ? "active attn-toggle" : "attn-toggle"}
          aria-pressed={attentionOnly}
          title="Toggle: show only rows needing attention"
          onClick={() => setAttentionOnly((v) => !v)}
        >
          ⚠ needs attention
        </button>
      </div>
      {rows.length === 0 ? (
        <div className="empty">
          nothing here{s.connected ? "" : " — connecting…"}
        </div>
      ) : (
        <table className="fleet">
          <thead>
            <tr>
              <th>kind</th>
              <th>label</th>
              <th>status</th>
              <th>age</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((row) => (
              <Row key={row.entity} row={row} />
            ))}
          </tbody>
        </table>
      )}
    </div>
  );
}
