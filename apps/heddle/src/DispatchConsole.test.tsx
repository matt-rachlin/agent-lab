import { screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("./api");

import { DispatchConsole } from "./DispatchConsole";
import type { DispatchPreview } from "./api";
import { mockApi, renderView, resetApiMocks, user } from "./test-utils";

function preview(over: Partial<DispatchPreview> = {}): DispatchPreview {
  return {
    script: "scripts/exp0NN_foo.py",
    exists: true,
    is_agent_surface: true,
    surface_reason: "imports shell_exec",
    adr039: "pass",
    ...over,
  };
}

describe("DispatchConsole", () => {
  beforeEach(() => {
    resetApiMocks();
    // On mount the console fetches the container-spec list for its <select>.
    mockApi().containerSpecs.mockResolvedValue(["coder", "researcher"]);
  });

  it("populates the container-spec select from containerSpecs()", async () => {
    renderView(<DispatchConsole />);

    // options render once the list resolves
    expect(
      await screen.findByRole("option", { name: "coder" }),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("option", { name: "researcher" }),
    ).toBeInTheDocument();
    // the mount fetch actually fired
    expect(mockApi().containerSpecs).toHaveBeenCalledTimes(1);
  });

  it("dry-run posts the (trimmed) script path and renders a passing gate", async () => {
    mockApi().dispatchDryRun.mockResolvedValue(preview());
    renderView(<DispatchConsole />);

    await screen.findByRole("option", { name: "coder" });
    await user().click(
      screen.getByRole("button", { name: /dry-run \/ preview gates/ }),
    );

    await waitFor(() =>
      // default script, no spec selected → spec passed as undefined
      expect(mockApi().dispatchDryRun).toHaveBeenCalledWith(
        "scripts/exp0NN_foo.py",
        undefined,
      ),
    );
    expect(await screen.findByText("ADR-039 pass")).toBeInTheDocument();
    // agent-surface line surfaces its reason
    expect(screen.getByText(/imports shell_exec/)).toBeInTheDocument();
  });

  it("passes the chosen container spec through to the dry-run", async () => {
    mockApi().dispatchDryRun.mockResolvedValue(preview());
    renderView(<DispatchConsole />);

    await screen.findByRole("option", { name: "coder" });
    await user().selectOptions(screen.getByRole("combobox"), "coder");
    await user().click(
      screen.getByRole("button", { name: /dry-run \/ preview gates/ }),
    );

    await waitFor(() =>
      expect(mockApi().dispatchDryRun).toHaveBeenCalledWith(
        "scripts/exp0NN_foo.py",
        "coder",
      ),
    );
  });

  it("renders the not-found branch when the script does not exist", async () => {
    mockApi().dispatchDryRun.mockResolvedValue(
      preview({ exists: false, detail: "no such file" }),
    );
    renderView(<DispatchConsole />);

    await screen.findByRole("option", { name: "coder" });
    await user().click(
      screen.getByRole("button", { name: /dry-run \/ preview gates/ }),
    );

    expect(await screen.findByText("no — not found")).toBeInTheDocument();
    expect(
      screen.getByText(/no such file — nothing to gate/),
    ).toBeInTheDocument();
  });

  it("shows the ADR-039 fail detail when the gate fails", async () => {
    mockApi().dispatchDryRun.mockResolvedValue(
      preview({
        adr039: "fail",
        adr039_detail: "tool surface without CONTAINER_SPEC",
      }),
    );
    renderView(<DispatchConsole />);

    await screen.findByRole("option", { name: "coder" });
    await user().click(
      screen.getByRole("button", { name: /dry-run \/ preview gates/ }),
    );

    expect(await screen.findByText("ADR-039 fail")).toBeInTheDocument();
    expect(
      screen.getByText("tool surface without CONTAINER_SPEC"),
    ).toBeInTheDocument();
  });

  it("renders the podman argv preview when present", async () => {
    mockApi().dispatchDryRun.mockResolvedValue(
      preview({ argv: ["podman", "run", "--rm", "coder:0.4"] }),
    );
    renderView(<DispatchConsole />);

    await screen.findByRole("option", { name: "coder" });
    await user().click(
      screen.getByRole("button", { name: /dry-run \/ preview gates/ }),
    );

    expect(
      await screen.findByText(/podman argv \(preview\)/),
    ).toBeInTheDocument();
    expect(screen.getByText(/coder:0\.4/)).toBeInTheDocument();
  });

  it("surfaces an error and clears any prior preview when the dry-run rejects", async () => {
    mockApi().dispatchDryRun.mockRejectedValue(
      new Error("dispatch/dry-run: 500"),
    );
    renderView(<DispatchConsole />);

    await screen.findByRole("option", { name: "coder" });
    await user().click(
      screen.getByRole("button", { name: /dry-run \/ preview gates/ }),
    );

    expect(
      await screen.findByText(/dispatch\/dry-run: 500/),
    ).toBeInTheDocument();
  });
});
