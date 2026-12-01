import { screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

// Auto-mock the fetch layer: every api.* becomes a vi.fn(). Hoisted above imports.
vi.mock("./api");
// The spec "test-drive" button calls navigate("chat"); stub it so the test
// asserts intent without a real hash navigation.
vi.mock("./router", () => ({ navigate: vi.fn() }));

import { AgentStudio } from "./AgentStudio";
import type { AgentSpec, Body } from "./api";
import { navigate } from "./router";
import { mockApi, renderView, resetApiMocks, user } from "./test-utils";

function body(over: Partial<Body> = {}): Body {
  return {
    name: "coder",
    posture: "required",
    rationale: null,
    max_trust: null,
    requires_verifier_stage: false,
    ...over,
  };
}

function spec(over: Partial<AgentSpec> = {}): AgentSpec {
  return {
    name: "researcher",
    version: "1",
    is_default: true,
    model_id: "qwen3.5-9b",
    tools: ["web_search", "shell_exec"],
    confirm_tools: ["shell_exec"],
    max_turns: 12,
    ...over,
  };
}

// AgentStudio fetches bodies + agents together via Promise.all — stub BOTH or
// the .all rejects and the view degrades to empty.
function stubReads(bodies: Body[], specs: AgentSpec[]) {
  mockApi().bodies.mockResolvedValue(bodies);
  mockApi().agents.mockResolvedValue(specs);
}

describe("AgentStudio", () => {
  beforeEach(() => {
    resetApiMocks();
  });

  it("renders the body registry and spawnable specs with header counts", async () => {
    stubReads([body(), body({ name: "probe", posture: "none" })], [spec()]);
    renderView(<AgentStudio />);

    // body rows
    expect(await screen.findByText("coder")).toBeInTheDocument();
    expect(screen.getByText("probe")).toBeInTheDocument();
    // spec card: name, model (model_id sits inline in .spec-meta with other text)
    expect(screen.getByText("researcher")).toBeInTheDocument();
    expect(
      screen.getByText(/qwen3\.5-9b/, { selector: ".spec-meta" }),
    ).toBeInTheDocument();
    // sub-header reports the counts it fetched
    expect(screen.getByText(/2\s*bodies, 1\s*specs/)).toBeInTheDocument();
  });

  it("confirm-gated tools render with the warning marker", async () => {
    stubReads([body()], [spec()]);
    renderView(<AgentStudio />);

    // shell_exec is in confirm_tools → chip carries the ⚠ marker
    expect(await screen.findByText("shell_exec ⚠")).toBeInTheDocument();
    // web_search is not confirm-gated → plain
    expect(screen.getByText("web_search")).toBeInTheDocument();
  });

  it("posture filter narrows the body table to the chosen posture", async () => {
    stubReads(
      [
        body({ name: "coder", posture: "required" }),
        body({ name: "probe", posture: "none" }),
      ],
      [spec()],
    );
    renderView(<AgentStudio />);

    await screen.findByText("coder");
    // click the "none · 1" filter button
    await user().click(screen.getByRole("button", { name: /^none/ }));

    expect(screen.getByText("probe")).toBeInTheDocument();
    expect(screen.queryByText("coder")).toBeNull();
  });

  it("selecting a body row reveals its detail with the rationale note", async () => {
    stubReads(
      [body({ name: "coder", rationale: "hand-audited probe" })],
      [spec()],
    );
    renderView(<AgentStudio />);

    await user().click(await screen.findByText("coder"));

    expect(await screen.findByText("hand-audited probe")).toBeInTheDocument();
    // the detail pane shows the uncapped trust-ceiling text (unique to detail)
    expect(screen.getByText("— (uncapped)")).toBeInTheDocument();
  });

  it("test-drive on a spec navigates to chat (no spawn here)", async () => {
    stubReads([body()], [spec()]);
    renderView(<AgentStudio />);

    await screen.findByText("researcher");
    await user().click(screen.getByRole("button", { name: /test-drive/ }));

    expect(navigate).toHaveBeenCalledWith("chat");
    expect(mockApi().spawn).not.toHaveBeenCalled();
  });

  it("shows the empty states when nothing is registered", async () => {
    stubReads([], []);
    renderView(<AgentStudio />);

    expect(await screen.findByText("no bodies")).toBeInTheDocument();
    expect(screen.getByText("no specs")).toBeInTheDocument();
  });

  it("degrades to empty when a fetch rejects (never throws into render)", async () => {
    mockApi().bodies.mockRejectedValue(new Error("registry down"));
    mockApi().agents.mockResolvedValue([spec()]);
    renderView(<AgentStudio />);

    // Promise.all rejected → both cleared → both empty states shown
    expect(await screen.findByText("no bodies")).toBeInTheDocument();
    expect(screen.getByText("no specs")).toBeInTheDocument();
  });
});
