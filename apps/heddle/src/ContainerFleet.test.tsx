import { screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("./api");

import { ContainerFleet } from "./ContainerFleet";
import type { ContainerDetail, ContainerLogs, StopResult } from "./api";
import { store } from "./store";
import {
  mockApi,
  renderView,
  resetApiMocks,
  seedStore,
  stubConfirm,
  user,
} from "./test-utils";
import type { FleetRow, FleetSnapshot } from "./types";

// A container FleetRow. The board keys the podman name off `entity.slice(10)`
// (the "container:" prefix is 10 chars), so entity = `container:${name}`.
function containerRow(name: string, over: Partial<FleetRow> = {}): FleetRow {
  return {
    entity: `container:${name}`,
    kind: "container",
    label: name,
    status: "running",
    attention: [],
    updated_at: 0,
    detail: { image: "docker.io/lab/coder@sha256:abc", state: "running" },
    ...over,
  };
}

function fleet(entities: FleetRow[]): FleetSnapshot {
  return {
    entities,
    counts: { container: entities.length },
    attention_total: entities.filter((e) => e.attention.length > 0).length,
  };
}

function detail(over: Partial<ContainerDetail> = {}): ContainerDetail {
  return {
    name: "coder-1",
    found: true,
    image: "docker.io/lab/coder@sha256:deadbeef",
    state: "running",
    started_at: "2026-07-21T10:00:00Z",
    networks: ["lab-internal"],
    mounts: [
      { source: "/data/lab/code", target: "/workspace", rw: true, mode: "z" },
    ],
    env_names: ["PYTHONPATH", "LAB_AGENT_CONTAINERIZED"],
    memory_limit: 4 * 1024 * 1024 * 1024,
    runtime: "runsc",
    ...over,
  };
}

const logs: ContainerLogs = {
  name: "coder-1",
  lines: ["boot line 1", "ready"],
};

let restore: () => void;

describe("ContainerFleet", () => {
  beforeEach(() => {
    resetApiMocks();
    // refetchFleet is fired after a stop; spy so it neither hits the network nor
    // races the assertion, and so we can assert the board refreshes.
    vi.spyOn(store, "refetchFleet").mockResolvedValue(undefined);
    restore = seedStore({
      connected: true,
      fleet: fleet([containerRow("coder-1")]),
    });
  });

  afterEach(() => {
    restore();
    vi.restoreAllMocks();
  });

  it("renders one row per container with the short image and orphan count", () => {
    restore();
    restore = seedStore({
      connected: true,
      fleet: fleet([
        containerRow("coder-1"),
        containerRow("orphan-x", { attention: ["orphan-container"] }),
      ]),
    });
    renderView(<ContainerFleet />);

    expect(screen.getByText("coder-1")).toBeInTheDocument();
    expect(screen.getByText("orphan-x")).toBeInTheDocument();
    // shortImage strips repo + digest → "coder"
    expect(screen.getAllByText("coder").length).toBeGreaterThan(0);
    expect(screen.getByText(/2 containers, 1 orphaned\./)).toBeInTheDocument();
  });

  it("shows the empty state when the fleet has no containers", () => {
    restore();
    restore = seedStore({ connected: true, fleet: fleet([]) });
    renderView(<ContainerFleet />);
    expect(screen.getByText("no containers")).toBeInTheDocument();
  });

  it("drills into a container and loads its inspect detail + logs", async () => {
    mockApi().containerDetail.mockResolvedValue(detail());
    mockApi().containerLogs.mockResolvedValue(logs);
    renderView(<ContainerFleet />);

    await user().click(screen.getByText("coder-1"));

    await waitFor(() =>
      expect(mockApi().containerDetail).toHaveBeenCalledWith("coder-1"),
    );
    expect(mockApi().containerLogs).toHaveBeenCalledWith("coder-1");
    // detail pane content: env NAMES (values never shown), a mount, log tail
    expect(await screen.findByText("PYTHONPATH")).toBeInTheDocument();
    expect(screen.getByText("/workspace")).toBeInTheDocument();
    expect(screen.getByText(/boot line 1/)).toBeInTheDocument();
  });

  it("surfaces an error when the inspect detail cannot be fetched", async () => {
    mockApi().containerDetail.mockRejectedValue(new Error("no such container"));
    mockApi().containerLogs.mockResolvedValue(logs);
    renderView(<ContainerFleet />);

    await user().click(screen.getByText("coder-1"));
    expect(await screen.findByText(/no such container/)).toBeInTheDocument();
  });

  it("shows the Stop affordance only for an orphan and stops it (confirm=true)", async () => {
    restore();
    restore = seedStore({
      connected: true,
      fleet: fleet([
        containerRow("orphan-x", { attention: ["orphan-container"] }),
      ]),
    });
    mockApi().containerDetail.mockResolvedValue(detail({ name: "orphan-x" }));
    mockApi().containerLogs.mockResolvedValue(logs);
    mockApi().stopContainer.mockResolvedValue({
      ok: true,
      confirmed_stopped: true,
    } satisfies StopResult);
    const confirm = stubConfirm(true);
    renderView(<ContainerFleet />);

    await user().click(screen.getByText("orphan-x"));
    const stopBtn = await screen.findByRole("button", { name: "Stop" });
    await user().click(stopBtn);

    expect(confirm).toHaveBeenCalled();
    await waitFor(() =>
      expect(mockApi().stopContainer).toHaveBeenCalledWith("orphan-x"),
    );
    expect(
      await screen.findByText(/stopped — confirmed_stopped=true/),
    ).toBeInTheDocument();
    // a successful stop refreshes the fleet board
    expect(store.refetchFleet).toHaveBeenCalled();
  });

  it("does NOT stop when the confirm dialog is dismissed", async () => {
    restore();
    restore = seedStore({
      connected: true,
      fleet: fleet([
        containerRow("orphan-x", { attention: ["orphan-container"] }),
      ]),
    });
    mockApi().containerDetail.mockResolvedValue(detail({ name: "orphan-x" }));
    mockApi().containerLogs.mockResolvedValue(logs);
    stubConfirm(false); // user cancels
    renderView(<ContainerFleet />);

    await user().click(screen.getByText("orphan-x"));
    await user().click(await screen.findByRole("button", { name: "Stop" }));

    await waitFor(() => expect(window.confirm).toHaveBeenCalled());
    expect(mockApi().stopContainer).not.toHaveBeenCalled();
  });
});
