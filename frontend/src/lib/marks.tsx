import { createContext, useCallback, useContext, useEffect, useMemo, useSyncExternalStore, type ReactNode } from "react";
import { api, type Mark } from "../api/client";
import { useShared } from "./data";

const AT_ONCE = 500;

/** Warnings for the rows on screen. Rows ask one by one, and are answered together, so lists don't wait for them. */
class Marks {
  private known = new Map<string, Mark>();
  private shown = new Map<string, number>();
  private waiting = new Set<string>();
  private listeners = new Set<() => void>();
  private timer: ReturnType<typeof setTimeout> | undefined;
  private round = 0;

  constructor(private profile: string, private onError: (message: string) => void) {}

  get = (id: string) => this.known.get(id);
  subscribe = (listener: () => void) => { this.listeners.add(listener); return () => { this.listeners.delete(listener); }; };

  show(id: string): () => void {
    this.shown.set(id, (this.shown.get(id) ?? 0) + 1);
    this.ask(id);
    return () => {
      const left = this.shown.get(id)! - 1;
      if (left) this.shown.set(id, left); else this.shown.delete(id);
    };
  }

  /** Something changed, so ask again. The old answers stay on screen until the new ones arrive. */
  reload() {
    this.round += 1;
    for (const id of this.shown.keys()) this.ask(id);
  }

  private ask(id: string) {
    this.waiting.add(id);
    this.timer ??= setTimeout(() => void this.send(), 20);
  }

  private async send() {
    this.timer = undefined;
    const ids = [...this.waiting].filter((id) => this.shown.has(id)), round = this.round;
    this.waiting.clear();
    try {
      for (let at = 0; at < ids.length; at += AT_ONCE) {
        const part = ids.slice(at, at + AT_ONCE);
        const found = await api<Record<string, Mark>>("/marks", { profile: this.profile, method: "POST", body: { ids: part } });
        if (round !== this.round) return;
        for (const id of part) if (found[id]) this.known.set(id, found[id]); else this.known.delete(id);
        for (const listener of this.listeners) listener();
      }
    } catch (error) {
      // Said out loud, because a missing flag would look like good news.
      this.onError(`Couldn't load the warning flags. ${(error as Error).message}`);
    }
  }
}

const MarksContext = createContext<Marks | null>(null);

export function MarksProvider({ children }: { children: ReactNode }) {
  const { profile, version, notify } = useShared();
  const marks = useMemo(() => new Marks(profile, (message) => notify(message, true)), [profile, notify]);
  useEffect(() => marks.reload(), [marks, version]);
  return <MarksContext.Provider value={marks}>{children}</MarksContext.Provider>;
}

export function useMark(id: string): Mark | undefined {
  const marks = useContext(MarksContext)!;
  useEffect(() => marks.show(id), [marks, id]);
  return useSyncExternalStore(marks.subscribe, useCallback(() => marks.get(id), [marks, id]));
}
