import { useSyncExternalStore } from "react";
import { store } from "./store";

// Re-render on any store change. The store mutates in place; the version counter
// is bumped by the subscribe callback firing, which useSyncExternalStore observes.
let version = 0;
store.subscribe(() => {
  version += 1;
});

export function useHeddle(): typeof store {
  useSyncExternalStore(
    (cb) => store.subscribe(cb),
    () => version,
  );
  return store;
}
