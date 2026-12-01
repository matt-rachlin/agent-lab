import { useEffect, useMemo, useState } from "react";
import { type GpuStatus, api } from "./api";

// GPU & Models console (spec §5 D5): the live GPU meter + model inventory.
// READ-ONLY in this phase — unload/load, lease-reclaim, and kill-switch are
// later control-role actions. In particular, a *foreground* model load is
// deliberately NOT offered from here: a foreground load OOM-killed the whole
// box (PG + MLflow + the session), so loads go through detached, memory-capped
// systemd-run, not this UI.
//
// Polls /api/gpu every 3s; a failed pull degrades to the last snapshot rather
// than throwing into render.

const POLL_MS = 3000;

// VRAM used/total ratio → bar tint: amber past 70%, red past 90%.
function vramClass(pct: number): string {
  if (pct > 90) return "hot";
  if (pct > 70) return "amber";
  return "";
}

function gb(mb: number): string {
  return (mb / 1024).toFixed(1);
}

function ttl(sec: number): string {
  if (sec < 0) return "—";
  if (sec < 60) return `${Math.floor(sec)}s`;
  if (sec < 3600) return `${Math.floor(sec / 60)}m`;
  return `${Math.floor(sec / 3600)}h`;
}

function StatTile({ label, value }: { label: string; value: string }) {
  return (
    <div className="stat-tile">
      <div className="stat-value">{value}</div>
      <div className="stat-label">{label}</div>
    </div>
  );
}

function Catalog({
  title,
  items,
  query,
}: {
  title: string;
  items: string[];
  query: string;
}) {
  const q = query.trim().toLowerCase();
  const shown = q ? items.filter((m) => m.toLowerCase().includes(q)) : items;
  return (
    <div className="catalog-col">
      <div className="pane-title">
        {title} · {shown.length}
        {q && shown.length !== items.length ? (
          <span className="mono-dim"> / {items.length}</span>
        ) : null}
      </div>
      {shown.length > 0 ? (
        <ul className="model-list">
          {shown.map((m) => (
            <li key={m} className="model-item" title={m}>
              {m}
            </li>
          ))}
        </ul>
      ) : (
        <div className="empty">{items.length === 0 ? "none" : "no match"}</div>
      )}
    </div>
  );
}

export function GpuModels() {
  const [gpu, setGpu] = useState<GpuStatus | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [query, setQuery] = useState("");

  useEffect(() => {
    let alive = true;
    const pull = async () => {
      try {
        const g = await api.gpu();
        if (!alive) return;
        setGpu(g);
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

  // The server returns `smi: {}` (not null) when nvidia-smi is unavailable, and
  // individual fields can be null (parse miss). An empty/partial dict is truthy,
  // so treat "no mem_total_mb" as no-smi — otherwise `smi.util_pct.toFixed()`
  // throws on undefined and crashes the whole view (defeating degrade-to-dash).
  const smiRaw = gpu?.gpu.smi ?? null;
  const smi = smiRaw && smiRaw.mem_total_mb != null ? smiRaw : null;
  const summary = gpu?.gpu.summary ?? null;
  const models = gpu?.models ?? null;

  // Resident set: union of the two sources (they should agree, but dedupe).
  const loaded = useMemo(() => {
    const set = new Set<string>();
    const add = (m: string | { name?: string }) => {
      const name = typeof m === "string" ? m : m?.name;
      if (name) set.add(name);
    };
    for (const m of summary?.ollama_loaded ?? []) add(m);
    for (const m of models?.ollama_loaded ?? []) add(m);
    return [...set];
  }, [summary?.ollama_loaded, models?.ollama_loaded]);

  const vramPct = smi?.mem_total_mb
    ? ((smi.mem_used_mb ?? 0) / smi.mem_total_mb) * 100
    : 0;

  return (
    <div className="stage">
      <h1>GPU & Models</h1>
      <div className="sub">
        Live VRAM meter, resident models, and the model catalog — one RTX 3080
        Ti (12 GB). Read-only.
        {error ? " — degraded, showing last snapshot." : ""}
      </div>

      {!gpu ? (
        <div className="empty">connecting…</div>
      ) : (
        <>
          {/* ── GPU meter ──────────────────────────────────────────────────── */}
          <div className="lane-title">gpu</div>
          <div className="gpu-meter">
            <div className="gpu-meter-head">
              <span className="mono-dim">VRAM</span>
              <span className="gpu-meter-num">
                {smi
                  ? `${gb(smi.mem_used_mb ?? 0)} / ${gb(smi.mem_total_mb ?? 0)} GB`
                  : "—"}
                <span className="mono-dim"> · {vramPct.toFixed(0)}%</span>
              </span>
            </div>
            <div className="vram-bar" title={`${vramPct.toFixed(0)}% used`}>
              <span
                className={`vram-fill ${vramClass(vramPct)}`}
                style={{ width: `${Math.min(100, vramPct)}%` }}
              />
            </div>
          </div>

          <div className="stat-row">
            <StatTile
              label="util"
              value={smi ? `${(smi.util_pct ?? 0).toFixed(0)}%` : "—"}
            />
            <StatTile
              label="temp"
              value={smi ? `${(smi.temp_c ?? 0).toFixed(0)}°C` : "—"}
            />
            <StatTile
              label="power"
              value={smi ? `${(smi.power_w ?? 0).toFixed(0)} W` : "—"}
            />
            <StatTile
              label="free"
              value={summary ? `${gb(summary.free_mb)} GB` : "—"}
            />
          </div>

          {/* GPU lease state. */}
          <div className="gpu-lease">
            {summary?.lease_held ? (
              <span className="lease-held">
                🔒 lease held by <b>{summary.lease_holder ?? "unknown"}</b>
                <span className="mono-dim">
                  {" "}
                  · TTL {ttl(summary.lease_ttl_sec)}
                </span>
              </span>
            ) : (
              <span className="lease-free mono-dim">GPU lease free</span>
            )}
            {summary?.busy_at_2gb_threshold ? (
              <span className="lease-busy"> · busy (&gt;2 GB resident)</span>
            ) : null}
          </div>

          {/* ── Loaded models ──────────────────────────────────────────────── */}
          <div className="lane-title">loaded · {loaded.length} resident</div>
          {loaded.length > 0 ? (
            <>
              <div className="pill-row">
                {loaded.map((m) => (
                  <span key={m} className="model-pill" title={m}>
                    {m}
                  </span>
                ))}
              </div>
              <div className="mono-dim vram-pressure">
                {vramPct > 90
                  ? "⚠ VRAM critical — new loads will contend or OOM."
                  : vramPct > 70
                    ? "VRAM pressure high — headroom limited."
                    : "VRAM headroom available."}
              </div>
            </>
          ) : (
            <div className="empty">no models resident — VRAM idle</div>
          )}

          {/* ── Model catalog ──────────────────────────────────────────────── */}
          <div className="lane-title">catalog</div>
          <input
            className="dispatch-input catalog-search"
            type="text"
            placeholder="filter models…"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
          />
          <div className="catalog">
            <Catalog
              title="ollama tags"
              items={models?.ollama_tags ?? []}
              query={query}
            />
            <Catalog
              title="llama-swap"
              items={models?.llama_swap ?? []}
              query={query}
            />
            <Catalog
              title="litellm routes"
              items={models?.litellm ?? []}
              query={query}
            />
          </div>
        </>
      )}
    </div>
  );
}
