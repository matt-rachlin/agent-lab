import { screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("./api");

import { FailureBoard } from "./FailureBoard";
import type { CorpusResult, FailureCluster, FailureClusters } from "./api";
import { mockApi, renderView, resetApiMocks, user } from "./test-utils";

function cluster(over: Partial<FailureCluster> = {}): FailureCluster {
  return {
    signature: "tool:web_search timeout",
    count: 5,
    example: { actor: "researcher", action: "tool:web_search", outcome: null },
    ...over,
  };
}

function clusters(over: Partial<FailureClusters> = {}): FailureClusters {
  return { clusters: [], total: 0, ...over };
}

function corpus(over: Partial<CorpusResult> = {}): CorpusResult {
  return { query: "tool:web_search", total: 0, hits: [], ...over };
}

/** Both sub-views fetch on mount; stub each so neither degrades to an error. */
function stubBoth(fc: FailureClusters, cr: CorpusResult) {
  mockApi().failures.mockResolvedValue(fc);
  mockApi().corpus.mockResolvedValue(cr);
}

describe("FailureBoard", () => {
  beforeEach(() => {
    resetApiMocks();
  });

  it("renders failure clusters ranked biggest-first with the total summary", async () => {
    stubBoth(
      clusters({
        total: 12,
        clusters: [
          cluster({ signature: "small-sig", count: 2 }),
          cluster({ signature: "huge-sig", count: 10 }),
        ],
      }),
      corpus(),
    );
    const { container } = renderView(<FailureBoard />);

    expect(await screen.findByText("huge-sig")).toBeInTheDocument();
    expect(
      screen.getByText(/12 failure-shaped actions across 2 clusters/),
    ).toBeInTheDocument();

    // biggest-first: the 10-count cluster renders above the 2-count one.
    const sigs = container.querySelectorAll(".fb-sig");
    expect(sigs[0].textContent).toBe("huge-sig");
    expect(sigs[1].textContent).toBe("small-sig");
  });

  it("shows the healthy empty state when there are no clusters", async () => {
    stubBoth(clusters({ clusters: [], total: 0 }), corpus());
    renderView(<FailureBoard />);
    expect(await screen.findByText(/the fleet is healthy/)).toBeInTheDocument();
  });

  it("surfaces the clustering error without breaking the corpus pane", async () => {
    mockApi().failures.mockRejectedValue(new Error("cluster boom"));
    mockApi().corpus.mockResolvedValue(corpus());
    renderView(<FailureBoard />);
    expect(await screen.findByText(/cluster boom/)).toBeInTheDocument();
  });

  it("runs the debounced default corpus query and renders hits", async () => {
    stubBoth(
      clusters(),
      corpus({
        query: "tool:web_search",
        total: 1,
        hits: [
          {
            id: 1,
            actor: "researcher",
            action: "tool:web_search geopolitics",
            outcome: "denied",
            created_at: "2026-07-20T10:00:00Z",
          },
        ],
      }),
    );
    renderView(<FailureBoard />);

    // 300ms debounce → resolves well within waitFor's default window.
    expect(
      await screen.findByText("tool:web_search geopolitics"),
    ).toBeInTheDocument();
    expect(mockApi().corpus).toHaveBeenCalledWith("tool:web_search");
    // outcome pill rendered
    expect(screen.getByText("denied")).toBeInTheDocument();
  });

  it("refetches the corpus when the query changes", async () => {
    stubBoth(clusters(), corpus());
    renderView(<FailureBoard />);

    const input = await screen.findByPlaceholderText(/search action \/ actor/);
    await user().clear(input);
    await user().type(input, "oom");

    await waitFor(() =>
      expect(mockApi().corpus).toHaveBeenLastCalledWith("oom"),
    );
  });

  it("clearing the query returns to the type-a-query prompt (no blank pull)", async () => {
    stubBoth(clusters(), corpus());
    renderView(<FailureBoard />);

    const input = await screen.findByPlaceholderText(/search action \/ actor/);
    await user().clear(input);

    expect(await screen.findByText(/type a query to mine/)).toBeInTheDocument();
    // an empty query never hits the server with ""
    expect(mockApi().corpus).not.toHaveBeenCalledWith("");
  });
});
