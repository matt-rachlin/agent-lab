import { screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("./api");

import { QueuesBudgets } from "./QueuesBudgets";
import type { KillSwitch, Queue, SpendSummary } from "./api";
import { mockApi, renderView, resetApiMocks } from "./test-utils";
import type { FleetRow } from "./types";

function task(over: Partial<FleetRow> = {}): FleetRow {
  return {
    entity: "job:pueue:42",
    kind: "job",
    label: "exp088 sweep",
    status: "Running",
    attention: [],
    updated_at: 0,
    detail: { group: "gpu" },
    ...over,
  };
}

function spend(over: Partial<SpendSummary> = {}): SpendSummary {
  return {
    actors: [{ actor: "coder", tier: 2, usd: 3.2, calls: 10, cap_usd: 5 }],
    caps: [],
    total_usd: 3.2,
    ...over,
  };
}

function killSwitch(over: Partial<KillSwitch> = {}): KillSwitch {
  return {
    available: true,
    killed: false,
    killed_reason: null,
    killed_at: null,
    daily_usd_budget: 20,
    daily_token_budget: null,
    daily_gpu_sec_budget: null,
    updated_at: null,
    ...over,
  };
}

function queue(over: Partial<Queue> = {}): Queue {
  return {
    tasks: [task()],
    spend: spend(),
    kill_switch: killSwitch(),
    ...over,
  };
}

describe("QueuesBudgets", () => {
  beforeEach(() => {
    resetApiMocks();
  });

  it("renders the spend banner with today's total against the daily budget", async () => {
    mockApi().queue.mockResolvedValue(queue());
    renderView(<QueuesBudgets />);

    // total spend (the bold banner figure) + budget from daily_usd_budget.
    // scope to <b> so it doesn't collide with the actor row's $3.20 cell.
    expect(
      await screen.findByText("$3.20", { selector: "b" }),
    ).toBeInTheDocument();
    expect(screen.getByText(/\$20\.00 budget/)).toBeInTheDocument();
    expect(screen.getByText("kill switch clear")).toBeInTheDocument();
  });

  it("renders the per-actor spend row", async () => {
    mockApi().queue.mockResolvedValue(queue());
    renderView(<QueuesBudgets />);

    expect(await screen.findByText("coder")).toBeInTheDocument();
    // cap column shows the formatted cap
    expect(screen.getByText("$5.00")).toBeInTheDocument();
    expect(screen.getByText("10")).toBeInTheDocument();
  });

  it("renders queue tasks with the pueue id, label, status and group", async () => {
    mockApi().queue.mockResolvedValue(queue());
    renderView(<QueuesBudgets />);

    // taskId strips "job:pueue:" → "42"
    expect(await screen.findByText("42")).toBeInTheDocument();
    expect(screen.getByText("exp088 sweep")).toBeInTheDocument();
    expect(screen.getByText("Running")).toBeInTheDocument();
    expect(screen.getByText("gpu")).toBeInTheDocument();
    // lane title reports the task count
    expect(screen.getByText(/queue · 1 tasks/)).toBeInTheDocument();
  });

  it("shows the engaged kill-switch banner with its reason", async () => {
    mockApi().queue.mockResolvedValue(
      queue({
        kill_switch: killSwitch({
          killed: true,
          killed_reason: "runaway spend",
        }),
      }),
    );
    renderView(<QueuesBudgets />);

    expect(
      await screen.findByText(/KILL SWITCH ENGAGED: runaway spend/),
    ).toBeInTheDocument();
  });

  it("shows empty states for no spend and an empty queue", async () => {
    mockApi().queue.mockResolvedValue(
      queue({
        tasks: [],
        spend: spend({ actors: [], total_usd: 0 }),
      }),
    );
    renderView(<QueuesBudgets />);

    expect(
      await screen.findByText("no spend recorded today"),
    ).toBeInTheDocument();
    expect(screen.getByText("queue empty")).toBeInTheDocument();
  });

  it("surfaces the degraded note when the pull fails", async () => {
    mockApi().queue.mockRejectedValue(new Error("queue: 500"));
    renderView(<QueuesBudgets />);

    expect(
      await screen.findByText(/degraded, showing last snapshot/),
    ).toBeInTheDocument();
  });
});
