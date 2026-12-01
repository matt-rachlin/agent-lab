import { screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

// App is the shell: ribbon + rail + hash-routed Stage + status bar. The router is
// REAL here (we assert real hash routing); only the fetch layer + the socket are
// stubbed. Routing to Chat mounts ChatSwitchboard, which reads api.agents — so
// ./api is mocked and that one read is stubbed benignly.
vi.mock("./api");

import { App } from "./App";
import {
  mockApi,
  renderView,
  resetApiMocks,
  seedStore,
  user,
} from "./test-utils";

// Minimal socket stub so store.connect() in App's mount effect is a no-op.
class FakeWebSocket {
  static OPEN = 1;
  readyState = 1;
  onopen: (() => void) | null = null;
  onclose: (() => void) | null = null;
  onerror: (() => void) | null = null;
  onmessage: ((e: { data: string }) => void) | null = null;
  send() {}
  close() {}
}

beforeEach(() => {
  resetApiMocks();
  window.location.hash = "";
  vi.stubGlobal("WebSocket", FakeWebSocket);
  // App's mount fires store.refetchFleet() fire-and-forget. Reject it: the store
  // swallows the error WITHOUT emitting, so no post-mount state update lands
  // outside act() (keeps the routing assertions the only source of updates).
  vi.stubGlobal(
    "fetch",
    vi.fn().mockRejectedValue(new Error("no fetch in test")),
  );
  // ChatSwitchboard's mount read, stubbed so routing there doesn't throw.
  mockApi().agents.mockResolvedValue([]);
});

afterEach(() => {
  vi.unstubAllGlobals();
  window.location.hash = "";
});

describe("App shell", () => {
  it("renders the full navigation rail", () => {
    renderView(<App />);
    for (const label of [
      "Fleet",
      "Chat",
      "Approvals",
      "Gallery",
      "Gen Queue",
    ]) {
      expect(screen.getByRole("button", { name: label })).toBeInTheDocument();
    }
  });

  it("routes the default (empty) hash to the Fleet stage with Fleet active", () => {
    renderView(<App />);
    expect(screen.getByRole("heading", { name: "Fleet" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Fleet" })).toHaveClass("active");
  });

  it("routes to the Chat stage when its rail entry is clicked", async () => {
    renderView(<App />);
    // Fleet stage first
    expect(screen.getByRole("heading", { name: "Fleet" })).toBeInTheDocument();

    await user().click(screen.getByRole("button", { name: "Chat" }));

    // hash updated + the Chat stage mounted + the active highlight moved
    expect(window.location.hash).toBe("#/chat");
    expect(
      await screen.findByRole("heading", { name: "Chat" }),
    ).toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: "Fleet" })).toBeNull();
    expect(screen.getByRole("button", { name: "Chat" })).toHaveClass("active");
  });

  it("reflects the store connection state in the ribbon", () => {
    const restore = seedStore({ connected: true });
    renderView(<App />);
    expect(screen.getByText("connected")).toBeInTheDocument();
    restore();
  });

  it("shows the reconnecting chip when the store is disconnected", () => {
    const restore = seedStore({ connected: false });
    renderView(<App />);
    expect(screen.getByText("reconnecting")).toBeInTheDocument();
    restore();
  });
});
