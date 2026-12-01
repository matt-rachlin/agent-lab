import { screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("./api");

import { DiffModels } from "./DiffModels";
import type { CommercialOk, DiffModel } from "./api";
import { mockApi, renderView, resetApiMocks } from "./test-utils";

function model(over: Partial<DiffModel> = {}): DiffModel {
  return {
    id: "sdxl-base",
    family: "sdxl",
    modality: "image",
    params: "3.5B",
    quant: null,
    path: null,
    vram_class: "12GB",
    license_id: "openrail++",
    commercial_ok: "true" as CommercialOk,
    revenue_or_mau_gate: null,
    output_rights: null,
    derivative_inherits: false,
    base_model: null,
    jurisdiction_exclusions: [],
    provenance_source: null,
    format: "safetensors",
    scanned: true,
    provenance_reviewed: true,
    internal_only: false,
    updated_at: null,
    ...over,
  };
}

describe("DiffModels", () => {
  beforeEach(() => {
    resetApiMocks();
  });

  it("renders the registry rows (id, family, vram) from api.diffusionModels", async () => {
    mockApi().diffusionModels.mockResolvedValue([
      model({ id: "sdxl-base", family: "sdxl", vram_class: "12GB" }),
    ]);
    const { container } = renderView(<DiffModels />);

    expect(await screen.findByText("sdxl-base")).toBeInTheDocument();
    expect(screen.getByText("sdxl")).toBeInTheDocument();
    expect(screen.getByText("12GB")).toBeInTheDocument();
    expect(container.querySelector("table.fleet")).not.toBeNull();
  });

  it("derives the license badge tier from commercial_ok / gate / internal_only", async () => {
    mockApi().diffusionModels.mockResolvedValue([
      model({ id: "clean", commercial_ok: "true" }), // commercial
      model({ id: "hard-no", commercial_ok: "false" }), // non-commercial
      model({ id: "cond", commercial_ok: "conditional" }), // community
      model({
        id: "gated",
        commercial_ok: "true",
        revenue_or_mau_gate: "1M MAU",
      }), // community (gate)
      model({ id: "internal", commercial_ok: "true", internal_only: true }), // community
    ]);
    const { container } = renderView(<DiffModels />);

    await screen.findByText("clean");

    // Tally derives 1 commercial, 3 community, 1 non-commercial.
    const tally = container.querySelector(".lic-tally") as HTMLElement;
    expect(tally.querySelector(".lic-badge.commercial b")?.textContent).toBe(
      "1",
    );
    expect(tally.querySelector(".lic-badge.community b")?.textContent).toBe(
      "3",
    );
    expect(
      tally.querySelector(".lic-badge.non-commercial b")?.textContent,
    ).toBe("1");

    // "false" is a truthy string — must still land non-commercial, not commercial.
    const rows = container.querySelectorAll("tbody tr");
    const hardNoRow = Array.from(rows).find((r) =>
      r.textContent?.includes("hard-no"),
    );
    expect(
      hardNoRow?.querySelector(".lic-badge.non-commercial"),
    ).not.toBeNull();
  });

  it("shows the empty-registry state when the list is empty", async () => {
    mockApi().diffusionModels.mockResolvedValue([]);
    renderView(<DiffModels />);
    expect(await screen.findByText(/registry empty/)).toBeInTheDocument();
  });

  it("surfaces the degraded note when the pull rejects", async () => {
    mockApi().diffusionModels.mockRejectedValue(new Error("db down"));
    renderView(<DiffModels />);
    expect(
      await screen.findByText(/degraded, showing last snapshot/),
    ).toBeInTheDocument();
  });
});
