import { createContext, useContext, useEffect, useState } from "react";
import { api, type ChangeRequest, type Params } from "../api/client";

interface Shared {
  profile: string;
  /** The Google address being audited. */
  account: string;
  hoverPreview: boolean;
  setHoverPreview: (on: boolean) => void;
  version: number;
  refresh: () => void;
  notify: (message: string, isError?: boolean) => void;
  openFile: (id: string) => void;
  /** Preview a change to sharing. Nothing happens in Drive until it is confirmed. */
  propose: (request: ChangeRequest) => void;
  openJob: (id: string) => void;
  /** Make a request file about these things for whoever owns them. */
  ask: (ids: string[]) => void;
}
export const SharedContext = createContext<Shared | null>(null);

export function useShared(): Shared {
  const value = useContext(SharedContext);
  if (!value) throw new Error("SharedContext is missing");
  return value;
}

/** Load from the local service, keeping the previous result on screen while the next one arrives. */
export function useData<T>(path: string | null, params: Params = {}) {
  const { profile, version } = useShared();
  const [state, setState] = useState<{ data?: T; error?: string; loading: boolean; /** The search the data on screen answers. */ search?: string }>({ loading: true });
  const key = JSON.stringify(params);
  useEffect(() => {
    if (!path) return;
    const control = new AbortController();
    setState((previous) => ({ data: previous.data, search: previous.search, loading: true }));
    api<T>(path, { profile, params: JSON.parse(key), signal: control.signal })
      .then((data) => setState({ data, search: String(JSON.parse(key).search ?? ""), loading: false }))
      .catch((error: Error) => {
        if (!control.signal.aborted) setState({ error: error.message, loading: false });
      });
    return () => control.abort();
  }, [path, key, profile, version]);
  return state;
}

/** Run a change to the local lists, then reload what is on screen. */
export function useChange() {
  const { profile, refresh, notify } = useShared();
  return async (path: string, method: string, body: unknown, done?: string): Promise<boolean> => {
    try {
      await api(path, { profile, method, body });
      if (done) notify(done);
      refresh();
      return true;
    } catch (error) {
      notify((error as Error).message, true);
      return false;
    }
  };
}
