// Vitest setup (runs before every test file, per vite.config.ts `setupFiles`).
//
// Registers the jest-dom matchers (toBeInTheDocument, toHaveClass, …) against
// Vitest's `expect`. Importing the `/vitest` entry also augments Vitest's
// Assertion type globally, so the matchers are typed in every test file without
// a per-file import.
import "@testing-library/jest-dom/vitest";
