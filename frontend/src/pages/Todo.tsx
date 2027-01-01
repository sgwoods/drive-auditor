import { DriveName } from "../components/SavedCopy";
import { Check, ChevronDown, ChevronRight, PartyPopper, Trash2 } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import type { ChangeRequest, Collection, TodoEntry, SharedCase, TodoPlace, TodoList } from "../api/client";
import { Fresh, Level } from "../components/Level";
import { PrivateWords } from "../components/PrivateWords";
import { ScoreReport } from "../components/Score";
import { SharedTodo } from "../components/SharedTodo";
import { ActionButton, type Action } from "../components/Actions";
import { FolderContents, ItemName } from "../components/FolderContents";
import { Button, Card, Heading, Loaded, Message, SearchBox, Tabs } from "../components/ui";
import { useChange, useData } from "../lib/data";
import { count, folderOf, pathTitle, plural, waysText } from "../lib/format";
import { href, useRoute } from "../lib/route";

const GUIDE = "https://github.com/sgwoods/drive-auditor/blob/main/docs/GOOD-PATTERNS.md";
const SHORT = 8;
const MOST_PEOPLE = 200;
const box = "max-w-full rounded-md border border-line bg-card px-2 py-1.5";
const isAddress = (entry: TodoEntry) => entry.key === "untrusted" || entry.key === "lookalike" || entry.key === "old";
const thing = (entry: TodoEntry, total: number) => isAddress(entry) ? plural(total, "address", "addresses") : plural(total, "place");

/** The change a fix makes for these places. It always opens as a preview first. */
function fixFor(entry: TodoEntry, places: TodoPlace[]): { action: Action; request: ChangeRequest } {
  const ids = places.map((place) => place.id);
  switch (entry.fix.id) {
    case "close": return { action: "stopLink", request: { action: "remove", link: true, file_ids: ids } };
    case "view": return { action: "changeRole", request: { action: "change_role", new_role: "reader", file_ids: ids,
      emails: [...new Set(places.flatMap((place) => place.emails))] } };
    case "remove": return { action: "removeEverywhere", request: { action: "remove", emails: ids } };
    case "untrusted": return entry.permission_id ? { action: "removePerson", request: { action: "remove", permission_id: entry.permission_id, file_ids: ids } }
      : { action: "removeEverywhere", request: { action: "remove", emails: ids } };
    case "retire": return { action: "removeEverywhere", request: { action: "remove", emails: ids } };
  }
}

function Place({ entry, place, ticked, onTick }: { entry: TodoEntry; place: TodoPlace; ticked: boolean; onTick: () => void }) {
  const [open, setOpen] = useState(false);
  const address = isAddress(entry);
  return <li className="border-t border-line"><div className="flex flex-wrap items-center gap-x-4 gap-y-1 px-4 py-2.5">
    <input type="checkbox" aria-label={`Select ${place.name}`} checked={ticked} onChange={onTick} />
    <div className="min-w-0 flex-1 basis-64">
      {address ? <a className="font-medium hover:underline [overflow-wrap:anywhere]" href={href("people", { search: place.name, open: place.name })}>{place.name}</a>
        : <ItemName id={place.id} name={place.name} mime={place.mime_type!} isFolder={place.is_folder} open={open} onToggle={() => setOpen(!open)} />}
      {place.path && <p className="truncate text-xs text-soft" title={pathTitle(place.path)}>{folderOf(place.path)}</p>}
      {place.inside && <p className="text-xs text-soft">Something inside matches your search</p>}
      {place.near && <p className="text-xs text-soft">Looks like {place.near}</p>}
      {place.ways && waysText(place.ways) && <p className="text-xs text-mid">{waysText(place.ways)}</p>}
    </div>
    <div className="basis-56 text-right text-xs text-soft">
      <p className="text-sm text-ink">{address ? `Can open ${plural(place.files, "item")}` : place.is_folder ? `${plural(place.files, "item")} affected` : "One file"} <Fresh value={place.fresh} /></p>
      {place.private > 0 && place.private < place.files && <p>{count(place.private)} of them look private</p>}
      {place.others ? <p>Also covers {plural(place.others, "item")} outside this collection</p> : null}
      {entry.fix.id === "view" && <p className="[overflow-wrap:anywhere]">{place.emails.slice(0, 3).join(", ")}{place.emails.length > 3 && ` and ${place.emails.length - 3} more`}</p>}</div></div>
    {open && <div className="px-4 pb-3 pl-8"><FolderContents id={place.id} name={place.name} /></div>}</li>;
}

function Entry({ entry, first, searching, asked }: { entry: TodoEntry; first: boolean; searching: boolean; /** Goes up each time the report asks for this one. */ asked: number }) {
  const card = useRef<HTMLElement>(null);
  const change = useChange();
  const [opened, setOpen] = useState<boolean>();
  const [all, setAll] = useState(false);
  const [showAside, setShowAside] = useState(false);
  const [ids, setIds] = useState<Set<string>>(new Set());
  useEffect(() => { if (asked) { setOpen(true); card.current?.scrollIntoView({ block: "start", behavior: "smooth" }); } }, [asked]);
  const open = opened ?? (first || searching || ids.size > 0);
  // Rows stay ticked when a search hides them, and "all" only means the rows on show.
  const shown = entry.places.filter((place) => place.match), setAside = entry.aside.filter((place) => place.match);
  const ticked = entry.places.filter((place) => ids.has(place.id));
  const chosen = ticked.length ? ticked : entry.choose ? [] : shown;
  const toggle = (id: string) => setIds((before) => { const next = new Set(before); if (!next.delete(id)) next.add(id); return next; });
  const links = entry.fix.id === "close";
  const { action, request } = fixFor(entry, chosen);
  const tooMany = (request.emails?.length ?? 0) > MOST_PEOPLE;
  const aside = (places: string[], on: boolean) => change("/todo/aside", "PUT", { key: entry.key, items: places, aside: on }, on ? "Set aside. It comes back if something new turns up in it." : "Back on the list.")
    .then((done) => { if (done) setIds(new Set()); });
  const hidden = ticked.filter((place) => !place.match).length;
  if (searching && !shown.length && !setAside.length) return null;
  return <Card className="mb-4 overflow-hidden"><section ref={card} aria-label={entry.title} className="scroll-mt-4">
    <button type="button" aria-expanded={open} onClick={() => setOpen(!open)} className="flex w-full items-start gap-2 px-4 py-3 text-left">
      {open ? <ChevronDown size={16} className="mt-1 shrink-0" /> : <ChevronRight size={16} className="mt-1 shrink-0" />}
      <span className="min-w-0 flex-1"><span className="flex flex-wrap items-center gap-2"><span className="text-base font-semibold">{entry.title}</span><Level level={entry.level} /><Fresh value={entry.fresh} /></span>
        <span className="block text-soft">{entry.total ? isAddress(entry) ? `${thing(entry, entry.total)} on things you own` : `${thing(entry, entry.total)}, ${entry.total === 1 ? "owned by you" : "all owned by you"}, covering ${plural(entry.files, "item")}` : "Everything here is set aside"}{searching && `. ${count(shown.length + setAside.length)} found`}</span></span></button>
    {open && <>
      <div className="space-y-3 px-4 pb-4">
        <p className="max-w-[75ch]">{entry.why}{entry.patterns.length > 0 && <>{" "}<a className="whitespace-nowrap text-accent hover:underline" href={GUIDE} target="_blank" rel="noreferrer noopener">Good patterns {entry.patterns.join(", ")}</a></>}</p>
        {entry.total > 0 && <div className="rounded-md border border-line bg-paper p-3">
          <p className="flex flex-wrap items-center gap-2"><strong className="font-medium">Recommended: {entry.fix.title}</strong>
            {entry.rule ? <span className="text-xs text-soft">Your own rule</span> : entry.fix.approved ? <span className="inline-flex items-center gap-1 text-xs text-accent"><Check size={13} aria-hidden />Approved fix</span>
              : <span className="text-xs text-mid">Suggested, not approved yet</span>}</p>
          <p className="mt-1 max-w-[75ch] text-soft">{entry.fix.text}</p>
          {entry.to_copy ? <p className="mt-2 rounded-md bg-mid-bg p-2 text-mid">These addresses own {plural(entry.to_copy, "file")} you haven't copied. Save what you need
            on <a className="underline" href={href("old")}>Old accounts</a> first.</p> : null}
          <div className="mt-3 flex flex-wrap items-center gap-3">
            {!entry.fix.approved ? <><Button kind="main" onClick={() => change(`/todo/fixes/${entry.fix.id}`, "PUT", { approved: true }, "Approved. Each use still shows a preview first.")}>Approve this fix</Button>
                <span className="text-soft">Approving changes nothing in Drive. It lets you use this fix here from now on.</span></>
              : tooMany ? <span>This covers more than {MOST_PEOPLE} people. Tick fewer places.</span>
              : chosen.length ? <ActionButton action={action} request={request} label={`Preview for ${ticked.length ? `the ${count(ticked.length)} ticked` : `${chosen.length === 1 ? "the" : "all"} ${thing(entry, chosen.length).replace(/^1 /, "")}${searching ? " found" : ""}`}`} />
              : <span className="text-soft">Tick what you want to change.</span>}
            {hidden > 0 && <span className="text-soft">{count(hidden)} of them {hidden === 1 ? "isn't" : "aren't"} shown by this search.</span>}
            {links && ticked.length > 0 && <Button onClick={() => change("/public-on-purpose", "POST", { ids: ticked.map((place) => place.id), kept: true }, "Marked as public on purpose.").then((done) => { if (done) setIds(new Set()); })}>Public on purpose</Button>}
            {ticked.length > 0 && <Button kind="quiet" onClick={() => aside(ticked.map((place) => place.id), true)}>Set aside for now</Button>}
            {entry.fix.approved && !entry.rule && !(links && ticked.length) && <Button kind="quiet" onClick={() => change(`/todo/fixes/${entry.fix.id}`, "PUT", { approved: false }, "No longer approved.")}>Take back approval</Button>}</div></div>}
        {entry.stuck > 0 && <p className="text-soft">{plural(entry.stuck, "more place")} can't be changed here, because a folder owned by someone else gives the access, Google doesn't let you, or something you marked as public on purpose depends on it.</p>}
      </div>
      {shown.length > 0 && <>
        <label className="flex items-center gap-3 border-t border-line px-4 py-2 text-soft"><input type="checkbox" checked={shown.every((place) => ids.has(place.id))}
          onChange={() => setIds((before) => { const next = new Set(before), off = shown.every((place) => before.has(place.id));
            for (const place of shown) if (off) next.delete(place.id); else next.add(place.id); return next; })} />{searching ? "Select all found" : "Select all"}</label>
        <ul>{shown.slice(0, all ? undefined : SHORT).map((place) => <Place key={place.id} entry={entry} place={place} ticked={ids.has(place.id)} onTick={() => toggle(place.id)} />)}</ul>
        {shown.length > SHORT && <Button kind="quiet" className="m-2" onClick={() => setAll(!all)}>{all ? "Show fewer" : `Show all ${count(shown.length)}`}</Button>}</>}
      {setAside.length > 0 && <div className="border-t border-line px-4 py-2"><Button kind="quiet" aria-expanded={showAside} onClick={() => setShowAside(!showAside)}>{count(setAside.length)} set aside</Button>
        {showAside && <ul className="mt-1">{setAside.map((place) => <li key={place.id} className="flex items-center justify-between gap-3 py-1"><span className="min-w-0 truncate" title={place.path ?? undefined}><DriveName id={place.id} name={place.name} className="" /></span>
          <Button kind="quiet" onClick={() => aside([place.id], false)}>Put back</Button></li>)}</ul>}</div>}
    </>}</section></Card>;
}

/** The owner's own rules, for things only they know should stay private. */
function Rules({ rules }: { rules: TodoList["rules"] }) {
  const change = useChange();
  const collections = useData<Collection[]>("/collections").data ?? [];
  const [collection, setCollection] = useState("");
  const [rule, setRule] = useState("links");
  return <Card className="mt-6 p-4"><h2 className="font-medium">Your own rules</h2>
    <p className="mt-1 max-w-[75ch] text-soft">Choose a <a className="text-accent hover:underline" href={href("collections")}>collection</a> and what should always be true for it. Anything that breaks the rule goes
      to the top of this list, now and after every sync.</p>
    {rules.length > 0 && <ul className="mt-3">{rules.map((item) => <li key={item.id} className="flex items-center justify-between gap-3 border-t border-line py-1.5"><span className="[overflow-wrap:anywhere]">{item.title}</span>
      <Button kind="quiet" onClick={() => change(`/todo/rules/${item.id}`, "DELETE", undefined, "Rule removed. Nothing else changed.")}><Trash2 size={16} /><span className="sr-only">Remove this rule</span></Button></li>)}</ul>}
    {collections.length ? <div className="mt-3 flex flex-wrap items-center gap-2">
      <select aria-label="Collection" className={box} value={collection} onChange={(event) => setCollection(event.target.value)}><option value="">Choose a collection…</option>
        {collections.map((item) => <option key={item.id} value={item.id}>{item.name}</option>)}</select>
      <select aria-label="Rule" className={box} value={rule} onChange={(event) => setRule(event.target.value)}><option value="links">Nothing should open by link</option><option value="editors">Only people I trust should edit</option></select>
      <Button kind="main" disabled={!collection} onClick={() => change("/todo/rules", "POST", { collection: Number(collection), rule }, "Rule added.").then((done) => { if (done) setCollection(""); })}>Add rule</Button></div>
      : <p className="mt-3 text-soft">Make a collection first.</p>}</Card>;
}

const entriesFound = (list?: TodoList) => (list?.entries ?? []).reduce((sum, entry) => sum + [...entry.places, ...entry.aside].filter((place) => place.match).length, 0);

export function Todo() {
  const { params, update } = useRoute();
  const search = params.search ?? "";
  const shared = params.whose === "shared";
  const state = useData<TodoList>(shared ? null : "/todo", { search });
  const searching = Boolean(state.search);
  const found = entriesFound(state.data);
  const entries = state.data?.entries ?? [];
  const [asked, setAsked] = useState({ key: "", times: 0 });
  return <>
    <Heading title="Priority To Do">Sharing problems worth fixing, worst first. Every sync looks for new ones and marks them for a week. Nothing changes in Drive until you've seen a preview and confirmed it.</Heading>
    {!search && <ScoreReport onOpen={(key) => { setAsked((before) => ({ key, times: before.times + 1 })); if (shared) update({ whose: undefined, case: undefined }); }} />}
    <div className="mb-4 flex"><SearchBox value={search} placeholder="Search by folder, file or address" onSearch={(text) => update({ search: text || undefined }, true)} /></div>
    <div className="mb-4"><Tabs label="Whose" value={shared ? "shared" : "mine"} options={[["mine", "What I own"], ["shared", "Shared with me"]]}
      onChange={(value) => update({ whose: value === "shared" ? value : undefined, case: undefined }, true)} /></div>
    {shared ? <SharedTodo search={search} only={params.case as SharedCase | undefined} onCase={(value) => update({ case: value }, true)} /> : <Loaded state={state}>
      {searching && !found && <Card className="mb-4"><Message title="Nothing on this list matches your search">It may be fine already, or its sharing may not be one of the problems this list looks for.</Message></Card>}
      {!searching && !entries.some((entry) => entry.total) && <Card className="mb-4"><Message title="Nothing to do"><PartyPopper className="mx-auto mb-2" aria-hidden />The last sync found no sharing problems you haven't dealt with.</Message></Card>}
      {entries.map((entry, index) => <Entry key={entry.key} entry={entry} first={index === 0 && entry.total > 0} searching={searching} asked={asked.key === entry.key ? asked.times : 0} />)}
      {state.data && <Rules rules={state.data.rules} />}</Loaded>}
    <PrivateWords />
  </>;
}
