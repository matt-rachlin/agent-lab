import { useEffect, useMemo, useState } from "react";
import { type Finding, type Scoreboard, api } from "./api";

// Knowledge Navigator (spec §5 E1 + E3): the findings ledger over the ADR-009
// deployable-gate scoreboard. E1 is the filterable findings table (newest first,
// superseded rows dimmed); E3 is the by-status rollup plus the ADR-008 trust
// ladder as a horizontal distribution drawn along the fixed rung order. Both
// pulls degrade to empty rather than throwing into render.

// Terminal deployable rungs — tinted distinct from the earlier trust rungs so
// the ladder reads as "how much mass has actually cleared the gate."
const DEPLOYABLE_RUNGS = new Set(["verified", "finding"]);

// A finding is superseded when a successor slug is set (status may still read
// "logged" until the ledger is re-swept), so key the dimming off the pointer.
function isSuperseded(f: Finding): boolean {
  return f.superseded_by !== null || f.status === "superseded";
}

export function KnowledgeNav() {
  const [findings, setFindings] = useState<Finding[]>([]);
  const [board, setBoard] = useState<Scoreboard | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [status, setStatus] = useState<string>("all");

  useEffect(() => {
    let alive = true;
    const pull = async () => {
      const [f, s] = await Promise.allSettled([
        api.findings(),
        api.scoreboard(),
      ]);
      if (!alive) return;
      if (f.status === "fulfilled") setFindings(f.value);
      if (s.status === "fulfilled") setBoard(s.value);
      const failed = [f, s].some((r) => r.status === "rejected");
      setError(failed ? "one or more pulls degraded" : null);
    };
    void pull();
    return () => {
      alive = false;
    };
  }, []);

  // Distinct statuses present, for the filter bar (counts from the live rows).
  const statusCounts = useMemo(() => {
    const c: Record<string, number> = {};
    for (const f of findings) c[f.status] = (c[f.status] ?? 0) + 1;
    return c;
  }, [findings]);
  const statuses = useMemo(
    () => Object.keys(statusCounts).sort(),
    [statusCounts],
  );

  // Newest first — server already sorts, but a stable created_at desc sort keeps
  // the view correct if the wire order ever changes. localeCompare works on ISO.
  const rows = useMemo(() => {
    let r = [...findings].sort((a, b) =>
      (b.created_at ?? "").localeCompare(a.created_at ?? ""),
    );
    if (status !== "all") r = r.filter((f) => f.status === status);
    return r;
  }, [findings, status]);

  const byTrust = board?.by_trust ?? {};
  // The canonical ADR-008 rungs, plus any off-ladder buckets actually present
  // (e.g. legacy `unverified`, terminal `retracted`) so no finding is silently
  // dropped from the distribution.
  const ladder = useMemo(() => {
    const base = board?.ladder ?? [];
    const extra = Object.keys(byTrust).filter((k) => !base.includes(k));
    return [...base, ...extra];
  }, [board?.ladder, byTrust]);
  const trustTotal = useMemo(
    () => Object.values(byTrust).reduce((a, b) => a + b, 0),
    [byTrust],
  );
  const byStatus = board?.by_status ?? {};

  return (
    <div className="stage">
      <h1>Knowledge Navigator</h1>
      <div className="sub">
        The findings ledger over the ADR-009 deployable-gate scoreboard —{" "}
        {findings.length} findings.
        {error ? " — degraded, showing last snapshot." : ""}
      </div>

      {/* ── Scoreboard (E3) ─────────────────────────────────────────────── */}
      <div className="lane-title">scoreboard · by status</div>
      {Object.keys(byStatus).length > 0 ? (
        <div className="stat-row">
          {Object.entries(byStatus)
            .sort((a, b) => b[1] - a[1])
            .map(([st, n]) => (
              <div className="stat-tile" key={st}>
                <div className="stat-value">{n}</div>
                <div className="stat-label">{st}</div>
              </div>
            ))}
        </div>
      ) : (
        <div className="empty">
          no scoreboard{board ? "" : " — connecting…"}
        </div>
      )}

      <div className="lane-title">trust ladder · ADR-008 distribution</div>
      {ladder.length > 0 ? (
        <div className="kn-ladder">
          {ladder.map((rung) => {
            const n = byTrust[rung] ?? 0;
            const pct = trustTotal > 0 ? (n / trustTotal) * 100 : 0;
            const fillClass = DEPLOYABLE_RUNGS.has(rung) ? "deployable" : "";
            return (
              <div className="kn-rung" key={rung}>
                <span className="kn-rung-label">{rung}</span>
                <span className="kn-bar" title={`${pct.toFixed(0)}%`}>
                  <span
                    className={`kn-bar-fill ${fillClass}`}
                    style={{ width: `${pct}%` }}
                  />
                </span>
                <span className="kn-rung-count mono-dim">{n}</span>
              </div>
            );
          })}
        </div>
      ) : (
        <div className="empty">
          no trust data{board ? "" : " — connecting…"}
        </div>
      )}

      {/* ── Findings ledger (E1) ────────────────────────────────────────── */}
      <div className="lane-title">findings · {rows.length} shown</div>
      <div className="filters">
        <button
          type="button"
          className={status === "all" ? "active" : ""}
          onClick={() => setStatus("all")}
        >
          all · {findings.length}
        </button>
        {statuses.map((st) => (
          <button
            type="button"
            key={st}
            className={status === st ? "active" : ""}
            onClick={() => setStatus(st)}
          >
            {st} · {statusCounts[st]}
          </button>
        ))}
      </div>

      {rows.length === 0 ? (
        <div className="empty">
          no findings{board || findings.length ? "" : " — connecting…"}
        </div>
      ) : (
        <table className="fleet">
          <thead>
            <tr>
              <th>slug</th>
              <th>claim</th>
              <th>status</th>
              <th>trust</th>
              <th>source exp</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((f) => (
              <tr
                key={f.slug}
                className={isSuperseded(f) ? "kn-superseded" : ""}
              >
                <td className="mono-dim">{f.slug}</td>
                <td className="kn-claim" title={f.claim}>
                  {f.claim}
                  {f.superseded_by ? (
                    <span className="mono-dim"> → {f.superseded_by}</span>
                  ) : null}
                </td>
                <td>
                  <span className={`status-pill ${f.status.toLowerCase()}`}>
                    {f.status}
                  </span>
                </td>
                <td className="mono-dim">{f.min_trust_seen}</td>
                <td className="mono-dim">
                  {f.source_exp !== null ? `EXP-${f.source_exp}` : "—"}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </div>
  );
}
