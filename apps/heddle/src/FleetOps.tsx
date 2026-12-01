import { useCallback, useEffect, useMemo, useState } from "react";
import {
  type AgentFleet,
  type AuditFeedResp,
  type CostSummary,
  type DeadmanStatus,
  type InteractionAggregates,
  type KillReport,
  type KillTargetRow,
  type QualityResp,
  type QualitySignalRow,
  api,
} from "./api";
import { ms, qualityFor, signalState, usd } from "./fleetFormat";
import { useHeddle } from "./useStore";

// Deployed-agent Fleet Ops (Wave-4). Surfaces the runs.* moat the human needs to
// run a fleet of live agents from the same app that already spawns/steers/approves:
//   · dead-man banner (deadman.DeadMansSwitch.status)
//   · GATED fleet emergency stop (killswitch.KillSwitch — confirm-required)
//   · the live roster (the SAME KillSwitch.enumerate the stop acts on)
//   · a per-agent drill-in: Trace / Cost / Audit / Quality + per-run steer
// Reads refresh on an interval AND whenever the shared `fleet` topic ticks (the
// store re-pulls /api/fleet on every fleet event) — no bespoke socket here.

const REFRESH_MS = 5000;

// ── Dead-man status banner ──────────────────────────────────────────────────
function DeadmanBanner({ dm }: { dm: DeadmanStatus | null }) {
  if (!dm) return null;
  if (dm.lapsed)
    return (
      <div className="banner-confirm fo-deadman-lapsed">
        ⛔ DEAD-MAN'S SWITCH LAPSED ({dm.name}) — no operator check-in; the
        fleet stop is armed to fire.
      </div>
    );
  if (dm.armed)
    return (
      <div className="fo-banner fo-deadman-ok">
        ● dead-man armed ({dm.name}) — check in within{" "}
        <b>{Math.max(0, Math.round(dm.seconds_remaining ?? 0))}s</b> (window{" "}
        {Math.round(dm.interval_s)}s)
      </div>
    );
  return (
    <div className="fo-banner fo-deadman-off">
      ○ dead-man disarmed ({dm.name}) — no lease held
      {dm.error ? ` · ${dm.error}` : ""}
    </div>
  );
}

// ── GATED fleet emergency stop ──────────────────────────────────────────────
function KillSwitchControl({
  targetCount,
  onFired,
}: {
  targetCount: number;
  onFired: () => void;
}) {
  const [reason, setReason] = useState("");
  const [deployedOnly, setDeployedOnly] = useState(false);
  const [busy, setBusy] = useState(false);
  const [report, setReport] = useState<KillReport | null>(null);
  const [err, setErr] = useState<string | null>(null);

  const fire = async (dryRun: boolean) => {
    const r = reason.trim();
    if (!r) {
      setErr("a reason is required");
      return;
    }
    if (
      !dryRun &&
      !window.confirm(
        `FIRE the fleet kill switch?\n\nThis stops ${
          deployedOnly ? "every DEPLOYED" : "EVERY live"
        } agent (${targetCount} target${targetCount === 1 ? "" : "s"}) for real — cooperative interrupt, then podman kill / os.kill.\n\nreason: ${r}`,
      )
    )
      return;
    setBusy(true);
    setErr(null);
    try {
      const rep = await api.fleetKillswitch({
        reason: r,
        deployedOnly,
        dryRun,
        confirm: !dryRun, // the server ALSO requires this for a real fire
      });
      setReport(rep);
      if (!dryRun) onFired();
    } catch (e) {
      setErr(String(e));
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="fo-killswitch">
      <div className="fo-ks-head">
        <span className="fo-ks-title">⚠ fleet emergency stop</span>
        <span className="mono-dim">
          gated — loopback + confirm required; publishes onto the same command
          bus steer does (policy-gated downstream)
        </span>
      </div>
      <div className="fo-ks-row">
        <input
          className="fo-input"
          placeholder="reason (required, auditable)"
          value={reason}
          onChange={(e) => setReason(e.target.value)}
        />
        <label className="fo-check">
          <input
            type="checkbox"
            checked={deployedOnly}
            onChange={(e) => setDeployedOnly(e.target.checked)}
          />
          deployed only
        </label>
        <button
          type="button"
          className="fo-btn"
          disabled={busy}
          onClick={() => void fire(true)}
        >
          dry-run (plan)
        </button>
        <button
          type="button"
          className="fo-btn danger"
          disabled={busy}
          onClick={() => void fire(false)}
        >
          {busy ? "…" : "FIRE"}
        </button>
      </div>
      {err && <div className="fo-error">{err}</div>}
      {report && (
        <div className="fo-ks-report">
          <div className="receipt">
            {report.dry_run ? "DRY-RUN plan" : "FIRED"} by {report.actor} —{" "}
            {report.target_count} target{report.target_count === 1 ? "" : "s"},{" "}
            {report.stopped_count} stopped, {report.error_count} with errors
          </div>
          {report.outcomes.length > 0 && (
            <table className="fleet fo-compact">
              <thead>
                <tr>
                  <th>target</th>
                  <th>stopped</th>
                  <th>actions</th>
                  <th>errors</th>
                </tr>
              </thead>
              <tbody>
                {report.outcomes.map((o) => (
                  <tr key={o.key}>
                    <td className="mono-dim">{o.key}</td>
                    <td>
                      <span
                        className={`status-pill ${o.stopped ? "finished" : "running"}`}
                      >
                        {o.stopped ? "stopped" : "live"}
                      </span>
                    </td>
                    <td className="mono-dim">{o.actions.join(" · ") || "—"}</td>
                    <td className={o.errors.length ? "warn-text" : "mono-dim"}>
                      {o.errors.join(" · ") || "—"}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </div>
      )}
    </div>
  );
}

// ── Quality strip (fleet-wide) + per-agent lookup ───────────────────────────
function QualityPill({ sig }: { sig: QualitySignalRow }) {
  const mean = sig.mean_recent;
  const cls = signalState(sig);
  return (
    <span
      className={`fo-qual ${cls}`}
      title={`${sig.model} · window ${sig.window}`}
    >
      {sig.agent}/{sig.model}: {mean == null ? "—" : mean.toFixed(3)} /{" "}
      {sig.threshold.toFixed(2)}
      {sig.tripped
        ? " ⛔ tripped"
        : sig.n_recent >= sig.min_samples
          ? " ✓"
          : ` (warming ${sig.n_recent}/${sig.min_samples})`}
    </span>
  );
}

// ── Drill-in tabs ───────────────────────────────────────────────────────────
type DrillTab = "trace" | "cost" | "audit" | "quality";

function TraceTab({ runId }: { runId: string }) {
  const [data, setData] = useState<InteractionAggregates | null>(null);
  const [sel, setSel] = useState<string | null>(null);
  useEffect(() => {
    setData(null);
    setSel(null);
    void api
      .interactions(runId)
      .then(setData)
      .catch(() => setData(null));
  }, [runId]);
  if (!data) return <div className="empty">loading trace…</div>;
  if (data.interaction_count === 0)
    return (
      <div className="empty">
        no interactions recorded for this run
        {data.error ? ` — ${data.error}` : ""}
      </div>
    );
  const selected = data.interactions.find((i) => i.interaction_id === sel);
  return (
    <>
      <div className="sub">
        {data.interaction_count} interactions · {data.total_llm_calls} LM calls
        · {data.total_tool_calls} tool calls · {data.total_tokens_in}↓/
        {data.total_tokens_out}↑ tok · {usd(data.total_cost_usd)}{" "}
        {data.exact_cost ? "(exact)" : "(incl. estimated)"}
      </div>
      <table className="fleet fo-compact">
        <thead>
          <tr>
            <th>interaction</th>
            <th>status</th>
            <th>LM</th>
            <th>tools</th>
            <th>tok</th>
            <th>cost</th>
            <th>dur</th>
          </tr>
        </thead>
        <tbody>
          {data.interactions.map((i) => {
            const open = () =>
              setSel(sel === i.interaction_id ? null : i.interaction_id);
            return (
              <tr
                key={i.interaction_id}
                className={`clickable-row${i.interaction_id === sel ? " selected" : ""}`}
                onClick={open}
                onKeyDown={(e) => e.key === "Enter" && open()}
                tabIndex={0}
              >
                <td className="mono-dim">{i.interaction_id}</td>
                <td>
                  <span className={`status-pill ${i.status}`}>{i.status}</span>
                </td>
                <td>{i.llm_calls}</td>
                <td>{i.tool_calls}</td>
                <td className="mono-dim">
                  {i.tokens_in}↓/{i.tokens_out}↑
                </td>
                <td className={i.exact_cost ? "" : "mono-dim"}>
                  {usd(i.cost_usd)}
                  {i.exact_cost ? "" : "≈"}
                </td>
                <td className="mono-dim">{ms(i.duration_ms)}</td>
              </tr>
            );
          })}
        </tbody>
      </table>
      {selected && (
        <div className="fo-itx-detail">
          <div className="pane-title">request</div>
          <pre className="fo-pre">{selected.request || "—"}</pre>
          <div className="pane-title">response</div>
          <pre className="fo-pre">{selected.response || "—"}</pre>
          <div className="mono-dim">
            seq {selected.seq_first}–{selected.seq_last} · {selected.decisions}{" "}
            decisions ·{" "}
            {selected.asb_digest
              ? `deployed ${selected.asb_digest.slice(0, 14)}…`
              : "not deployed"}
          </div>
        </div>
      )}
    </>
  );
}

function CostTab({ agent }: { agent: string | null }) {
  const [data, setData] = useState<CostSummary | null>(null);
  const [group, setGroup] = useState<"agent" | "model" | "window">("model");
  useEffect(() => {
    setData(null);
    void api
      .cost({ groupBy: group, agent: agent ?? undefined, windowHours: 24 })
      .then(setData)
      .catch(() => setData(null));
  }, [agent, group]);
  if (!data) return <div className="empty">loading cost…</div>;
  const t = data.total;
  return (
    <>
      <div className="fo-tabbar">
        {(["model", "agent", "window"] as const).map((g) => (
          <button
            type="button"
            key={g}
            className={`fo-chip${group === g ? " active" : ""}`}
            onClick={() => setGroup(g)}
          >
            by {g}
          </button>
        ))}
      </div>
      <div className="sub">
        total {usd(t.cost_usd)} — exact {usd(t.cost_usd_exact)} / estimated{" "}
        {usd(t.cost_usd_estimated)} · {t.interactions} interactions ·{" "}
        {t.llm_calls} LM ({t.cached_calls} cached) · p50 {ms(t.latency_p50_ms)}{" "}
        / p95 {ms(t.latency_p95_ms)}
      </div>
      {data.groups.length === 0 ? (
        <div className="empty">
          no cost rows{data.error ? ` — ${data.error}` : ""}
        </div>
      ) : (
        <table className="fleet fo-compact">
          <thead>
            <tr>
              <th>{data.group_by}</th>
              <th>itx</th>
              <th>LM</th>
              <th>tok</th>
              <th>exact $</th>
              <th>est $</th>
              <th>p50/p95</th>
            </tr>
          </thead>
          <tbody>
            {data.groups.map((g) => (
              <tr key={g.key}>
                <td className="mono-dim">{g.key}</td>
                <td>{g.interactions}</td>
                <td>{g.llm_calls}</td>
                <td className="mono-dim">
                  {g.tokens_in}↓/{g.tokens_out}↑
                </td>
                <td>{usd(g.cost_usd_exact)}</td>
                <td className="mono-dim">{usd(g.cost_usd_estimated)}</td>
                <td className="mono-dim">
                  {ms(g.latency_p50_ms)}/{ms(g.latency_p95_ms)}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </>
  );
}

function AuditTab({ target }: { target: string }) {
  const [data, setData] = useState<AuditFeedResp | null>(null);
  const [sideOnly, setSideOnly] = useState(false);
  const [errOnly, setErrOnly] = useState(false);
  useEffect(() => {
    setData(null);
    void api
      .audit({
        target,
        limit: 200,
        sideEffectingOnly: sideOnly,
        errorsOnly: errOnly,
      })
      .then(setData)
      .catch(() => setData(null));
  }, [target, sideOnly, errOnly]);
  if (!data) return <div className="empty">loading audit…</div>;
  return (
    <>
      <div className="fo-tabbar">
        <label className="fo-check">
          <input
            type="checkbox"
            checked={sideOnly}
            onChange={(e) => setSideOnly(e.target.checked)}
          />
          side-effecting only
        </label>
        <label className="fo-check">
          <input
            type="checkbox"
            checked={errOnly}
            onChange={(e) => setErrOnly(e.target.checked)}
          />
          errors only
        </label>
        <span className="mono-dim">
          {data.entry_count} entries · {data.interaction_count} interactions ·{" "}
          {usd(data.total_cost_usd)}
        </span>
      </div>
      {data.entries.length === 0 ? (
        <div className="empty">
          no matching activity{data.error ? ` — ${data.error}` : ""}
        </div>
      ) : (
        <div className="fo-audit">
          {data.entries.map((e) => (
            <div
              className={`fo-aud-row${e.is_error ? " err" : ""}${e.side_effecting ? " side" : ""}`}
              key={`${e.run_id}-${e.seq}-${e.kind}`}
            >
              <span className="fo-aud-time mono-dim">
                {new Date(e.timestamp).toLocaleTimeString()}
              </span>
              <span className={`fo-aud-kind ${e.kind}`}>{e.kind}</span>
              <span className="fo-aud-sum">{e.summary}</span>
              {e.side_effecting && (
                <span
                  className="att side-effect-flag"
                  title={
                    e.reversibility_known
                      ? (e.reversibility ?? "irreversible")
                      : "reversibility UNKNOWN — assumed dangerous"
                  }
                >
                  ⚠ {e.reversibility ?? "irreversible"}
                  {e.reversibility_known ? "" : "?"}
                </span>
              )}
              {e.cost_usd > 0 && (
                <span className="mono-dim fo-aud-cost">{usd(e.cost_usd)}</span>
              )}
            </div>
          ))}
        </div>
      )}
    </>
  );
}

function QualityTab({
  agent,
  quality,
}: {
  agent: string | null;
  quality: QualityResp | null;
}) {
  const sigs = qualityFor(quality, agent);
  if (!agent) return <div className="empty">no agent for this target</div>;
  if (sigs.length === 0)
    return (
      <div className="empty">
        no shadow-eval signal for {agent} yet — the online-eval monitor grades a
        sample of live interactions off-band; a signal appears once it has
        graded one.
      </div>
    );
  return (
    <table className="fleet fo-compact">
      <thead>
        <tr>
          <th>model</th>
          <th>rolling mean</th>
          <th>threshold</th>
          <th>recent</th>
          <th>lifetime pass</th>
          <th>state</th>
        </tr>
      </thead>
      <tbody>
        {sigs.map((s) => (
          <tr key={`${s.agent}-${s.model}`}>
            <td className="mono-dim">{s.model}</td>
            <td>{s.mean_recent == null ? "—" : s.mean_recent.toFixed(3)}</td>
            <td className="mono-dim">{s.threshold.toFixed(2)}</td>
            <td className="mono-dim">
              {s.n_recent}/{s.window}
            </td>
            <td className="mono-dim">
              {s.n_total ? `${s.n_passed}/${s.n_total}` : "—"}
            </td>
            <td>
              <span
                className={`status-pill ${s.tripped ? "errored" : s.n_recent >= s.min_samples ? "finished" : "running"}`}
              >
                {s.tripped
                  ? "tripped"
                  : s.n_recent >= s.min_samples
                    ? "ok"
                    : "warming"}
              </span>
            </td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

// ── Per-run steer bar (reuses the existing steer contract) ──────────────────
const DRILL_STEER: { kind: string; label: string; needsMsg?: boolean }[] = [
  { kind: "pause", label: "pause" },
  { kind: "resume", label: "resume" },
  { kind: "interrupt", label: "interrupt" },
  { kind: "inject", label: "inject", needsMsg: true },
];

function DrillSteer({ runId }: { runId: string }) {
  const [receipt, setReceipt] = useState<string | null>(null);
  const steer = async (kind: string, needsMsg?: boolean) => {
    let message: string | undefined;
    if (needsMsg) {
      const v = window.prompt(`${kind} — message:`);
      if (v === null) return;
      message = v;
    }
    try {
      const r = await api.steer(runId, kind, message);
      setReceipt(
        `published ${r.kind} (${r.command_id.slice(0, 8)}) — awaiting fact`,
      );
    } catch (e) {
      setReceipt(`rejected: ${e}`);
    }
  };
  return (
    <div className="fo-steer">
      <span className="mono-dim">steer:</span>
      {DRILL_STEER.map((b) => (
        <button
          type="button"
          key={b.kind}
          className="steer"
          onClick={() => void steer(b.kind, b.needsMsg)}
        >
          {b.label}
        </button>
      ))}
      {receipt && <span className="receipt fo-inline-receipt">{receipt}</span>}
    </div>
  );
}

// ── Drill-in panel ──────────────────────────────────────────────────────────
function FleetDrill({
  target,
  quality,
}: {
  target: KillTargetRow;
  quality: QualityResp | null;
}) {
  const [tab, setTab] = useState<DrillTab>("trace");
  const hasRun = !!target.run_id;
  const auditTarget = target.run_id || target.agent || "";
  return (
    <div className="cf-detail">
      <div className="cf-detail-head">
        <div className="pane-title">
          {target.agent ?? target.key}
          <span className="mono-dim"> · {target.describe}</span>
        </div>
      </div>
      {hasRun && <DrillSteer runId={target.run_id} />}
      <div className="fo-tabbar">
        {(["trace", "cost", "audit", "quality"] as const).map((t) => (
          <button
            type="button"
            key={t}
            className={`fo-tab${tab === t ? " active" : ""}`}
            onClick={() => setTab(t)}
          >
            {t}
          </button>
        ))}
      </div>
      <div className="fo-tabbody">
        {tab === "trace" &&
          (hasRun ? (
            <TraceTab runId={target.run_id} />
          ) : (
            <div className="empty">
              no Heddle run log for this labjobs-only target
            </div>
          ))}
        {tab === "cost" && <CostTab agent={target.agent} />}
        {tab === "audit" &&
          (auditTarget ? (
            <AuditTab target={auditTarget} />
          ) : (
            <div className="empty">no run or agent to scope the audit feed</div>
          ))}
        {tab === "quality" && (
          <QualityTab agent={target.agent} quality={quality} />
        )}
      </div>
    </div>
  );
}

// ── Main view ───────────────────────────────────────────────────────────────
export function FleetOps() {
  const s = useHeddle();
  const [fleet, setFleet] = useState<AgentFleet | null>(null);
  const [dm, setDm] = useState<DeadmanStatus | null>(null);
  const [quality, setQuality] = useState<QualityResp | null>(null);
  const [selected, setSelected] = useState<string | null>(null);

  const refresh = useCallback(async () => {
    const [f, d, q] = await Promise.allSettled([
      api.agentFleet(),
      api.deadman(),
      api.quality(),
    ]);
    if (f.status === "fulfilled") setFleet(f.value);
    if (d.status === "fulfilled") setDm(d.value);
    if (q.status === "fulfilled") setQuality(q.value);
  }, []);

  useEffect(() => {
    void refresh();
    const iv = window.setInterval(refresh, REFRESH_MS);
    return () => window.clearInterval(iv);
  }, [refresh]);

  // The store re-pulls /api/fleet on every `fleet` event; piggyback on its
  // entity count as a cheap change signal to re-pull the ops roster too.
  const fleetVer = s.fleet.entities.length;
  useEffect(() => {
    if (fleetVer >= 0) void refresh();
  }, [fleetVer, refresh]);

  const targets = fleet?.targets ?? [];
  const selectedTarget = useMemo(
    () => targets.find((t) => t.key === selected) ?? null,
    [targets, selected],
  );
  const trippedSignals = (quality?.signals ?? []).filter((x) => x.tripped);

  return (
    <div className="stage">
      <h1>Fleet Ops</h1>
      <div className="sub">
        deployed-agent operations — {targets.length} live target
        {targets.length === 1 ? "" : "s"}
        {fleet?.counts.deployed ? ` (${fleet.counts.deployed} deployed)` : ""} ·
        trace · cost · audit · quality · kill-switch
      </div>

      <DeadmanBanner dm={dm} />

      {trippedSignals.length > 0 && (
        <div className="banner-confirm">
          ⛔ QUALITY ALERT — {trippedSignals.length} signal
          {trippedSignals.length === 1 ? "" : "s"} tripped:{" "}
          {trippedSignals.map((sig) => (
            <QualityPill key={`${sig.agent}-${sig.model}`} sig={sig} />
          ))}
        </div>
      )}

      <KillSwitchControl targetCount={targets.length} onFired={refresh} />

      {targets.length === 0 ? (
        <div className="empty">
          no live agents{s.connected ? "" : " — connecting…"}
          {fleet?.error ? ` · ${fleet.error}` : ""}
        </div>
      ) : (
        <table className="fleet">
          <thead>
            <tr>
              <th>agent</th>
              <th>run / job</th>
              <th>container</th>
              <th>registry</th>
              <th>deployed</th>
              <th>quality</th>
            </tr>
          </thead>
          <tbody>
            {targets.map((t) => {
              const open = () => setSelected(selected === t.key ? null : t.key);
              const sigs = qualityFor(quality, t.agent);
              const tripped = sigs.some((x) => x.tripped);
              return (
                <tr
                  key={t.key}
                  className={`clickable-row${t.key === selected ? " selected" : ""}`}
                  onClick={open}
                  onKeyDown={(e) => e.key === "Enter" && open()}
                  tabIndex={0}
                >
                  <td>{t.agent ?? "—"}</td>
                  <td className="mono-dim" title={t.key}>
                    {t.run_id
                      ? t.run_id.slice(0, 20)
                      : t.labjobs_job_id
                        ? `job:${t.labjobs_job_id.slice(-8)}`
                        : t.key || "—"}
                  </td>
                  <td className="mono-dim">{t.container ?? "—"}</td>
                  <td className="mono-dim">{t.registry}</td>
                  <td>
                    {t.deployed ? (
                      <span className="status-pill finished">deployed</span>
                    ) : (
                      <span className="mono-dim">—</span>
                    )}
                  </td>
                  <td>
                    {sigs.length === 0 ? (
                      <span className="mono-dim">—</span>
                    ) : (
                      <span
                        className={`status-pill ${tripped ? "errored" : "finished"}`}
                      >
                        {tripped ? "tripped" : "ok"}
                      </span>
                    )}
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      )}

      {selectedTarget && (
        <FleetDrill target={selectedTarget} quality={quality} />
      )}
    </div>
  );
}
