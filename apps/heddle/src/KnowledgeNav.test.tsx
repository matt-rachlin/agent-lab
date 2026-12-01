import { screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("./api");

import { KnowledgeNav } from "./KnowledgeNav";
import type { Finding, Scoreboard } from "./api";
import { mockApi, renderView, resetApiMocks, user } from "./test-utils";

function finding(over: Partial<Finding> = {}): Finding {
  return {
    slug: "F-001-thing",
    claim: "the thing holds",
    confidence: "high",
    source_exp: 42,
    status: "logged",
    created_at: "2026-07-20T10:00:00Z",
    superseded_by: null,
    min_trust_seen: "verified",
    mlflow_run_id: null,
    ...over,
  };
}

function board(over: Partial<Scoreboard> = {}): Scoreboard {
  return {
    by_status: { logged: 3, superseded: 1 },
    by_trust: { raw: 2, verified: 1, finding: 1 },
    ladder: ["raw", "checked", "verified", "finding"],
    ...over,
  };
}

/** Both pulls resolve (the view uses Promise.allSettled). */
function stubBoth(findings: Finding[], sb: Scoreboard) {
  mockApi().findings.mockResolvedValue(findings);
  mockApi().scoreboard.mockResolvedValue(sb);
}

describe("KnowledgeNav", () => {
  beforeEach(() => {
    resetApiMocks();
  });

  it("renders findings rows plus the scoreboard and trust-ladder rollups", async () => {
    stubBoth(
      [finding({ slug: "F-010-a", claim: "claim A", source_exp: 7 })],
      board(),
    );
    const { container } = renderView(<KnowledgeNav />);

    expect(await screen.findByText("F-010-a")).toBeInTheDocument();
    expect(screen.getByText("claim A")).toBeInTheDocument();
    // source_exp rendered as EXP-<n>
    expect(screen.getByText("EXP-7")).toBeInTheDocument();
    // scoreboard by-status tiles + trust-ladder rungs from api.scoreboard
    expect(container.querySelector(".stat-row")).not.toBeNull();
    expect(container.querySelectorAll(".kn-rung").length).toBe(4);
  });

  it("newest-first ordering by created_at", async () => {
    stubBoth(
      [
        finding({ slug: "F-old", created_at: "2026-01-01T00:00:00Z" }),
        finding({ slug: "F-new", created_at: "2026-07-01T00:00:00Z" }),
      ],
      board(),
    );
    const { container } = renderView(<KnowledgeNav />);

    await screen.findByText("F-new");
    const slugCells = container.querySelectorAll(
      "tbody tr td.mono-dim:first-child",
    );
    expect(slugCells[0].textContent).toBe("F-new");
    expect(slugCells[1].textContent).toBe("F-old");
  });

  it("filters findings by status", async () => {
    stubBoth(
      [
        finding({ slug: "F-logged", status: "logged" }),
        finding({ slug: "F-super", status: "superseded" }),
      ],
      board(),
    );
    renderView(<KnowledgeNav />);

    await screen.findByText("F-logged");
    // filter buttons carry "status · count"; click superseded
    await user().click(screen.getByRole("button", { name: /superseded · 1/ }));

    expect(screen.queryByText("F-logged")).not.toBeInTheDocument();
    expect(screen.getByText("F-super")).toBeInTheDocument();
  });

  it("dims a superseded finding and shows its successor pointer", async () => {
    stubBoth(
      [
        finding({
          slug: "F-dead",
          status: "logged",
          superseded_by: "F-live",
        }),
      ],
      board(),
    );
    const { container } = renderView(<KnowledgeNav />);

    await screen.findByText("F-dead");
    expect(container.querySelector("tr.kn-superseded")).not.toBeNull();
    expect(screen.getByText("→ F-live")).toBeInTheDocument();
  });

  it("surfaces the degraded note when one pull rejects", async () => {
    mockApi().findings.mockResolvedValue([finding()]);
    mockApi().scoreboard.mockRejectedValue(new Error("no board"));
    renderView(<KnowledgeNav />);

    expect(
      await screen.findByText(/degraded, showing last snapshot/),
    ).toBeInTheDocument();
  });

  it("shows the empty findings state", async () => {
    stubBoth([], board());
    renderView(<KnowledgeNav />);
    // wait for the pull to settle, then assert the empty table state
    expect(await screen.findByText("no findings")).toBeInTheDocument();
  });
});
