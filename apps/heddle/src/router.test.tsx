import { render, screen } from "@testing-library/react";
import { act } from "react";
import { afterEach, beforeEach, describe, expect, it } from "vitest";

// router.ts is the hash-route parse/navigate layer (design §3.4 — every entity is
// a URL). Tested directly against window.location.hash: navigate writes it,
// parseHash reads it, and useRoute tracks it across hashchange.

import { navigate, parseHash, useRoute } from "./router";

beforeEach(() => {
  // Start every test from a clean hash so parseHash's default is observable.
  window.location.hash = "";
});

afterEach(() => {
  window.location.hash = "";
});

describe("parseHash", () => {
  it("defaults to the fleet view with no arg on an empty hash", () => {
    window.location.hash = "";
    expect(parseHash()).toEqual({ view: "fleet", arg: undefined });
  });

  it("splits view and single-segment arg", () => {
    window.location.hash = "#/run/abc123";
    expect(parseHash()).toEqual({ view: "run", arg: "abc123" });
  });

  it("keeps a multi-segment arg intact (join on /)", () => {
    window.location.hash = "#/run/a/b/c";
    expect(parseHash()).toEqual({ view: "run", arg: "a/b/c" });
  });

  it("treats a bare view (no arg) as arg-undefined", () => {
    window.location.hash = "#/approvals";
    expect(parseHash()).toEqual({ view: "approvals", arg: undefined });
  });

  it("tolerates a hash missing the leading slash", () => {
    window.location.hash = "#chat";
    expect(parseHash()).toEqual({ view: "chat", arg: undefined });
  });
});

describe("navigate", () => {
  it("prefixes a bare path with #/", () => {
    navigate("fleet");
    expect(window.location.hash).toBe("#/fleet");
  });

  it("passes through a path that already starts with #", () => {
    navigate("#/run/xyz");
    expect(window.location.hash).toBe("#/run/xyz");
  });

  it("round-trips through parseHash", () => {
    navigate("run/deadbeef");
    expect(parseHash()).toEqual({ view: "run", arg: "deadbeef" });
  });
});

describe("useRoute", () => {
  function Probe() {
    const r = useRoute();
    return (
      <span>
        {r.view}:{r.arg ?? "∅"}
      </span>
    );
  }

  it("renders the current route and updates on a hashchange", () => {
    window.location.hash = "#/approvals";
    render(<Probe />);
    expect(screen.getByText("approvals:∅")).toBeInTheDocument();

    // navigate fires hashchange; the effect listener re-parses.
    act(() => {
      navigate("run/r-9");
      window.dispatchEvent(new HashChangeEvent("hashchange"));
    });
    expect(screen.getByText("run:r-9")).toBeInTheDocument();
  });
});
