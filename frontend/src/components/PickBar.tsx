import { Globe } from "lucide-react";
import { useEffect, useState } from "react";
import { api, type Page, type Params } from "../api/client";
import { useChange, useShared } from "../lib/data";
import { count, plural } from "../lib/format";
import { ActionButton } from "./Actions";
import { Button } from "./ui";

const MOST = 500, AT_ONCE = 200;
export interface Picked { ids: Set<string>; set: (ids: Set<string>) => void; toggle: (id: string) => void }

/** Ticks that stay while you move between pages, and clear once the list itself changes. */
export function usePicked(query: Params, total: number | undefined): Picked {
  const [ids, set] = useState(new Set<string>());
  const key = JSON.stringify(query);
  useEffect(() => set(new Set()), [key, total]);
  return { ids, set, toggle: (id) => set((now) => {
    const next = new Set(now);
    if (!next.delete(id)) next.add(id);
    return next;
  }) };
}

/** What to do with every ticked link or folder at once. */
export function PickBar<T>({ path, query, total, idOf, noun, picked, kept = false }: {
  path: string; query: Params; total: number; idOf: (item: T) => string; noun: string; picked: Picked; kept?: boolean;
}) {
  const { profile, notify } = useShared();
  const change = useChange();
  const [busy, setBusy] = useState(false);
  const ids = [...picked.ids];

  async function pickAll() {
    setBusy(true);
    try {
      const all = new Set<string>();
      for (let offset = 0; offset < Math.min(total, MOST) && all.size < MOST; offset += AT_ONCE) {
        const page = await api<Page<T>>(path, { profile, params: { ...query, limit: AT_ONCE, offset } });
        for (const item of page.items) if (all.size < MOST) all.add(idOf(item));
      }
      picked.set(all);
    } catch (error) {
      notify((error as Error).message, true);
    } finally {
      setBusy(false);
    }
  }
  const mark = () => change("/public-on-purpose", "POST", { ids, kept: !kept }, kept
    ? `${plural(ids.length, "item")} no longer marked as public on purpose.` : `Marked ${plural(ids.length, "item")} as public on purpose.`);
  return <div className="flex min-h-12 flex-wrap items-center justify-between gap-2 border-b border-line px-4 py-2">
    <span className={ids.length ? "font-medium" : "text-soft"}>{ids.length ? `${count(ids.length)} selected` : plural(total, noun)}</span>
    <span className="flex flex-wrap gap-2">
      {ids.length > 0 && <>
        {!kept && ids.length <= MOST && <ActionButton action="stopLink" request={{ action: "remove", link: true, file_ids: ids }} />}
        <Button disabled={ids.length > MOST} onClick={mark}><Globe size={14} />{kept ? "Not on purpose" : "Public on purpose"}</Button>
        <Button kind="quiet" onClick={() => picked.set(new Set())}>Clear</Button></>}
      {total > 0 && ids.length < Math.min(total, MOST) && <Button disabled={busy} onClick={pickAll}>
        {total > MOST ? `Select the first ${MOST}` : `Select all ${count(total)}`}</Button>}
    </span>
  </div>;
}
