import { createContext, useContext, useEffect, useState } from "react";
import { api, type Page, type Params } from "../api/client";
import { count } from "./format";
import { useShared } from "./data";

/** The most that one selection can hold, and how many are asked for or sent at a time. */
export const MOST = 5000, AT_ONCE = 200;
export interface Picked { ids: Set<string>; set: (ids: Set<string>) => void; toggle: (id: string) => void }

/** Ticks that stay while you move between pages, and clear once the list itself changes. */
export function usePicked(query: Params, total?: number): Picked {
  const [ids, set] = useState(new Set<string>());
  const key = JSON.stringify(query);
  useEffect(() => set(new Set()), [key, total]);
  return { ids, set, toggle: (id) => set((now) => {
    const next = new Set(now);
    if (!next.delete(id)) next.add(id);
    return next;
  }) };
}

/** Ticks everything in a list, on every page of it. */
export function useSelectAll<T>(path: string, query: Params, total: number, idOf: (item: T) => string, picked: Picked) {
  const { profile, notify } = useShared();
  const [busy, setBusy] = useState(false);
  // Several rows can be about one file, so the number ticked may be lower than the number of rows.
  const [full, setFull] = useState(Infinity);
  const key = JSON.stringify(query);
  useEffect(() => setFull(Infinity), [key, total]);
  async function all() {
    setBusy(true);
    try {
      const ids = new Set<string>();
      for (let offset = 0; offset < Math.min(total, MOST); offset += AT_ONCE) {
        const page = await api<Page<T>>(path, { profile, params: { ...query, limit: AT_ONCE, offset } });
        for (const item of page.items) ids.add(idOf(item));
      }
      setFull(ids.size);
      picked.set(ids);
    } catch (error) {
      notify((error as Error).message, true);
    } finally {
      setBusy(false);
    }
  }
  return { all, busy, label: total > MOST ? `Select the first ${count(MOST)}` : `Select all ${count(total)}`,
    offered: total > 0 && picked.ids.size < Math.min(total, MOST, full) };
}

/** Lets rows inside a folder that is open in place be ticked along with the list around it. `within` means a folder above is ticked. */
const PickContext = createContext<{ picked: Picked; within: boolean } | null>(null);

export function Picking({ picked, id, children }: { picked: Picked; id: string; children: React.ReactNode }) {
  const above = useContext(PickContext);
  return <PickContext.Provider value={{ picked, within: Boolean(above?.within) || picked.ids.has(id) }}>{children}</PickContext.Provider>;
}

/** The tick box of a row inside an opened folder, if the list around it has ticks. */
export function InsideTick({ id, name }: { id: string; name: string }) {
  const around = useContext(PickContext);
  if (!around) return null;
  return <input type="checkbox" aria-label={`Select ${name}`} disabled={around.within} title={around.within ? "Included, because its folder is ticked" : undefined}
    checked={around.within || around.picked.ids.has(id)} onChange={() => around.picked.toggle(id)} onClick={(event) => event.stopPropagation()} />;
}

/** Carries the ticks one folder deeper. */
export function Deeper({ id, children }: { id: string; children: React.ReactNode }) {
  const around = useContext(PickContext);
  return around ? <Picking picked={around.picked} id={id}>{children}</Picking> : <>{children}</>;
}
