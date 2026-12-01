import { useEffect, useState } from "react";
import {
  type ActionLogRow,
  type TrustLedger,
  type TrustTransition,
  api,
} from "./api";
import { navigate } from "./router";

// Trust Ledger + Action-Log Audit (spec §5 E2 + E4): the two hash-chained
// integrity surfaces of the lab. Trust (ADR-008) is the raw → … → finding trust
// ladder — human-minted transitions are the anchors the chain is trusted from.
// Audit (ADR-013) is the append-only action log; the server caps the pull at 200
// of the ~41k rows, so the actor / outcome filters are how you reach the rest.
// Both fetches are defensive: a failed pull degrades to empty, never throws.

const RUN_ID_RE = /^[0-9a-f]{16,}$/i;

function isRunId(id: string | null): id is string {
  return id !== null && RUN_ID_RE.test(id);
}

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

// Color a trust level by its position on the ladder: raw is dim, finding (top)
// reads as verified-green, with warm→cool steps between. Works for any ladder
// length — the class is picked off the position ratio, not a fixed level name.
function levelClass(level: string, ladder: string[]): string {
  const i = ladder.indexOf(level);
  if (i < 0 || ladder.length < 2) return "lvl-raw";
  const r = i / (ladder.length - 1);
  if (r >= 1) return "lvl-top";
  if (r >= 0.66) return "lvl-hi";
  if (r >= 0.34) return "lvl-mid";
  if (r > 0) return "lvl-lo";
  return "lvl-raw";
}

// denied/failure outcomes → red, dry_run → amber, null/other → dim (spec §5 E4).
// A safety refusal like `real_person_no_consent` is a genuine failure — it must
// not render with the same neutral styling as an un-recorded (null) outcome.
const _FAILURE_OUTCOMES = new Set([
  "denied",
  "error",
  "killed",
  "budget_exceeded",
  "real_person_no_consent",
  "blocked",
  "failed",
]);
function outcomeClass(outcome: string | null): string {
  if (outcome && _FAILURE_OUTCOMES.has(outcome)) return "denied";
  if (outcome === "dry_run") return "dry_run";
  return "dim";
}

function TrustLevelPill({
  level,
  ladder,
}: {
  level: string;
  ladder: string[];
}) {
  return (
    <span className={`trust-lvl ${levelClass(level, ladder)}`}>{level}</span>
  );
}

function TransitionRow({
  t,
  ladder,
}: {
  t: TrustTransition;
  ladder: string[];
}) {
  const runnable = isRunId(t.run_id);
  // Trust-ledger ids are trace hashes (sweep cells), not substrate run ids —
  // they resolve through the trajectory viewer, not the run cockpit.
  const open = runnable ? () => navigate(`trajectory/${t.run_id}`) : undefined;
  return (
    <tr className={t.is_human ? "human" : ""}>
      <td>
        {runnable ? (
          <button
            type="button"
            className="link mono"
            onClick={open}
            title={t.run_id ?? ""}
          >
            {t.run_id?.slice(0, 12)}
          </button>
        ) : (
          <span className="mono-dim">{t.run_id ?? "—"}</span>
        )}
      </td>
      <td className="trust-transition">
        <span className="mono-dim">{t.from_level ?? "∅"}</span>
        <span className="trust-arrow">→</span>
        <TrustLevelPill level={t.to_level} ladder={ladder} />
      </td>
      <td className="mono-dim">{t.actor}</td>
      <td>
        {t.is_human && (
          <span className="badge-human" title="human-minted — a trust anchor">
            HUMAN
          </span>
        )}
        {t.signed && (
          <span className="badge-signed" title="cryptographically signed">
            SIGNED
          </span>
        )}
      </td>
      <td className="trust-reason" title={t.reason ?? ""}>
        {t.reason ?? ""}
      </td>
      <td className="mono-dim">{fmtTime(t.created_at)}</td>
    </tr>
  );
}

function TrustLedgerView() {
  const [ledger, setLedger] = useState<TrustLedger | null>(null);
  const [error, setError] = useState<string | null>(null);
  // When set, the transition list is narrowed to one actor (server-side).
  const [actor, setActor] = useState<string | null>(null);

  useEffect(() => {
    let alive = true;
    (async () => {
      try {
        const l = await api.trust(actor ? { actor } : undefined);
        if (alive) {
          setLedger(l);
          setError(null);
        }
      } catch (e) {
        if (alive) setError(String(e));
      }
    })();
    return () => {
      alive = false;
    };
  }, [actor]);

  if (error) return <div className="empty">{error}</div>;
  if (!ledger) return <div className="empty">loading…</div>;

  const { ladder, transitions } = ledger;
  const total = ledger.total ?? transitions.length;
  const humanTotal = ledger.human_total ?? 0;
  const byActor = ledger.by_actor ?? [];

  return (
    <>
      <div className="trust-legend">
        <span className="mono-dim">ladder</span>
        {ladder.map((lvl, i) => (
          <span key={lvl} className="trust-legend-step">
            <TrustLevelPill level={lvl} ladder={ladder} />
            {i < ladder.length - 1 && <span className="trust-arrow">→</span>}
          </span>
        ))}
      </div>
      <div className="sub">
        {total.toLocaleString()} transitions total · {humanTotal} human-minted
        {humanTotal === 0
          ? " — every transition below is an automated gate/verifier promotion (a sweep grading its own cells up the ladder), not something awaiting you."
          : " (the human trust anchors)"}
      </div>

      {/* Per-actor rollup — collapse the wall of near-identical automated rows
          (e.g. one verifier battery grading 800 cells = 1,600 transitions) into
          one scannable line each. Click an actor to drill into its transitions. */}
      {byActor.length > 0 && (
        <>
          <div className="lane-title">
            by actor{actor ? ` · filtered: ${actor}` : ""}
            {actor && (
              <button
                type="button"
                className="link"
                onClick={() => setActor(null)}
                style={{ marginLeft: 8 }}
              >
                clear
              </button>
            )}
          </div>
          <div className="trust-actor-summary">
            {byActor.map((r) => (
              <button
                type="button"
                key={r.actor}
                className={`trust-actor-chip ${r.actor === actor ? "active" : ""}`}
                title={`${r.count.toLocaleString()} transitions · last ${fmtTime(r.last)}`}
                onClick={() => setActor(r.actor === actor ? null : r.actor)}
              >
                <span className="trust-actor-name">{r.actor}</span>
                <span className="trust-actor-count mono-dim">
                  {r.count.toLocaleString()}
                </span>
              </button>
            ))}
          </div>
        </>
      )}

      <div className="lane-title">
        {actor ? `transitions · ${actor}` : "recent transitions"} ·{" "}
        {transitions.length} shown
        {transitions.length >= 300 ? " (newest 300)" : ""}
      </div>
      {transitions.length === 0 ? (
        <div className="empty">no transitions</div>
      ) : (
        <table className="fleet">
          <thead>
            <tr>
              <th>run</th>
              <th>transition</th>
              <th>actor</th>
              <th>anchor</th>
              <th>reason</th>
              <th>time</th>
            </tr>
          </thead>
          <tbody>
            {transitions.map((t) => (
              <TransitionRow key={t.id} t={t} ladder={ladder} />
            ))}
          </tbody>
        </table>
      )}
    </>
  );
}

function ActionRow({ a }: { a: ActionLogRow }) {
  const oc = a.outcome ?? "—";
  return (
    <tr>
      <td className="mono-dim">{a.actor}</td>
      <td>{a.action}</td>
      <td>
        <span className={`outcome ${outcomeClass(a.outcome)}`}>{oc}</span>
      </td>
      <td className="mono-dim">{a.approved_by ?? "—"}</td>
      <td className="mono-dim">{fmtTime(a.created_at)}</td>
    </tr>
  );
}

function ActionAuditView() {
  const [rows, setRows] = useState<ActionLogRow[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [actor, setActor] = useState("");
  const [outcome, setOutcome] = useState("");

  // Refetch on filter change (debounced so a keystroke run doesn't storm the
  // server). Empty filters return the newest 200 of the ~41k-row log.
  useEffect(() => {
    let alive = true;
    const handle = window.setTimeout(async () => {
      try {
        const r = await api.actions(
          actor.trim() || undefined,
          outcome.trim() || undefined,
        );
        if (alive) {
          setRows(r);
          setError(null);
        }
      } catch (e) {
        if (alive) setError(String(e));
      }
    }, 250);
    return () => {
      alive = false;
      window.clearTimeout(handle);
    };
  }, [actor, outcome]);

  return (
    <>
      <div className="audit-filters">
        <input
          type="text"
          className="dispatch-input"
          placeholder="filter actor…"
          value={actor}
          onChange={(e) => setActor(e.target.value)}
        />
        <input
          type="text"
          className="dispatch-input"
          placeholder="filter outcome (denied · real_person_no_consent …)"
          value={outcome}
          onChange={(e) => setOutcome(e.target.value)}
        />
      </div>
      <div className="sub">
        {rows.length} rows{rows.length >= 200 ? " (capped at 200)" : ""} ·
        ADR-013 hash-chained action log
      </div>
      {error ? (
        <div className="empty">{error}</div>
      ) : rows.length === 0 ? (
        <div className="empty">no matching actions</div>
      ) : (
        <table className="fleet">
          <thead>
            <tr>
              <th>actor</th>
              <th>action</th>
              <th>outcome</th>
              <th>approved by</th>
              <th>time</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((a) => (
              <ActionRow key={a.id} a={a} />
            ))}
          </tbody>
        </table>
      )}
    </>
  );
}

export function TrustAudit() {
  const [tab, setTab] = useState<"trust" | "audit">("trust");
  return (
    <div className="stage">
      <h1>Trust &amp; Audit</h1>
      <div className="sub">
        The two hash-chained integrity ledgers — ADR-008 trust ladder and
        ADR-013 action log.
      </div>
      <div className="filters">
        <button
          type="button"
          className={tab === "trust" ? "active" : ""}
          onClick={() => setTab("trust")}
        >
          trust ledger
        </button>
        <button
          type="button"
          className={tab === "audit" ? "active" : ""}
          onClick={() => setTab("audit")}
        >
          action-log audit
        </button>
      </div>
      {tab === "trust" ? <TrustLedgerView /> : <ActionAuditView />}
    </div>
  );
}
