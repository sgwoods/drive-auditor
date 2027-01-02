import { useState } from "react";
import type { LooseFile, LooseGroup, LooseGroups as Found } from "../api/client";
import { useChange, useData, useShared } from "../lib/data";
import { count, date, folderOf, matches, plural, who } from "../lib/format";
import { previewUrl, size } from "../lib/preview";
import { FileIcon } from "./FileIcon";
import { Preview } from "./Preview";
import { Button, Card, SearchBox } from "./ui";

const AT_ONCE = 5;
const ASKED = 200; // Drive is asked about each file others can open before its preview.
const day = (value: string) => date(`${value}T12:00`);

/** Why these are together, and where the date in the name comes from. */
function why({ why: reason, dated_by, day: on, files }: LooseGroup): string {
  const undated = files.filter((file) => !file.taken).length;
  const taken = `taken on ${day(on)}`;
  if (reason === "day") return `Photos ${taken}, added to Drive at different times.`;
  if (dated_by === "arrived") return `Added to Drive together on ${day(on)}. Google has no photo date for these, so the folder uses the day they were added.`;
  return `Added to Drive together, and ${undated ? `${count(files.length - undated)} of them ` : ""}${taken}.${undated ? " The rest have no photo date." : ""}`;
}

/** Files that other people can open. They stay unless the owner files them anyway, which ends access from a folder nobody can see. */
function Shared({ files, onFile }: { files: LooseFile[]; /** Nothing while the group has no name. */ onFile?: (ids: string[]) => void }) {
  const { propose } = useShared();
  const linked = files.filter((file) => file.people.some((one) => one.type === "anyone"));
  const named = files.filter((file) => file.people.some((one) => one.email));
  const emails = [...new Set(named.flatMap((file) => file.people.flatMap((one) => one.email ? [one.email] : [])))];
  const people = [...new Map(files.flatMap((file) => file.people).map((one) => [who(one), one.name ?? who(one)])).values()];
  const ids = (from: LooseFile[]) => from.map((file) => file.id);
  const known = files.filter((file) => file.people.length).slice(0, ASKED);
  return <div className="mt-3 rounded-md bg-mid-bg p-3 text-mid"><p className="[overflow-wrap:anywhere]">{plural(files.length, "file")} {files.length === 1 ? "stays" : "stay"} for now, because {people.length
    ? <>other people can open {files.length === 1 ? "it" : "them"}: {people.slice(0, 4).join(", ")}{people.length > 4 && ` and ${count(people.length - 4)} more`}</> : `Google doesn't show who can open ${files.length === 1 ? "it" : "them"}`}.
    {people.length > 0 && ` ${files.length === 1 ? "It" : "They"} may be in a folder of someone else's that you can't see. Filing ${files.length === 1 ? "it" : "them"} ends the access that folder gives. The preview asks Drive first, and names who would lose access.`}</p>
    {people.length > 0 && <div className="mt-2 flex flex-wrap gap-2 text-ink">
      <Button disabled={!onFile} onClick={() => onFile?.(ids(known))}>File {known.length < files.length ? `${count(known.length)} of them` : files.length === 1 ? "it" : `these ${count(files.length)}`} anyway…</Button>
      {linked.length > 0 && <Button onClick={() => propose({ action: "remove", link: true, file_ids: ids(linked) })}>Turn off the link on {plural(linked.length, "file")}…</Button>}
      {emails.length > 0 && <Button onClick={() => propose({ action: "remove", emails, file_ids: ids(named) })}>Remove {plural(emails.length, "person", "people")}…</Button>}</div>}</div>;
}

/** The name and the unticked files of a group. Kept above the cards, so a search that hides one doesn't forget them. */
interface Choice { name: string; left: Set<string> }
const firstChoice = (group: LooseGroup): Choice => ({ name: `${group.day} ${group.words || group.place?.name || ""}`.trim(), left: new Set(group.files.filter((file) => file.stays).map((file) => file.id)) });

function GroupCard({ group, skipped, choice: { name, left }, onChoose }: { group: LooseGroup; skipped: boolean; choice: Choice; onChoose: (next: Choice) => void }) {
  const { propose, openFile, account } = useShared();
  const change = useChange();
  const setName = (next: string) => onChoose({ name: next, left }), setLeft = (next: Set<string>) => onChoose({ name, left: next });
  const [listed, setListed] = useState(false), [pictures, setPictures] = useState(false);
  const stays = group.files.filter((file) => file.stays);
  const chosen = group.files.filter((file) => !left.has(file.id));
  const held = stays.filter((file) => left.has(file.id));
  const file = (without: Set<string>) => {
    const going = group.files.filter((one) => !without.has(one.id));
    propose({ action: "file_group", file_ids: going.map((one) => one.id), to_new: name.trim(), ...(going.some((one) => one.stays) ? { end_hidden: true } : {}) });
  };
  const twins = group.files.filter((file) => file.twin).length;
  const first = group.files[0]!.name, last = group.files.at(-1)!.name;
  const shown = group.files.filter((file) => previewUrl(file, account)).slice(0, 3);
  const label = `folder-${group.id}`;
  return <li><Card className="p-4">
    <p className="font-medium [overflow-wrap:anywhere]">{plural(group.files.length, "file")}: {first} to {last}{group.size > 0 && <span className="font-normal text-soft"> ({size(group.size)})</span>}</p>
    <p className="text-soft">{why(group)}{group.place && ` ${group.placed === group.files.length ? "All" : count(group.placed)} of them were taken near ${group.place.full}.`}</p>
    {twins > 0 && <p className="text-mid">{twins === group.files.length ? "All of these have" : twins === 1 ? "1 of these has" : `${count(twins)} of these have`} a likely twin, with the same name and size, in a folder already. Open the list to see where.</p>}
    <div className="mt-2 flex flex-wrap gap-2">
      <Button kind="quiet" aria-expanded={listed} onClick={() => setListed(!listed)}>{listed ? "Hide files" : "Choose files"}</Button>
      {shown.length > 0 && <Button kind="quiet" aria-expanded={pictures} onClick={() => setPictures(!pictures)}>{pictures ? "Hide previews" : `Show ${plural(shown.length, "preview")}`}</Button>}</div>
    {pictures && <div className="mt-2 grid gap-2 sm:grid-cols-3">{shown.map((file) => <Preview key={file.id} file={file} className="h-40" />)}</div>}
    {listed && <ul className="mt-2 max-h-72 overflow-y-auto rounded-md border border-line">{group.files.map((file) => <li key={file.id} className="flex items-start gap-2 border-b border-line px-3 py-1.5 last:border-0">
      <input type="checkbox" className="mt-1" aria-label={`Include ${file.name}`} disabled={skipped || (file.stays && !file.people.length)} checked={!left.has(file.id)}
        onChange={() => { const next = new Set(left); if (!next.delete(file.id)) next.add(file.id); setLeft(next); }} />
      <span className="mt-0.5"><FileIcon mime={file.mime_type} /></span>
      <div className="min-w-0 flex-1"><button type="button" className="text-left hover:underline [overflow-wrap:anywhere]" onClick={() => openFile(file.id)}>{file.name}</button>
        <p className="text-xs text-soft [overflow-wrap:anywhere]">{file.taken ? `Taken ${day(file.taken)}` : `Added ${date(file.created)}`}{file.twin && <span className="text-mid">. Likely twin in {folderOf(file.twin)}</span>}
          {file.stays && <span className="text-mid">. {left.has(file.id) ? "Stays for now: " : ""}{file.people.length ? `open to ${file.people.slice(0, 2).map((one) => one.name ?? who(one)).join(", ")}${file.people.length > 2 ? ` and ${count(file.people.length - 2)} more` : ""}` : "Google doesn't show who can open it"}</span>}</p></div></li>)}</ul>}
    {held.length > 0 && !skipped && <Shared files={held} onFile={name.trim() ? (ids) => {
      const without = new Set([...left].filter((id) => !ids.includes(id)));
      setLeft(without);
      file(without);
    } : undefined} />}
    {skipped ? <div className="mt-3"><Button onClick={() => change("/loose/skip", "POST", { ids: group.files.map((file) => file.id), skipped: false }, "Back with the suggestions.")}>Suggest again</Button></div>
      : <form className="mt-3 flex flex-wrap items-end gap-2" onSubmit={(event) => { event.preventDefault(); file(left); }}>
        <div className="min-w-0 flex-1 basis-64"><label htmlFor={label} className="mb-1 block text-xs text-soft [overflow-wrap:anywhere]">Folder name for {group.files.length === 1 ? "this file" : `these ${count(group.files.length)} files`}, {first} to {last}. Add a few words after the date{group.words && `. "${group.words}" is the collection most of these are in`}</label>
          <input id={label} autoComplete="off" value={name} maxLength={100} onChange={(event) => setName(event.target.value)} className="w-full rounded-md border border-line bg-card px-2.5 py-1.5" /></div>
        <Button kind="main" type="submit" disabled={!name.trim() || !chosen.length}>File {plural(chosen.length, "file")}…</Button>
        <Button onClick={() => change("/loose/skip", "POST", { ids: group.files.map((file) => file.id), skipped: true }, "Skipped. Nothing changed in Drive.")}>Skip</Button></form>}
  </Card></li>;
}

/** Suggested folders for files that are in none. Nothing moves until a preview is confirmed. */
export function LooseGroups() {
  const [skipped, setSkipped] = useState(false), [many, setMany] = useState(AT_ONCE), [search, setSearch] = useState("");
  const [choices, setChoices] = useState<Record<string, Choice>>({});
  const keyOf = (group: LooseGroup) => `${group.id} ${group.day}`;
  const { data, error } = useData<Found>("/loose", { skipped });
  if (error) return <p role="alert" className="rounded-md bg-mid-bg p-3 text-mid">{error}</p>;
  const groups = (data?.groups ?? []).filter((group) => !search.trim() || matches(search, group.day, group.words, group.place?.full) || group.files.some((file) => matches(search, file.name)));
  if (!data || (!data.groups.length && !data.skipped && !data.alone)) return null;
  return <section className="py-2"><h2 className="text-base font-semibold">{skipped ? "Skipped groups" : "Suggested groups"}</h2>
    <p className="max-w-prose text-soft">{skipped ? "You skipped these. They stay where they are." : "Files that seem to belong together, because of when they were added or taken. Each group goes into its own private folder inside Orphaned. File names don't change."}</p>
    {data.dates_missing && <p className="mt-2 rounded-md bg-mid-bg p-3 text-mid">When and where photos were taken hasn't been read for all of these yet. Press Full sync in the left menu once, so groups can use it.</p>}
    {data.groups.length > AT_ONCE && <div className="mt-3 flex"><SearchBox value={search} placeholder="Search these groups by file name, date or place" onSearch={(text) => { setSearch(text); setMany(AT_ONCE); }} /></div>}
    {groups.length > 0 ? <div className="mt-3"><ul className="space-y-4">{groups.slice(0, many).map((group) => <GroupCard key={keyOf(group)} group={group} skipped={skipped} choice={choices[keyOf(group)] ?? firstChoice(group)}
      onChoose={(next) => setChoices((now) => ({ ...now, [keyOf(group)]: next }))} />)}</ul>
      {groups.length > many && <div className="pt-3"><Button onClick={() => setMany(many + AT_ONCE)}>Show more ({count(groups.length - many)} left)</Button></div>}</div>
      : <p className="mt-2 text-soft">{search.trim() && data.groups.length > 0 ? "No group matches your search." : skipped ? "No skipped groups." : "No groups to suggest."}</p>}
    <p className="mt-2 flex flex-wrap items-center gap-2 text-soft">{data.alone > 0 && !skipped && `${plural(data.alone, "file")} didn't fit a group. ${data.alone === 1 ? "It's" : "They're"} in the list below.`}
      {(skipped || data.skipped > 0) && <Button kind="quiet" onClick={() => { setSkipped(!skipped); setMany(AT_ONCE); }}>{skipped ? "Back to suggestions" : `Show skipped (${plural(data.skipped, "file")})`}</Button>}</p></section>;
}
