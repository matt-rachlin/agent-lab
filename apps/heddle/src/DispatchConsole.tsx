import { useEffect, useState } from "react";
import { type DispatchPreview, api } from "./api";

// Dispatch dry-run / gate-preview surface (spec §5 D6). This is a READ-ONLY
// preview: it shows the ADR-039 containerization verdict and the exact podman
// argv the substrate WOULD run, without queueing anything. Real dispatch is a
// later control-role action (POST /api/dispatch) — deliberately not wired here.

const NONE = "";

function Adr039Pill({ p }: { p: DispatchPreview }) {
  const verdict = p.adr039 ?? "unknown";
  return <span className={`gate-pill ${verdict}`}>ADR-039 {verdict}</span>;
}

export function DispatchConsole() {
  const [script, setScript] = useState("scripts/exp0NN_foo.py");
  const [spec, setSpec] = useState<string>(NONE);
  const [specs, setSpecs] = useState<string[]>([]);
  const [preview, setPreview] = useState<DispatchPreview | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    let alive = true;
    (async () => {
      try {
        const list = await api.containerSpecs();
        if (alive) setSpecs(list);
      } catch {
        if (alive) setSpecs([]);
      }
    })();
    return () => {
      alive = false;
    };
  }, []);

  const run = async () => {
    if (!script.trim()) return;
    setBusy(true);
    try {
      const r = await api.dispatchDryRun(script.trim(), spec || undefined);
      setPreview(r);
      setError(null);
    } catch (e) {
      setPreview(null);
      setError(String(e));
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="stage">
      <h1>Dispatch Console</h1>
      <div className="sub">
        Previews the ADR-039 containerization gate and the exact podman argv the
        substrate would run — WITHOUT queueing anything. Read-only: real
        dispatch is a later control-role action.
      </div>

      <div className="chat-form">
        <label>
          script path
          <input
            className="dispatch-input"
            type="text"
            value={script}
            placeholder="scripts/exp0NN_foo.py"
            onChange={(e) => setScript(e.target.value)}
            onKeyDown={(e) => e.key === "Enter" && run()}
          />
        </label>
        <label>
          container spec
          <select value={spec} onChange={(e) => setSpec(e.target.value)}>
            <option value={NONE}>(none)</option>
            {specs.map((s) => (
              <option key={s} value={s}>
                {s}
              </option>
            ))}
          </select>
        </label>
        <div className="chat-actions">
          <button
            type="button"
            className="steer confirm"
            disabled={busy || !script.trim()}
            onClick={run}
          >
            {busy ? "previewing…" : "dry-run / preview gates"}
          </button>
        </div>
      </div>

      {error && <div className="empty">{error}</div>}

      {preview && (
        <div className="dispatch-result">
          <div className="dispatch-row">
            <span className="mono-dim">script</span>
            <span className="mono-path">{preview.script}</span>
          </div>

          <div className="dispatch-row">
            <span className="mono-dim">exists</span>
            <span className={preview.exists ? "ok-text" : "err-text"}>
              {preview.exists ? "yes" : "no — not found"}
            </span>
          </div>

          {!preview.exists ? (
            <div className="empty">
              {preview.detail ?? "script not found"} — nothing to gate.
            </div>
          ) : (
            <>
              <div className="dispatch-row">
                <span className="mono-dim">agent surface</span>
                <span
                  className={
                    preview.is_agent_surface ? "warn-text" : "mono-dim"
                  }
                >
                  {preview.is_agent_surface
                    ? `yes${preview.surface_reason ? ` — ${preview.surface_reason}` : ""}`
                    : "no — not a tool surface"}
                </span>
              </div>

              <div className="dispatch-row">
                <span className="mono-dim">ADR-039 gate</span>
                <Adr039Pill p={preview} />
              </div>

              {preview.adr039 === "fail" && preview.adr039_detail && (
                <pre className="dispatch-detail err">
                  {preview.adr039_detail}
                </pre>
              )}
              {preview.adr039 === "unknown" && preview.adr039_detail && (
                <pre className="dispatch-detail warn">
                  {preview.adr039_detail}
                </pre>
              )}

              {preview.spec_error && (
                <div className="dispatch-row">
                  <span className="mono-dim">spec</span>
                  <span className="err-text">{preview.spec_error}</span>
                </div>
              )}
              {preview.argv_error && (
                <div className="dispatch-row">
                  <span className="mono-dim">argv</span>
                  <span className="err-text">
                    argv build failed — {preview.argv_error}
                  </span>
                </div>
              )}

              {preview.argv && (
                <div className="dispatch-argv">
                  <div className="pane-title">podman argv (preview)</div>
                  <pre className="argv-pre">{preview.argv.join(" \\\n  ")}</pre>
                </div>
              )}
            </>
          )}
        </div>
      )}
    </div>
  );
}
