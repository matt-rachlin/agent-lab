import { beforeEach, describe, expect, it, vi } from "vitest";

// api.ts is the jget/jpost fetch client + the typed api.* surface. It is tested
// directly (not through a view): mock the global `fetch`, call an api method, and
// assert it (a) built the right URL + HTTP method + body, (b) parsed the JSON
// envelope, and (c) surfaced an HTTP error on a non-2xx.

import { api } from "./api";

// A minimal Response-shaped stub. `json()` returns `body`; ok/status control the
// error branch in jget (throw on !ok) and jpost (prefer body.detail on !ok).
function res(body: unknown, ok = true, status = 200): Response {
  return {
    ok,
    status,
    json: async () => body,
  } as Response;
}

let fetchMock: ReturnType<typeof vi.fn>;

beforeEach(() => {
  fetchMock = vi.fn();
  vi.stubGlobal("fetch", fetchMock);
});

/** The [url, init] pair fetch was called with on invocation `i`. */
function callArgs(i = 0): [string, RequestInit | undefined] {
  const c = fetchMock.mock.calls[i] as [string, RequestInit | undefined];
  return c;
}

describe("jget (via api reads)", () => {
  it("builds a GET URL with an encoded path arg and parses the JSON body", async () => {
    fetchMock.mockResolvedValue(res({ run_id: "a/b", state: {} }));
    const out = await api.runDetail("a/b");

    const [url, init] = callArgs();
    expect(url).toBe("/api/runs/a%2Fb");
    // jget passes no init → a plain GET
    expect(init).toBeUndefined();
    expect(out).toEqual({ run_id: "a/b", state: {} });
  });

  it("throws `${url}: ${status}` when the response is not ok", async () => {
    fetchMock.mockResolvedValue(res(null, false, 404));
    await expect(api.agents()).rejects.toThrow("/api/agents: 404");
  });

  it("omits an empty query string but appends set params (actions)", async () => {
    fetchMock.mockResolvedValue(res([]));
    await api.actions();
    expect(callArgs()[0]).toBe("/api/actions");

    fetchMock.mockResolvedValue(res([]));
    await api.actions("coder", "denied");
    expect(callArgs(1)[0]).toBe("/api/actions?actor=coder&outcome=denied");
  });

  it("maps camelCase opts to snake_case query params (cost)", async () => {
    fetchMock.mockResolvedValue(res({}));
    await api.cost({ groupBy: "agent", windowHours: 24 });
    expect(callArgs()[0]).toBe("/api/cost?group_by=agent&window_hours=24");
  });

  it("emits only the flags that are set, in declared order (audit)", async () => {
    fetchMock.mockResolvedValue(res({}));
    await api.audit({ limit: 5, errorsOnly: true });
    expect(callArgs()[0]).toBe("/api/audit?limit=5&errors_only=true");
  });

  it("joins the actors filter with commas (behavior)", async () => {
    fetchMock.mockResolvedValue(res({}));
    await api.behavior(["a", "b"]);
    expect(callArgs()[0]).toBe("/api/behavior?actors=a,b");

    fetchMock.mockResolvedValue(res({}));
    await api.behavior();
    expect(callArgs(1)[0]).toBe("/api/behavior");
  });

  it("adds deployed_only only when true (agentFleet)", async () => {
    fetchMock.mockResolvedValue(res({ targets: [], counts: {} }));
    await api.agentFleet(true);
    expect(callArgs()[0]).toBe("/api/agent-fleet?deployed_only=true");

    fetchMock.mockResolvedValue(res({ targets: [], counts: {} }));
    await api.agentFleet();
    expect(callArgs(1)[0]).toBe("/api/agent-fleet");
  });

  it("builds the paged diffusion URLs with limit/offset/modality", async () => {
    fetchMock.mockResolvedValue(
      res({ jobs: [], status: null, limit: 50, total: 0, offset: 0 }),
    );
    await api.diffusionJobs("running", 50);
    expect(callArgs()[0]).toBe(
      "/api/diffusion/jobs?limit=50&offset=0&status=running",
    );

    fetchMock.mockResolvedValue(
      res({ artifacts: [], total: 0, limit: 10, offset: 5, modality: "image" }),
    );
    await api.diffusionGallery(10, 5, "image");
    expect(callArgs(1)[0]).toBe(
      "/api/diffusion/gallery?limit=10&offset=5&modality=image",
    );
  });
});

describe("jpost (via api writes)", () => {
  it("sends a JSON POST with the content-type header and stringified body", async () => {
    fetchMock.mockResolvedValue(res({ run_id: "r1" }));
    const out = await api.spawn("coder", "hello", true);

    const [url, init] = callArgs();
    expect(url).toBe("/api/runs");
    expect(init?.method).toBe("POST");
    expect((init?.headers as Record<string, string>)["content-type"]).toBe(
      "application/json",
    );
    expect(JSON.parse(init?.body as string)).toEqual({
      spec: "coder",
      input: "hello",
      stub: true,
    });
    expect(out).toEqual({ run_id: "r1" });
  });

  it("defaults steer's payload to {} and drops an undefined message", async () => {
    fetchMock.mockResolvedValue(res({ command_id: "c1", kind: "pause" }));
    await api.steer("run-1", "pause");

    const [url, init] = callArgs();
    expect(url).toBe("/api/runs/run-1/steer");
    // JSON.stringify drops `message: undefined` entirely
    expect(JSON.parse(init?.body as string)).toEqual({
      kind: "pause",
      payload: {},
    });
  });

  it("maps the killswitch opts to the snake_case wire body with defaults", async () => {
    fetchMock.mockResolvedValue(res({ reason: "x", outcomes: [] }));
    await api.fleetKillswitch({ reason: "runaway" });

    expect(JSON.parse(callArgs()[1]?.body as string)).toEqual({
      reason: "runaway",
      actor: "human",
      deployed_only: false,
      dry_run: false,
      confirm: false,
    });
  });

  it("prefers the body's `detail` field for the error message on !ok", async () => {
    fetchMock.mockResolvedValue(res({ detail: "loopback only" }, false, 403));
    await expect(api.spawn("coder", "hi", false)).rejects.toThrow(
      "loopback only",
    );
  });

  it("falls back to `${url}: ${status}` when the error body has no detail", async () => {
    fetchMock.mockResolvedValue(res({}, false, 500));
    await expect(api.spawn("coder", "hi", false)).rejects.toThrow(
      "/api/runs: 500",
    );
  });

  it("tolerates a non-JSON error body (json() rejects) and still throws", async () => {
    fetchMock.mockResolvedValue({
      ok: false,
      status: 502,
      json: async () => {
        throw new Error("not json");
      },
    } as unknown as Response);
    await expect(api.spawn("coder", "hi", false)).rejects.toThrow(
      "/api/runs: 502",
    );
  });
});
