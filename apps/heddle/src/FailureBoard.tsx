import { useEffect, useState } from "react";
import {
  type CorpusHit,
  type CorpusResult,
  type FailureCluster,
  type FailureClusters,
  api,
} from "./api";

// Failure Clustering + Corpus Miner (spec §5 B6 + F4). Two stacked surfaces over
// the ADR-013 action log: (B6) failure-shaped rows grouped into signature
// clusters ranked biggest-first — near-empty while most outcomes are NULL, so the
// empty state is an intentional "fleet is healthy" note, not a broken blank; (F4)
// a debounced substring search over the ~41k-row corpus — everything the agents
// actually did. Both fetches are defensive: a failed pull degrades to empty.

const CORPUS_CAP = 100;
const DEFAULT_QUERY = "tool:web_search";

function fmtTime(iso: string | null): string {
  if (!iso) return "—";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  return d.toLocaleString([], {
    month: "short",
    day: "numeric",
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
  });
}

// Severity color for a cluster, read off the signature + example outcome text.
// error/exception/denied/timeout → err (red); warn/retry/degraded → warn (amber);
// everything else stays info (purple). Purely presentational — biggest-first
// ranking, not this class, decides list order.
function severityClass(c: FailureCluster): "err" | "warn" | "info" {
  const s = `${c.signature} ${c.example.outcome ?? ""}`.toLowerCase();
  if (
    /error|exception|fail|denied|timeout|refused|crash|oom|fatal|abort/.test(s)
  )
    return "err";
  if (/warn|retry|degrad|partial|slow|stall/.test(s)) return "warn";
  return "info";
}

// denied → red, dry_run → amber, everything else dim (matches TrustAudit §5 E4).
function outcomeClass(outcome: string | null): string {
  if (outcome === "denied") return "denied";
  if (outcome === "dry_run") return "dry_run";
  return "dim";
}

function ClusterRow({ c, max }: { c: FailureCluster; max: number }) {
  const sev = severityClass(c);
  const pct = max > 0 ? Math.max(4, Math.round((c.count / max) * 100)) : 0;
  const oc = c.example.outcome ?? "—";
  return (
    <div className="fb-cluster">
      <div className="fb-cluster-head">
        <span className={`fb-count ${sev}`}>{c.count}</span>
        <span className="fb-sig" title={c.signature}>
          {c.signature}
        </span>
      </div>
      <div className="fb-bar">
        <div className={`fb-bar-fill ${sev}`} style={{ width: `${pct}%` }} />
      </div>
      <div className="fb-example">
        <span className="mono-dim">e.g.</span>
        <span className="fb-ex-actor">{c.example.actor}</span>
        <span className="fb-ex-action">{c.example.action}</span>
        <span className={`outcome ${outcomeClass(c.example.outcome)}`}>
          {oc}
        </span>
      </div>
    </div>
  );
}

function FailureClustersView() {
  const [data, setData] = useState<FailureClusters | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let alive = true;
    (async () => {
      try {
        const d = await api.failures();
        if (alive) {
          setData(d);
          setError(null);
        }
      } catch (e) {
        if (alive) setError(String(e));
      }
    })();
    return () => {
      alive = false;
    };
  }, []);

  // Rank biggest-first defensively (the server already sorts, but never trust it).
  const clusters = [...(data?.clusters ?? [])].sort(
    (a, b) => b.count - a.count,
  );
  const max = clusters.reduce((m, c) => Math.max(m, c.count), 0);

  return (
    <>
      <div className="pane-title fb-section">
        failure clustering · ADR-013 action log (spec §5 B6)
      </div>
      {error ? (
        <div className="empty">{error}</div>
      ) : !data ? (
        <div className="empty">loading…</div>
      ) : clusters.length === 0 ? (
        <div className="empty healthy">
          <span className="fb-healthy-mark">✓</span> no clustered failures in
          the recent window — the fleet is healthy
        </div>
      ) : (
        <>
          <div className="sub">
            {data.total} failure-shaped action
            {data.total === 1 ? "" : "s"} across {clusters.length} cluster
            {clusters.length === 1 ? "" : "s"} — biggest first
          </div>
          <div className="fb-clusters">
            {clusters.map((c) => (
              <ClusterRow key={c.signature} c={c} max={max} />
            ))}
          </div>
        </>
      )}
    </>
  );
}

function HitRow({ h }: { h: CorpusHit }) {
  const oc = h.outcome ?? "—";
  return (
    <tr>
      <td className="mono-dim">{h.actor}</td>
      <td>{h.action}</td>
      <td>
        <span className={`outcome ${outcomeClass(h.outcome)}`}>{oc}</span>
      </td>
      <td className="mono-dim">{fmtTime(h.created_at)}</td>
    </tr>
  );
}

function CorpusMiner() {
  const [query, setQuery] = useState(DEFAULT_QUERY);
  const [result, setResult] = useState<CorpusResult | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);

  // Debounced 300ms search. An empty query is a no-op (the server returns nothing
  // useful for ""), so we clear the result rather than storm it with a blank pull.
  useEffect(() => {
    const q = query.trim();
    if (!q) {
      setResult(null);
      setError(null);
      setLoading(false);
      return;
    }
    let alive = true;
    setLoading(true);
    const handle = window.setTimeout(async () => {
      try {
        const r = await api.corpus(q);
        if (alive) {
          setResult(r);
          setError(null);
        }
      } catch (e) {
        if (alive) setError(String(e));
      } finally {
        if (alive) setLoading(false);
      }
    }, 300);
    return () => {
      alive = false;
      window.clearTimeout(handle);
    };
  }, [query]);

  const hits = result?.hits ?? [];

  return (
    <>
      <div className="pane-title fb-section">
        corpus miner · search everything the agents did (spec §5 F4)
      </div>
      <div className="audit-filters">
        <input
          type="text"
          className="dispatch-input fb-search"
          placeholder="search action / actor substring… (e.g. tool:web_search)"
          value={query}
          onChange={(e) => setQuery(e.target.value)}
        />
      </div>
      {error ? (
        <div className="empty">{error}</div>
      ) : !query.trim() ? (
        <div className="empty">type a query to mine the ~41k-row corpus</div>
      ) : loading && !result ? (
        <div className="empty">searching…</div>
      ) : (
        <>
          <div className="sub">
            {result?.total ?? 0} match
            {(result?.total ?? 0) === 1 ? "" : "es"} for
            <span className="fb-query"> “{result?.query ?? query.trim()}”</span>
            {(result?.total ?? 0) > hits.length
              ? ` — showing newest ${hits.length} of ${result?.total}`
              : ""}
          </div>
          {hits.length === 0 ? (
            <div className="empty">no rows match this query</div>
          ) : (
            <div className="fb-corpus-scroll">
              <table className="fleet">
                <thead>
                  <tr>
                    <th>actor</th>
                    <th>action</th>
                    <th>outcome</th>
                    <th>time</th>
                  </tr>
                </thead>
                <tbody>
                  {hits.map((h) => (
                    <HitRow key={h.id} h={h} />
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </>
      )}
    </>
  );
}

export function FailureBoard() {
  return (
    <div className="stage">
      <h1>Failures &amp; Corpus</h1>
      <div className="sub">
        Two lenses on the ADR-013 action log — where the fleet fails (clustered
        by signature) and everything it actually did (searchable corpus of{" "}
        {CORPUS_CAP}+-per-query hits).
      </div>
      <FailureClustersView />
      <CorpusMiner />
    </div>
  );
}
