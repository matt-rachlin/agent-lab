import { useEffect, useState } from "react";
import { type AgentSpec, api } from "./api";
import { navigate } from "./router";

// Talk to anything (spec §5 A3). Phase 1 scope: spawn any registered spec as a
// containerized run and jump into its cockpit. The conversation IS a substrate
// run — searchable, forkable, steerable. (Raw-model scratch chat + dual-compare
// land with the AgentSpec generation-param extension, spec §9.8.)

export function ChatSwitchboard() {
  const [agents, setAgents] = useState<AgentSpec[]>([]);
  const [spec, setSpec] = useState<string>("");
  const [input, setInput] = useState<string>("");
  const [stub, setStub] = useState<boolean>(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    api
      .agents()
      .then((a) => {
        setAgents(a);
        const def = a.find((x) => x.is_default) ?? a[0];
        if (def) setSpec(def.name);
      })
      .catch((e) => setError(String(e)));
  }, []);

  const spawn = async () => {
    if (!spec || !input.trim()) return;
    try {
      const r = await api.spawn(spec, input, stub);
      navigate(`run/${r.run_id}`);
    } catch (e) {
      setError(String(e));
    }
  };

  const picked = agents.find((a) => a.name === spec);

  return (
    <div className="stage">
      <h1>Chat</h1>
      <div className="sub">
        Spawn any registered agent as a containerized run and drive it in the
        cockpit.
      </div>
      {error && <div className="receipt">rejected: {error}</div>}
      <div className="chat-form">
        <label>
          agent
          <select value={spec} onChange={(e) => setSpec(e.target.value)}>
            {agents.map((a) => (
              <option key={`${a.name}@${a.version}`} value={a.name}>
                {a.name} ({a.model_id})
              </option>
            ))}
          </select>
        </label>
        {picked && (
          <div className="spec-detail mono-dim">
            model {picked.model_id} · tools [{picked.tools.join(", ") || "none"}
            ]
            {picked.confirm_tools.length > 0
              ? ` · confirm [${picked.confirm_tools.join(", ")}]`
              : ""}
          </div>
        )}
        <textarea
          placeholder="first message / goal…"
          value={input}
          onChange={(e) => setInput(e.target.value)}
          rows={4}
        />
        <div className="chat-actions">
          <label className="stub-toggle">
            <input
              type="checkbox"
              checked={stub}
              onChange={(e) => setStub(e.target.checked)}
            />{" "}
            stub (offline, no model spend)
          </label>
          <button
            type="button"
            className="steer confirm"
            onClick={spawn}
            disabled={!spec || !input.trim()}
          >
            spawn &amp; open
          </button>
        </div>
      </div>
    </div>
  );
}
