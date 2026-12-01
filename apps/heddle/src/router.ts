import { useEffect, useState } from "react";

// Deep-link routing over the URL hash (design §3.4 — every entity is a URL).
// #/fleet · #/run/<id> · #/approvals · #/chat

export interface Route {
  view: string;
  arg?: string;
}

export function parseHash(): Route {
  const h = location.hash.replace(/^#\/?/, "");
  const [view, ...rest] = h.split("/");
  return { view: view || "fleet", arg: rest.join("/") || undefined };
}

export function navigate(path: string): void {
  location.hash = path.startsWith("#") ? path : `#/${path}`;
}

export function useRoute(): Route {
  const [route, setRoute] = useState<Route>(parseHash());
  useEffect(() => {
    const onHash = () => setRoute(parseHash());
    window.addEventListener("hashchange", onHash);
    return () => window.removeEventListener("hashchange", onHash);
  }, []);
  return route;
}
