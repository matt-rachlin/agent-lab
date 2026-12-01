import { render, screen, waitFor } from "@testing-library/react";
import { act } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

// store.ts owns the single WebSocket + per-topic subscriptions + a tiny pub/sub.
// The WS logic is tested against a FRESH `new HeddleStore()` (clean topic set per
// test) driven through a fake WebSocket — no real socket is opened; we invoke the
// handlers (onopen / onmessage / onclose) the store wired. useStore's useHeddle is
// tested against the exported singleton via a real render.

import { HeddleStore, store } from "./store";
import { seedStore } from "./test-utils";
import { useHeddle } from "./useStore";

// ── Fake WebSocket ────────────────────────────────────────────────────────────
// Captures constructed instances so the test can drive the store's handlers. The
// store reads `WebSocket.OPEN`, so the static constant must exist on the stub.
class FakeWebSocket {
  static OPEN = 1;
  static instances: FakeWebSocket[] = [];
  url: string;
  readyState = FakeWebSocket.OPEN;
  sent: string[] = [];
  onopen: (() => void) | null = null;
  onclose: (() => void) | null = null;
  onerror: (() => void) | null = null;
  onmessage: ((e: { data: string }) => void) | null = null;

  constructor(url: string) {
    this.url = url;
    FakeWebSocket.instances.push(this);
  }
  send(data: string) {
    this.sent.push(data);
  }
  close() {
    this.readyState = 3;
    this.onclose?.();
  }
  /** Deliver a server frame through the store's onmessage seam. */
  deliver(frame: unknown) {
    this.onmessage?.({ data: JSON.stringify(frame) });
  }
}

function lastSocket(): FakeWebSocket {
  return FakeWebSocket.instances[FakeWebSocket.instances.length - 1];
}

beforeEach(() => {
  FakeWebSocket.instances = [];
  vi.stubGlobal("WebSocket", FakeWebSocket);
  vi.useFakeTimers();
});

afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

describe("HeddleStore connect + subscribe", () => {
  it("opens a ws to /ws and subscribes the fleet topic on open", () => {
    const s = new HeddleStore();
    s.connect();
    const ws = lastSocket();
    expect(ws.url).toMatch(/\/ws$/);
    expect(s.connected).toBe(false);

    ws.onopen?.();
    expect(s.connected).toBe(true);
    expect(ws.sent.map((m) => JSON.parse(m))).toContainEqual({
      op: "sub",
      topic: "fleet",
    });
  });

  it("notifies subscribers on a frame and stops after unsubscribe", () => {
    const s = new HeddleStore();
    const listener = vi.fn();
    const off = s.subscribe(listener);
    s.connect();
    lastSocket().onopen?.();
    expect(listener).toHaveBeenCalledTimes(1);

    lastSocket().deliver({ op: "status", sources: {}, dropped: 0 });
    expect(listener).toHaveBeenCalledTimes(2);

    off();
    lastSocket().deliver({ op: "status", sources: {}, dropped: 0 });
    expect(listener).toHaveBeenCalledTimes(2); // no further calls
  });

  it("sends a live sub frame when subscribeTopic is called on an open socket", () => {
    const s = new HeddleStore();
    s.connect();
    const ws = lastSocket();
    ws.onopen?.();
    ws.sent.length = 0;

    s.subscribeTopic("run:xyz");
    expect(ws.sent.map((m) => JSON.parse(m))).toContainEqual({
      op: "sub",
      topic: "run:xyz",
    });
  });

  it("marks disconnected and schedules a reconnect on close", () => {
    const s = new HeddleStore();
    s.connect();
    const first = lastSocket();
    first.onopen?.();
    expect(s.connected).toBe(true);

    first.close();
    expect(s.connected).toBe(false);

    // reconnect timer (2s) opens a fresh socket
    act(() => {
      vi.advanceTimersByTime(2000);
    });
    expect(FakeWebSocket.instances.length).toBe(2);
  });
});

describe("HeddleStore onFrame routing", () => {
  it("applies a fleet snapshot to store.fleet", () => {
    const s = new HeddleStore();
    s.connect();
    const snap = {
      entities: [{ entity: "x" }],
      counts: { run: 1 },
      attention_total: 2,
    };
    lastSocket().deliver({ op: "snapshot", topic: "fleet", state: snap });
    expect(s.fleet).toEqual(snap);
  });

  it("bumps the per-run tick on a run:<id> event", () => {
    const s = new HeddleStore();
    s.connect();
    const ws = lastSocket();
    ws.deliver({ op: "event", topic: "run:abc", events: [] });
    ws.deliver({ op: "event", topic: "run:abc", events: [] });
    ws.deliver({ op: "event", topic: "run:other", events: [] });
    expect(s.runTick.abc).toBe(2);
    expect(s.runTick.other).toBe(1);
  });

  it("bumps approvalsTick on an approvals event", () => {
    const s = new HeddleStore();
    s.connect();
    lastSocket().deliver({ op: "event", topic: "approvals", events: [] });
    expect(s.approvalsTick).toBe(1);
  });

  it("updates status + dropped on a status frame", () => {
    const s = new HeddleStore();
    s.connect();
    const sources = {
      pg: { source: "pg", state: "live", detail: "", age_s: 0 },
    };
    lastSocket().deliver({ op: "status", sources, dropped: 4 });
    expect(s.status).toEqual(sources);
    expect(s.dropped).toBe(4);
  });

  it("re-pulls the fleet snapshot via fetch on a fleet event", async () => {
    vi.useRealTimers(); // waitFor polls on real timers
    const s = new HeddleStore();
    const fresh = { entities: [], counts: { run: 3 }, attention_total: 0 };
    const fetchMock = vi.fn().mockResolvedValue({
      json: async () => fresh,
    } as Response);
    vi.stubGlobal("fetch", fetchMock);

    s.connect();
    lastSocket().deliver({ op: "event", topic: "fleet", events: [] });

    expect(fetchMock).toHaveBeenCalledWith("/api/fleet");
    await waitFor(() => expect(s.fleet).toEqual(fresh));
  });
});

describe("useHeddle (useStore)", () => {
  it("returns the singleton and re-renders when an inbound frame mutates it", () => {
    // Drive the exported singleton through the same fake-ws seam so the real
    // emit() → useSyncExternalStore path is exercised (no private access).
    const restore = seedStore({ approvalsTick: 0 });

    function Probe() {
      const st = useHeddle();
      // identity: the hook hands back the singleton, not a copy
      expect(st).toBe(store);
      return <span>tick:{st.approvalsTick}</span>;
    }
    render(<Probe />);
    expect(screen.getByText("tick:0")).toBeInTheDocument();

    act(() => {
      store.connect();
      lastSocket().deliver({ op: "event", topic: "approvals", events: [] });
    });

    expect(screen.getByText("tick:1")).toBeInTheDocument();
    restore();
  });
});
