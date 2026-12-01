import { useCallback, useEffect, useMemo, useState } from "react";
import { type ContainerDetail, api } from "./api";
import { store } from "./store";
import type { FleetRow } from "./types";
import { useHeddle } from "./useStore";

// Podman container fleet (spec §5 D1). The list is a projection of the fleet
// snapshot the indexer already holds; drilling in fetches the safe podman-inspect
// subset (env NAMES only — values are never wired, secrets hygiene) plus a tail
// of logs. An orphan-container flag (a container with no live pueue task — the
// classic pueue-kill orphan) surfaces a Stop affordance behind a confirm.

// The indexer guarantees this shape for every kind==="container" row; the cast is
// sound because FleetRow.detail is a plain projection built server-side per kind.
interface ContainerRowDetail {
  image?: string;
  state?: string;
  status?: string;
  networks?: string[];
}

function rowDetail(row: FleetRow): ContainerRowDetail {
  return row.detail as ContainerRowDetail;
}

function shortImage(image: string): string {
  const repo = image.split("@")[0];
  return repo.split("/").slice(-1)[0] || repo;
}

function fmtBytes(n: number): string {
  if (!n) return "unlimited";
  const units = ["B", "KB", "MB", "GB", "TB"];
  let v = n;
  let i = 0;
  while (v >= 1024 && i < units.length - 1) {
    v /= 1024;
    i += 1;
  }
  return `${v < 10 && i > 0 ? v.toFixed(1) : Math.round(v)} ${units[i]}`;
}

export function ContainerFleet() {
  const s = useHeddle();
  const [selected, setSelected] = useState<string | null>(null);
  const [detail, setDetail] = useState<ContainerDetail | null>(null);
  const [logs, setLogs] = useState<string[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [stopReceipt, setStopReceipt] = useState<string | null>(null);
  const [stopping, setStopping] = useState(false);

  const rows = useMemo(
    () => s.fleet.entities.filter((e) => e.kind === "container"),
    [s.fleet.entities],
  );

  const selectedRow = useMemo(
    () => rows.find((r) => r.entity.slice(10) === selected),
    [rows, selected],
  );
  const isOrphan = !!selectedRow?.attention.includes("orphan-container");

  const loadDetail = useCallback(async (name: string) => {
    try {
      setDetail(await api.containerDetail(name));
      setError(null);
    } catch (e) {
      setDetail(null);
      setError(String(e));
    }
  }, []);

  const loadLogs = useCallback(async (name: string) => {
    try {
      setLogs((await api.containerLogs(name)).lines);
    } catch {
      setLogs([]);
    }
  }, []);

  useEffect(() => {
    if (!selected) {
      setDetail(null);
      setLogs([]);
      return;
    }
    setStopReceipt(null);
    void loadDetail(selected);
    void loadLogs(selected);
  }, [selected, loadDetail, loadLogs]);

  const stop = async () => {
    if (!selected) return;
    if (
      !window.confirm(
        `Stop container ${selected}? This runs \`podman stop\` — the orphan will be terminated.`,
      )
    )
      return;
    setStopping(true);
    try {
      const r = await api.stopContainer(selected);
      setStopReceipt(
        r.ok
          ? `stopped — confirmed_stopped=${r.confirmed_stopped}`
          : `stop failed (confirmed_stopped=${r.confirmed_stopped}): ${r.detail ?? "unknown"}`,
      );
      void loadDetail(selected);
      void store.refetchFleet();
    } catch (e) {
      setStopReceipt(`stop rejected: ${e}`);
    } finally {
      setStopping(false);
    }
  };

  return (
    <div className="stage">
      <h1>Containers</h1>
      <div className="sub">
        Podman fleet — {rows.length} containers,{" "}
        {rows.filter((r) => r.attention.length > 0).length} orphaned.
      </div>

      {rows.length === 0 ? (
        <div className="empty">
          no containers{s.connected ? "" : " — connecting…"}
        </div>
      ) : (
        <table className="fleet">
          <thead>
            <tr>
              <th>name</th>
              <th>image</th>
              <th>state</th>
              <th>networks</th>
              <th>attention</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((row) => {
              const name = row.entity.slice(10);
              const d = rowDetail(row);
              const state = d.state || row.status || "—";
              const open = () => setSelected(name);
              return (
                <tr
                  key={row.entity}
                  className={`clickable-row${name === selected ? " selected" : ""}`}
                  onClick={open}
                  onKeyDown={(e) => e.key === "Enter" && open()}
                  tabIndex={0}
                >
                  <td>{name}</td>
                  <td className="mono-dim" title={d.image ?? ""}>
                    {d.image ? shortImage(d.image) : "—"}
                  </td>
                  <td>
                    <span className={`status-pill ${state.toLowerCase()}`}>
                      {state}
                    </span>
                  </td>
                  <td className="mono-dim">{(d.networks ?? []).join(", ")}</td>
                  <td>
                    {row.attention.map((a) => (
                      <span key={a} className={`att ${a}`} title={a}>
                        ⚠ {a}
                      </span>
                    ))}
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      )}

      {selected && (
        <div className="cf-detail">
          <div className="cf-detail-head">
            <div className="pane-title">{selected}</div>
            <button
              type="button"
              className="link"
              onClick={() => setSelected(null)}
            >
              close
            </button>
          </div>

          {isOrphan && (
            <div className="banner-orphan">
              ⚠ ORPHAN CONTAINER — no live pueue task, likely a pueue-kill
              orphan.
              <button
                type="button"
                className="cf-stop"
                onClick={stop}
                disabled={stopping}
              >
                {stopping ? "stopping…" : "Stop"}
              </button>
            </div>
          )}
          {stopReceipt && <div className="receipt">{stopReceipt}</div>}

          {error && <div className="empty">{error}</div>}
          {!error && !detail && <div className="empty">loading…</div>}

          {detail && (
            <>
              <div className="cf-meta">
                <div className="cf-row">
                  <span className="cf-key">image</span>
                  <span className="mono-path">
                    {detail.image.split("@")[0]}
                  </span>
                </div>
                {detail.image.includes("@") && (
                  <div className="cf-row">
                    <span className="cf-key">digest</span>
                    <span className="mono-path">
                      {detail.image.split("@")[1]}
                    </span>
                  </div>
                )}
                <div className="cf-row">
                  <span className="cf-key">state</span>
                  <span className={`status-pill ${detail.state.toLowerCase()}`}>
                    {detail.state}
                  </span>
                </div>
                <div className="cf-row">
                  <span className="cf-key">runtime</span>
                  <span className="mono-path">{detail.runtime || "—"}</span>
                </div>
                <div className="cf-row">
                  <span className="cf-key">started</span>
                  <span className="mono-dim">{detail.started_at ?? "—"}</span>
                </div>
                <div className="cf-row">
                  <span className="cf-key">memory</span>
                  <span className="mono-dim">
                    {fmtBytes(detail.memory_limit)}
                  </span>
                </div>
                <div className="cf-row">
                  <span className="cf-key">networks</span>
                  <span className="mono-path">
                    {detail.networks.join(", ") || "—"}
                  </span>
                </div>
              </div>

              <div className="pane-title cf-section">
                mounts ({detail.mounts.length})
              </div>
              {detail.mounts.length === 0 ? (
                <div className="mono-dim cf-none">no mounts</div>
              ) : (
                <table className="fleet">
                  <thead>
                    <tr>
                      <th>source</th>
                      <th>target</th>
                      <th>mode</th>
                    </tr>
                  </thead>
                  <tbody>
                    {detail.mounts.map((m) => (
                      <tr key={`${m.source}:${m.target}`}>
                        <td className="mono-path">{m.source}</td>
                        <td className="mono-path">{m.target}</td>
                        <td className={m.rw ? "warn-text" : "mono-dim"}>
                          {m.rw ? "rw" : "ro"}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              )}

              <div className="pane-title cf-section">
                environment ({detail.env_names.length})
              </div>
              <div className="cf-env">
                {detail.env_names.map((n) => (
                  <span key={n} className="cf-env-name">
                    {n}
                  </span>
                ))}
              </div>
              <div className="cf-note">
                names only — values are never read or shown (secrets hygiene).
              </div>

              <div className="cf-detail-head cf-section">
                <div className="pane-title">logs · tail 200</div>
                <button
                  type="button"
                  className="link"
                  onClick={() => selected && void loadLogs(selected)}
                >
                  refresh
                </button>
              </div>
              <pre className="cf-logs">
                {logs.length ? logs.join("\n") : "no log lines"}
              </pre>
            </>
          )}
        </div>
      )}
    </div>
  );
}
