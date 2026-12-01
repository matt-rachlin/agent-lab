import { screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("./api");
// navigate touches window.location.hash; stub it to assert intent only.
vi.mock("./router", () => ({ navigate: vi.fn() }));

import { ChatSwitchboard } from "./ChatSwitchboard";
import type { AgentSpec } from "./api";
import { navigate } from "./router";
import { mockApi, renderView, resetApiMocks, user } from "./test-utils";

function spec(over: Partial<AgentSpec> = {}): AgentSpec {
  return {
    name: "coder",
    version: "1",
    is_default: false,
    model_id: "qwen3.5-9b",
    tools: ["shell_exec", "fs_write"],
    confirm_tools: ["fs_write"],
    max_turns: 12,
    ...over,
  };
}

describe("ChatSwitchboard", () => {
  beforeEach(() => {
    resetApiMocks();
    vi.mocked(navigate).mockClear();
    mockApi().spawn.mockResolvedValue({ run_id: "run-77" });
  });

  it("lists agents and preselects the default spec + its detail", async () => {
    mockApi().agents.mockResolvedValue([
      spec({ name: "researcher", model_id: "kimi" }),
      spec({ name: "coder", is_default: true }),
    ]);
    renderView(<ChatSwitchboard />);

    // both options render with their model id
    expect(
      await screen.findByRole("option", { name: /researcher \(kimi\)/ }),
    ).toBeInTheDocument();
    // the default (coder) is selected, so its spec detail is shown
    expect(await screen.findByText(/model qwen3.5-9b/)).toBeInTheDocument();
    expect(
      screen.getByText(/tools \[shell_exec, fs_write\]/),
    ).toBeInTheDocument();
    expect(screen.getByText(/confirm \[fs_write\]/)).toBeInTheDocument();
  });

  it("falls back to the first agent when none is flagged default", async () => {
    mockApi().agents.mockResolvedValue([
      spec({ name: "first", model_id: "m1" }),
      spec({ name: "second", model_id: "m2" }),
    ]);
    renderView(<ChatSwitchboard />);
    // first agent's detail shown → it is the selected spec
    expect(await screen.findByText(/model m1/)).toBeInTheDocument();
  });

  it("keeps spawn disabled until a goal is typed", async () => {
    mockApi().agents.mockResolvedValue([spec({ is_default: true })]);
    renderView(<ChatSwitchboard />);

    const btn = await screen.findByRole("button", { name: /spawn & open/ });
    expect(btn).toBeDisabled();
    await user().type(screen.getByPlaceholderText(/first message/), "fix bug");
    expect(btn).toBeEnabled();
  });

  it("spawns the selected spec with the stub flag, then routes to its cockpit", async () => {
    mockApi().agents.mockResolvedValue([spec({ is_default: true })]);
    renderView(<ChatSwitchboard />);

    await screen.findByText(/model qwen3.5-9b/);
    await user().type(screen.getByPlaceholderText(/first message/), "fix bug");
    await user().click(screen.getByRole("checkbox")); // stub = true
    await user().click(screen.getByRole("button", { name: /spawn & open/ }));

    await waitFor(() =>
      expect(mockApi().spawn).toHaveBeenCalledWith("coder", "fix bug", true),
    );
    expect(navigate).toHaveBeenCalledWith("run/run-77");
  });

  it("surfaces a load error and never routes", async () => {
    mockApi().agents.mockRejectedValue(new Error("registry down"));
    renderView(<ChatSwitchboard />);
    expect(
      await screen.findByText(/rejected: .*registry down/),
    ).toBeInTheDocument();
    expect(navigate).not.toHaveBeenCalled();
  });

  it("surfaces a spawn rejection without navigating", async () => {
    mockApi().agents.mockResolvedValue([spec({ is_default: true })]);
    mockApi().spawn.mockRejectedValue(new Error("403 loopback only"));
    renderView(<ChatSwitchboard />);

    await screen.findByText(/model qwen3.5-9b/);
    await user().type(screen.getByPlaceholderText(/first message/), "go");
    await user().click(screen.getByRole("button", { name: /spawn & open/ }));

    expect(
      await screen.findByText(/rejected: .*403 loopback only/),
    ).toBeInTheDocument();
    expect(navigate).not.toHaveBeenCalled();
  });
});
