import { screen, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("./api");

import { ToolCatalog } from "./ToolCatalog";
import type { Prompt, Tool } from "./api";
import { mockApi, renderView, resetApiMocks, user } from "./test-utils";

function tool(over: Partial<Tool> = {}): Tool {
  return {
    name: "fs_read",
    module: "lab.agent.tools.fs",
    side_effect: "read",
    ...over,
  };
}

function prompt(over: Partial<Prompt> = {}): Prompt {
  return {
    name: "coder-system",
    version: "3",
    sha256: "abcdef0123456789aaaa",
    body_len: 812,
    ...over,
  };
}

// ToolCatalog fires both reads via Promise.allSettled — stub both by default.
function stubReads(tools: Tool[], prompts: Prompt[]) {
  mockApi().tools.mockResolvedValue(tools);
  mockApi().prompts.mockResolvedValue(prompts);
}

describe("ToolCatalog", () => {
  beforeEach(() => {
    resetApiMocks();
  });

  it("renders the tool inventory rows and the header count", async () => {
    stubReads(
      [
        tool(),
        tool({
          name: "shell_exec",
          module: "lab.agent.tools.shell",
          side_effect: "irreversible",
        }),
      ],
      [],
    );
    renderView(<ToolCatalog />);

    expect(await screen.findByText("fs_read")).toBeInTheDocument();
    expect(screen.getByText("shell_exec")).toBeInTheDocument();
    expect(screen.getByText("lab.agent.tools.fs")).toBeInTheDocument();
    expect(screen.getByText(/2\s*tools/)).toBeInTheDocument();
  });

  it("warns when an irreversible-class tool is in the catalog", async () => {
    stubReads([tool({ name: "shell_exec", side_effect: "irreversible" })], []);
    renderView(<ToolCatalog />);

    expect(
      await screen.findByText(/1 irreversible-class tool .* highlighted below/),
    ).toBeInTheDocument();
  });

  it("the side-effect filter narrows the table to the chosen class", async () => {
    stubReads(
      [
        tool({ name: "fs_read", side_effect: "read" }),
        tool({ name: "shell_exec", side_effect: "irreversible" }),
      ],
      [],
    );
    renderView(<ToolCatalog />);

    await screen.findByText("fs_read");
    // filter down to the read class → shell_exec drops out
    await user().click(screen.getByRole("button", { name: /^read ·/ }));

    expect(screen.getByText("fs_read")).toBeInTheDocument();
    expect(screen.queryByText("shell_exec")).toBeNull();
  });

  it("renders the prompt registry when it has entries", async () => {
    stubReads([tool()], [prompt()]);
    renderView(<ToolCatalog />);

    expect(await screen.findByText("coder-system")).toBeInTheDocument();
    // sha is shortened to 12 chars in the cell
    expect(screen.getByText("abcdef012345")).toBeInTheDocument();
    expect(screen.getByText("812")).toBeInTheDocument();
  });

  it("shows the empty prompt-registry message when it is empty", async () => {
    stubReads([tool()], []);
    renderView(<ToolCatalog />);

    expect(
      await screen.findByText(/the prompt registry is empty/),
    ).toBeInTheDocument();
  });

  it("degrades with a note when one of the two pulls rejects", async () => {
    // allSettled: tools rejects, prompts resolves → tools empty + degraded note
    mockApi().tools.mockRejectedValue(new Error("tools: 500"));
    mockApi().prompts.mockResolvedValue([prompt()]);
    renderView(<ToolCatalog />);

    // the surviving prompt still renders
    expect(await screen.findByText("coder-system")).toBeInTheDocument();
    expect(
      screen.getByText(/degraded, showing last snapshot/),
    ).toBeInTheDocument();
    // tools lane is empty (loaded, so no "connecting")
    const emptyTools = screen.getByText("no tools");
    expect(emptyTools).toBeInTheDocument();
    // sanity: the empty marker is in a .empty node, not the table
    expect(within(emptyTools).queryByText("fs_read")).toBeNull();
  });
});
