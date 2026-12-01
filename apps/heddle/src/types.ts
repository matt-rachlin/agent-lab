// Wire types mirroring lab.heddle.server (envelope.py / rest.py). Kept minimal —
// the fleet board reads the indexer snapshot; per-entity detail comes later phases.

export type Fidelity =
  | "live-exact"
  | "live-estimated"
  | "live-action-only"
  | "post-hoc";
export type Freshness =
  | "live"
  | "durable-only"
  | "stale"
  | "unreachable"
  | "unknown";

export interface HeddleEvent {
  id: string;
  source: string;
  entity: string;
  seq: number | null;
  type: string;
  ts: string;
  caused_by: string | null;
  fidelity: Fidelity;
  payload: Record<string, unknown>;
}

export interface FleetRow {
  entity: string;
  kind: string;
  label: string;
  status: string;
  attention: string[];
  updated_at: number;
  detail: Record<string, unknown>;
}

export interface FleetSnapshot {
  entities: FleetRow[];
  counts: Record<string, number>;
  attention_total: number;
}

export interface FreshnessReport {
  source: string;
  state: Freshness;
  detail: string;
  age_s: number | null;
}

export type StatusFrame = Record<string, FreshnessReport>;
