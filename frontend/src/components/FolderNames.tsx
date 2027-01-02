import { useState } from "react";
import type { FolderName, FolderNames as Found } from "../api/client";
import { useChange, useData, useShared, useUntick } from "../lib/data";
import { count, folderOf, matches, pathTitle, plural } from "../lib/format";
import { href } from "../lib/route";
import { Button, Card, Heading, Loaded, Message, PAGE_SIZE, Pager, SearchBox } from "./ui";

/** Where a suggested name comes from, so it can be judged before it's used. */
function why({ span, dated_by, strays, collection, shared_words, place, placed }: FolderName): string {
  const most = strays ? "nearly all " : "";
  return [span && (dated_by === "taken" ? `${most}photos taken ${span}` : `${most}files added to Drive ${span}, which may not be when they were made`),
    collection && `most files are in your collection "${collection}"`, shared_words && `most file names have "${shared_words}"`, place && `${plural(placed, "photo")} taken near ${place}`].filter(Boolean).join("; ").replace(/^./, (letter) => letter.toUpperCase()) + ".";
}

/** One line on the Folders page, only when there is something to suggest. */
export function NamesLink({ onOpen }: { onOpen: () => void }) {
  const { data } = useData<Found>("/folder-names");
  if (!data || (!data.items.length && !data.skipped)) return null;
  return <p className="mb-3 flex flex-wrap items-center gap-2 rounded-md bg-tint px-3 py-2"><span className="min-w-0 flex-1 basis-60">
    {data.items.length ? `${plural(data.items.length, "folder")} with a general name, such as "${data.items[0]!.name}", could have a better one.` : "No more folder names to suggest."}</span>
    <Button onClick={onOpen}>{data.items.length ? "See suggested names" : "See skipped"}</Button></p>;
}

export function FolderNames({ onClose }: { onClose: () => void }) {
  const { propose } = useShared();
  const change = useChange();
  const [skipped, setSkipped] = useState(false), [offset, setOffset] = useState(0);
  const [typed, setTyped] = useState<Record<string, string>>({});
  const [ticked, setTicked] = useState<Set<string>>(new Set());
  useUntick((done) => setTicked((now) => new Set([...now].filter((id) => !done.includes(id)))));
  const state = useData<Found>("/folder-names", { skipped });
  const [search, setSearch] = useState("");
  const every = state.data?.items ?? [];
  const items = search.trim() ? every.filter((item) => matches(search, item.name, item.path, item.suggestion, typed[item.id])) : every;
  const nameOf = (item: FolderName) => (typed[item.id] ?? item.suggestion).trim();
  const chosen = every.filter((item) => ticked.has(item.id) && nameOf(item));
  const away = chosen.filter((item) => !items.includes(item)).length;
  const start = (from: FolderName[]) => propose({ action: "rename", names: Object.fromEntries(from.map((item) => [item.id, nameOf(item)])) });
  return <>
    <Heading title="Better folder names">Folders of yours with a general name, and a better one worked out from the dates, places and names of the files inside. Change any suggestion, or skip it. Nothing is renamed until you confirm a preview.</Heading>
    <div className="mb-3 flex flex-wrap items-center gap-2"><Button onClick={onClose}>Back to folders</Button>
      {(skipped || Boolean(state.data?.skipped)) && <Button kind="quiet" onClick={() => { setSkipped(!skipped); setOffset(0); }}>{skipped ? "Back to suggestions" : `Show skipped (${state.data!.skipped})`}</Button>}
      {!skipped && (items.length > 0 || chosen.length > 0) && <span className="ml-auto flex flex-wrap gap-2">
        {items.some((item) => !ticked.has(item.id)) && <Button onClick={() => setTicked(new Set([...ticked, ...items.map((item) => item.id)]))}>Tick all {items.length}{search.trim() && " found"}</Button>}
        {chosen.length > 0 && <Button onClick={() => setTicked(new Set())}>Clear ticks</Button>}
        <Button kind="main" disabled={!chosen.length} onClick={() => start(chosen)}>Rename {plural(chosen.length, "folder")}…</Button></span>}
      {!skipped && away > 0 && <p className="basis-full text-right text-mid">Includes {away} you ticked that {away === 1 ? "isn't" : "aren't"} shown in this search.</p>}</div>
    {every.length > 10 && <div className="mb-3 flex"><SearchBox value={search} placeholder="Search by folder name" onSearch={(text) => { setSearch(text); setOffset(0); }} /></div>}
    <Card className="overflow-hidden"><Loaded state={state}>
      {!items.length ? <Message title={search.trim() ? "No folder matches your search" : skipped ? "No skipped folders" : "No names to suggest"} />
        : <ul>{items.slice(offset, offset + PAGE_SIZE).map((item) => <li key={item.id} className="flex items-start gap-3 border-b border-line px-4 py-3 last:border-0">
          {!skipped && <input type="checkbox" className="mt-1" aria-label={`Choose ${item.name}`} checked={ticked.has(item.id)}
            onChange={() => setTicked((now) => { const next = new Set(now); if (!next.delete(item.id)) next.add(item.id); return next; })} />}
          <div className="min-w-0 flex-1 [overflow-wrap:anywhere]">
            <p><a className="font-medium hover:underline" href={href("folders", { folder: item.id })}>{item.name}</a> <span className="text-soft" title={pathTitle(item.path)}>in {folderOf(item.path)}, {plural(item.files, "file")}</span></p>
            <p className="text-xs text-soft">{why(item)} For example: {item.samples.join(", ")}</p>
            {item.shared_with > 0 && <p className="text-xs text-mid">Shared, so others will see the new name{item.place && ", and a place if it has one"}.</p>}
            <div className="mt-2 flex flex-wrap gap-2">{skipped ? <Button onClick={() => change("/folder-names/skip", "POST", { ids: [item.id], skipped: false }, "Back with the suggestions.")}>Suggest again</Button>
              : <><input aria-label={`New name for ${item.name}`} value={typed[item.id] ?? item.suggestion} maxLength={200} onChange={(event) => setTyped({ ...typed, [item.id]: event.target.value })}
                className="min-w-0 flex-1 basis-56 rounded-md border border-line bg-card px-2.5 py-1.5" />
                <Button disabled={!nameOf(item)} onClick={() => start([item])}>Rename…</Button>
                <Button kind="quiet" onClick={() => change("/folder-names/skip", "POST", { ids: [item.id], skipped: true }, "Skipped. Nothing changed in Drive.")}>Skip</Button></>}</div></div></li>)}</ul>}
      <Pager total={items.length} offset={offset} onChange={setOffset} /></Loaded></Card>
    {!skipped && Boolean(state.data?.unclear) && <p className="mt-3 max-w-prose text-soft">{plural(state.data!.unclear, "more folder")} {state.data!.unclear === 1 ? "has" : "have"} a general name, but there isn't enough inside to suggest a better one. Adding a collection that covers those files can help.</p>}
    {state.data && state.data.places.photos > 0 && <p className="mt-3 max-w-prose text-soft">{state.data.places.unread > 0 ? `Google hasn't been asked yet where ${plural(state.data.places.unread, "photo")} of yours ${state.data.places.unread === 1 ? "was" : "were"} taken. Press Full sync once.`
      : `${count(state.data.places.placed)} of your ${plural(state.data.places.photos, "photo")} ${state.data.places.placed === 1 ? "says" : "say"} where ${state.data.places.placed === 1 ? "it was" : "they were"} taken.`} Place names come from a GeoNames list stored on this Mac.</p>}
    <p className="mt-2 max-w-prose text-soft">If an app saves files into one of these folders, such as a phone's photo backup, skip it or check the app after renaming.</p>
  </>;
}
