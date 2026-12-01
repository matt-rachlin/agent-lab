import { screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("./api");

import { ServiceHealth } from "./ServiceHealth";
import type { NetworkTopology, ServiceStatus } from "./api";
import { mockApi, renderView, resetApiMocks } from "./test-utils";

const services: ServiceStatus[] = [
  { name: "postgres", kind: "db", state: "up", detail: "18.1, 4 conns" },
  { name: "valkey", kind: "cache", state: "up", detail: "" },
  { name: "litellm", kind: "proxy", state: "degraded", detail: "high latency" },
];

const network: NetworkTopology = {
  networks: [
    { name: "lab-internal", driver: "bridge", internal: true },
    { name: "lab-egress", driver: "bridge", internal: false },
  ],
  forwarders: [{ name: "socat-pg", target: "127.0.0.1:5432" }],
  egress_proxy: "squid @ lab-egress:3128 (allowlist)",
};

describe("ServiceHealth", () => {
  beforeEach(() => {
    resetApiMocks();
  });

  it("renders the core services with an N/M-up summary", async () => {
    mockApi().services.mockResolvedValue(services);
    mockApi().network.mockResolvedValue(network);
    renderView(<ServiceHealth />);

    // 2 of 3 up (litellm is degraded)
    expect(await screen.findByText(/services · 2\/3 up/)).toBeInTheDocument();
    expect(screen.getByText("postgres")).toBeInTheDocument();
    expect(screen.getByText("18.1, 4 conns")).toBeInTheDocument();
    // a service with no detail falls back to its state
    expect(screen.getByText("high latency")).toBeInTheDocument();
  });

  it("renders the podman topology: networks, forwarders and egress proxy", async () => {
    mockApi().services.mockResolvedValue(services);
    mockApi().network.mockResolvedValue(network);
    renderView(<ServiceHealth />);

    expect(await screen.findByText("lab-internal")).toBeInTheDocument();
    // the internal network is badged deny; the routable one open
    expect(screen.getByText("internal · deny")).toBeInTheDocument();
    expect(screen.getByText("routable")).toBeInTheDocument();
    // forwarder + egress note
    expect(screen.getByText("socat-pg")).toBeInTheDocument();
    expect(screen.getByText("127.0.0.1:5432")).toBeInTheDocument();
    expect(
      screen.getByText("squid @ lab-egress:3128 (allowlist)"),
    ).toBeInTheDocument();
  });

  it("shows the empty state when there are no services", async () => {
    mockApi().services.mockResolvedValue([]);
    mockApi().network.mockResolvedValue({
      networks: [],
      forwarders: [],
      egress_proxy: "—",
    });
    renderView(<ServiceHealth />);

    expect(await screen.findByText("no services")).toBeInTheDocument();
    expect(screen.getByText("no networks")).toBeInTheDocument();
    expect(screen.getByText("no forwarders")).toBeInTheDocument();
  });

  it("degrades to the connecting state (no crash) when the pull rejects", async () => {
    mockApi().services.mockRejectedValue(new Error("server down"));
    mockApi().network.mockRejectedValue(new Error("server down"));
    renderView(<ServiceHealth />);

    // both panes never received a snapshot → connecting hints, header shows the
    // degraded note.
    expect(
      await screen.findByText("no services — connecting…"),
    ).toBeInTheDocument();
    expect(
      screen.getByText(/degraded, showing last snapshot/),
    ).toBeInTheDocument();
  });
});
