import { screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("./api");
vi.mock("./router");

import { TrustAudit } from "./TrustAudit";
import type { ActionLogRow, TrustLedger, TrustTransition } from "./api";
import { navigate } from "./router";
import { mockApi, renderView, resetApiMocks, user } from "./test-utils";

const LADDER = ["raw", "checked", "verified", "finding"];

function transition(over: Partial<TrustTransition> = {}): TrustTransition {
  return {
    id: 1,
    run_id: null,
    from_level: "raw",
    to_level: "checked",
    actor: "curator",
    is_human: false,
    reason: "auto-promoted",
    signed: false,
    created_at: "2026-07-20T10:00:00Z",
    ...over,
  };
}

function ledger(transitions: TrustTransition[]): TrustLedger {
  const humans = transitions.filter((t) => t.is_human).length;
  const byActor = [...new Set(transitions.map((t) => t.actor))].map((a) => ({
    actor: a,
    count: transitions.filter((t) => t.actor === a).length,
    last: "2026-07-20T10:00:00Z",
  }));
  return {
    ladder: LADDER,
    transitions,
    total: transitions.length,
    human_total: humans,
    by_actor: byActor,
  };
}

function action(over: Partial<ActionLogRow> = {}): ActionLogRow {
  return {
    id: 1,
    actor: "coder",
    action: "tool:shell_exec",
    approved_by: null,
    outcome: null,
    created_at: "2026-07-20T10:00:00Z",
    ...over,
  };
}

describe("TrustAudit", () => {
  beforeEach(() => {
    resetApiMocks();
    vi.mocked(navigate).mockReset();
  });

  it("renders the trust ladder and its transitions (human anchor badged)", async () => {
    mockApi().trust.mockResolvedValue(
      ledger([
        transition({
          id: 7,
          to_level: "finding",
          actor: "matt",
          is_human: true,
          reason: "hand-minted anchor",
        }),
      ]),
    );
    renderView(<TrustAudit />);

    // ladder legend renders every rung; the human transition carries the anchor badge
    expect(await screen.findByText("hand-minted anchor")).toBeInTheDocument();
    expect(screen.getByText("HUMAN")).toBeInTheDocument();
    expect(
      screen.getByText(/1 transitions total · 1 human-minted/),
    ).toBeInTheDocument();
  });

  it("opens a run-id transition into the trajectory viewer", async () => {
    const runId = "a1b2c3d4e5f60718"; // 16 hex → matches RUN_ID_RE
    mockApi().trust.mockResolvedValue(
      ledger([transition({ id: 3, run_id: runId, to_level: "verified" })]),
    );
    renderView(<TrustAudit />);

    // the id button shows the first 12 chars
    const btn = await screen.findByRole("button", {
      name: runId.slice(0, 12),
    });
    await user().click(btn);
    expect(navigate).toHaveBeenCalledWith(`trajectory/${runId}`);
  });

  it("shows the empty state when the ledger has no transitions", async () => {
    mockApi().trust.mockResolvedValue(ledger([]));
    renderView(<TrustAudit />);
    expect(await screen.findByText("no transitions")).toBeInTheDocument();
  });

  it("degrades to an error message when the trust pull rejects", async () => {
    mockApi().trust.mockRejectedValue(new Error("trust boom"));
    renderView(<TrustAudit />);
    expect(await screen.findByText(/trust boom/)).toBeInTheDocument();
  });

  it("loads the action-log audit only after switching to that tab", async () => {
    mockApi().trust.mockResolvedValue(ledger([]));
    mockApi().actions.mockResolvedValue([
      action({ actor: "coder", action: "tool:web_search", outcome: "denied" }),
    ]);
    renderView(<TrustAudit />);

    // trust tab is default → actions not pulled yet
    await screen.findByText("no transitions");
    expect(mockApi().actions).not.toHaveBeenCalled();

    await user().click(
      screen.getByRole("button", { name: "action-log audit" }),
    );

    expect(await screen.findByText("tool:web_search")).toBeInTheDocument();
    // empty-filter pull → newest 200 (both args undefined)
    await waitFor(() =>
      expect(mockApi().actions).toHaveBeenCalledWith(undefined, undefined),
    );
  });

  it("refetches the audit with the actor filter as it is typed", async () => {
    mockApi().trust.mockResolvedValue(ledger([]));
    mockApi().actions.mockResolvedValue([action()]);
    renderView(<TrustAudit />);

    await user().click(
      screen.getByRole("button", { name: "action-log audit" }),
    );
    const filter = await screen.findByPlaceholderText("filter actor…");
    await user().type(filter, "coder");

    await waitFor(() =>
      expect(mockApi().actions).toHaveBeenLastCalledWith("coder", undefined),
    );
  });

  it("shows the no-match state when the filtered audit is empty", async () => {
    mockApi().trust.mockResolvedValue(ledger([]));
    mockApi().actions.mockResolvedValue([]);
    renderView(<TrustAudit />);

    await user().click(
      screen.getByRole("button", { name: "action-log audit" }),
    );
    expect(await screen.findByText("no matching actions")).toBeInTheDocument();
  });
});
