import { UserMinus, UserCog, X } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { api, type ChangeRequest, type TickedPeople } from "../api/client";
import { useShared } from "../lib/data";
import { plural } from "../lib/format";
import { Button } from "./ui";

const MOST = 200; // As many addresses as one change takes.

/** Who can open the ticked files, to take some of them off just those files. Every choice opens the usual preview. */
export function PeopleDialog({ ids, onClose }: { ids: string[]; onClose: () => void }) {
  const { profile, propose } = useShared();
  const panel = useRef<HTMLDialogElement>(null);
  const [data, setData] = useState<TickedPeople>();
  const [error, setError] = useState<string>();
  const [ticked, setTicked] = useState<ReadonlySet<string>>(new Set());
  useEffect(() => {
    const dialog = panel.current;
    dialog?.showModal();
    return () => dialog?.close();
  }, []);
  useEffect(() => {
    const control = new AbortController();
    api<TickedPeople>("/files/people", { profile, method: "POST", body: { ids }, signal: control.signal }).then((found) => {
      setData(found);
      const named = found.people.filter((one) => one.type === "user" || one.type === "group");
      if (named.length === 1) setTicked(new Set([named[0]!.value]));
    }).catch((reason: Error) => { if (!control.signal.aborted) setError(reason.message); });
    return () => control.abort();
  }, [profile]); // eslint-disable-line react-hooks/exhaustive-deps
  const named = data?.people.filter((one) => one.type === "user" || one.type === "group") ?? [];
  const wide = data?.people.filter((one) => one.type === "domain" || one.type === "anyone") ?? [];
  const chosen = named.filter((one) => ticked.has(one.value)), lower = chosen.filter((one) => one.can_lower);
  const go = (request: Omit<ChangeRequest, "file_ids">) => { onClose(); propose({ ...request, file_ids: ids }); };
  const where = (items: number) => data?.inside ? `${plural(items, "item")}, counting what's inside` : plural(items, "file");
  const toggle = (value: string) => setTicked((now) => { const next = new Set(now); if (!next.delete(value)) next.add(value); return next; });
  return <dialog ref={panel} aria-label="Remove people" onCancel={(event) => { event.preventDefault(); onClose(); }}
    className="m-auto max-h-[90dvh] w-full max-w-lg rounded-lg border border-line bg-card p-5 text-ink shadow-xl backdrop:bg-black/40">
    <div className="flex items-start justify-between gap-3"><h2 className="text-lg font-semibold">Who can open what you ticked</h2>
      <Button kind="quiet" aria-label="Close" className="px-1.5" onClick={onClose}><X size={18} /></Button></div>
    {error ? <p role="alert" className="mt-3 text-high">{error}</p> : !data ? <p className="mt-3 text-soft">Loading…</p> : <>
      {data.people.length === 0 ? <p className="mt-3 text-soft">{data.not_yours < ids.length ? "Nobody else can open these, as of the last sync." : "You don't own any of these, so only their owners can take people off."}</p>
        : <p className="mt-2 text-soft">Tick who to take off. Only the {plural(ids.length, "item")} you ticked {ids.length === 1 ? "is" : "are"} covered{data.inside && ", with everything inside"}.{data.people.some((one) => one.above) && " Where access comes from a folder above, it changes on that folder, so its other files change too."} You see a preview first.</p>}
      {data.not_yours > 0 && data.people.length > 0 && <p className="mt-2 text-soft">{plural(data.not_yours, "ticked item")} {data.not_yours === 1 ? "isn't" : "aren't"} yours, and {data.not_yours === 1 ? "is" : "are"} left out of this list.</p>}
      {named.length > 1 && <Button className="mt-3" onClick={() => setTicked(new Set(chosen.length === named.length ? [] : named.map((one) => one.value)))}>{chosen.length === named.length ? "Clear ticks" : `Tick all ${named.length}`}</Button>}
      <ul className="mt-3 max-h-[45dvh] divide-y divide-line overflow-y-auto">
        {named.map((one) => <li key={one.value}><label className="flex cursor-pointer items-start gap-3 py-2.5"><input type="checkbox" className="mt-1" checked={ticked.has(one.value)} onChange={() => toggle(one.value)} />
          <span className="min-w-0"><span className="block font-medium [overflow-wrap:anywhere]">{one.name && one.name !== one.value ? `${one.name} (${one.value})` : one.value}</span>
            <span className="block text-xs text-soft">{one.type === "group" && "A Google group. "}{where(one.items)}{one.closed ? ". Account closed" : one.can_lower ? ". Can edit or comment" : ". Can view"}{one.above && ". Some of it comes from a folder above, so it would change there"}</span></span></label></li>)}
        {wide.map((one) => <li key={one.value} className="flex items-center justify-between gap-3 py-2.5"><span className="min-w-0"><span className="block font-medium">{one.type === "anyone" ? "Anyone with the link" : `Everyone at ${one.value}`}</span>
          <span className="block text-xs text-soft">{where(one.items)}{one.above && ". Some of it comes from a folder above, so it would change there"}</span></span>
          <Button onClick={() => go({ action: "remove", ...(one.type === "anyone" ? { link: true } : { domain: one.value }) })}>{one.type === "anyone" ? "Stop link sharing…" : "Remove…"}</Button></li>)}</ul>
      {chosen.length > MOST && <p className="mt-2 text-mid">Tick {MOST} or fewer at a time.</p>}</>}
    <div className="mt-5 flex flex-wrap justify-end gap-2"><Button onClick={onClose}>Cancel</Button>
      {lower.length > 0 && chosen.length <= MOST && <Button onClick={() => go({ action: "change_role", new_role: "reader", emails: lower.map((one) => one.value) })}><UserCog size={14} />Lower to viewing…</Button>}
      {named.length > 0 && <Button kind="main" disabled={!chosen.length || chosen.length > MOST} onClick={() => go({ action: "remove", emails: chosen.map((one) => one.value) })}>
        <UserMinus size={14} />Remove access…</Button>}</div>
  </dialog>;
}
