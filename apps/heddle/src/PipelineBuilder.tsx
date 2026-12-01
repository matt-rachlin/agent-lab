import { useEffect, useState } from "react";
import { type Pipeline, api } from "./api";

// Pipeline Builder (spec §5 C2). A READ-ONLY catalog of the ADR-065 headless,
// containerized pipelines — the eval-certified compositions of the lab's
// deployable agents that form the integration layer's batch face. Each pipeline
// takes JSON on stdin, runs a multi-tier agent workflow, and emits JSON on
// stdout, fully observable in the fleet while it runs.
//
// This phase is catalog-only. The visual DAG editor and the eval-before-promote
// gate (author a composition, certify it against its eval suite, then promote it
// to a headless container) are future work — nothing here mutates or dispatches.
//
// The pull is defensive: a failure degrades to the last snapshot (or an empty
// catalog) rather than throwing into render; the interval is cleared on unmount.

const POLL_MS = 15000;

function StageChain({ stages }: { stages: string[] }) {
  return (
    <div className="pl-chain">
      {stages.map((stage, i) => (
        <span className="pl-chain-step" key={stage}>
          <span className="pl-stage">{stage}</span>
          {i < stages.length - 1 ? (
            <span className="pl-arrow mono-dim">→</span>
          ) : null}
        </span>
      ))}
    </div>
  );
}

function PipelineCard({ pipeline }: { pipeline: Pipeline }) {
  const stages = pipeline.stages ?? [];
  return (
    <div className="pl-card">
      <div className="pl-card-head">
        <span className="pl-name">{pipeline.name}</span>
        <span className="pl-badge">headless · ADR-065</span>
      </div>
      {pipeline.description ? (
        <div className="pl-desc">{pipeline.description}</div>
      ) : null}
      {stages.length > 0 ? (
        <StageChain stages={stages} />
      ) : (
        <div className="pl-nostages mono-dim">
          stages not introspectable yet — runs as a sealed headless container
        </div>
      )}
    </div>
  );
}

export function PipelineBuilder() {
  const [pipelines, setPipelines] = useState<Pipeline[] | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let alive = true;
    const pull = async () => {
      try {
        const rows = await api.pipelines();
        if (!alive) return;
        setPipelines(Array.isArray(rows) ? rows : []);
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

  const rows = pipelines ?? [];

  return (
    <div className="stage">
      <h1>Pipelines</h1>
      <div className="sub">
        The eval-certified <b>headless pipeline containers</b> (ADR-065) — each
        packages a composition of the lab's deployable agents into the
        integration layer's batch face.
        {error ? " — degraded, showing last snapshot." : ""}
      </div>

      {/* How pipelines run — the headless contract in one line. */}
      <div className="pl-explain">
        <span className="pl-flow">
          <span className="pl-flow-node">JSON on stdin</span>
          <span className="pl-arrow mono-dim">→</span>
          <span className="pl-flow-node">multi-tier agent workflow</span>
          <span className="pl-arrow mono-dim">→</span>
          <span className="pl-flow-node">JSON on stdout</span>
        </span>
        <span className="pl-explain-note mono-dim">
          fully observable in the fleet while running
        </span>
      </div>

      {rows.length > 0 ? (
        <div className="pl-grid">
          {rows.map((p) => (
            <PipelineCard key={p.name} pipeline={p} />
          ))}
        </div>
      ) : (
        <div className="empty">
          no pipelines{pipelines ? "" : " — connecting…"}
        </div>
      )}
    </div>
  );
}
