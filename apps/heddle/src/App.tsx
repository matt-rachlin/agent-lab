import { useEffect } from "react";
import { AgentStudio } from "./AgentStudio";
import { ApprovalInbox } from "./ApprovalInbox";
import { AttentionInbox } from "./AttentionInbox";
import { BehaviorCompare } from "./BehaviorCompare";
import { ChatSwitchboard } from "./ChatSwitchboard";
import { ContainerFleet } from "./ContainerFleet";
import { DiffModels } from "./DiffModels";
import { DispatchConsole } from "./DispatchConsole";
import { FailureBoard } from "./FailureBoard";
import { FleetBoard } from "./FleetBoard";
import { FleetOps } from "./FleetOps";
import { Gallery } from "./Gallery";
import { GenQueue } from "./GenQueue";
import { GpuModels } from "./GpuModels";
import { KnowledgeNav } from "./KnowledgeNav";
import { PipelineBuilder } from "./PipelineBuilder";
import { QueuesBudgets } from "./QueuesBudgets";
import { RunCockpit } from "./RunCockpit";
import { RunDiff } from "./RunDiff";
import { ServiceHealth } from "./ServiceHealth";
import { SweepMatrix } from "./SweepMatrix";
import { ToolCatalog } from "./ToolCatalog";
import { TrajectoryViewer } from "./TrajectoryViewer";
import { TrustAudit } from "./TrustAudit";
import { navigate, useRoute } from "./router";
import { store } from "./store";
import type { Freshness } from "./types";
import { useHeddle } from "./useStore";

// Rail entries → route views. Phase 1 ships Fleet / Chat / Approvals + the
// Run cockpit (reached by drilling a run); later rails are stubs so the
// information architecture is present from day one.
const RAILS: { label: string; view: string }[] = [
  { label: "Fleet", view: "fleet" },
  { label: "Fleet Ops", view: "fleetops" },
  { label: "Chat", view: "chat" },
  { label: "Approvals", view: "approvals" },
  { label: "Experiments", view: "experiments" },
  { label: "Queues", view: "queues" },
  { label: "Dispatch", view: "dispatch" },
  { label: "Containers", view: "containers" },
  { label: "GPU", view: "gpu" },
  { label: "Services", view: "services" },
  { label: "Knowledge", view: "knowledge" },
  { label: "Trust & Audit", view: "trust" },
  { label: "Attention", view: "attention" },
  { label: "Agents", view: "studio" },
  { label: "Tools", view: "tools" },
  { label: "Pipelines", view: "pipelines" },
  { label: "Run Diff", view: "diff" },
  { label: "Failures", view: "failures" },
  { label: "Behavior", view: "behavior" },
  { label: "Gallery", view: "gallery" },
  { label: "Diff Models", view: "diffmodels" },
  { label: "Gen Queue", view: "genqueue" },
];

function statusClass(state: Freshness | undefined): string {
  return state ?? "off";
}

function Ribbon() {
  const s = useHeddle();
  const live = Object.values(s.status).filter((r) => r.state === "live").length;
  const total = Object.keys(s.status).length;
  return (
    <div className="ribbon">
      <button type="button" className="brand" onClick={() => navigate("fleet")}>
        heddle
      </button>
      <span className={`chip ${s.connected ? "" : "warn"}`}>
        <span className={`dot ${s.connected ? "live" : "unreachable"}`} />
        {s.connected ? "connected" : "reconnecting"}
      </span>
      <span className="chip">
        sources{" "}
        <b>
          {live}/{total}
        </b>{" "}
        live
      </span>
      <button
        type="button"
        className={`chip clickable ${s.fleet.attention_total > 0 ? "warn" : ""}`}
        onClick={() => navigate("approvals")}
      >
        attention <b>{s.fleet.attention_total}</b>
      </button>
      <span className="spacer" />
      <span className="chip mono-dim">
        {s.fleet.entities.length} entities
        {s.dropped > 0 ? ` · ${s.dropped} dropped` : ""}
      </span>
    </div>
  );
}

function StatusBar() {
  const s = useHeddle();
  const sources = Object.values(s.status).sort((a, b) =>
    a.source.localeCompare(b.source),
  );
  return (
    <div className="statusbar">
      {sources.length === 0 && <span>waiting for status…</span>}
      {sources.map((r) => (
        <span className="src" key={r.source} title={r.detail || r.state}>
          <span className={`dot ${statusClass(r.state)}`} />
          {r.source}
        </span>
      ))}
    </div>
  );
}

function Stage({ view, arg }: { view: string; arg?: string }) {
  if (view === "run" && arg) return <RunCockpit runId={arg} />;
  if (view === "trajectory" && arg) return <TrajectoryViewer runId={arg} />;
  if (view === "fleetops") return <FleetOps />;
  if (view === "chat") return <ChatSwitchboard />;
  if (view === "approvals") return <ApprovalInbox />;
  if (view === "experiments") return <SweepMatrix />;
  if (view === "queues") return <QueuesBudgets />;
  if (view === "dispatch") return <DispatchConsole />;
  if (view === "containers") return <ContainerFleet />;
  if (view === "gpu") return <GpuModels />;
  if (view === "services") return <ServiceHealth />;
  if (view === "knowledge") return <KnowledgeNav />;
  if (view === "trust") return <TrustAudit />;
  if (view === "attention") return <AttentionInbox />;
  if (view === "studio") return <AgentStudio />;
  if (view === "tools") return <ToolCatalog />;
  if (view === "pipelines") return <PipelineBuilder />;
  if (view === "diff") return <RunDiff />;
  if (view === "failures") return <FailureBoard />;
  if (view === "behavior") return <BehaviorCompare />;
  if (view === "gallery") return <Gallery />;
  if (view === "diffmodels") return <DiffModels />;
  if (view === "genqueue") return <GenQueue />;
  return <FleetBoard />;
}

export function App() {
  const route = useRoute();
  useEffect(() => {
    store.connect();
    void store.refetchFleet();
  }, []);

  const activeRail =
    route.view === "run"
      ? "fleet"
      : route.view === "trajectory"
        ? "experiments"
        : route.view;
  return (
    <div className="app">
      <Ribbon />
      <nav className="rail">
        {RAILS.map((r) => (
          <button
            type="button"
            key={r.label}
            className={r.view === activeRail ? "active" : ""}
            onClick={() => navigate(r.view === "stub" ? "stub" : r.view)}
          >
            {r.label}
          </button>
        ))}
      </nav>
      <Stage view={route.view} arg={route.arg} />
      <StatusBar />
    </div>
  );
}
