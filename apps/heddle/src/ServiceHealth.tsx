import { useEffect, useState } from "react";
import { type NetworkTopology, type ServiceStatus, api } from "./api";

// Service Health + Network (spec §5 D8 + D3). Two read-only snapshots polled
// every 5s: the lab's core services (postgres, valkey, litellm:14000, mlflow,
// ollama, llama-swap, searxng) and the podman topology behind the ADR-052
// egress boundary. Every pull is defensive — a failure degrades to the last
// snapshot rather than throwing into render; the interval is cleared on unmount.

const POLL_MS = 5000;

export function ServiceHealth() {
  const [services, setServices] = useState<ServiceStatus[] | null>(null);
  const [network, setNetwork] = useState<NetworkTopology | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let alive = true;
    const pull = async () => {
      try {
        const [svc, net] = await Promise.all([api.services(), api.network()]);
        if (!alive) return;
        setServices(svc);
        setNetwork(net);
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

  const svc = services ?? [];
  const up = svc.filter((s) => s.state === "up").length;
  const total = svc.length;

  return (
    <div className="stage">
      <h1>Service Health &amp; Network</h1>
      <div className="sub">
        Core-service health and the podman egress topology (ADR-052).
        {error ? " — degraded, showing last snapshot." : ""}
      </div>

      {/* ── Services ─ colored dot + name + detail, N/M-up summary header ─── */}
      <div className="lane-title">
        services · {total > 0 ? `${up}/${total} up` : "…"}
      </div>
      {svc.length > 0 ? (
        <div className="svc-grid">
          {svc.map((s) => (
            <div className="svc-row" key={s.name}>
              <span className={`svc-dot ${s.state}`} title={s.state} />
              <span className="svc-name">{s.name}</span>
              <span className="svc-kind mono-dim">{s.kind}</span>
              <span className="svc-detail mono-dim">{s.detail || s.state}</span>
            </div>
          ))}
        </div>
      ) : (
        <div className="empty">
          no services{services ? "" : " — connecting…"}
        </div>
      )}

      {/* ── Network topology (ADR-052 security boundary) ─────────────────── */}
      <div className="lane-title">network topology</div>
      <div className="sub net-explain">
        Agents run on an <b>internal-deny</b> podman network (no route out); the
        only egress is the <b>Squid allowlist proxy</b>. Host services are
        reached through <b>socat forwarders</b>, never direct routes. This is
        the ADR-052 security boundary.
      </div>

      <div className="net-block">
        <div className="net-sub mono-dim">podman networks</div>
        {network && network.networks.length > 0 ? (
          <div className="net-list">
            {network.networks.map((n) => (
              <div
                className={`net-item${n.internal ? " internal" : ""}`}
                key={n.name}
              >
                <span className="net-name">{n.name}</span>
                <span className="net-driver mono-dim">{n.driver}</span>
                {n.internal ? (
                  <span className="net-badge deny">internal · deny</span>
                ) : (
                  <span className="net-badge open">routable</span>
                )}
              </div>
            ))}
          </div>
        ) : (
          <div className="empty">
            no networks{network ? "" : " — connecting…"}
          </div>
        )}
      </div>

      <div className="net-block">
        <div className="net-sub mono-dim">socat forwarders</div>
        {network && network.forwarders.length > 0 ? (
          <div className="net-list">
            {network.forwarders.map((f) => (
              <div className="fwd-row" key={f.name}>
                <span
                  className={`dot ${f.running === false ? "unreachable" : f.running ? "live" : "off"}`}
                  title={
                    f.running === false
                      ? "not running"
                      : f.running
                        ? "running"
                        : "state unknown"
                  }
                />
                <span className="fwd-name">{f.name}</span>
                <span className="fwd-arrow mono-dim">→</span>
                <span className="fwd-target mono-dim">{f.target}</span>
                {f.running === false ? (
                  <span className="fwd-target err-text"> · down</span>
                ) : null}
              </div>
            ))}
          </div>
        ) : (
          <div className="empty">no forwarders</div>
        )}
      </div>

      <div className="net-block">
        <div className="net-sub mono-dim">egress proxy</div>
        <div className="egress-note">{network?.egress_proxy ?? "—"}</div>
      </div>
    </div>
  );
}
