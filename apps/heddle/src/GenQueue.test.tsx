import { screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("./api");

import { GenQueue } from "./GenQueue";
import type { DiffJob, DiffJobsPage, DiffModel } from "./api";
import { mockApi, renderView, resetApiMocks, user } from "./test-utils";

function model(over: Partial<DiffModel> = {}): DiffModel {
  return {
    id: "sdxl",
    family: null,
    modality: "image",
    params: null,
    quant: null,
    path: null,
    vram_class: null,
    license_id: null,
    commercial_ok: "true",
    revenue_or_mau_gate: null,
    output_rights: null,
    derivative_inherits: false,
    base_model: null,
    jurisdiction_exclusions: [],
    provenance_source: null,
    format: null,
    scanned: true,
    provenance_reviewed: true,
    internal_only: false,
    updated_at: null,
    ...over,
  };
}

function job(over: Partial<DiffJob> = {}): DiffJob {
  return {
    id: 1,
    backend: "diffusers_local",
    model_id: "sdxl",
    seed: null,
    status: "done",
    started_at: "t0",
    finished_at: "t1",
    gpu_lease_held_ms: null,
    error: null,
    cost_usd: null,
    modality: "image",
    prompt: "p",
    run_ref: null,
    ...over,
  };
}

function jobsPage(jobs: DiffJob[]): DiffJobsPage {
  return { jobs, status: null, limit: 100, total: jobs.length, offset: 0 };
}

describe("GenQueue", () => {
  beforeEach(() => {
    resetApiMocks();
    mockApi().diffusionModels.mockResolvedValue([model()]);
    mockApi().diffusionJobs.mockResolvedValue(jobsPage([]));
    mockApi().submitDiffusionJob.mockResolvedValue({
      ok: true,
      job_id: 999,
      status: "queued",
      run_ref: "run-g",
      idempotent_replay: false,
    });
  });

  it("shows the empty state with no jobs", async () => {
    renderView(<GenQueue />);
    expect(
      await screen.findByText(/no generation jobs yet — Phase 2 smoke pending/),
    ).toBeInTheDocument();
  });

  it("renders a job row with its state pill and model", async () => {
    mockApi().diffusionJobs.mockResolvedValue(
      jobsPage([job({ id: 5, status: "running", model_id: "flux" })]),
    );
    renderView(<GenQueue />);

    expect(await screen.findByText("running")).toBeInTheDocument();
    expect(screen.getByText("flux")).toBeInTheDocument();
    expect(screen.getByText("5")).toBeInTheDocument();
  });

  it("gates the model picker by intent (commercial pool vs all)", async () => {
    mockApi().diffusionModels.mockResolvedValue([
      model({ id: "sdxl", commercial_ok: "true", internal_only: false }),
      model({ id: "nsfw-mix", commercial_ok: "false", internal_only: true }),
    ]);
    renderView(<GenQueue />);

    // commercial (default) → only the clean model is offered
    await screen.findByRole("option", { name: "sdxl" });
    expect(screen.queryByRole("option", { name: "nsfw-mix" })).toBeNull();

    // widen to internal → the gated model appears
    await user().selectOptions(
      screen.getByDisplayValue(/commercial \(clean pool\)/),
      "internal",
    );
    expect(
      await screen.findByRole("option", { name: "nsfw-mix" }),
    ).toBeInTheDocument();
  });

  it("submits an optimistic job with size+intent nested in request", async () => {
    renderView(<GenQueue />);
    await screen.findByRole("option", { name: "sdxl" });

    await user().type(
      screen.getByPlaceholderText(/a studio product photo/),
      "a cat astronaut",
    );
    const btn = screen.getByRole("button", { name: "generate" });
    await waitFor(() => expect(btn).toBeEnabled());
    await user().click(btn);

    await waitFor(() =>
      expect(mockApi().submitDiffusionJob).toHaveBeenCalledWith(
        expect.objectContaining({
          prompt: "a cat astronaut",
          backend: "diffusers_local",
          model_id: "sdxl",
          seed: null,
          modality: "image",
          request: { size: "1024x1024", intent: "commercial" },
        }),
      ),
    );
    // the optimistic (pending-visibility) row shows the returned job id
    expect(await screen.findByText("999")).toBeInTheDocument();
    expect(screen.getByText(/pending/)).toBeInTheDocument();
  });

  it("surfaces a 403 as a control-gated (loopback-only) message", async () => {
    mockApi().submitDiffusionJob.mockRejectedValue(new Error("403 Forbidden"));
    renderView(<GenQueue />);
    await screen.findByRole("option", { name: "sdxl" });

    await user().type(
      screen.getByPlaceholderText(/a studio product photo/),
      "test",
    );
    const btn = screen.getByRole("button", { name: "generate" });
    await waitFor(() => expect(btn).toBeEnabled());
    await user().click(btn);

    expect(
      await screen.findByText(/control-gated: generation is loopback-only/),
    ).toBeInTheDocument();
  });
});
