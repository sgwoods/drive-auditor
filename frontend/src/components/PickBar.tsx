import { Globe } from "lucide-react";
import type { Params } from "../api/client";
import { useChange } from "../lib/data";
import { count, plural } from "../lib/format";
import { NotShown, useSelectAll, type Picked } from "../lib/picks";
import { BulkActions, type Whose } from "./BulkActions";
import { Button } from "./ui";

/** What to do with every ticked row at once. */
export function PickBar<T>({ path, query, total, idOf, noun, picked, kept = false, whose, skipOwners, shown }: {
  path: string; query: Params; total: number; idOf: (item: T) => string; noun: string; picked: Picked; kept?: boolean; whose?: Whose; skipOwners?: string[]; /** The rows on screen. */ shown: string[];
}) {
  const change = useChange();
  const ids = [...picked.ids];
  const everything = useSelectAll(path, query, total, idOf, picked);
  const mark = () => change("/public-on-purpose", "POST", { ids, kept: !kept }, kept
    ? `${plural(ids.length, "item")} no longer marked as public on purpose.` : `Marked ${plural(ids.length, "item")} as public on purpose.`);
  return <div className="flex min-h-12 flex-wrap items-center justify-between gap-2 border-b border-line px-4 py-2">
    <span className={ids.length ? "font-medium" : "text-soft"}>{ids.length ? `${count(ids.length)} selected` : plural(total, noun)}</span>
    <span className="flex flex-wrap gap-2">
      {ids.length > 0 && <BulkActions ids={ids} whose={whose} skipOwners={skipOwners} stopLink={!whose && !kept} onDone={() => picked.set(new Set())}>
        {!whose && <Button onClick={mark}><Globe size={14} />{kept ? "Not on purpose" : "Public on purpose"}</Button>}</BulkActions>}
      {everything.offered && <Button disabled={everything.busy} onClick={everything.all}>{everything.label}</Button>}
    </span>
    <NotShown picked={picked} shown={shown} />
  </div>;
}
