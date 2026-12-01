import { screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("./api");
// The fork-result actions call router.navigate; stub it.
vi.mock("./router", () => ({ navigate: vi.fn() }));

import { RunDiff } from "./RunDiff";
import type { ForkResult, RunDiff as RunDiffData } from "./api";
import { navigate } from "./router";
import {
  mockApi,
  renderView,
  resetApiMocks,
  stubConfirm,
  user,
} from "./test-utils";

function diffData(over: Partial<RunDiffData> = {}): RunDiffData {
  return {
    run_a: "run-a",
    run_b: "run-b",
    len_a: 2,
    len_b: 2,
    entries: [
      {
        index: 0,
        kind: "same",
        type: "MessageEmitted",
        a_seq: 1,
        b_seq: 1,
        detail: "",
        snippet: "hello",
      },
      {
        index: 1,
        kind: "changed",
        type: "ToolRequested",
        a_seq: 2,
        b_seq: 2,
        detail: "shell_exec",
        snippet: "ls vs pwd",
      },
    ],
    counts: { same: 1, changed: 1, only_in_a: 0, only_in_b: 0 },
    identical: false,
    divergence: { index: 1, kind: "changed", a_seq: 2, b_seq: 2 },
    tokens_a: 100,
    tokens_b: 120,
    token_delta: 20,
    models_a: [],
    models_b: [],
    model_deltas: [],
    message_divergences: 0,
    tool_divergences: 1,
    llm_divergences: 0,
    ...over,
  };
}

const forkResult: ForkResult = {
  ok: true,
  forked_run_id: "run-forked",
  parent: "run-a",
  at_seq: 5,
};

describe("RunDiff", () => {
  beforeEach(() => {
    resetApiMocks();
  });

  it("renders both the diff and fork panels with a disabled diff button", () => {
    renderView(<RunDiff />);
    expect(screen.getByText("diff two runs")).toBeInTheDocument();
    expect(
      screen.getByText("fork a run (what-if intervention)"),
    ).toBeInTheDocument();
    // diff is disabled until both run ids are entered
    expect(screen.getByRole("button", { name: "diff" })).toBeDisabled();
  });

  it("diffs two runs and renders the summary + aligned entries", async () => {
    mockApi().diff.mockResolvedValue(diffData());
    renderView(<RunDiff />);

    await user().type(screen.getByLabelText("run id A"), "run-a");
    await user().type(screen.getByLabelText("run id B"), "run-b");
    await user().click(screen.getByRole("button", { name: "diff" }));

    await waitFor(() =>
      expect(mockApi().diff).toHaveBeenCalledWith("run-a", "run-b"),
    );
    // summary chips + divergence callout + token delta
    expect(await screen.findByText("same 1")).toBeInTheDocument();
    expect(screen.getByText("changed 1")).toBeInTheDocument();
    expect(
      screen.getByText(/diverges @ index 1 \(changed\)/),
    ).toBeInTheDocument();
    // an aligned entry row snippet
    expect(screen.getByText(/ls vs pwd/)).toBeInTheDocument();
  });

  it("shows a friendly note when a diff 404s (no events to align)", async () => {
    mockApi().diff.mockRejectedValue(new Error("/api/diff: 404"));
    renderView(<RunDiff />);

    await user().type(screen.getByLabelText("run id A"), "run-a");
    await user().type(screen.getByLabelText("run id B"), "run-b");
    await user().click(screen.getByRole("button", { name: "diff" }));

    expect(
      await screen.findByText(/has no events in the log/),
    ).toBeInTheDocument();
  });

  it("refuses to fork on an invalid seq (no api call)", async () => {
    renderView(<RunDiff />);

    await user().type(screen.getByLabelText("run id to fork"), "run-a");
    // leave seq empty → NaN
    await user().click(screen.getByRole("button", { name: "fork" }));

    expect(
      await screen.findByText(/Enter a run id and a non-negative seq/),
    ).toBeInTheDocument();
    expect(mockApi().fork).not.toHaveBeenCalled();
  });

  it("forks for real (confirm=true) and shows the receipt", async () => {
    mockApi().fork.mockResolvedValue(forkResult);
    stubConfirm(true);
    renderView(<RunDiff />);

    await user().type(screen.getByLabelText("run id to fork"), "run-a");
    await user().type(screen.getByLabelText("fork at seq"), "5");
    await user().click(screen.getByRole("button", { name: "fork" }));

    await waitFor(() =>
      expect(mockApi().fork).toHaveBeenCalledWith("run-a", 5),
    );
    expect(await screen.findByText(/forked → run-forked/)).toBeInTheDocument();
  });

  it("does NOT fork when the confirm dialog is dismissed", async () => {
    stubConfirm(false);
    renderView(<RunDiff />);

    await user().type(screen.getByLabelText("run id to fork"), "run-a");
    await user().type(screen.getByLabelText("fork at seq"), "5");
    await user().click(screen.getByRole("button", { name: "fork" }));

    await waitFor(() => expect(window.confirm).toHaveBeenCalled());
    expect(mockApi().fork).not.toHaveBeenCalled();
  });

  it("opens the forked run in the cockpit from the receipt actions", async () => {
    mockApi().fork.mockResolvedValue(forkResult);
    stubConfirm(true);
    renderView(<RunDiff />);

    await user().type(screen.getByLabelText("run id to fork"), "run-a");
    await user().type(screen.getByLabelText("fork at seq"), "5");
    await user().click(screen.getByRole("button", { name: "fork" }));

    await user().click(
      await screen.findByRole("button", { name: /open cockpit/ }),
    );
    expect(navigate).toHaveBeenCalledWith("run/run-forked");
  });
});
