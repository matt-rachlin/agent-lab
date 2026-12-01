// Reusable Testing-Library harness for Heddle view tests.
//
// The pattern every view test follows (mechanical to copy for the other 23):
//
//   import { vi } from "vitest";
//   vi.mock("./api");                       // 1. auto-mock the fetch layer (hoisted)
//   import { api } from "./api";            // 2. now every api.* is a vi.fn()
//   import { mockApi, renderView } from "./test-utils";
//   ...
//   beforeEach(() => resetApiMocks());      // 3. clean slate per test
//   mockApi().approvals.mockResolvedValue(fixture);   // 4. stub what the view calls
//   renderView(<ApprovalInbox />);          // 5. render + assert real behavior
//
// Views fetch exclusively through the `api` object in ./api (thin jget/jpost
// wrappers over fetch), so mocking that one module isolates the component from
// the network. Views read live state through the `store` singleton (useHeddle)
// and route over window.location.hash — neither needs a context provider, which
// is why renderView is a thin wrapper today. It exists so that if a future view
// ever needs a provider, the fan-out adds it in ONE place.

import { type RenderResult, render } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { ReactElement } from "react";
import { type MockedObject, vi } from "vitest";
import { api } from "./api";
import { store } from "./store";

// ── Rendering ───────────────────────────────────────────────────────────────

/** Render a view. Central seam for any provider the fan-out later needs. */
export function renderView(ui: ReactElement): RenderResult {
  return render(ui);
}

/** A fresh user-event instance (real click/type sequencing, not fireEvent). */
export function user() {
  return userEvent.setup();
}

// ── api mock ────────────────────────────────────────────────────────────────

/**
 * Typed handle to the auto-mocked api object. The test file MUST call
 * `vi.mock("./api")` at module top (Vitest hoists it above imports) before using
 * this — that auto-mock turns every api.* method into a `vi.fn()`. This returns
 * the same object typed as mocked, so `mockApi().approvals.mockResolvedValue(x)`
 * and `expect(mockApi().resolveApproval).toHaveBeenCalledWith(...)` are typed.
 */
export function mockApi(): MockedObject<typeof api> {
  return vi.mocked(api);
}

/** Reset every api mock's calls + implementations. Call in beforeEach. */
export function resetApiMocks(): void {
  for (const fn of Object.values(api)) {
    if (vi.isMockFunction(fn)) fn.mockReset();
  }
}

// ── store seeding ─────────────────────────────────────────────────────────────

/**
 * Overwrite fields on the live `store` singleton so a view's useHeddle() read
 * sees a known snapshot (e.g. `connected: true`, a seeded fleet). Returns a
 * restore fn that puts the touched fields back. The store is a plain mutable
 * instance, so this is a direct assign — no provider indirection.
 */
export function seedStore(patch: Partial<typeof store>): () => void {
  const keys = Object.keys(patch) as (keyof typeof store)[];
  const prev = {} as Record<keyof typeof store, unknown>;
  for (const k of keys) prev[k] = store[k];
  Object.assign(store, patch);
  return () => {
    Object.assign(store, prev);
  };
}

// ── window dialog stubs ───────────────────────────────────────────────────────
// FleetOps' kill-switch, ApprovalInbox's deny-note, and RunCockpit's steer bar
// gate on window.confirm / window.prompt. jsdom stubs them as no-ops that warn;
// these spies give the test control over the user's answer.

/** Make window.confirm return `result` for this test. */
export function stubConfirm(result: boolean) {
  return vi.spyOn(window, "confirm").mockReturnValue(result);
}

/** Make window.prompt return `result` (string = entered, null = cancelled). */
export function stubPrompt(result: string | null) {
  return vi.spyOn(window, "prompt").mockReturnValue(result);
}
