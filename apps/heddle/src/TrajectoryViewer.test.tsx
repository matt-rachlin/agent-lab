import { screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("./api");
// The substrate "open in cockpit" link calls router.navigate; stub it.
vi.mock("./router", () => ({ navigate: vi.fn() }));

import { TrajectoryViewer } from "./TrajectoryViewer";
import type { Trajectory } from "./api";
import { navigate } from "./router";
import { mockApi, renderView, resetApiMocks, user } from "./test-utils";

function substrateTraj(over: Partial<Trajectory> = {}): Trajectory {
  return {
    run_id: "run-xyz",
    source: "substrate",
    steps: [
      {
        id: "e1",
        seq: 1,
        type: "runs.MessageEmitted",
        source: "agent",
        payload: { text: "hello from the agent" },
      },
      {
        id: "e2",
        seq: 2,
        type: "runs.ToolRequested",
        source: "agent",
        payload: { tool: "shell_exec", args: { cmd: "ls" } },
      },
    ],
    ...over,
  };
}

describe("TrajectoryViewer", () => {
  beforeEach(() => {
    resetApiMocks();
  });

  it("shows the loading state until the trajectory resolves", () => {
    mockApi().trajectory.mockReturnValue(new Promise<Trajectory>(() => {}));
    renderView(<TrajectoryViewer runId="run-xyz" />);
    expect(screen.getByText("loading…")).toBeInTheDocument();
  });

  it("surfaces an error when the trajectory cannot be fetched", async () => {
    mockApi().trajectory.mockRejectedValue(new Error("no such run"));
    renderView(<TrajectoryViewer runId="run-xyz" />);
    expect(await screen.findByText(/no such run/)).toBeInTheDocument();
  });

  it("renders substrate steps with their type + summary and step count", async () => {
    mockApi().trajectory.mockResolvedValue(substrateTraj());
    renderView(<TrajectoryViewer runId="run-xyz" />);

    await waitFor(() =>
      expect(mockApi().trajectory).toHaveBeenCalledWith("run-xyz"),
    );
    // "runs." prefix is stripped in the step head
    expect(await screen.findByText("MessageEmitted")).toBeInTheDocument();
    expect(screen.getByText("ToolRequested")).toBeInTheDocument();
    expect(screen.getByText(/hello from the agent/)).toBeInTheDocument();
    // 2 steps, pluralized
    expect(screen.getByText(/2 steps/)).toBeInTheDocument();
  });

  it("expands a step to reveal its full JSON payload on click", async () => {
    mockApi().trajectory.mockResolvedValue(substrateTraj());
    renderView(<TrajectoryViewer runId="run-xyz" />);

    const head = await screen.findByText("MessageEmitted");
    // collapsed: aria-expanded=false, no raw payload key visible yet
    const button = head.closest("button");
    expect(button).toHaveAttribute("aria-expanded", "false");

    await user().click(head);
    expect(button).toHaveAttribute("aria-expanded", "true");
    // the pretty-printed JSON now includes the caused/payload structure
    expect(screen.getByText(/"seq": 1/)).toBeInTheDocument();
  });

  it("navigates to the cockpit from a substrate trajectory", async () => {
    mockApi().trajectory.mockResolvedValue(substrateTraj());
    renderView(<TrajectoryViewer runId="run-xyz" />);

    await user().click(
      await screen.findByRole("button", { name: /open in cockpit/ }),
    );
    expect(navigate).toHaveBeenCalledWith("run/run-xyz");
  });

  it("shows the empty state for an exprun-trace run with no steps", async () => {
    mockApi().trajectory.mockResolvedValue({
      run_id: "cell-1",
      source: "exprun-trace",
      steps: [],
    });
    renderView(<TrajectoryViewer runId="cell-1" />);

    expect(await screen.findByText(/no trajectory found/)).toBeInTheDocument();
  });

  it("renders arbitrary trace records for an exprun-trace source", async () => {
    mockApi().trajectory.mockResolvedValue({
      run_id: "cell-1",
      source: "exprun-trace",
      steps: [{ _event: "cell", cell_id: 5, status: "done" }],
    });
    renderView(<TrajectoryViewer runId="cell-1" />);

    // the trace summary joins scalar top-level fields
    expect(await screen.findByText(/cell_id=5/)).toBeInTheDocument();
    expect(screen.getByText(/status=done/)).toBeInTheDocument();
  });
});
