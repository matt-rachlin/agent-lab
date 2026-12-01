import { screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("./api");
vi.mock("./router");

import { SweepMatrix } from "./SweepMatrix";
import type { Cell, ExpCells, Experiment } from "./api";
import { navigate } from "./router";
import { mockApi, renderView, resetApiMocks, user } from "./test-utils";

function exp(over: Partial<Experiment> = {}): Experiment {
  return {
    slug: "EXP-100-demo",
    status: "running",
    total_cells: 10,
    pre_registered_at: null,
    plan_git_sha: null,
    cells_run: 6,
    cells_done: 4,
    cells_error: 1,
    n_models: 2,
    cost_usd: 1.23,
    ...over,
  };
}

function cell(over: Partial<Cell> = {}): Cell {
  return {
    run_id: "run-aaa",
    model_id: "qwen3",
    task_id: 0,
    config_hash: "h",
    seed: 1,
    status: "done",
    trust_level: null,
    cost_usd: 0.5,
    tokens_in: null,
    tokens_out: null,
    turns: null,
    ...over,
  };
}

function expCells(over: Partial<ExpCells> = {}): ExpCells {
  return { slug: "EXP-100-demo", cells: [], models: [], tasks: [], ...over };
}

describe("SweepMatrix", () => {
  beforeEach(() => {
    resetApiMocks();
    vi.mocked(navigate).mockReset();
  });

  it("renders the experiment list with status pill, progress and cost", async () => {
    mockApi().experiments.mockResolvedValue([
      exp({ slug: "EXP-100-demo", status: "running", cost_usd: 2.5 }),
    ]);
    const { container } = renderView(<SweepMatrix />);

    expect(
      await screen.findByRole("button", { name: "EXP-100-demo" }),
    ).toBeInTheDocument();
    // status pill (scoped — "running" also names the filter button) + cost + progress
    expect(container.querySelector(".status-pill.running")?.textContent).toBe(
      "running",
    );
    expect(screen.getByText("$2.50")).toBeInTheDocument();
    expect(screen.getByText(/4 \/ 6 \/ 10/)).toBeInTheDocument();
  });

  it("filters the list by status", async () => {
    mockApi().experiments.mockResolvedValue([
      exp({ slug: "EXP-A-run", status: "running" }),
      exp({ slug: "EXP-B-done", status: "done" }),
    ]);
    renderView(<SweepMatrix />);

    await screen.findByRole("button", { name: "EXP-A-run" });
    // filter buttons are the distinct statuses; click the "done" filter.
    await user().click(screen.getByRole("button", { name: "done" }));

    expect(
      screen.queryByRole("button", { name: "EXP-A-run" }),
    ).not.toBeInTheDocument();
    expect(
      screen.getByRole("button", { name: "EXP-B-done" }),
    ).toBeInTheDocument();
  });

  it("shows the loaded-empty state when there are no experiments", async () => {
    mockApi().experiments.mockResolvedValue([]);
    renderView(<SweepMatrix />);
    expect(await screen.findByText("no experiments")).toBeInTheDocument();
  });

  it("drills into a selected experiment's cell grid via api.expCells", async () => {
    mockApi().experiments.mockResolvedValue([exp({ slug: "EXP-100-demo" })]);
    mockApi().expCells.mockResolvedValue(
      expCells({
        models: ["qwen3"],
        tasks: [0, 1],
        cells: [
          cell({ model_id: "qwen3", task_id: 0, status: "done" }),
          cell({
            model_id: "qwen3",
            task_id: 1,
            status: "error",
            run_id: "run-err",
          }),
        ],
      }),
    );
    renderView(<SweepMatrix />);

    await user().click(
      await screen.findByRole("button", { name: "EXP-100-demo" }),
    );

    // grid header shows the drilled slug + the per-model summary
    expect(
      await screen.findByRole("heading", { name: "EXP-100-demo" }),
    ).toBeInTheDocument();
    expect(mockApi().expCells).toHaveBeenCalledWith("EXP-100-demo");
    expect(
      screen.getByText(/1 models · 2 tasks · 2 cells/),
    ).toBeInTheDocument();
    // model summary row: 1 done of 2, 1 error
    expect(screen.getByText(/1\/2 done/)).toBeInTheDocument();
  });

  it("navigates to a cell's trajectory when its grid cell is clicked", async () => {
    mockApi().experiments.mockResolvedValue([exp({ slug: "EXP-100-demo" })]);
    mockApi().expCells.mockResolvedValue(
      expCells({
        models: ["qwen3"],
        tasks: [0],
        cells: [
          cell({
            model_id: "qwen3",
            task_id: 0,
            status: "done",
            run_id: "run-xyz",
          }),
        ],
      }),
    );
    const { container } = renderView(<SweepMatrix />);

    await user().click(
      await screen.findByRole("button", { name: "EXP-100-demo" }),
    );
    await screen.findByRole("heading", { name: "EXP-100-demo" });

    const gridCell = container.querySelector(
      "table.cellgrid button.gc.done",
    ) as HTMLButtonElement;
    expect(gridCell).not.toBeNull();
    await user().click(gridCell);

    expect(navigate).toHaveBeenCalledWith("trajectory/run-xyz");
  });

  it("returns to the experiment list via the back link", async () => {
    mockApi().experiments.mockResolvedValue([exp({ slug: "EXP-100-demo" })]);
    mockApi().expCells.mockResolvedValue(
      expCells({ models: ["qwen3"], tasks: [0] }),
    );
    renderView(<SweepMatrix />);

    await user().click(
      await screen.findByRole("button", { name: "EXP-100-demo" }),
    );
    await screen.findByRole("heading", { name: "EXP-100-demo" });

    await user().click(
      screen.getByRole("button", { name: /back to experiments/ }),
    );
    await waitFor(() =>
      expect(
        screen.getByRole("heading", { name: "Sweep Matrix" }),
      ).toBeInTheDocument(),
    );
  });
});
