import { useEffect, useState } from "react";
import { type AttentionItem, api } from "./api";
import { navigate } from "./router";

// Attention Inbox (spec §5 G2) — the single triage queue of everything that
// genuinely needs the human: approvals blocking a containerized agent, substrate
// runs awaiting confirmation, orphaned podman containers, a tripped kill-switch,
// and surfaced errors. Polled every 5s (cleared on unmount); the server returns
// the list already sorted by urgency (critical → low), so render order is the
// wire order. Every pull is defensive — a failure degrades to the last snapshot
// rather than throwing into render. When the list is empty the box is calm and
// intentional, not broken.

const POLL_MS = 5000;

// Human-readable lane label per kind (the wire `kind` is a machine token).
const KIND_LABEL: Record<AttentionItem["kind"], string> = {
  approval: "approval",
  "awaiting-confirmation": "awaiting confirmation",
  "orphan-container": "orphan container",
  "kill-switch": "kill switch",
  error: "error",
};

export function AttentionInbox() {
  const [items, setItems] = useState<AttentionItem[] | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let alive = true;
    const pull = async () => {
      try {
        const next = await api.attention();
        if (!alive) return;
        setItems(next);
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

  const list = items ?? [];
  const critical = list.filter((i) => i.urgency === "critical").length;

  return (
    <div className="stage">
      <h1>Attention</h1>
      <div className="sub">
        {list.length === 0
          ? "The triage queue for everything that needs a human decision."
          : `${list.length} item${list.length === 1 ? "" : "s"} need your attention${
              critical > 0 ? ` — ${critical} critical` : ""
            }.`}
        {error ? " — degraded, showing last snapshot." : ""}
      </div>

      {list.length === 0 ? (
        <div className="att-calm">
          <div className="att-calm-mark">✓</div>
          <div className="att-calm-title">
            {items ? "Nothing needs your attention right now." : "Connecting…"}
          </div>
          {items && (
            <div className="att-calm-note mono-dim">
              No blocked agents, no orphaned containers, no tripped gates.
              Re-checked every 5s.
            </div>
          )}
        </div>
      ) : (
        <div className="att-list">
          {list.map((item, idx) => (
            <div
              className={`att-card ${item.urgency}`}
              key={`${item.kind}-${item.link ?? "nolink"}-${idx}`}
            >
              <span className={`att-urgency ${item.urgency}`}>
                {item.urgency}
              </span>
              <span className="att-kind">{KIND_LABEL[item.kind]}</span>
              <span className="att-summary">{item.summary}</span>
              {item.link ? (
                <button
                  type="button"
                  className="steer confirm att-go"
                  onClick={() => item.link && navigate(item.link)}
                >
                  go →
                </button>
              ) : (
                <span className="att-nolink mono-dim">no target</span>
              )}
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
