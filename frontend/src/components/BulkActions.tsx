import { PackageCheck, Wrench } from "lucide-react";
import { useState } from "react";
import { api, type ChangeRequest, type Collection } from "../api/client";
import { useData, useShared } from "../lib/data";
import { plural } from "../lib/format";
import { AT_ONCE, MOST } from "../lib/picks";
import { ActionButton } from "./Actions";
import { Button } from "./ui";

export type Whose = Pick<ChangeRequest, "emails" | "domain">;
/** For copies: addresses whose own files are left out. */
type Skip = string[];

/** What can be done with everything ticked. With a person or domain, their access can be removed. Otherwise link sharing can be stopped. */
export function BulkActions({ ids, whose, collection, stopLink = !whose, skipOwners, onDone, children }: {
  ids: string[]; whose?: Whose; /** The collection on screen, if any. */ collection?: { id: number; name: string }; stopLink?: boolean; skipOwners?: Skip;
  onDone: () => void; children?: React.ReactNode;
}) {
  const { profile, notify, refresh } = useShared();
  const [busy, setBusy] = useState(false);
  const collections = useData<Collection[]>(collection ? null : "/collections").data ?? [];
  if (ids.length > MOST) return <span className="text-mid">Choose {MOST.toLocaleString()} or fewer.</span>;

  async function send(path: string, body: (part: string[]) => unknown, done: string) {
    setBusy(true);
    try {
      for (let at = 0; at < ids.length; at += AT_ONCE) await api(path, { profile, method: "POST", body: body(ids.slice(at, at + AT_ONCE)) });
      notify(done);
      onDone();
    } catch (error) {
      notify((error as Error).message, true);
    } finally {
      setBusy(false);
      refresh();
    }
  }
  const items = plural(ids.length, "item");
  const collect = (target: { id: number; name: string }, state: "added" | "removed") => send(`/collections/${target.id}/items`,
    (part) => ({ ids: part, state }), `${state === "added" ? "Added" : "Took"} ${items} ${state === "added" ? "to" : "out of"} ${target.name}.`);
  return <>
    <ActionButton action="ownCopy" label="Make my own copies" request={{ action: "copy", file_ids: ids, skip_owners: skipOwners }} />
    {whose && <ActionButton action="removePerson" label="Remove their access" request={{ action: "remove", file_ids: ids, ...whose }} />}
    {stopLink && <ActionButton action="stopLink" request={{ action: "remove", link: true, file_ids: ids }} />}
    {children}
    {collection ? <Button disabled={busy} onClick={() => collect(collection, "removed")}>Take out of collection</Button>
      : collections.length > 0 && <select aria-label="Add to a collection" value="" disabled={busy} className="rounded-md border border-line bg-card px-2 py-1.5"
        onChange={(event) => { const target = collections.find((item) => item.id === Number(event.target.value)); if (target) void collect(target, "added"); }}>
        <option value="">Add to collection…</option>
        {collections.map((item) => <option key={item.id} value={item.id}>{item.name}</option>)}</select>}
    <Button disabled={busy} onClick={() => send("/fix-list", (part) => ({ items: part.map((value) => ({ kind: "file", value })) }), `Added ${items} to your fix list.`)}>
      <Wrench size={14} />Add to fix list</Button>
    <Button disabled={busy} title="A note that you probably don't need these any more. Nothing changes in Drive." onClick={() => send("/finished", (part) => ({ ids: part, finished: true }), `Marked ${items} as probably finished with. Nothing changed in Drive.`)}>
      <PackageCheck size={14} />Mark finished with</Button>
    <Button kind="quiet" onClick={onDone}>Clear</Button>
  </>;
}
