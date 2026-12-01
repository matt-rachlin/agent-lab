import { screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("./api");

import { GpuModels } from "./GpuModels";
import type { GpuStatus } from "./api";
import { mockApi, renderView, resetApiMocks, user } from "./test-utils";

function gpuStatus(over: Partial<GpuStatus> = {}): GpuStatus {
  return {
    gpu: {
      smi: {
        util_pct: 42,
        mem_used_mb: 6144,
        mem_total_mb: 12288,
        temp_c: 55,
        power_w: 210,
      },
      summary: {
        used_mb: 6144,
        free_mb: 6144,
        total_mb: 12288,
        busy_at_2gb_threshold: true,
        lease_held: true,
        lease_holder: "sweep-42",
        lease_ttl_sec: 120,
        lease_vram_threshold_mb: 2048,
        ollama_loaded: ["qwen3.5-9b"],
      },
    },
    models: {
      ollama_loaded: ["qwen3.5-9b"],
      ollama_tags: ["qwen3.5-9b", "gemma3-12b"],
      llama_swap: ["gpt-oss-20b-local"],
      litellm: ["claude-opus"],
    },
    ...over,
  };
}

describe("GpuModels", () => {
  beforeEach(() => {
    resetApiMocks();
  });

  it("shows the connecting state until the first gpu snapshot resolves", () => {
    mockApi().gpu.mockReturnValue(new Promise<GpuStatus>(() => {}));
    renderView(<GpuModels />);
    expect(screen.getByText("connecting…")).toBeInTheDocument();
  });

  it("renders the VRAM meter, stat tiles, lease and loaded models", async () => {
    mockApi().gpu.mockResolvedValue(gpuStatus());
    renderView(<GpuModels />);

    // VRAM meter: 6.0 / 12.0 GB
    expect(await screen.findByText(/6\.0 \/ 12\.0 GB/)).toBeInTheDocument();
    // stat tiles
    expect(screen.getByText("42%")).toBeInTheDocument();
    expect(screen.getByText("55°C")).toBeInTheDocument();
    expect(screen.getByText("210 W")).toBeInTheDocument();
    // lease holder surfaced
    expect(screen.getByText("sweep-42")).toBeInTheDocument();
    // loaded models roster (deduped union) + resident count
    expect(screen.getByText("loaded · 1 resident")).toBeInTheDocument();
    expect(screen.getAllByText("qwen3.5-9b").length).toBeGreaterThan(0);
  });

  it("shows the idle state when no models are resident", async () => {
    mockApi().gpu.mockResolvedValue(
      gpuStatus({
        gpu: {
          smi: gpuStatus().gpu.smi,
          summary: { ...gpuStatus().gpu.summary, ollama_loaded: [] },
        },
        models: {
          ollama_loaded: [],
          ollama_tags: [],
          llama_swap: [],
          litellm: [],
        },
      }),
    );
    renderView(<GpuModels />);
    expect(
      await screen.findByText("no models resident — VRAM idle"),
    ).toBeInTheDocument();
  });

  it("filters the model catalog by the search query", async () => {
    mockApi().gpu.mockResolvedValue(gpuStatus());
    renderView(<GpuModels />);

    // gemma is in the ollama-tags catalog before filtering
    expect(await screen.findByText("gemma3-12b")).toBeInTheDocument();

    await user().type(screen.getByPlaceholderText("filter models…"), "gpt-oss");

    // the gpt-oss llama-swap entry survives; the gemma tag is filtered out
    expect(screen.getByText("gpt-oss-20b-local")).toBeInTheDocument();
    expect(screen.queryByText("gemma3-12b")).toBeNull();
  });
});
