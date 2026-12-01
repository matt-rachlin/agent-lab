import { useEffect, useMemo, useState } from "react";
import { type AgentSpec, type Body, api } from "./api";
import { navigate } from "./router";

// Body/agent catalog + spec inspector (spec §5 C1). READ-ONLY this phase: it
// surfaces the ADR-014 body registry (verification posture) and the file-backed
// Loom spawnable specs, but does not author, edit, or promote anything. Spec
// authoring and promotion are later control actions; the only affordance here is
// "test-drive", which navigates to Chat where the actual spawn is performed.

type Posture = Body["posture"];

const POSTURES: Posture[] = ["required", "optional", "none"];

const POSTURE_NOTE: Record<Posture, string> = {
  required:
    "This body emits factual claims — a verifier stage must check its output before it can gain trust.",
  optional:
    "Verification at this layer is caller-elected — a wrapping body decides whether to verify.",
  none: "Probe/artifact producer — it emits no factual claims, so verification does not apply.",
};

function BodyDetail({ body }: { body: Body }) {
  return (
    <div className="body-detail">
      <div className="body-detail-head">
        <b>{body.name}</b>
        <span className={`posture-pill ${body.posture}`}>{body.posture}</span>
      </div>
      <p className="body-detail-note">
        {body.rationale ?? POSTURE_NOTE[body.posture]}
      </p>
      <div className="body-detail-meta">
        <span className="mono-dim">trust ceiling</span>{" "}
        {body.max_trust ?? "— (uncapped)"}
        {body.requires_verifier_stage ? (
          <span className="verifier-flag">requires verifier stage</span>
        ) : null}
      </div>
    </div>
  );
}

function SpecCard({ spec }: { spec: AgentSpec }) {
  const confirm = new Set(spec.confirm_tools);
  return (
    <div className="spec-card">
      <div className="spec-card-head">
        <b>
          {spec.name}
          <span className="mono-dim">@{spec.version}</span>
        </b>
        {spec.is_default ? <span className="spec-default">default</span> : null}
      </div>
      <div className="spec-meta">
        <span className="mono-dim">model</span> {spec.model_id}
        {spec.max_turns != null ? (
          <>
            {" · "}
            <span className="mono-dim">max turns</span> {spec.max_turns}
          </>
        ) : null}
      </div>
      <div className="spec-tools">
        {spec.tools.length === 0 ? (
          <span className="mono-dim">no tools</span>
        ) : (
          spec.tools.map((t) => (
            <span
              key={t}
              className={confirm.has(t) ? "tool-chip confirm" : "tool-chip"}
              title={confirm.has(t) ? "confirm-gated" : undefined}
            >
              {t}
              {confirm.has(t) ? " ⚠" : ""}
            </span>
          ))
        )}
      </div>
      <button
        type="button"
        className="spec-testdrive"
        onClick={() => navigate("chat")}
      >
        test-drive &rarr;
      </button>
    </div>
  );
}

export function AgentStudio() {
  const [bodies, setBodies] = useState<Body[]>([]);
  const [specs, setSpecs] = useState<AgentSpec[]>([]);
  const [posture, setPosture] = useState<Posture | "all">("all");
  const [selected, setSelected] = useState<string | null>(null);

  useEffect(() => {
    let live = true;
    void (async () => {
      try {
        const [b, s] = await Promise.all([api.bodies(), api.agents()]);
        if (!live) return;
        setBodies(b);
        setSpecs(s);
      } catch {
        // Degrade to empty — never throw into render (contract §"defensive fetch").
        if (live) {
          setBodies([]);
          setSpecs([]);
        }
      }
    })();
    return () => {
      live = false;
    };
  }, []);

  const counts = useMemo(() => {
    const c: Record<string, number> = {};
    for (const b of bodies) c[b.posture] = (c[b.posture] ?? 0) + 1;
    return c;
  }, [bodies]);

  const rows = useMemo(
    () =>
      posture === "all" ? bodies : bodies.filter((b) => b.posture === posture),
    [bodies, posture],
  );

  const selectedBody = useMemo(
    () => bodies.find((b) => b.name === selected) ?? null,
    [bodies, selected],
  );

  return (
    <div className="stage">
      <h1>Agent Studio</h1>
      <div className="sub">
        The body registry and spawnable specs &mdash; read-only. {bodies.length}{" "}
        bodies, {specs.length} specs. Authoring and promotion land later; use
        test-drive to spawn a spec in Chat.
      </div>

      <div className="lane-title">bodies &mdash; verification posture</div>
      <div className="filters">
        <button
          type="button"
          className={posture === "all" ? "active" : ""}
          onClick={() => setPosture("all")}
        >
          all
        </button>
        {POSTURES.map((p) => (
          <button
            type="button"
            key={p}
            className={posture === p ? "active" : ""}
            onClick={() => setPosture(p)}
          >
            {p} &middot; {counts[p] ?? 0}
          </button>
        ))}
      </div>

      {rows.length === 0 ? (
        <div className="empty">no bodies</div>
      ) : (
        <table className="fleet">
          <thead>
            <tr>
              <th>name</th>
              <th>posture</th>
              <th>trust ceiling</th>
              <th>verifier stage</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((b) => {
              const sel = b.name === selected;
              const select = () => setSelected(sel ? null : b.name);
              return (
                <tr
                  key={b.name}
                  className={sel ? "clickable-row selected" : "clickable-row"}
                  onClick={select}
                  onKeyDown={(e) => e.key === "Enter" && select()}
                  tabIndex={0}
                >
                  <td>{b.name}</td>
                  <td>
                    <span className={`posture-pill ${b.posture}`}>
                      {b.posture}
                    </span>
                  </td>
                  <td className="mono-dim">{b.max_trust ?? "—"}</td>
                  <td>
                    {b.requires_verifier_stage ? (
                      <span className="verifier-flag">required</span>
                    ) : (
                      <span className="mono-dim">&mdash;</span>
                    )}
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      )}

      {selectedBody ? <BodyDetail body={selectedBody} /> : null}

      <div className="lane-title">spawnable specs &mdash; file-backed loom</div>
      {specs.length === 0 ? (
        <div className="empty">no specs</div>
      ) : (
        <div className="spec-cards">
          {specs.map((s) => (
            <SpecCard key={`${s.name}@${s.version}`} spec={s} />
          ))}
        </div>
      )}
    </div>
  );
}
