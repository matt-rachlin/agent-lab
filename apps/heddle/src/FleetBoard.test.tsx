import { screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("./api");
// FleetBoard opens a run row via router.navigate (mutates location.hash); stub it
// so the click asserts intent without a real navigation.
vi.mock("./router", () => ({ navigate: vi.fn() }));

import { FleetBoard } from "./FleetBoard";
import { navigate } from "./router";
import { renderView, resetApiMocks, seedStore, user } from "./test-utils";
import type { FleetRow, FleetSnapshot } from "./types";

function row(over: Partial<FleetRow> = {}): FleetRow {
  return {
    entity: "run:abc123",
    kind: "run",
    label: "coder @ abc123",
    status: "running",
    attention: [],
    updated_at: 0,
    detail: {},
    ...over,
  };
}

function snapshot(entities: FleetRow[]): FleetSnapshot {
  const counts: Record<string, number> = {};
  let attention_total = 0;
  for (const e of entities) {
    counts[e.kind] = (counts[e.kind] ?? 0) + 1;
    if (e.attention.length > 0) attention_total += 1;
  }
  return { entities, counts, attention_total };
}

let restore: () => void;

describe("FleetBoard", () => {
  beforeEach(() => {
    resetApiMocks();
    restore = seedStore({ connected: true, fleet: snapshot([]) });
  });

  afterEach(() => {
    restore();
    vi.clearAllMocks();
  });

  it("renders the roster with the entity + attention totals in the sub-header", () => {
    restore();
    restore = seedStore({
      connected: true,
      fleet: snapshot([
        row(),
        row({
          entity: "container:x",
          kind: "container",
          label: "cont-x",
          attention: ["orphan-container"],
        }),
      ]),
    });
    renderView(<FleetBoard />);

    expect(screen.getByText("coder @ abc123")).toBeInTheDocument();
    expect(screen.getByText("cont-x")).toBeInTheDocument();
    expect(
      screen.getByText(/2 entities, 1 needing attention\./),
    ).toBeInTheDocument();
  });

  it("shows the empty state when nothing is alive", () => {
    renderView(<FleetBoard />);
    expect(screen.getByText("nothing here")).toBeInTheDocument();
  });

  it("filters the table to a single kind when its filter button is pressed", async () => {
    restore();
    restore = seedStore({
      connected: true,
      fleet: snapshot([
        row(),
        row({
          entity: "container:x",
          kind: "container",
          label: "cont-x",
        }),
      ]),
    });
    renderView(<FleetBoard />);

    // both kinds visible initially
    expect(screen.getByText("coder @ abc123")).toBeInTheDocument();
    expect(screen.getByText("cont-x")).toBeInTheDocument();

    // the container filter button shows its label + count
    await user().click(screen.getByRole("button", { name: /container · 1/ }));

    expect(screen.queryByText("coder @ abc123")).toBeNull();
    expect(screen.getByText("cont-x")).toBeInTheDocument();
  });

  it("narrows to attention-only rows when the toggle is pressed", async () => {
    restore();
    restore = seedStore({
      connected: true,
      fleet: snapshot([
        row(),
        row({
          entity: "run:needy",
          label: "needy-run",
          attention: ["awaiting-confirmation"],
        }),
      ]),
    });
    renderView(<FleetBoard />);

    await user().click(screen.getByRole("button", { name: /needs attention/ }));

    expect(screen.queryByText("coder @ abc123")).toBeNull();
    expect(screen.getByText("needy-run")).toBeInTheDocument();
  });

  it("navigates to the run cockpit when a run row is clicked", async () => {
    restore();
    restore = seedStore({ connected: true, fleet: snapshot([row()]) });
    renderView(<FleetBoard />);

    await user().click(screen.getByText("coder @ abc123"));
    expect(navigate).toHaveBeenCalledWith("run/abc123");
  });

  it("does NOT make a non-run row navigable", async () => {
    restore();
    restore = seedStore({
      connected: true,
      fleet: snapshot([
        row({ entity: "container:x", kind: "container", label: "cont-x" }),
      ]),
    });
    renderView(<FleetBoard />);

    await user().click(screen.getByText("cont-x"));
    expect(navigate).not.toHaveBeenCalled();
  });
});
