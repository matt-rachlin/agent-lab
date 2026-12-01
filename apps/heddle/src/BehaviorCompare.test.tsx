import { screen, waitFor, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("./api");

import { BehaviorCompare } from "./BehaviorCompare";
import type { BehaviorActor, BehaviorSummary } from "./api";
import { mockApi, renderView, resetApiMocks, user } from "./test-utils";

function actor(over: Partial<BehaviorActor> = {}): BehaviorActor {
  return {
    actor: "coder",
    total: 100,
    denied: 2,
    dry_run: 1,
    tool_calls: 40,
    blocked: 0,
    denial_rate: 0.02,
    ...over,
  };
}

function summary(actors: BehaviorActor[]): BehaviorSummary {
  return { actors };
}

describe("BehaviorCompare", () => {
  beforeEach(() => {
    resetApiMocks();
  });

  it("renders the per-actor rollup table from api.behavior (called with no filter on mount)", async () => {
    mockApi().actors.mockResolvedValue(["coder", "planner"]);
    mockApi().behavior.mockResolvedValue(
      summary([
        actor({ actor: "coder", total: 1234, tool_calls: 400, denied: 8 }),
      ]),
    );
    const { container } = renderView(<BehaviorCompare />);

    // The row cell carries the actor name + its localeString-formatted counts.
    // ("coder" also names a picker button, so assert against the table cell.)
    expect(await screen.findByText("1,234")).toBeInTheDocument();
    expect(container.querySelector("td.bc-actor")?.textContent).toBe("coder");
    expect(screen.getByText("400")).toBeInTheDocument();
    // Mount pull is the full-fleet rollup: behavior(undefined).
    expect(mockApi().behavior).toHaveBeenCalledWith(undefined);
  });

  it("sorts rows biggest-total first regardless of wire order", async () => {
    mockApi().actors.mockResolvedValue([]);
    mockApi().behavior.mockResolvedValue(
      summary([
        actor({ actor: "small", total: 10 }),
        actor({ actor: "big", total: 9000 }),
      ]),
    );
    const { container } = renderView(<BehaviorCompare />);

    await screen.findByText("big");
    const actorCells = container.querySelectorAll("td.bc-actor");
    expect(actorCells[0].textContent).toBe("big");
    expect(actorCells[1].textContent).toBe("small");
  });

  it("marks an actor over the 5% denial threshold as hot", async () => {
    mockApi().actors.mockResolvedValue([]);
    mockApi().behavior.mockResolvedValue(
      summary([actor({ actor: "risky", denial_rate: 0.4, denied: 40 })]),
    );
    const { container } = renderView(<BehaviorCompare />);

    await screen.findByText("risky");
    expect(container.querySelector("tr.bc-hot")).not.toBeNull();
    expect(container.querySelector(".fill.hot")).not.toBeNull();
    // The header sub advertises the red-legend when any actor is hot.
    expect(screen.getByText(/red = denial rate over 5%/)).toBeInTheDocument();
  });

  it("refetches server-side when an actor is picked (head-to-head compare)", async () => {
    mockApi().actors.mockResolvedValue(["coder", "planner"]);
    mockApi().behavior.mockResolvedValue(summary([actor()]));
    renderView(<BehaviorCompare />);

    // Picker button appears once api.actors resolves.
    const pick = await screen.findByRole("button", { name: "planner" });
    await user().click(pick);

    await waitFor(() =>
      expect(mockApi().behavior).toHaveBeenLastCalledWith(["planner"]),
    );
    expect(
      screen.getByText(/comparing 1 picked actor head-to-head/),
    ).toBeInTheDocument();
  });

  it("clears the selection back to the full fleet when 'all' is clicked", async () => {
    mockApi().actors.mockResolvedValue(["coder", "planner"]);
    mockApi().behavior.mockResolvedValue(summary([actor()]));
    renderView(<BehaviorCompare />);

    await user().click(await screen.findByRole("button", { name: "planner" }));
    await waitFor(() =>
      expect(mockApi().behavior).toHaveBeenLastCalledWith(["planner"]),
    );

    await user().click(
      within(document.querySelector(".bc-picker") as HTMLElement).getByRole(
        "button",
        { name: "all" },
      ),
    );
    await waitFor(() =>
      expect(mockApi().behavior).toHaveBeenLastCalledWith(undefined),
    );
  });

  it("shows the empty state when the rollup has no actors", async () => {
    mockApi().actors.mockResolvedValue([]);
    mockApi().behavior.mockResolvedValue(summary([]));
    renderView(<BehaviorCompare />);
    expect(await screen.findByText("no actors")).toBeInTheDocument();
  });

  it("degrades to an error message when the rollup pull rejects", async () => {
    mockApi().actors.mockResolvedValue([]);
    mockApi().behavior.mockRejectedValue(new Error("boom"));
    renderView(<BehaviorCompare />);
    expect(await screen.findByText(/boom/)).toBeInTheDocument();
  });
});
