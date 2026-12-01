import react from "@vitejs/plugin-react";
import { defineConfig } from "vitest/config";

// Dev proxy: Vite dev server (:5173) forwards API + WS to heddle-server (:8180),
// so `just dev` runs against the real backend. Production serves the built
// bundle from heddle-server directly (no proxy).
export default defineConfig({
  plugins: [react()],
  server: {
    proxy: {
      "/api": "http://127.0.0.1:8180",
      "/healthz": "http://127.0.0.1:8180",
      "/ws": { target: "ws://127.0.0.1:8180", ws: true },
    },
  },
  // Component tests run in jsdom with jest-dom matchers registered in the setup
  // file; `globals: true` gives Testing Library its automatic post-test cleanup.
  // Test files still import { describe, it, expect, vi } from "vitest" explicitly
  // so `tsc -b` typechecks them without a global-types entry in tsconfig.
  test: {
    environment: "jsdom",
    globals: true,
    setupFiles: ["./src/test-setup.ts"],
    css: false,
  },
});
