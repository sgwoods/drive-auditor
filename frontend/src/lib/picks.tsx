import { createContext, useContext, useEffect, useRef, useState } from "react";
import { api, type Page, type Params } from "../api/client";
import { count } from "./format";
import { useShared, useUntick } from "./data";

/** The most that one selection can hold, and how many are asked for or sent at a time. */
export const MOST = 5000, AT_ONCE = 200;
export interface Picked { ids: Set<string>; set: (ids: Set<string>) => void; toggle: (id: string) => void }

/** Ticks that stay while you move between pages, and clear once the list itself changes. With `search`, the one that `total` is for,
    they also stay when only the search changes. */
export function usePicked(query: Params, total?: number, search?: string): Picked {
  const [ids, set] = useState(new Set<string>());
  const key = JSON.stringify(search === undefined ? query : { ...query, search: undefined });
  const seen = useRef<{ key: string; totals: Record<string, number> }>({ key, totals: {} });
  useEffect(() => {
    if (total === undefined) return;
    const at = search ?? "", before = seen.current;
    const known = before.key === key ? before.totals[at] : undefined;
    // A different count for the same list means something in it changed, so old ticks can't be trusted.
    if (before.key !== key || (search === undefined ? Object.keys(before.totals).length > 0 && known !== total : known !== undefined && known !== total)) {
      set(new Set());
      seen.current = { key, totals: { [at]: total } };
    } else before.totals[at] = total;
  }, [key, total, search]);
  useUntick((done) => {
    set((now) => new Set([...now].filter((id) => !done.includes(id))));
    seen.current = { key: seen.current.key, totals: {} };  // The list is about to change because of that run, which is no reason to drop the rest.
  });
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
  const [done, setDone] = useState<Set<string>>();
  const key = JSON.stringify(query);
  useEffect(() => setDone(undefined), [key, total]);
  async function all() {
    setBusy(true);
    try {
      const ids = new Set<string>();
      for (let offset = 0; offset < Math.min(total, MOST); offset += AT_ONCE) {
        const page = await api<Page<T>>(path, { profile, params: { ...query, limit: AT_ONCE, offset } });
        for (const item of page.items) ids.add(idOf(item));
      }
      setDone(ids);
      // Ticks from an earlier search stay.
      picked.set(new Set([...picked.ids, ...ids]));
    } catch (error) {
      notify((error as Error).message, true);
    } finally {
      setBusy(false);
    }
  }
  return { all, busy, label: total > MOST ? `Select the first ${count(MOST)}` : `Select all ${count(total)}`,
    offered: total > 0 && !(done && [...done].every((id) => picked.ids.has(id))) };
}

/** Says when something ticked isn't a row on screen, so nothing is changed that you can't see is ticked. */
export function NotShown({ picked, shown }: { picked: Picked; shown: string[] }) {
  const rows = new Set(shown), away = [...picked.ids].filter((id) => !rows.has(id)).length;
  if (!away) return null;
  return <p className="flex basis-full flex-wrap items-center justify-end gap-2 text-mid">{away === picked.ids.size ? "What you ticked isn't" : `${count(away)} of these ${away === 1 ? "isn't" : "aren't"}`} in
    the rows listed here. {away === 1 ? "It" : "They"} may be on another page, in another search or inside an opened folder.
    <button type="button" className="font-medium text-accent hover:underline" onClick={() => picked.set(new Set([...picked.ids].filter((id) => rows.has(id))))}>Untick {away === 1 ? "it" : "them"}</button></p>;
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
