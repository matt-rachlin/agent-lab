import { screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

// Auto-mock the fetch layer: every api.* becomes a vi.fn(). Hoisted above imports.
vi.mock("./api");

import { ApprovalInbox } from "./ApprovalInbox";
import type { Approvals, LabApproval, LoomApproval } from "./api";
import {
  mockApi,
  renderView,
  resetApiMocks,
  stubPrompt,
  user,
} from "./test-utils";

// The router.navigate call in the loom lane touches window.location.hash; stub
// it so the test asserts intent without a real navigation.
vi.mock("./router", () => ({ navigate: vi.fn() }));

function labApproval(over: Partial<LabApproval> = {}): LabApproval {
  return {
    id: 7,
    created_at: "2026-07-21T10:00:00Z",
    run_ref: "coder-body",
    actor: "coder",
    tool: "shell_exec",
    side_effect: "write",
    capability: "fs.write",
    args: { cmd: "rm -rf /tmp/x" },
    context: {},
    ...over,
  };
}

function loomApproval(over: Partial<LoomApproval> = {}): LoomApproval {
  return {
    run_id: "run-abc",
    agent: "researcher",
    prompt: "delete row?",
    ...over,
  };
}

function approvals(over: Partial<Approvals> = {}): Approvals {
  return { lab: [], loom: [], ...over };
}

describe("ApprovalInbox", () => {
  beforeEach(() => {
    resetApiMocks();
    mockApi().resolveApproval.mockResolvedValue({ ok: true });
    mockApi().steer.mockResolvedValue({ command_id: "cmd-1", kind: "approve" });
  });

  it("shows the empty state when nothing is pending", async () => {
    mockApi().approvals.mockResolvedValue(approvals());
    renderView(<ApprovalInbox />);
    expect(
      await screen.findByText("no agent is waiting on a human right now."),
    ).toBeInTheDocument();
  });

  it("renders a blocked lab-body approval with a plain-English explanation", async () => {
    mockApi().approvals.mockResolvedValue(approvals({ lab: [labApproval()] }));
    renderView(<ApprovalInbox />);

    // tool + actor appear (in both the header and the explanation sentence)
    expect((await screen.findAllByText("shell_exec")).length).toBeGreaterThan(
      0,
    );
    expect(screen.getAllByText("coder").length).toBeGreaterThan(0);
    // the side-effect badge
    expect(screen.getByText("write")).toBeInTheDocument();
    // plain-English "what approving grants" line
    expect(screen.getByText(/Approve →/)).toBeInTheDocument();
    // raw request is still available (collapsed in <details>)
    expect(screen.getByText(/rm -rf \/tmp\/x/)).toBeInTheDocument();
    // pending count in the sub-header
    expect(
      screen.getByText(/1 pending — an agent is blocked/),
    ).toBeInTheDocument();
  });

  it("explains an earned-autonomy ratchet promotion in human terms", async () => {
    mockApi().approvals.mockResolvedValue(
      approvals({
        lab: [
          labApproval({
            tool: "authz_ratchet_promote",
            capability: "authz.ratchet.promote",
            side_effect: "write_local",
            actor: "comms",
            args: { clean_streak: 68 },
          }),
        ],
      }),
    );
    renderView(<ApprovalInbox />);

    expect(await screen.findByText(/autonomy promotion/)).toBeInTheDocument();
    expect(screen.getByText(/68 actions in a row/)).toBeInTheDocument();
    // the "what approving grants" explanation is present
    expect(screen.getByText(/Approve →/)).toBeInTheDocument();
  });

  it("approve calls resolveApproval(id, true) with no note", async () => {
    mockApi().approvals.mockResolvedValue(approvals({ lab: [labApproval()] }));
    renderView(<ApprovalInbox />);

    await user().click(await screen.findByRole("button", { name: "approve" }));

    await waitFor(() =>
      expect(mockApi().resolveApproval).toHaveBeenCalledWith(
        7,
        true,
        undefined,
      ),
    );
  });

  it("deny prompts for a note and passes it to resolveApproval(id, false, note)", async () => {
    mockApi().approvals.mockResolvedValue(approvals({ lab: [labApproval()] }));
    stubPrompt("looks dangerous");
    renderView(<ApprovalInbox />);

    await user().click(await screen.findByRole("button", { name: "deny" }));

    await waitFor(() =>
      expect(mockApi().resolveApproval).toHaveBeenCalledWith(
        7,
        false,
        "looks dangerous",
      ),
    );
  });

  it("loom-lane approve steers the substrate run, not the broker endpoint", async () => {
    mockApi().approvals.mockResolvedValue(
      approvals({ loom: [loomApproval()] }),
    );
    renderView(<ApprovalInbox />);

    // "delete row?" identifies the loom card; its approve button steers.
    expect(await screen.findByText("delete row?")).toBeInTheDocument();
    await user().click(screen.getByRole("button", { name: "approve" }));

    await waitFor(() =>
      expect(mockApi().steer).toHaveBeenCalledWith("run-abc", "approve"),
    );
    expect(mockApi().resolveApproval).not.toHaveBeenCalled();
  });
});
