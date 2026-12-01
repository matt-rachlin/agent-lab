import { screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("./api");

import { PipelineBuilder } from "./PipelineBuilder";
import type { Pipeline } from "./api";
import { mockApi, renderView, resetApiMocks } from "./test-utils";

function pipeline(over: Partial<Pipeline> = {}): Pipeline {
  return { name: "code-review", stages: null, description: null, ...over };
}

describe("PipelineBuilder", () => {
  beforeEach(() => {
    resetApiMocks();
  });

  it("renders the pipeline catalog with name and description", async () => {
    mockApi().pipelines.mockResolvedValue([
      pipeline({ name: "code-review", description: "review a diff" }),
      pipeline({ name: "deep-research" }),
    ]);
    renderView(<PipelineBuilder />);

    expect(await screen.findByText("code-review")).toBeInTheDocument();
    expect(screen.getByText("review a diff")).toBeInTheDocument();
    expect(screen.getByText("deep-research")).toBeInTheDocument();
  });

  it("renders the stage chain when stages are introspectable", async () => {
    mockApi().pipelines.mockResolvedValue([
      pipeline({ name: "survey", stages: ["gather", "synthesize", "cite"] }),
    ]);
    renderView(<PipelineBuilder />);

    expect(await screen.findByText("gather")).toBeInTheDocument();
    expect(screen.getByText("synthesize")).toBeInTheDocument();
    expect(screen.getByText("cite")).toBeInTheDocument();
  });

  it("shows the sealed-container note when a pipeline has no stages", async () => {
    mockApi().pipelines.mockResolvedValue([pipeline({ stages: null })]);
    renderView(<PipelineBuilder />);

    expect(
      await screen.findByText(/stages not introspectable yet/),
    ).toBeInTheDocument();
  });

  it("shows the empty state when the catalog is empty", async () => {
    mockApi().pipelines.mockResolvedValue([]);
    renderView(<PipelineBuilder />);

    expect(await screen.findByText("no pipelines")).toBeInTheDocument();
  });

  it("surfaces the degraded note when the pull fails", async () => {
    mockApi().pipelines.mockRejectedValue(new Error("pipelines: 503"));
    renderView(<PipelineBuilder />);

    expect(
      await screen.findByText(/degraded, showing last snapshot/),
    ).toBeInTheDocument();
  });
});
