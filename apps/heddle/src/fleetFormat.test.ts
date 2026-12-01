import { describe, expect, it } from "vitest";
import type { QualityResp, QualitySignalRow } from "./api";
import { ms, qualityFor, signalState, usd } from "./fleetFormat";

function sig(over: Partial<QualitySignalRow>): QualitySignalRow {
  return {
    agent: "coder",
    model: "qwen3.5-9b",
    window: 50,
    threshold: 0.9,
    min_samples: 10,
    scores: [],
    n_total: 0,
    n_passed: 0,
    last_score: null,
    updated_at: null,
    mean_recent: null,
    n_recent: 0,
    tripped: false,
    ...over,
  };
}

describe("usd", () => {
  it("renders sub-cent costs at 6dp and larger at 4dp", () => {
    expect(usd(0.000123)).toBe("$0.000123");
    expect(usd(1.23456)).toBe("$1.2346");
  });
  it("renders a dash for null/undefined (never NaN)", () => {
    expect(usd(null)).toBe("—");
    expect(usd(undefined)).toBe("—");
  });
  it("treats an exact zero as a real value, not missing", () => {
    expect(usd(0)).toBe("$0.000000");
  });
});

describe("ms", () => {
  it("uses seconds at or above 1000ms", () => {
    expect(ms(1500)).toBe("1.5s");
    expect(ms(999)).toBe("999ms");
  });
  it("renders a dash for 0/undefined", () => {
    expect(ms(0)).toBe("—");
    expect(ms(undefined)).toBe("—");
  });
});

describe("signalState", () => {
  it("is tripped when the module says tripped (regardless of warmth)", () => {
    expect(signalState(sig({ tripped: true, n_recent: 3 }))).toBe("tripped");
  });
  it("is ok once warmed up and not tripped", () => {
    expect(signalState(sig({ n_recent: 12, min_samples: 10 }))).toBe("ok");
  });
  it("is warming below min_samples", () => {
    expect(signalState(sig({ n_recent: 4, min_samples: 10 }))).toBe("warming");
  });
});

describe("qualityFor", () => {
  const q: QualityResp = {
    signals: [
      sig({ agent: "coder", model: "a" }),
      sig({ agent: "coder", model: "b" }),
      sig({ agent: "researcher", model: "c" }),
    ],
    any_tripped: false,
    warm_count: 0,
    path: "/x",
  };
  it("filters signals to the requested agent", () => {
    expect(qualityFor(q, "coder").map((s) => s.model)).toEqual(["a", "b"]);
    expect(qualityFor(q, "researcher").map((s) => s.model)).toEqual(["c"]);
  });
  it("returns empty for a null store or null agent (no crash on a bare fleet)", () => {
    expect(qualityFor(null, "coder")).toEqual([]);
    expect(qualityFor(q, null)).toEqual([]);
  });
});
