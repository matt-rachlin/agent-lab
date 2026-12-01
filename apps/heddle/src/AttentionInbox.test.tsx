import { screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("./api");
// A card's "go →" button deep-links via navigate(item.link); stub it.
vi.mock("./router", () => ({ navigate: vi.fn() }));

import { AttentionInbox } from "./AttentionInbox";
import type { AttentionItem } from "./api";
import { navigate } from "./router";
import { mockApi, renderView, resetApiMocks, user } from "./test-utils";

function item(over: Partial<AttentionItem> = {}): AttentionItem {
  return {
    kind: "approval",
    urgency: "high",
    summary: "coder is blocked on shell_exec",
    link: "run/run-1",
    ...over,
  };
}

describe("AttentionInbox", () => {
  beforeEach(() => {
    resetApiMocks();
  });

  it("shows the calm empty state once the (empty) queue resolves", async () => {
    mockApi().attention.mockResolvedValue([]);
    renderView(<AttentionInbox />);

    expect(
      await screen.findByText("Nothing needs your attention right now."),
    ).toBeInTheDocument();
  });

  it("renders the triage cards with kind label, urgency and summary", async () => {
    mockApi().attention.mockResolvedValue([
      item(),
      item({
        kind: "kill-switch",
        urgency: "critical",
        summary: "fleet kill-switch engaged",
        link: "queues",
      }),
    ]);
    renderView(<AttentionInbox />);

    expect(
      await screen.findByText("coder is blocked on shell_exec"),
    ).toBeInTheDocument();
    // machine token "kill-switch" is rendered via its human label
    expect(screen.getByText("kill switch")).toBeInTheDocument();
    expect(screen.getByText("fleet kill-switch engaged")).toBeInTheDocument();
    // sub-header counts items + criticals
    expect(
      screen.getByText(/2 items need your attention — 1 critical/),
    ).toBeInTheDocument();
  });

  it("the go button navigates to the item's deep-link", async () => {
    mockApi().attention.mockResolvedValue([item({ link: "run/run-1" })]);
    renderView(<AttentionInbox />);

    await user().click(await screen.findByRole("button", { name: "go →" }));

    expect(navigate).toHaveBeenCalledWith("run/run-1");
  });

  it("an item with no link shows a no-target chip instead of a button", async () => {
    mockApi().attention.mockResolvedValue([
      item({ link: null, summary: "unlinked error" }),
    ]);
    renderView(<AttentionInbox />);

    expect(await screen.findByText("unlinked error")).toBeInTheDocument();
    expect(screen.getByText("no target")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "go →" })).toBeNull();
  });

  it("surfaces the degraded note when the pull fails", async () => {
    mockApi().attention.mockRejectedValue(new Error("indexer offline"));
    renderView(<AttentionInbox />);

    expect(
      await screen.findByText(/degraded, showing last snapshot/),
    ).toBeInTheDocument();
  });
});
