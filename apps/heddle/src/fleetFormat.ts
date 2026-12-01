// Pure display + classification logic for Fleet Ops (Wave-4). Extracted from
// FleetOps.tsx so the load-bearing formatting/trip decisions are unit-testable
// without a DOM (vitest, node env). No React import here on purpose.

import type { QualityResp, QualitySignalRow } from "./api";

/** USD formatting: 6 dp under a cent (fleet costs are often sub-cent), else 4. */
export function usd(v: number | null | undefined): string {
  if (v == null) return "—";
  return `$${v.toFixed(v < 0.01 ? 6 : 4)}`;
}

/** Millisecond duration → human string (s for ≥1000ms). */
export function ms(v: number | null | undefined): string {
  if (!v) return "—";
  if (v >= 1000) return `${(v / 1000).toFixed(1)}s`;
  return `${Math.round(v)}ms`;
}

/** The rolling-quality trip/warm classification (mirrors QualitySignal.tripped). */
export type SignalState = "tripped" | "ok" | "warming";

export function signalState(sig: QualitySignalRow): SignalState {
  if (sig.tripped) return "tripped";
  if (sig.n_recent >= sig.min_samples) return "ok";
  return "warming";
}

/** The signals for one agent (per-agent quality lookup used by list + drill-in). */
export function qualityFor(
  q: QualityResp | null,
  agent: string | null,
): QualitySignalRow[] {
  if (!q || !agent) return [];
  return q.signals.filter((s) => s.agent === agent);
}
