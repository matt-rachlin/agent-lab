import { screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("./api");

import { FleetOps } from "./FleetOps";
import type {
  AgentFleet,
  DeadmanStatus,
  KillReport,
  KillTargetRow,
  QualityResp,
} from "./api";
import {
  mockApi,
  renderView,
  resetApiMocks,
  stubConfirm,
  user,
} from "./test-utils";

function target(over: Partial<KillTargetRow> = {}): KillTargetRow {
  return {
    key: "run-1",
    run_id: "run-1",
    labjobs_job_id: null,
    container: "agent-coder-1",
    pid: 4242,
    host: null,
    agent: "coder",
    kind: "run",
    deployed: true,
    registry: "heddle",
    describe: "coder @ run-1",
    ...over,
  };
}

function fleet(over: Partial<AgentFleet> = {}): AgentFleet {
  return { targets: [], counts: {}, ...over };
}

const deadmanDisarmed: DeadmanStatus = {
  state: "disarmed",
  deadline: null,
  seconds_remaining: null,
  armed: false,
  lapsed: false,
  name: "fleet",
  interval_s: 60,
};

const noQuality: QualityResp = {
  signals: [],
  any_tripped: false,
  warm_count: 0,
  path: "/x",
};

function killReport(over: Partial<KillReport> = {}): KillReport {
  return {
    reason: "boom",
    actor: "human",
    at: "2026-07-21T10:00:00Z",
    dry_run: false,
    target_count: 1,
    stopped_count: 1,
    error_count: 0,
    outcomes: [],
    ...over,
  };
}

/** Stub the three reads FleetOps.refresh() fires via Promise.allSettled. */
function stubReads(f: AgentFleet) {
  mockApi().agentFleet.mockResolvedValue(f);
  mockApi().deadman.mockResolvedValue(deadmanDisarmed);
  mockApi().quality.mockResolvedValue(noQuality);
}

describe("FleetOps", () => {
  beforeEach(() => {
    resetApiMocks();
  });

  it("renders the live roster from agentFleet", async () => {
    stubReads(fleet({ targets: [target()], counts: { deployed: 1 } }));
    renderView(<FleetOps />);

    expect(await screen.findByText("coder")).toBeInTheDocument();
    expect(screen.getByText("agent-coder-1")).toBeInTheDocument();
    expect(
      screen.getByText(/deployed-agent operations — 1 live target/),
    ).toBeInTheDocument();
  });

  it("shows the empty state when the fleet has no live targets", async () => {
    stubReads(fleet({ targets: [] }));
    renderView(<FleetOps />);
    expect(await screen.findByText(/no live agents/)).toBeInTheDocument();
  });

  it("refuses to fire the kill switch without a reason (no api call)", async () => {
    stubReads(fleet({ targets: [target()] }));
    const confirm = stubConfirm(true);
    renderView(<FleetOps />);

    await screen.findByText("coder");
    await user().click(screen.getByRole("button", { name: "FIRE" }));

    expect(await screen.findByText("a reason is required")).toBeInTheDocument();
    expect(confirm).not.toHaveBeenCalled();
    expect(mockApi().fleetKillswitch).not.toHaveBeenCalled();
  });

  it("does NOT fire when the confirm dialog is dismissed (gated)", async () => {
    stubReads(fleet({ targets: [target()] }));
    stubConfirm(false); // user clicks Cancel
    renderView(<FleetOps />);

    await screen.findByText("coder");
    await user().type(
      screen.getByPlaceholderText(/reason \(required/),
      "runaway spend",
    );
    await user().click(screen.getByRole("button", { name: "FIRE" }));

    // confirm was consulted, but the gate held: no real fire.
    await waitFor(() => expect(window.confirm).toHaveBeenCalled());
    expect(mockApi().fleetKillswitch).not.toHaveBeenCalled();
  });

  it("fires for real (confirm=true) with reason + confirm flag, then shows the receipt", async () => {
    stubReads(fleet({ targets: [target()] }));
    stubConfirm(true);
    mockApi().fleetKillswitch.mockResolvedValue(killReport());
    renderView(<FleetOps />);

    await screen.findByText("coder");
    await user().type(
      screen.getByPlaceholderText(/reason \(required/),
      "runaway spend",
    );
    await user().click(screen.getByRole("button", { name: "FIRE" }));

    await waitFor(() =>
      expect(mockApi().fleetKillswitch).toHaveBeenCalledWith({
        reason: "runaway spend",
        deployedOnly: false,
        dryRun: false,
        confirm: true,
      }),
    );
    expect(await screen.findByText(/FIRED by human/)).toBeInTheDocument();
  });

  it("dry-run plans without a confirm dialog and with confirm=false", async () => {
    stubReads(fleet({ targets: [target()] }));
    const confirm = stubConfirm(true);
    mockApi().fleetKillswitch.mockResolvedValue(
      killReport({ dry_run: true, stopped_count: 0 }),
    );
    renderView(<FleetOps />);

    await screen.findByText("coder");
    await user().type(
      screen.getByPlaceholderText(/reason \(required/),
      "plan check",
    );
    await user().click(screen.getByRole("button", { name: "dry-run (plan)" }));

    await waitFor(() =>
      expect(mockApi().fleetKillswitch).toHaveBeenCalledWith({
        reason: "plan check",
        deployedOnly: false,
        dryRun: true,
        confirm: false,
      }),
    );
    // a plan never asks the human to confirm
    expect(confirm).not.toHaveBeenCalled();
    expect(await screen.findByText(/DRY-RUN plan/)).toBeInTheDocument();
  });
});
