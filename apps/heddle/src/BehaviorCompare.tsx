import { useEffect, useMemo, useState } from "react";
import { type BehaviorActor, api } from "./api";

// Behavioral Comparator (spec §5 F2): the empirical behavioral profile of every
// actor, rolled up from the ADR-013 hash-chained action log. This is behavioral
// ground truth — how agents *actually* behave (what they run, what gets denied /
// blocked), not how they're specced. The picker narrows the rollup server-side
// (?actors=a,b,c) to compare a chosen few head-to-head; with nothing picked the
// full fleet is shown. Both fetches are defensive: a failed pull degrades to an
// empty table, never throws into render.

// Denials above this fraction of an actor's actions read as a hot (red) bar.
const DENIAL_HOT = 0.05;

function pct(rate: number): string {
  return `${(rate * 100).toFixed(rate > 0 && rate < 0.001 ? 3 : 1)}%`;
}

function fillClass(rate: number): string {
  return rate > DENIAL_HOT ? "fill hot" : "fill";
}

function Row({ a }: { a: BehaviorActor }) {
  const hot = a.denial_rate > DENIAL_HOT;
  return (
    <tr className={hot ? "bc-hot" : ""}>
      <td className="bc-actor">{a.actor}</td>
      <td className="mono bc-num">{a.total.toLocaleString()}</td>
      <td className="mono bc-num">{a.tool_calls.toLocaleString()}</td>
      <td className="mono bc-num">{a.denied.toLocaleString()}</td>
      <td>
        <div className="bc-rate">
          <span
            className="spend-bar"
            title={`denial rate ${pct(a.denial_rate)}`}
          >
            <span
              className={fillClass(a.denial_rate)}
              style={{ width: `${Math.min(100, a.denial_rate * 100)}%` }}
            />
          </span>
          <span className={hot ? "bc-rate-pct hot" : "bc-rate-pct"}>
            {pct(a.denial_rate)}
          </span>
        </div>
      </td>
      <td className="mono bc-num">{a.dry_run.toLocaleString()}</td>
      <td className="mono bc-num">{a.blocked.toLocaleString()}</td>
    </tr>
  );
}

export function BehaviorCompare() {
  const [names, setNames] = useState<string[]>([]);
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [rows, setRows] = useState<BehaviorActor[]>([]);
  const [error, setError] = useState<string | null>(null);

  // Actor list for the picker (one-shot). Failure leaves the picker empty; the
  // table below still loads the full rollup.
  useEffect(() => {
    let alive = true;
    (async () => {
      try {
        const a = await api.actors();
        if (alive) setNames(a);
      } catch {
        // picker degrades to empty; not fatal.
      }
    })();
    return () => {
      alive = false;
    };
  }, []);

  // Rollup — refetch whenever the selection changes. `picked` recomputes only
  // when `selected` changes, so it is a stable effect dependency. Empty
  // selection → all actors; a subset → the server-side head-to-head comparison.
  const picked = useMemo(() => [...selected].sort(), [selected]);
  useEffect(() => {
    let alive = true;
    (async () => {
      try {
        const r = await api.behavior(picked.length > 0 ? picked : undefined);
        if (alive) {
          setRows(r.actors);
          setError(null);
        }
      } catch (e) {
        if (alive) setError(String(e));
      }
    })();
    return () => {
      alive = false;
    };
  }, [picked]);

  const sorted = useMemo(
    () => [...rows].sort((x, y) => y.total - x.total),
    [rows],
  );

  const toggle = (name: string) =>
    setSelected((prev) => {
      const next = new Set(prev);
      if (next.has(name)) next.delete(name);
      else next.add(name);
      return next;
    });

  const totalActions = sorted.reduce((n, a) => n + a.total, 0);
  const anyHot = sorted.some((a) => a.denial_rate > DENIAL_HOT);

  return (
    <div className="stage">
      <h1>Behavior</h1>
      <div className="sub">
        The empirical behavioral profile — how {sorted.length}{" "}
        {sorted.length === 1 ? "actor" : "actors"} actually behave, rolled up
        from the ADR-013 hash-chained action log. This is behavioral ground
        truth (what agents run, what gets denied / blocked), not how they're
        specced. {totalActions.toLocaleString()} logged actions
        {anyHot ? " · red = denial rate over 5%" : ""}.
      </div>

      <div className="filters bc-picker">
        <button
          type="button"
          className={selected.size === 0 ? "active" : ""}
          onClick={() => setSelected(new Set())}
          title="show every actor"
        >
          all
        </button>
        {names.map((n) => (
          <button
            type="button"
            key={n}
            className={selected.has(n) ? "active" : ""}
            onClick={() => toggle(n)}
          >
            {n}
          </button>
        ))}
      </div>
      {selected.size > 0 && (
        <div className="sub bc-compare-note">
          comparing {selected.size} picked{" "}
          {selected.size === 1 ? "actor" : "actors"} head-to-head — click{" "}
          <b>all</b> to clear
        </div>
      )}

      {error ? (
        <div className="empty">{error}</div>
      ) : sorted.length === 0 ? (
        <div className="empty">no actors</div>
      ) : (
        <div className="tc-scroll">
          <table className="fleet">
            <thead>
              <tr>
                <th>actor</th>
                <th>total</th>
                <th>tool calls</th>
                <th>denied</th>
                <th>denial rate</th>
                <th>dry run</th>
                <th>blocked</th>
              </tr>
            </thead>
            <tbody>
              {sorted.map((a) => (
                <Row key={a.actor} a={a} />
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}
