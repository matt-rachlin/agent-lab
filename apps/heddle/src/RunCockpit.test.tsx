import { screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("./api");

import { RunCockpit } from "./RunCockpit";
import type { RunDetail, RunEvent } from "./api";
import { mockApi, renderView, resetApiMocks, user } from "./test-utils";

function ev(over: Partial<RunEvent> = {}): RunEvent {
  return {
    id: "e1",
    seq: 1,
    type: "runs.MessageEmitted",
    source: "agent",
    timestamp: "2026-07-21T10:00:00Z",
    caused_by: null,
    payload: { text: "hello world" },
    ...over,
  };
}

function detail(over: Partial<RunDetail["state"]> = {}): RunDetail {
  return {
    run_id: "run-xyz",
    state: {
      status: "running",
      agent: "coder",
      goal: "fix the bug",
      event_count: 1,
      messages: [{ role: "user", text: "please fix" }],
      awaiting_confirmation: false,
      confirmation_prompt: null,
      ...over,
    },
    aggregates: {},
    events: [ev()],
  };
}

describe("RunCockpit", () => {
  beforeEach(() => {
    resetApiMocks();
    mockApi().steer.mockResolvedValue({
      command_id: "cmd-abcd1234",
      kind: "pause",
    });
  });

  it("shows the loading state until the run detail resolves", () => {
    // a promise that never settles keeps the cockpit in its loading branch
    mockApi().runDetail.mockReturnValue(new Promise<RunDetail>(() => {}));
    renderView(<RunCockpit runId="run-xyz" />);
    expect(screen.getByText("loading…")).toBeInTheDocument();
  });

  it("renders the run header, event log and conversation", async () => {
    mockApi().runDetail.mockResolvedValue(detail());
    renderView(<RunCockpit runId="run-xyz" />);

    expect(await screen.findByText("coder")).toBeInTheDocument();
    expect(screen.getByText("running")).toBeInTheDocument();
    expect(screen.getByText(/fix the bug/)).toBeInTheDocument();
    // event log summary + conversation message both render
    expect(screen.getByText("hello world")).toBeInTheDocument();
    expect(screen.getByText("please fix")).toBeInTheDocument();
  });

  it("surfaces an error when the run cannot be fetched", async () => {
    mockApi().runDetail.mockRejectedValue(new Error("unknown run"));
    renderView(<RunCockpit runId="run-xyz" />);
    expect(await screen.findByText(/unknown run/)).toBeInTheDocument();
  });

  it("a steer button posts the command and shows the published receipt", async () => {
    mockApi().runDetail.mockResolvedValue(detail());
    renderView(<RunCockpit runId="run-xyz" />);

    await screen.findByText("coder");
    await user().click(screen.getByRole("button", { name: "pause" }));

    await waitFor(() =>
      expect(mockApi().steer).toHaveBeenCalledWith(
        "run-xyz",
        "pause",
        undefined,
        undefined,
      ),
    );
    expect(
      await screen.findByText(/published pause \(cmd-abcd\)/),
    ).toBeInTheDocument();
  });

  it("hides approve/deny until the run is awaiting confirmation", async () => {
    mockApi().runDetail.mockResolvedValue(detail());
    renderView(<RunCockpit runId="run-xyz" />);
    await screen.findByText("coder");
    expect(screen.queryByRole("button", { name: "approve" })).toBeNull();
  });

  it("reveals approve/deny and the banner when awaiting confirmation", async () => {
    mockApi().runDetail.mockResolvedValue(
      detail({
        awaiting_confirmation: true,
        confirmation_prompt: "delete the table?",
      }),
    );
    renderView(<RunCockpit runId="run-xyz" />);

    expect(
      await screen.findByText(/AWAITING CONFIRMATION/),
    ).toBeInTheDocument();
    expect(screen.getByText(/delete the table\?/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "approve" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "deny" })).toBeInTheDocument();
  });
});
