import { useCallback, useSyncExternalStore } from "react";

export type RouteParams = Record<string, string | undefined>;

function subscribe(notify: () => void) {
  window.addEventListener("hashchange", notify);
  return () => window.removeEventListener("hashchange", notify);
}

export function href(page: string, params: RouteParams = {}): string {
  const query = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) if (value) query.set(key, value);
  return `#/${page}${query.size ? `?${query}` : ""}`;
}

/** The page and its filters live in the address, so Back works and views can be bookmarked. */
export function useRoute() {
  const hash = useSyncExternalStore(subscribe, () => window.location.hash);
  const [path = "", query = ""] = hash.replace(/^#\/?/, "").split("?");
  const page = path || "overview";
  const params: RouteParams = Object.fromEntries(new URLSearchParams(query));
  const update = useCallback((changes: RouteParams, replace = false) => {
    const [currentPath = "", currentQuery = ""] = window.location.hash.replace(/^#\/?/, "").split("?");
    const next = href(currentPath || "overview", { ...Object.fromEntries(new URLSearchParams(currentQuery)), ...changes });
    if (replace) {
      window.history.replaceState(null, "", next);
      window.dispatchEvent(new HashChangeEvent("hashchange"));
    } else {
      window.location.hash = next;
    }
  }, []);
  return { page, params, update };
}
