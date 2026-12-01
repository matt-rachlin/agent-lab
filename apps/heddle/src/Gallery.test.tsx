import { screen, waitFor, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("./api");
vi.mock("./router", () => ({ navigate: vi.fn() }));

import { Gallery } from "./Gallery";
import type {
  ArtifactLineage,
  ArtifactScore,
  GalleryArtifact,
  GalleryPage,
} from "./api";
import { navigate } from "./router";
import { mockApi, renderView, resetApiMocks, user } from "./test-utils";

function score(over: Partial<ArtifactScore> = {}): ArtifactScore {
  return {
    metric: "aesthetic",
    value: 0.82,
    judge_model: "clip",
    metric_version: "v1",
    ...over,
  };
}

function art(over: Partial<GalleryArtifact> = {}): GalleryArtifact {
  return {
    id: 1,
    sha256: "abcdef0123456789",
    modality: "image",
    thumb_url: null,
    image_url: null,
    bytes: 2048,
    width: 512,
    height: 512,
    duration: null,
    created_at: "2026-07-21T10:00:00Z",
    run_ref: null,
    exp_slug: null,
    scores: [],
    ...over,
  };
}

function page(
  items: GalleryArtifact[],
  modality: string | null = null,
  modalityCounts?: Record<string, number>,
): GalleryPage {
  const counts: Record<string, number> = modalityCounts ?? {};
  if (!modalityCounts) {
    for (const a of items) counts[a.modality] = (counts[a.modality] ?? 0) + 1;
  }
  return {
    artifacts: items,
    total: items.length,
    limit: 120,
    offset: 0,
    modality,
    modality_counts: counts,
  };
}

const noLineage: ArtifactLineage = {
  artifact_id: 1,
  exists: true,
  parents: [],
  children: [],
};

describe("Gallery", () => {
  beforeEach(() => {
    resetApiMocks();
    vi.mocked(navigate).mockClear();
    mockApi().artifactLineage.mockResolvedValue(noLineage);
  });

  it("shows the empty state when no artifacts exist", async () => {
    mockApi().diffusionGallery.mockResolvedValue(page([]));
    renderView(<Gallery />);
    expect(
      await screen.findByText(/no artifacts yet — Phase 2 smoke pending/),
    ).toBeInTheDocument();
  });

  it("renders a tile per artifact with its modality and top score", async () => {
    mockApi().diffusionGallery.mockResolvedValue(
      page([
        art({ id: 1, exp_slug: "EXP-100", scores: [score({ value: 0.9 })] }),
      ]),
    );
    renderView(<Gallery />);

    // The tile button's accessible name is its content; select it by title.
    const cell = await screen.findByTitle("EXP-100");
    // modality tag renders on both the thumb placeholder and the meta row
    expect(within(cell).getAllByText("image").length).toBeGreaterThan(0);
    // top score pill on the tile
    expect(within(cell).getByText("aesthetic")).toBeInTheDocument();
    expect(within(cell).getByText("0.90")).toBeInTheDocument();
  });

  it("filters the grid by the modality tab (server-side)", async () => {
    const img = art({ id: 1, modality: "image", exp_slug: "IMG" });
    const vid = art({ id: 2, modality: "video", exp_slug: "VID" });
    const counts = { image: 1, video: 1 };
    // Filtering is now server-side: the active tab is passed as the `modality`
    // arg and the server returns the filtered page (with whole-table counts).
    mockApi().diffusionGallery.mockImplementation(
      (_limit?: number, _offset?: number, modality?: string) =>
        Promise.resolve(
          modality === "video"
            ? page([vid], "video", counts)
            : page([img, vid], null, counts),
        ),
    );
    renderView(<Gallery />);

    await screen.findByTitle("IMG");
    expect(screen.getByTitle("VID")).toBeInTheDocument();

    // switch to the video tab (the tab's name carries its "· N" count, which
    // disambiguates it from the video tile button).
    await user().click(screen.getByRole("button", { name: /video ·/ }));
    await waitFor(() => expect(screen.queryByTitle("IMG")).toBeNull());
    expect(screen.getByTitle("VID")).toBeInTheDocument();
    expect(mockApi().diffusionGallery).toHaveBeenCalledWith(
      expect.any(Number),
      0,
      "video",
    );
  });

  it("opens the detail pane on tile click with sha, size and scores", async () => {
    mockApi().diffusionGallery.mockResolvedValue(
      page([
        art({
          id: 42,
          exp_slug: "EXP-D",
          sha256: "deadbeefcafebabe",
          scores: [score({ metric: "clip", value: 0.75 })],
        }),
      ]),
    );
    renderView(<Gallery />);

    await user().click(await screen.findByTitle("EXP-D"));

    expect(await screen.findByText("artifact detail")).toBeInTheDocument();
    expect(screen.getByText("512×512")).toBeInTheDocument();
    // sha is shortened to 10 chars in the detail pane
    expect(screen.getByText("deadbeefca")).toBeInTheDocument();
    expect(mockApi().artifactLineage).toHaveBeenCalledWith(42);
  });

  it("deep-links the workflow trajectory when the artifact has a run_ref", async () => {
    mockApi().diffusionGallery.mockResolvedValue(
      page([art({ id: 7, exp_slug: "EXP-R", run_ref: "run-xyz" })]),
    );
    renderView(<Gallery />);

    await user().click(await screen.findByTitle("EXP-R"));
    await user().click(
      await screen.findByRole("button", { name: /open workflow trajectory/ }),
    );
    expect(navigate).toHaveBeenCalledWith("trajectory/run-xyz");
  });

  it("degrades to the last snapshot and flags it on a fetch error", async () => {
    mockApi().diffusionGallery.mockRejectedValue(new Error("gallery 500"));
    renderView(<Gallery />);
    await waitFor(() =>
      expect(
        screen.getByText(/degraded, showing last snapshot/),
      ).toBeInTheDocument(),
    );
  });
});
