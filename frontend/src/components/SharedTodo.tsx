import { DriveName } from "./SavedCopy";
import { Check, ChevronDown, ChevronRight, Copy, FileLock2, Mail } from "lucide-react";
import { useState } from "react";
import type { Group, SharedCase, SharedEntry, SharedPlace } from "../api/client";
import { useChange, useData, useShared } from "../lib/data";
import { count, folderOf, pathTitle, plural } from "../lib/format";
import { href } from "../lib/route";
import { ActionButton } from "./Actions";
import { FolderContents, ItemName, Owner } from "./FolderContents";
import { Fresh, Level } from "./Level";
import { Button, Card, Loaded, Message, Tabs } from "./ui";

const SHORT = 8;
const CASES: [SharedCase | "all", string][] = [["all", "All"], ["untrusted", "From untrusted people"], ["personal", "Personal to me"], ["family", "From family"], ["direct", "Only me"], ["other", "The rest"]];
const STAY: Record<string, string> = {
  through_folder: "You get in through a folder above, so you can only leave that folder",
  not_named: "You get in through a link, a group or a domain, not by name",
  in_shared_drive: "In a shared drive, which its managers control",
};

/** The message for one owner. It's only text on this page until the person sends it themselves. */
function messageFor(places: SharedPlace[]): string {
  const name = places[0]!.owner_name?.split(" ")[0];
  const open = places.some((place) => place.link);
  const list = places.map((place) => `- ${place.name}${place.url ? `\n  ${place.url}` : ""}`).join("\n");
  return `Hi${name ? ` ${name}` : ""},\n\nI noticed ${places.length === 1 ? "something" : "some things"} you own in Google Drive that ${open ? "anyone with the link can open" : "more people may be able to open than you meant"}:\n\n${list}\n\n`
    + `Was that on purpose? If not, right-click ${places.length === 1 ? "it" : "each one"} in Drive, choose Share, ${open ? "and set General access to Restricted" : "and check who is listed"}. People added by name keep their access.\n\nThanks!`;
}

function AskOwner({ places, onClose }: { places: SharedPlace[]; onClose: () => void }) {
  const { notify, ask } = useShared();
  const owners = new Map<string, SharedPlace[]>();
  for (const place of places) owners.set(place.owner ?? "", [...owners.get(place.owner ?? "") ?? [], place]);
  return <section aria-label="Ask the owner" className="mx-4 mb-4 rounded-md border border-line bg-paper p-3">
    <div className="flex items-start justify-between gap-3"><p><strong className="font-medium">Ask the owner to fix it.</strong> <span className="text-soft">Copy the message and send it yourself, however you usually reach them. Drive Auditor never sends anything.</span></p>
      <Button kind="quiet" onClick={onClose}>Close</Button></div>
    {[...owners].map(([owner, theirs]) => <div key={owner} className="mt-3"><p className="mb-1 font-medium [overflow-wrap:anywhere]">{owner ? `To ${owner}` : "Google doesn't show who owns these"}</p>
      <textarea readOnly rows={9} aria-label={`Message to ${owner || "the owner"}`} value={messageFor(theirs)} className="w-full rounded-md border border-line bg-card p-2 text-xs" />
      <Button className="mt-1" onClick={() => navigator.clipboard.writeText(messageFor(theirs)).then(() => notify("Message copied."), () => notify("Couldn't copy it. Select the text instead.", true))}><Copy size={14} />Copy message</Button></div>)}
    <p className="mt-4 border-t border-line pt-3"><strong className="font-medium">Do they use Drive Auditor too?</strong> <span className="text-soft">Save a protected request file instead. They can go through it one by one, with a preview of each fix.</span></p>
    <Button className="mt-2" onClick={() => ask(places.map((place) => place.id))}><FileLock2 size={14} />Save a request file…</Button>
  </section>;
}

function Row({ place, ticked, onTick }: { place: SharedPlace; ticked: boolean; onTick: () => void }) {
  const [open, setOpen] = useState(false);
  return <li className="border-t border-line"><div className="flex flex-wrap items-center gap-x-4 gap-y-1 px-4 py-2.5">
    <input type="checkbox" aria-label={`Select ${place.name}`} checked={ticked} onChange={onTick} />
    <div className="min-w-0 flex-1 basis-64">
      <ItemName id={place.id} name={place.name} mime={place.mime_type!} isFolder={place.is_folder} open={open} onToggle={() => setOpen(!open)} />
      {place.path && <p className="truncate text-xs text-soft" title={pathTitle(place.path)}>{folderOf(place.path)}</p>}
      {place.inside && <p className="text-xs text-soft">Something inside matches your search</p>}
      <Owner mine={false} email={place.owner} /></div>
    <div className="basis-64 text-right text-xs text-soft">
      <p className="text-sm text-ink">{place.is_folder ? plural(place.files, "item") : "One file"} <Fresh value={place.fresh} /></p>
      {place.link && <p>{place.edits ? "Anyone with the link can edit" : "Anyone with the link can open"}{place.findable && ", or find it by searching"}</p>}
      {place.has_copy && <p className="inline-flex items-center gap-1 text-accent"><Check size={12} aria-hidden />You have a copy</p>}
      {place.stay && <p>{STAY[place.stay]}</p>}</div></div>
    {open && <div className="px-4 pb-3 pl-8"><FolderContents id={place.id} name={place.name} /></div>}</li>;
}

function Entry({ entry, first, searching }: { entry: SharedEntry; first: boolean; searching: boolean }) {
  const change = useChange();
  const [opened, setOpen] = useState<boolean>();
  const [all, setAll] = useState(false);
  const [showAside, setShowAside] = useState(false);
  const [asking, setAsking] = useState(false);
  const [ids, setIds] = useState<Set<string>>(new Set());
  const open = opened ?? (first || searching || ids.size > 0);
  const shown = entry.places.filter((place) => place.match), aside = entry.aside.filter((place) => place.match);
  const ticked = entry.places.filter((place) => ids.has(place.id));
  const file_ids = ticked.map((place) => place.id);
  const hidden = ticked.filter((place) => !place.match).length;
  const household = ticked.some((place) => place.household);
  const canLeave = ticked.some((place) => !place.stay);
  // Your three reasons for changing someone else's sharing. "Only me" has no link to close.
  const closable = entry.key === "personal" || entry.key === "family" ? ticked.filter((place) => place.can_close) : [];
  const toggle = (id: string) => setIds((before) => { const next = new Set(before); if (!next.delete(id)) next.add(id); return next; });
  const alone = (items: string[], on: boolean) => change("/todo/aside", "PUT", { key: "alone", items, aside: on }, on ? "Left alone. It won't come back to this list by itself." : "Back on the list.")
    .then((done) => { if (done) { setIds(new Set()); setAsking(false); } });
  if (searching && !shown.length && !aside.length) return null;
  return <Card className="mb-4 overflow-hidden"><section aria-label={entry.title}>
    <button type="button" aria-expanded={open} onClick={() => setOpen(!open)} className="flex w-full items-start gap-2 px-4 py-3 text-left">
      {open ? <ChevronDown size={16} className="mt-1 shrink-0" /> : <ChevronRight size={16} className="mt-1 shrink-0" />}
      <span className="min-w-0 flex-1"><span className="flex flex-wrap items-center gap-2"><span className="text-base font-semibold">{entry.title}</span><Level level={entry.level} /><Fresh value={entry.fresh} /></span>
        <span className="block text-soft">{entry.total ? plural(entry.total, "place") : "You're leaving everything here alone"}{searching && `. ${count(shown.length + aside.length)} found`}</span></span></button>
    {open && <>
      <div className="space-y-3 px-4 pb-4"><p className="max-w-[75ch]">{entry.why}</p>
        {entry.total > 0 && <div className="flex flex-wrap items-center gap-2 rounded-md border border-line bg-paper p-3">
          {!ticked.length ? <span className="text-soft">Tick something to choose what to do with it. Doing nothing is fine too.</span> : <>
            <span className="mr-1 font-medium">{count(ticked.length)} ticked{hidden > 0 && ` (${count(hidden)} hidden by this search)`}</span>
            <Button onClick={() => alone(file_ids, true)}>Leave alone</Button>
            {entry.key !== "untrusted" && <Button aria-expanded={asking} onClick={() => setAsking(!asking)}><Mail size={14} />Ask the owner</Button>}
            {!household && <><ActionButton action="ownCopy" label="Copy, but stay on it" request={{ action: "copy", file_ids }} />
              {(["copyLeave", "abandon"] as const).map((action) => <ActionButton key={action} action={action} needs="You aren't named on any of these yourself, so there's nothing to take you off."
                request={canLeave ? { action: action === "abandon" ? "abandon" : "copy_leave", file_ids } : undefined} />)}</>}
            {closable.length > 0 && <ActionButton action="closeTheirs" label={closable.length < ticked.length ? `Close the link for them (${count(closable.length)})` : undefined}
              request={{ action: "remove", link: true, file_ids: closable.map((place) => place.id) }} />}
            {household && <span className="w-full text-soft">Someone in your family you trust fully owns {ticked.length === 1 ? "this" : "some of these"}, so copying or leaving isn't offered here.</span>}</>}</div>}</div>
      {asking && ticked.length > 0 && <AskOwner places={ticked} onClose={() => setAsking(false)} />}
      {shown.length > 0 && <>
        <label className="flex items-center gap-3 border-t border-line px-4 py-2 text-soft"><input type="checkbox" checked={shown.every((place) => ids.has(place.id))}
          onChange={() => setIds((before) => { const next = new Set(before), off = shown.every((place) => before.has(place.id));
            for (const place of shown) if (off) next.delete(place.id); else next.add(place.id); return next; })} />{searching ? "Select all found" : "Select all"} ({count(shown.length)})</label>
        <ul>{shown.slice(0, all ? undefined : SHORT).map((place) => <Row key={place.id} place={place} ticked={ids.has(place.id)} onTick={() => toggle(place.id)} />)}</ul>
        {shown.length > SHORT && <Button kind="quiet" className="m-2" onClick={() => setAll(!all)}>{all ? "Show fewer" : `Show all ${count(shown.length)}`}</Button>}</>}
      {aside.length > 0 && <div className="border-t border-line px-4 py-2"><Button kind="quiet" aria-expanded={showAside} onClick={() => setShowAside(!showAside)}>{count(aside.length)} left alone</Button>
        {showAside && <ul className="mt-1">{aside.map((place) => <li key={place.id} className="flex items-center justify-between gap-3 py-1"><span className="min-w-0 truncate" title={place.path ?? undefined}><DriveName id={place.id} name={place.name} className="" /></span>
          <Button kind="quiet" onClick={() => alone([place.id], false)}>Put back</Button></li>)}</ul>}</div>}
    </>}</section></Card>;
}

/** Which groups count as family, because Google can't tell. */
function FamilyGroups() {
  const change = useChange();
  const groups = useData<Group[]>("/groups").data ?? [];
  return <Card className="mt-6 p-4"><h2 className="font-medium">Who counts as family</h2>
    <p className="mt-1 max-w-[75ch] text-soft">Everyone in the groups you tick. For family you've marked as trusted, copying or leaving their things isn't suggested. You can change groups and trust on <a className="text-accent hover:underline" href={href("people")}>People</a>.</p>
    <div className="mt-2 flex flex-wrap gap-x-5 gap-y-1">{groups.map((group) => <label key={group.id} className="inline-flex items-center gap-2"><input type="checkbox" checked={Boolean(group.family)}
      onChange={(event) => change(`/groups/${group.id}/family`, "PUT", { family: event.target.checked }, event.target.checked ? `${group.name} counts as family.` : `${group.name} no longer counts as family.`)} />
      {group.name} <span className="text-soft">({count(group.member_count)})</span></label>)}</div></Card>;
}

export function SharedTodo({ search, only, onCase }: { search: string; only: SharedCase | undefined; onCase: (value: SharedCase | undefined) => void }) {
  const state = useData<{ entries: SharedEntry[] }>("/todo/shared", { search, case: only });
  const entries = state.data?.entries ?? [], searching = Boolean(state.search);
  const nothing = !entries.some((entry) => searching ? [...entry.places, ...entry.aside].some((place) => place.match) : entry.total);
  return <><div className="mb-4"><Tabs label="Which of these" value={only ?? "all"} options={CASES} onChange={(value) => onCase(value === "all" ? undefined : value)} /></div>
    <Loaded state={state}>
      {nothing && <Card className="mb-4"><Message title={searching ? "Nothing here matches your search" : "Nothing here needs you"}>Other people's things only show up here when one of your reasons may fit, or when strangers can edit or find them.</Message></Card>}
      {entries.map((entry, index) => <Entry key={`${only} ${entry.key}`} entry={entry} first={index === 0 && entry.total > 0} searching={searching} />)}
      <FamilyGroups /></Loaded></>;
}
