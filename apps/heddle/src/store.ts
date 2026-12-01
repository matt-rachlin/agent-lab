// The live store: one WebSocket to heddle-server, per-topic subscriptions, and a
// tiny pub/sub for React. Mirrors the substrate-TUI discipline (design §4.4):
// snapshot on subscribe, then apply batched events; a reconnect re-subscribes.

import type { FleetSnapshot, HeddleEvent, StatusFrame } from "./types";

type Listener = () => void;

interface WsFrame {
  op: "snapshot" | "event" | "status";
  topic?: string;
  state?: unknown;
  events?: HeddleEvent[];
  sources?: StatusFrame;
  dropped?: number;
}

export class HeddleStore {
  fleet: FleetSnapshot = { entities: [], counts: {}, attention_total: 0 };
  status: StatusFrame = {};
  connected = false;
  dropped = 0;
  /** Live tick bumped whenever a subscribed run topic gets an event — the
   *  cockpit re-fetches detail on change (indexer/substrate stay authoritative). */
  runTick: Record<string, number> = {};
  /** Live tick for the approvals topic — the inbox re-fetches on change. */
  approvalsTick = 0;

  private ws: WebSocket | null = null;
  private listeners = new Set<Listener>();
  private topics = new Set<string>(["fleet"]);
  private reconnectTimer: number | null = null;

  subscribe(fn: Listener): () => void {
    this.listeners.add(fn);
    return () => {
      this.listeners.delete(fn);
    };
  }

  /** Subscribe to a topic's live feed (Phase 1 per-run cockpit + approvals). */
  subscribeTopic(topic: string): void {
    this.topics.add(topic);
    if (this.ws && this.ws.readyState === WebSocket.OPEN) {
      this.ws.send(JSON.stringify({ op: "sub", topic }));
    }
  }

  private emit(): void {
    for (const fn of this.listeners) fn();
  }

  connect(): void {
    const proto = location.protocol === "https:" ? "wss" : "ws";
    const ws = new WebSocket(`${proto}://${location.host}/ws`);
    this.ws = ws;

    ws.onopen = () => {
      this.connected = true;
      for (const t of this.topics)
        ws.send(JSON.stringify({ op: "sub", topic: t }));
      this.emit();
    };
    ws.onclose = () => {
      this.connected = false;
      this.emit();
      this.scheduleReconnect();
    };
    ws.onerror = () => ws.close();
    ws.onmessage = (msg) =>
      this.onFrame(JSON.parse(msg.data as string) as WsFrame);
  }

  private scheduleReconnect(): void {
    if (this.reconnectTimer !== null) return;
    this.reconnectTimer = window.setTimeout(() => {
      this.reconnectTimer = null;
      this.connect();
    }, 2000);
  }

  private onFrame(frame: WsFrame): void {
    if (frame.op === "snapshot" && frame.topic === "fleet") {
      this.fleet = frame.state as FleetSnapshot;
    } else if (frame.op === "event" && frame.topic === "fleet") {
      // The indexer is authoritative; a cheap re-pull keeps the board exact
      // rather than re-deriving the fold client-side (Phase 0b scope).
      void this.refetchFleet();
      return;
    } else if (frame.op === "event" && frame.topic?.startsWith("run:")) {
      const rid = frame.topic.slice(4);
      this.runTick[rid] = (this.runTick[rid] ?? 0) + 1;
    } else if (frame.op === "event" && frame.topic === "approvals") {
      this.approvalsTick += 1;
    } else if (frame.op === "status") {
      this.status = frame.sources ?? {};
      this.dropped = frame.dropped ?? 0;
    }
    this.emit();
  }

  async refetchFleet(): Promise<void> {
    try {
      const r = await fetch("/api/fleet");
      this.fleet = (await r.json()) as FleetSnapshot;
      this.emit();
    } catch {
      /* degraded — keep last snapshot */
    }
  }
}

export const store = new HeddleStore();
