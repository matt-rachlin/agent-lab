// Thin typed fetch wrappers over the heddle-server REST surface (rest.py).

import type { FleetRow } from "./types";

export interface RunEvent {
  id: string;
  seq: number;
  type: string;
  source: string;
  timestamp: string;
  caused_by: string | null;
  payload: Record<string, unknown>;
}

export interface RunDetail {
  run_id: string;
  state: {
    status: string;
    agent: string;
    goal: string;
    event_count: number;
    messages: { role: string; text?: string }[];
    awaiting_confirmation?: boolean;
    confirmation_prompt?: string | null;
    result?: unknown;
    error?: unknown;
  };
  aggregates: Record<string, unknown>;
  events: RunEvent[];
}

export interface AgentSpec {
  name: string;
  version: string;
  is_default: boolean;
  model_id: string;
  tools: string[];
  confirm_tools: string[];
  max_turns: number | null;
}

// ── AgentStudio types (spec §5 C1) — body/agent catalog ─────────────────────
// /api/bodies: the 41 registered ADR-014 bodies with their verification posture.
// `posture` is the required/optional/none verification stance; `rationale` is the
// note justifying an optional/none stance (null for the plain `required` majority).
// `max_trust` (trust ceiling this body's output can reach) and
// `requires_verifier_stage` are optional — the server omits them when unset, so
// they are typed as optional and rendered as "—" / absent when missing.
export interface Body {
  name: string;
  posture: "required" | "optional" | "none";
  rationale: string | null;
  max_trust?: string | null;
  requires_verifier_stage?: boolean;
}

export interface LabApproval {
  id: number;
  created_at: string | null;
  run_ref: string | null;
  actor: string;
  tool: string;
  side_effect: string;
  capability: string | null;
  args: Record<string, unknown>;
  context: Record<string, unknown>;
}

export interface LoomApproval {
  run_id: string;
  agent: string;
  prompt: string | null;
}

export interface Approvals {
  lab: LabApproval[];
  loom: LoomApproval[];
}

// Unified step-through trajectory (spec §5 B2). Substrate runs replay the event
// log (steps are RunEvent-shaped); sweep cells read ExpRun trace.jsonl records
// (steps are arbitrary dicts). `source` discriminates the two shapes.
export interface Trajectory {
  run_id: string;
  source: "substrate" | "exprun-trace";
  trace_path?: string | null;
  steps: Record<string, unknown>[];
}

// Sweep Matrix (spec §5 B1). Shapes mirror labdata.list_experiments /
// experiment_cells — note the wire uses `model_id` on a cell (not `model`) and
// task ids come back numeric for most sweeps, so they are typed permissively.
export interface Experiment {
  slug: string;
  status: string;
  total_cells: number;
  pre_registered_at: string | null;
  plan_git_sha: string | null;
  cells_run: number;
  cells_done: number;
  cells_error: number;
  n_models: number;
  cost_usd: number;
}

export interface Cell {
  run_id: string;
  model_id: string;
  task_id: string | number;
  config_hash: string;
  seed: number | null;
  status: string;
  trust_level: string | null;
  cost_usd: number | null;
  tokens_in: number | null;
  tokens_out: number | null;
  turns: number | null;
}

export interface ExpCells {
  slug: string;
  cells: Cell[];
  models: string[];
  tasks: (string | number)[];
}

async function jget<T>(url: string): Promise<T> {
  const r = await fetch(url);
  if (!r.ok) throw new Error(`${url}: ${r.status}`);
  return (await r.json()) as T;
}

async function jpost<T>(url: string, body: unknown): Promise<T> {
  const r = await fetch(url, {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify(body),
  });
  const data = (await r.json().catch(() => ({}))) as T;
  if (!r.ok)
    throw new Error(
      (data as { detail?: string })?.detail ?? `${url}: ${r.status}`,
    );
  return data;
}

export const api = {
  runDetail: (id: string) =>
    jget<RunDetail>(`/api/runs/${encodeURIComponent(id)}`),
  agents: () => jget<AgentSpec[]>("/api/agents"),
  // ── AgentStudio (spec §5 C1) — read-only body catalog ─────────────────────
  bodies: () => jget<Body[]>("/api/bodies"),
  approvals: () => jget<Approvals>("/api/approvals"),
  spawn: (spec: string, input: string, stub: boolean) =>
    jpost<{ run_id: string }>("/api/runs", { spec, input, stub }),
  steer: (
    id: string,
    kind: string,
    message?: string,
    payload?: Record<string, unknown>,
  ) =>
    jpost<{ command_id: string; kind: string }>(
      `/api/runs/${encodeURIComponent(id)}/steer`,
      {
        kind,
        message,
        payload: payload ?? {},
      },
    ),
  resolveApproval: (id: number, approved: boolean, note?: string) =>
    jpost<{ ok: boolean }>(`/api/approvals/${id}/resolve`, { approved, note }),

  // ── DispatchConsole (spec §5 D6) — dispatch dry-run / gate-preview ─────────
  // READ-ONLY preview surface; nothing is queued.
  containerSpecs: () => jget<string[]>("/api/container-specs"),
  dispatchDryRun: (script: string, spec?: string) =>
    jpost<DispatchPreview>("/api/dispatch/dry-run", { script, spec }),

  // ── TrajectoryViewer (spec §5 B2) — unified step-through ───────────────────
  trajectory: (runId: string) =>
    jget<Trajectory>(`/api/trajectory/${encodeURIComponent(runId)}`),

  // ── QueuesBudgets (spec §5 D7) — queue + spend + kill-switch snapshot ──────
  queue: () => jget<Queue>("/api/queue"),

  // ── SweepMatrix (spec §5 B1) — experiment list + per-experiment cell grid ──
  experiments: () => jget<Experiment[]>("/api/experiments"),
  expCells: (slug: string) =>
    jget<ExpCells>(`/api/exp/${encodeURIComponent(slug)}/cells`),

  // ── GpuModels (spec §5 D5) — live GPU + model inventory ────────────────────
  gpu: () => jget<GpuStatus>("/api/gpu"),

  // ── ServiceHealth (spec §5 D8 + D3) — core-service health + podman topology ─
  services: () => jget<ServiceStatus[]>("/api/services"),
  network: () => jget<NetworkTopology>("/api/network"),

  // ── ContainerFleet (spec §5 D1) — podman fleet detail / logs / stop ─────────
  containerDetail: (name: string) =>
    jget<ContainerDetail>(`/api/containers/${encodeURIComponent(name)}`),
  containerLogs: (name: string, tail = 200) =>
    jget<ContainerLogs>(
      `/api/containers/${encodeURIComponent(name)}/logs?tail=${tail}`,
    ),
  stopContainer: (name: string) =>
    jpost<StopResult>(`/api/containers/${encodeURIComponent(name)}/stop`, {}),

  // ── AttentionInbox (spec §5 G2) — unified human-attention triage queue ──────
  attention: () => jget<AttentionItem[]>("/api/attention"),

  // ── KnowledgeNav (spec §5 E1 + E3) — findings ledger + ADR-009 scoreboard ───
  findings: () => jget<Finding[]>("/api/findings"),
  scoreboard: () => jget<Scoreboard>("/api/scoreboard"),

  // ── PipelineBuilder (spec §5 C2) — ADR-065 headless pipeline catalog ────────
  // Read-only this phase; the server returns the eval-certified headless
  // pipeline containers (stages are null until introspection lands).
  pipelines: () => jget<Pipeline[]>("/api/pipelines"),

  // ── TrustAudit (spec §5 E2) — ADR-008 hash-chained trust ladder ─────────────
  // `actor` narrows the (newest-`limit`) transition list to one actor; the
  // by-actor summary + totals in the response are always whole-table.
  trust: (opts?: { runId?: string; actor?: string }) => {
    const q = new URLSearchParams();
    if (opts?.runId) q.set("run_id", opts.runId);
    if (opts?.actor) q.set("actor", opts.actor);
    const qs = q.toString();
    return jget<TrustLedger>(`/api/trust${qs ? `?${qs}` : ""}`);
  },

  // ── TrustAudit (spec §5 E4) — ADR-013 hash-chained action-log audit ─────────
  // Server caps the result at 200 rows; the actor / outcome filters narrow it.
  actions: (actor?: string, outcome?: string) => {
    const q = new URLSearchParams();
    if (actor) q.set("actor", actor);
    if (outcome) q.set("outcome", outcome);
    const qs = q.toString();
    return jget<ActionLogRow[]>(`/api/actions${qs ? `?${qs}` : ""}`);
  },

  // ── ToolCatalog (spec §5 C4 + C3) — tool inventory + prompt registry ────────
  // Both read-only. /api/tools is the 22-tool inventory with the declared
  // side-effect class that arms the ADR-013 gate; /api/prompts is the
  // content-addressed prompt registry (ADR-034), typically sparse.
  tools: () => jget<Tool[]>("/api/tools"),
  prompts: () => jget<Prompt[]>("/api/prompts"),

  // ── RunDiff + Fork (spec §5 B4 + F1) — replay diff + what-if intervention ────
  // /api/diff aligns two runs' event logs (best on a run vs its fork); 404s when
  // either run has no events. /fork replays the shared prefix from the content-
  // addressed cache (zero token re-spend) — the foundation of what-if branching.
  diff: (a: string, b: string) =>
    jget<RunDiff>(
      `/api/diff?a=${encodeURIComponent(a)}&b=${encodeURIComponent(b)}`,
    ),
  fork: (runId: string, atSeq: number) =>
    jpost<ForkResult>(
      `/api/runs/${encodeURIComponent(runId)}/fork?at_seq=${atSeq}`,
      {},
    ),

  // ── BehaviorCompare (spec §5 F2) — empirical per-actor behavioral profile ───
  // /api/behavior rolls up the ADR-013 hash-chained action log into one row per
  // actor (how agents actually behave, not how they're specced). The optional
  // `actors` arg narrows the rollup server-side (?actors=a,b,c) to compare a
  // chosen few head-to-head; omitted, it returns all actors. /api/actors is the
  // bare actor list that feeds the picker.
  behavior: (actors?: string[]) => {
    const qs =
      actors && actors.length > 0
        ? `?actors=${actors.map(encodeURIComponent).join(",")}`
        : "";
    return jget<BehaviorSummary>(`/api/behavior${qs}`);
  },
  actors: () => jget<string[]>("/api/actors"),

  // ── FailureBoard (spec §5 B6 + F4) — failure clustering + corpus mining ─────
  // /api/failures groups failure-shaped action-log rows into signature clusters
  // (ranked, biggest first) — near-empty while most outcomes are NULL/success.
  // /api/corpus substring-searches the ~41k-row action log by action/actor; the
  // server caps the hit list at 100 while `total` reports the full match count.
  failures: () => jget<FailureClusters>("/api/failures"),
  corpus: (q: string) =>
    jget<CorpusResult>(`/api/corpus?q=${encodeURIComponent(q)}`),

  // ── Diffusion domain (plan §5) ──────────────────────────────────────────────
  // Read helpers are backed by labdiffusion.py over the gen_* tables and are
  // defensive server-side (a missing table returns a degraded/empty shape).
  //
  // Gallery: paged artifacts under a {artifacts,total,limit,offset,modality}
  // envelope (key is `artifacts`, not `items`). `scores` is a LIST of score
  // objects; thumb/image URLs are server-provided route paths. Filtering is
  // client-side, so `modality` is optional here.
  diffusionGallery: (
    limit = 120,
    offset = 0,
    modality?: string,
  ): Promise<GalleryPage> => {
    const q = new URLSearchParams({
      limit: String(limit),
      offset: String(offset),
    });
    if (modality) q.set("modality", modality);
    return jget<GalleryPage>(`/api/diffusion/gallery?${q.toString()}`);
  },
  // Registry mirror (gen_models) — a bare LIST incl. the ADR-D3 license fields.
  // `commercial_ok` is a STRING enum ("true"|"false"|"conditional").
  diffusionModels: (modality?: string) =>
    jget<DiffModel[]>(
      `/api/diffusion/models${modality ? `?modality=${encodeURIComponent(modality)}` : ""}`,
    ),
  // Job list (gen_jobs) under a {jobs,status,limit,total,offset} envelope.
  diffusionJobs: (status?: string, limit = 100, offset = 0) => {
    const q = new URLSearchParams({
      limit: String(limit),
      offset: String(offset),
    });
    if (status) q.set("status", status);
    return jget<DiffJobsPage>(`/api/diffusion/jobs?${q.toString()}`);
  },
  // Enqueue a generation → 202 {ok,job_id,status,run_ref,idempotent_replay}.
  // Control-gated server-side (loopback only); a non-loopback caller gets a 403
  // surfaced through jpost's error path.
  submitDiffusionJob: (req: GenJobRequest) =>
    jpost<SubmitJobResult>("/api/diffusion/jobs", req),
  // Artifact lineage (gen_lineage) → {artifact_id,exists,parents,children},
  // each entry a {artifact_id,parent_artifact_id,edge_kind,created_at} edge.
  artifactLineage: (id: string | number) =>
    jget<ArtifactLineage>(
      `/api/diffusion/artifacts/${encodeURIComponent(String(id))}/lineage`,
    ),

  // ── Fleet Ops (Wave-4) — deployed-agent trace / cost / audit / quality /
  //    dead-man / kill-switch. All reads are off the substrate + durable stores.
  // The live fleet roster is the SAME enumeration the kill switch acts on.
  agentFleet: (deployedOnly = false) =>
    jget<AgentFleet>(
      `/api/agent-fleet${deployedOnly ? "?deployed_only=true" : ""}`,
    ),
  // Per-run interaction trace roll-up (interaction_aggregates).
  interactions: (runId: string) =>
    jget<InteractionAggregates>(
      `/api/runs/${encodeURIComponent(runId)}/interactions`,
    ),
  // Cost roll-up with the exact-vs-estimated split (cost_dash.cost_summary).
  cost: (opts?: {
    groupBy?: CostGroupBy;
    agent?: string;
    windowHours?: number;
    sinceHours?: number;
  }) => {
    const q = new URLSearchParams();
    if (opts?.groupBy) q.set("group_by", opts.groupBy);
    if (opts?.agent) q.set("agent", opts.agent);
    if (opts?.windowHours != null)
      q.set("window_hours", String(opts.windowHours));
    if (opts?.sinceHours != null) q.set("since_hours", String(opts.sinceHours));
    const qs = q.toString();
    return jget<CostSummary>(`/api/cost${qs ? `?${qs}` : ""}`);
  },
  // Audit timeline (audit_feed). No target → fleet-wide "while I slept".
  audit: (opts?: {
    target?: string;
    sinceHours?: number;
    limit?: number;
    sideEffectingOnly?: boolean;
    errorsOnly?: boolean;
  }) => {
    const q = new URLSearchParams();
    if (opts?.target) q.set("target", opts.target);
    if (opts?.sinceHours != null) q.set("since_hours", String(opts.sinceHours));
    if (opts?.limit != null) q.set("limit", String(opts.limit));
    if (opts?.sideEffectingOnly) q.set("side_effecting_only", "true");
    if (opts?.errorsOnly) q.set("errors_only", "true");
    const qs = q.toString();
    return jget<AuditFeedResp>(`/api/audit${qs ? `?${qs}` : ""}`);
  },
  // Rolling shadow-eval quality signals (online_eval durable SignalStore).
  quality: () => jget<QualityResp>("/api/quality"),
  // Dead-man lease status — pure observation (never fires).
  deadman: () => jget<DeadmanStatus>("/api/deadman"),
  // GATED fleet emergency stop. Control-role (loopback) + confirm-required for a
  // real fire; dry_run plans without touching anything. Returns the KillReport.
  fleetKillswitch: (opts: {
    reason: string;
    actor?: string;
    deployedOnly?: boolean;
    dryRun?: boolean;
    confirm?: boolean;
  }) =>
    jpost<KillReport>("/api/fleet/killswitch", {
      reason: opts.reason,
      actor: opts.actor ?? "human",
      deployed_only: opts.deployedOnly ?? false,
      dry_run: opts.dryRun ?? false,
      confirm: opts.confirm ?? false,
    }),
};

// ── Fleet Ops types (Wave-4) ────────────────────────────────────────────────
// /api/agent-fleet: the live deployed-agent roster from KillSwitch.enumerate —
// exactly what the emergency stop would act on. `deployed` marks an ADR-079
// deployed run (RunStarted carried an asb_digest); `registry` records which
// enumerator surfaced it (heddle / labjobs / heddle+labjobs).
export interface KillTargetRow {
  key: string;
  run_id: string;
  labjobs_job_id: string | null;
  container: string | null;
  pid: number | null;
  host: string | null;
  agent: string | null;
  kind: string | null;
  deployed: boolean;
  registry: string;
  describe: string;
}

export interface AgentFleet {
  targets: KillTargetRow[];
  counts: Record<string, number>;
  error?: string;
}

// /api/runs/{id}/interactions: interaction_aggregates — per-interaction roll-up
// (LM/tool/decision counts, tokens, cost, timing) plus the summed totals. The
// exact-vs-estimated honesty carries on `exact_cost` (true iff every LM call was
// provider-billed).
export interface InteractionRollup {
  interaction_id: string;
  run_id: string;
  status: string;
  request: string;
  response: string;
  agent: string;
  asb_digest: string | null;
  llm_calls: number;
  tool_calls: number;
  decisions: number;
  tokens_in: number;
  tokens_out: number;
  total_tokens: number;
  cost_usd: number;
  exact_cost: boolean;
  duration_ms: number;
  started_at: string | null;
  finished_at: string | null;
  seq_first: number;
  seq_last: number;
}

export interface InteractionAggregates {
  run_id: string;
  interaction_count: number;
  interactions: InteractionRollup[];
  total_llm_calls: number;
  total_tool_calls: number;
  total_tokens_in: number;
  total_tokens_out: number;
  total_cost_usd: number;
  exact_cost: boolean;
  error?: string;
}

// /api/cost: cost_dash.CostSummary.as_dict. `cost_usd_exact` is the provider-
// billed portion, `cost_usd_estimated` the ≈4-chars/token heuristic portion —
// a consumer that must not conflate the two reads the split, never `cost_usd`.
export type CostGroupBy = "agent" | "model" | "interaction" | "window";

export interface CostRollup {
  key: string;
  interactions: number;
  llm_calls: number;
  cached_calls: number;
  tokens_in: number;
  tokens_out: number;
  total_tokens: number;
  cost_usd: number;
  cost_usd_exact: number;
  cost_usd_estimated: number;
  exact_cost: boolean;
  latency_unit: string;
  latency_p50_ms: number;
  latency_p95_ms: number;
}

export interface CostSummary {
  group_by: string;
  agent: string | null;
  since: string | null;
  until: string | null;
  window: string | null;
  total: CostRollup;
  groups: CostRollup[];
  error?: string;
}

// /api/audit: audit_feed.AuditFeed.as_dict. Each entry is a typed, wall-clock-
// ordered fact. `side_effecting` is a world-changing (irreversible) tool call;
// `is_error` a failure; `reversibility_known=false` means the tool was unknown to
// the capability registry and conservatively assumed dangerous.
export type AuditKind =
  | "interaction_start"
  | "interaction_finish"
  | "llm_call"
  | "tool_call"
  | "decision"
  | "error";

export interface AuditEntry {
  timestamp: string;
  seq: number;
  run_id: string;
  interaction_id: string;
  kind: AuditKind;
  agent: string;
  summary: string;
  detail: Record<string, unknown>;
  side_effecting: boolean;
  is_error: boolean;
  reversibility: string | null;
  reversibility_known: boolean;
  cost_usd: number;
}

export interface AuditFeedResp {
  scope: string;
  since: string | null;
  until: string | null;
  entry_count: number;
  interaction_count: number;
  run_count: number;
  total_cost_usd: number;
  entries: AuditEntry[];
  error?: string;
}

// /api/quality: the durable online-eval SignalStore rows. `tripped` is the alert
// condition (warmed up AND rolling mean below threshold). An empty list is the
// honest "no shadow-eval has graded a deployed interaction yet" state.
export interface QualitySignalRow {
  agent: string;
  model: string;
  window: number;
  threshold: number;
  min_samples: number;
  scores: number[];
  n_total: number;
  n_passed: number;
  last_score: number | null;
  updated_at: string | null;
  mean_recent: number | null;
  n_recent: number;
  tripped: boolean;
}

export interface QualityResp {
  signals: QualitySignalRow[];
  any_tripped: boolean;
  warm_count: number;
  path: string;
  error?: string;
}

// /api/deadman: the fleet dead-man lease observation. `lapsed` is the fire
// condition (deadline passed / lease vanished after arming). `state` is one of
// disarmed / ok / lapsed.
export interface DeadmanStatus {
  state: "disarmed" | "ok" | "lapsed" | "unknown";
  deadline: string | null;
  seconds_remaining: number | null;
  armed: boolean;
  lapsed: boolean;
  name: string;
  interval_s: number;
  error?: string;
}

// /api/fleet/killswitch → killswitch.KillReport.as_dict. `dry_run` distinguishes
// a plan from a real fire; each outcome carries its escalation `actions` ledger
// and any `errors` so a partial stop is never silent.
export interface KillOutcome {
  key: string;
  run_id: string;
  labjobs_job_id: string | null;
  container: string | null;
  pid: number | null;
  actions: string[];
  errors: string[];
  stopped: boolean;
}

export interface KillReport {
  reason: string;
  actor: string;
  at: string;
  dry_run: boolean;
  target_count: number;
  stopped_count: number;
  error_count: number;
  outcomes: KillOutcome[];
}

// ── Diffusion types (plan §5) ────────────────────────────────────────────────
// A single artifact score. The gallery returns `scores` as a LIST of these
// (metric → value, plus the judge + metric-version provenance); `value` may be
// null before a judge has scored the artifact.
export interface ArtifactScore {
  metric: string;
  value: number | null;
  judge_model: string | null;
  metric_version: string | null;
}

// Gallery artifact — matches the server contract exactly. `thumb_url` /
// `image_url` are server-provided route paths (/api/diffusion/artifacts/{id}/
// thumbnail and /image), null until the pixels exist. `run_ref` (a substrate
// run id) deep-links the workflow trajectory via TrajectoryViewer; `exp_slug`
// tags the sourcing sweep. `bytes`/`duration` populate for image vs time-based
// modalities respectively.
export interface GalleryArtifact {
  id: number;
  sha256: string;
  modality: string;
  thumb_url: string | null;
  image_url: string | null;
  bytes: number | null;
  width: number | null;
  height: number | null;
  duration: number | null;
  created_at: string | null;
  run_ref: string | null;
  exp_slug: string | null;
  scores: ArtifactScore[];
}

// Paged gallery envelope — the key is `artifacts`. `modality_counts` is the
// whole-table per-modality total (independent of the current page/filter) so the
// tab bar can show true counts.
export interface GalleryPage {
  artifacts: GalleryArtifact[];
  total: number;
  limit: number;
  offset: number;
  modality: string | null;
  modality_counts?: Record<string, number>;
}

// Lineage (gen_lineage) → parents/children edge lists for one artifact. Each
// edge is {artifact_id (the child side), parent_artifact_id, edge_kind,
// created_at}. Rendered as an ancestry chain in the Gallery detail pane.
export interface LineageEdge {
  artifact_id: number;
  parent_artifact_id: number;
  edge_kind: string;
  created_at: string | null;
}

export interface ArtifactLineage {
  artifact_id: number;
  exists: boolean;
  parents: LineageEdge[];
  children: LineageEdge[];
}

// Registry model (gen_models). `commercial_ok` is a STRING enum — beware
// truthiness ("false" is a truthy string). The badge tier switches on the
// string + `internal_only` + presence of `revenue_or_mau_gate` (see
// DiffModels.tsx). `internal_only` marks the intent-gated pool; the default
// generate pool is commercial_ok==="true" AND internal_only===false.
export type CommercialOk = "true" | "false" | "conditional";

export interface DiffModel {
  id: string;
  family: string | null;
  modality: string | null;
  params: string | null;
  quant: string | null;
  path: string | null;
  vram_class: string | null;
  license_id: string | null;
  commercial_ok: CommercialOk;
  revenue_or_mau_gate: string | null;
  output_rights: string | null;
  derivative_inherits: boolean;
  base_model: string | null;
  jurisdiction_exclusions: string[];
  provenance_source: string | null;
  format: string | null;
  scanned: boolean;
  provenance_reviewed: boolean;
  internal_only: boolean;
  updated_at: string | null;
}

// Generation job (gen_jobs). `status` is the lifecycle string normalized to a
// pill class in the view. `backend` discriminates local vs cloud (cost only
// applies to cloud). `gpu_lease_held_ms` is the GPU hold time for local jobs.
export interface DiffJob {
  id: number;
  backend: string | null;
  model_id: string | null;
  seed: number | null;
  status: string;
  started_at: string | null;
  finished_at: string | null;
  gpu_lease_held_ms: number | null;
  error: string | null;
  cost_usd: number | null;
  modality: string | null;
  prompt: string | null;
  run_ref: string | null;
}

// Paged job envelope.
export interface DiffJobsPage {
  jobs: DiffJob[];
  status: string | null;
  limit: number;
  total: number;
  offset: number;
}

// POST /api/diffusion/jobs body. Extra form fields (size/intent) live INSIDE
// `request`, not top-level. `idempotency_key` is generated client-side per
// submit attempt-group and reused across retries so a re-send is deduped by the
// server (which replies with idempotent_replay=true).
export interface GenJobRequest {
  prompt: string;
  backend: "diffusers_local";
  model_id: string | null;
  seed: number | null;
  modality: "image";
  request: Record<string, unknown>;
  idempotency_key: string | null;
}

export interface SubmitJobResult {
  ok: boolean;
  job_id: number;
  status: string;
  run_ref: string;
  idempotent_replay: boolean;
}

// ── BehaviorCompare types (spec §5 F2) ──────────────────────────────────────
// Mirrors rest.py /api/behavior: one aggregate row per actor over the ADR-013
// action log. `total` is every logged action; `tool_calls` is the tool-use
// subset (intensity); `denied` / `dry_run` / `blocked` are the gate outcomes;
// `denial_rate` is denied/total as a 0–1 fraction (1.0 = every action denied).
export interface BehaviorActor {
  actor: string;
  total: number;
  denied: number;
  dry_run: number;
  tool_calls: number;
  blocked: number;
  denial_rate: number;
}

export interface BehaviorSummary {
  actors: BehaviorActor[];
}

// ── ToolCatalog types (spec §5 C4 + C3) ─────────────────────────────────────
// /api/tools: each registered agent tool with its declared side-effect class.
// The class is the security-relevant axis — `irreversible` (shell_exec) is the
// one that makes arming a body a real security decision; `exec` runs code in
// the sandbox; `write_local` mutates the workspace; `external_read` reaches the
// network read-only; `read` is inert. `unknown` is the defensive fallback for a
// tool whose declaration the server could not classify.
export type SideEffect =
  | "read"
  | "external_read"
  | "write_local"
  | "exec"
  | "irreversible"
  | "unknown";

export interface Tool {
  name: string;
  module: string;
  side_effect: SideEffect;
}

// /api/prompts: the content-addressed prompt registry (ADR-034). Each entry is
// keyed by (name, version) and pinned by the sha256 of its body; body_len is
// the character length. The registry is intentionally sparse in this phase.
export interface Prompt {
  name: string;
  version: string;
  sha256: string;
  body_len: number;
}

// ── DispatchConsole types (spec §5 D6) ──────────────────────────────────────
// Shapes mirror labdata.dispatch_preview: a missing script yields
// {gate:"error",detail}; a present script yields the ADR-039 surface + gate
// fields; a spec adds the podman argv preview (or argv_error / spec_error).
export interface DispatchPreview {
  script: string;
  exists: boolean;
  gate?: string;
  detail?: string;
  is_agent_surface?: boolean;
  surface_reason?: string;
  adr039?: "pass" | "fail" | "unknown";
  adr039_detail?: string;
  spec?: string;
  argv?: string[];
  argv_error?: string;
  spec_error?: string;
}

// ── QueuesBudgets types (spec §5 D7) ─────────────────────────────────────────
// Mirrors rest.py /api/queue: pueue tasks as FleetRow, per-actor spend today,
// and the global spend/GPU kill switch. Read-only surface in this phase.
export interface SpendActor {
  actor: string;
  tier: number;
  usd: number;
  calls: number;
  cap_usd: number | null;
}

export interface SpendCap {
  actor: string;
  tier: number;
  cap_usd: number;
}

export interface SpendSummary {
  actors: SpendActor[];
  caps: SpendCap[];
  total_usd: number;
}

export interface KillSwitch {
  available: boolean;
  killed: boolean;
  killed_reason: string | null;
  killed_at: string | null;
  daily_usd_budget: number | null;
  daily_token_budget: number | null;
  daily_gpu_sec_budget: number | null;
  updated_at: string | null;
}

export interface Queue {
  tasks: FleetRow[];
  spend: SpendSummary;
  kill_switch: KillSwitch;
}

// ── ServiceHealth types (spec §5 D8 + D3) ────────────────────────────────────
// /api/services: the lab's core services (postgres, valkey, litellm:14000,
// mlflow, ollama, llama-swap, searxng). state is a fixed four-value health.
// /api/network: the podman topology behind the ADR-052 egress boundary —
// internal-deny networks + socat forwarders + the Squid egress proxy note.
export type ServiceState = "up" | "down" | "degraded" | "unknown";

export interface ServiceStatus {
  name: string;
  kind: string;
  state: ServiceState;
  detail: string;
}

export interface PodmanNetwork {
  name: string;
  driver: string;
  internal: boolean;
}

export interface Forwarder {
  name: string;
  target: string;
  // Live running state from `podman ps` (absent on older servers).
  running?: boolean;
}

export interface NetworkTopology {
  networks: PodmanNetwork[];
  forwarders: Forwarder[];
  egress_proxy: string;
}

// ── GpuModels types (spec §5 D5) ─────────────────────────────────────────────
// Mirrors rest.py /api/gpu. `smi` is live nvidia-smi (mem in MB, floats); the
// `summary` layer adds the lab's lease/threshold view (mem in MB, ints) where
// lease_ttl_sec is -1 and lease_holder null when no lease is held. `models`
// lists the four inventory sources — ollama tags/resident, llama-swap, litellm.
// nvidia-smi live line. The server returns `{}` when nvidia-smi is unavailable
// and any field can be null on a parse miss (labops._num → float | None), so the
// numeric fields are nullable — consumers must guard (see GpuModels.tsx).
export interface GpuSmi {
  util_pct: number | null;
  mem_used_mb: number | null;
  mem_total_mb: number | null;
  temp_c: number | null;
  power_w: number | null;
}

export interface OllamaResident {
  name: string;
  size_vram_mb?: number;
  expires_at?: string | null;
}

export interface GpuSummary {
  used_mb: number;
  free_mb: number;
  total_mb: number;
  busy_at_2gb_threshold: boolean;
  lease_held: boolean;
  lease_holder: string | null;
  lease_ttl_sec: number;
  lease_vram_threshold_mb: number | null;
  // gpu_probe emits richer resident objects; the model-catalog source emits
  // bare names. Accept both — GpuModels normalizes to a name set.
  ollama_loaded: (string | OllamaResident)[];
}

export interface GpuModelInventory {
  ollama_loaded: string[];
  ollama_tags: string[];
  llama_swap: string[];
  litellm: string[];
}

export interface GpuStatus {
  gpu: { smi: GpuSmi; summary: GpuSummary };
  models: GpuModelInventory;
}

// ── ContainerFleet types (spec §5 D1) ───────────────────────────────────────
// Mirrors rest.py /api/containers/{name}: podman inspect projected to the safe
// subset (env NAMES only — values are never wired). memory_limit is bytes
// (0 = unlimited). A stop returns {ok, confirmed_stopped} (+ detail on error).
export interface ContainerMount {
  source: string;
  target: string;
  rw: boolean;
  mode: string;
}

export interface ContainerDetail {
  name: string;
  found: boolean;
  image: string;
  state: string;
  started_at: string | null;
  networks: string[];
  mounts: ContainerMount[];
  env_names: string[];
  memory_limit: number;
  runtime: string;
}

export interface ContainerLogs {
  name: string;
  lines: string[];
}

export interface StopResult {
  ok: boolean;
  confirmed_stopped: boolean;
  detail?: string;
}

// ── AttentionInbox types (spec §5 G2) ───────────────────────────────────────
// Mirrors rest.py /api/attention: the unified triage queue of everything that
// genuinely needs the human, already sorted by urgency (critical → low). `kind`
// discriminates the source lane (an approval blocking an agent, a substrate run
// awaiting confirmation, an orphaned podman container, a tripped kill-switch, or
// a surfaced error). `link` is a view-relative deep-link ("run/<id>",
// "containers", "queues") when the item has a destination, else null.
export type AttentionUrgency = "critical" | "high" | "med" | "low";

export type AttentionKind =
  | "approval"
  | "awaiting-confirmation"
  | "orphan-container"
  | "kill-switch"
  | "error";

export interface AttentionItem {
  kind: AttentionKind;
  urgency: AttentionUrgency;
  summary: string;
  link: string | null;
}

// ── KnowledgeNav types (spec §5 E1 + E3) ────────────────────────────────────
// /api/findings: the findings ledger, newest first. source_exp is the numeric
// experiment id (null when the finding is not exp-grounded); superseded_by is a
// finding slug (null when current). `min_trust_seen` carries the finding's real
// ADR-008 trust_level (read from doc frontmatter, matching `lab finding list`) —
// the legacy DB column of the same name is a uniform placeholder and is not used.
// `created_at` may be null (the ledger orders NULLS LAST).
export interface Finding {
  slug: string;
  claim: string;
  confidence: string;
  source_exp: number | null;
  status: string;
  created_at: string | null;
  superseded_by: string | null;
  min_trust_seen: string;
  mlflow_run_id: string | null;
}

// /api/scoreboard: the ADR-009 deployable-gate rollup. by_status counts findings
// per lifecycle status; by_trust counts them per trust rung; ladder is the fixed
// trust ordering (raw → … → finding) the by_trust distribution is drawn along.
export interface Scoreboard {
  by_status: Record<string, number>;
  by_trust: Record<string, number>;
  ladder: string[];
}

// ── TrustAudit types (spec §5 E2 + E4) ───────────────────────────────────────
// /api/trust: the ADR-008 trust ladder (ordered levels raw → … → finding) plus
// the hash-chained transitions (newest first). is_human marks a human-minted
// transition — the trust anchor of the chain; signed marks a cryptographically
// signed one. run_id is a bare substrate run id (or null for non-run levels).
// /api/actions: the ADR-013 hash-chained action audit (newest first, ≤200 rows).
export interface TrustTransition {
  id: number;
  run_id: string | null;
  from_level: string | null;
  to_level: string;
  actor: string;
  is_human: boolean;
  reason: string | null;
  signed: boolean;
  created_at: string | null;
}

// One row of the whole-table per-actor rollup (who made how many trust
// transitions, and when they last did). Lets the view collapse tens of
// thousands of automated gate/verifier promotions into a scannable summary.
export interface TrustActorRollup {
  actor: string;
  count: number;
  last: string | null;
}

export interface TrustLedger {
  ladder: string[];
  transitions: TrustTransition[];
  // Whole-table (not just the fetched page) — present on current servers.
  total?: number;
  human_total?: number;
  by_actor?: TrustActorRollup[];
}

export interface ActionLogRow {
  id: number;
  actor: string;
  action: string;
  approved_by: string | null;
  outcome: string | null;
  created_at: string | null;
}

// ── PipelineBuilder types (spec §5 C2) ──────────────────────────────────────
// Mirrors rest.py /api/pipelines: the ADR-065 eval-certified headless pipeline
// containers (code-review, context-package-gen, deep-research, survey) that
// package compositions of the lab's deployable agents. `stages` is null until
// stage introspection lands (the catalog is read-only this phase); when
// present it is the ordered stage chain. `description` is optional prose.
export interface Pipeline {
  name: string;
  stages?: string[] | null;
  description?: string | null;
}

// ── RunDiff + Fork types (spec §5 B4 + F1) ──────────────────────────────────
// Mirrors rest.py /api/diff — the loom RunDiff shape. NB: the live wire uses
// `kind` + `index` (the spec prose said klass/position); these types follow the
// real server. Each entry aligns a position across the two event logs: `same`
// (both, equal), `changed` (both, differ), `only_in_a` / `only_in_b` (present
// in one run only — where a fork's replayed prefix diverges from its parent).
// a_seq/b_seq are the per-run sequence numbers (null when absent from that run).
export type DiffClass = "same" | "changed" | "only_in_a" | "only_in_b";

export interface DiffEntry {
  index: number;
  kind: DiffClass;
  type: string;
  a_seq: number | null;
  b_seq: number | null;
  detail: string;
  snippet: string;
}

// The first position where the two logs stop agreeing (null when identical).
export interface DiffDivergence {
  index: number;
  kind: DiffClass;
  a_seq: number | null;
  b_seq: number | null;
}

export interface DiffCounts {
  same: number;
  changed: number;
  only_in_a: number;
  only_in_b: number;
}

export interface RunDiff {
  run_a: string;
  run_b: string;
  len_a: number;
  len_b: number;
  entries: DiffEntry[];
  counts: DiffCounts;
  identical: boolean;
  divergence: DiffDivergence | null;
  tokens_a: number;
  tokens_b: number;
  token_delta: number;
  models_a: string[];
  models_b: string[];
  model_deltas: unknown[];
  message_divergences: number;
  tool_divergences: number;
  llm_divergences: number;
}

// /fork returns the new run id (a fresh substrate run seeded with the replayed
// prefix); `parent` + `at_seq` echo the branch point.
export interface ForkResult {
  ok: boolean;
  forked_run_id: string;
  parent: string;
  at_seq: number;
}

// ── FailureBoard types (spec §5 B6 + F4) ────────────────────────────────────
// /api/failures: failure-shaped action-log rows grouped into signature clusters,
// ranked biggest-first. `example` is one representative row for the cluster (its
// outcome may be null). `total` is the count of failure-shaped rows across all
// clusters. The set is intentionally near-empty while most outcomes are NULL.
export interface FailureExample {
  actor: string;
  action: string;
  outcome: string | null;
}

export interface FailureCluster {
  signature: string;
  count: number;
  example: FailureExample;
}

export interface FailureClusters {
  clusters: FailureCluster[];
  total: number;
}

// /api/corpus: substring search over the ~41k-row action log. `total` is the full
// match count; `hits` is server-capped (≤100 newest), each a single action-log
// row. `outcome` / `created_at` may be null. This is the trajectory-corpus miner.
export interface CorpusHit {
  id: number;
  actor: string;
  action: string;
  outcome: string | null;
  created_at: string | null;
}

export interface CorpusResult {
  query: string;
  total: number;
  hits: CorpusHit[];
}
