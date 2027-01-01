import { useState } from "react";
import type { LooseFile, LooseGroup, LooseGroups as Found } from "../api/client";
import { useChange, useData, useShared } from "../lib/data";
import { count, date, folderOf, plural, who } from "../lib/format";
import { previewUrl, size } from "../lib/preview";
import { FileIcon } from "./FileIcon";
import { Preview } from "./Preview";
import { Button, Card } from "./ui";

const AT_ONCE = 5;
const day = (value: string) => date(`${value}T12:00`);

/** Why these are together, and where the date in the name comes from. */
function why({ why: reason, dated_by, day: on, files }: LooseGroup): string {
  const undated = files.filter((file) => !file.taken).length;
  const taken = `taken on ${day(on)}`;
  if (reason === "day") return `Photos ${taken}, added to Drive at different times.`;
  if (dated_by === "arrived") return `Added to Drive together on ${day(on)}. Google has no photo date for these, so the folder uses the day they were added.`;
  return `Added to Drive together, and ${undated ? `${count(files.length - undated)} of them ` : ""}${taken}.${undated ? " The rest have no photo date." : ""}`;
}

/** Files that other people can open, which have to be closed before they can move. */
function Shared({ files }: { files: LooseFile[] }) {
  const { propose } = useShared();
  const linked = files.filter((file) => file.people.some((one) => one.type === "anyone"));
  const named = files.filter((file) => file.people.some((one) => one.email));
  const emails = [...new Set(named.flatMap((file) => file.people.flatMap((one) => one.email ? [one.email] : [])))];
  const people = [...new Map(files.flatMap((file) => file.people).map((one) => [who(one), one.name ?? who(one)])).values()];
  const ids = (from: LooseFile[]) => from.map((file) => file.id);
  return <div className="mt-3 rounded-md bg-mid-bg p-3 text-mid"><p className="[overflow-wrap:anywhere]">{plural(files.length, "file")} can't be moved yet, because {people.length
    ? <>other people can open {files.length === 1 ? "it" : "them"}: {people.slice(0, 4).join(", ")}{people.length > 4 && ` and ${count(people.length - 4)} more`}</> : `Google doesn't show who can open ${files.length === 1 ? "it" : "them"}`}.
    {people.length > 0 && ` ${files.length === 1 ? "It" : "They"} may be in a folder of someone else's that you can't see. If you don't need to share ${files.length === 1 ? "it" : "them"} any more, remove that access first.`}</p>
    {people.length > 0 && <div className="mt-2 flex flex-wrap gap-2 text-ink">
      {linked.length > 0 && <Button onClick={() => propose({ action: "remove", link: true, file_ids: ids(linked) })}>Turn off the link on {plural(linked.length, "file")}…</Button>}
      {emails.length > 0 && <Button onClick={() => propose({ action: "remove", emails, file_ids: ids(named) })}>Remove {plural(emails.length, "person", "people")}…</Button>}</div>}</div>;
}

function GroupCard({ group, skipped }: { group: LooseGroup; skipped: boolean }) {
  const { propose, openFile, account } = useShared();
  const change = useChange();
  const [name, setName] = useState(`${group.day} ${group.words}`.trim());
  const [left, setLeft] = useState<Set<string>>(new Set());
  const [listed, setListed] = useState(false), [pictures, setPictures] = useState(false);
  const free = group.files.filter((file) => !file.stays), stays = group.files.filter((file) => file.stays);
  const chosen = free.filter((file) => !left.has(file.id));
  const twins = group.files.filter((file) => file.twin).length;
  const first = group.files[0]!.name, last = group.files.at(-1)!.name;
  const shown = group.files.filter((file) => previewUrl(file, account)).slice(0, 3);
  const label = `folder-${group.id}`;
  return <li className="border-b border-line p-4 last:border-0">
    <p className="font-medium [overflow-wrap:anywhere]">{plural(group.files.length, "file")}: {first} to {last}{group.size > 0 && <span className="font-normal text-soft"> ({size(group.size)})</span>}</p>
    <p className="text-soft">{why(group)}</p>
    {twins > 0 && <p className="text-mid">{twins === group.files.length ? "All of these have" : twins === 1 ? "1 of these has" : `${count(twins)} of these have`} a likely twin, with the same name and size, in a folder already. Open the list to see where.</p>}
    <div className="mt-2 flex flex-wrap gap-2">
      <Button kind="quiet" aria-expanded={listed} onClick={() => setListed(!listed)}>{listed ? "Hide files" : "Choose files"}</Button>
      {shown.length > 0 && <Button kind="quiet" aria-expanded={pictures} onClick={() => setPictures(!pictures)}>{pictures ? "Hide previews" : `Show ${plural(shown.length, "preview")}`}</Button>}</div>
    {pictures && <div className="mt-2 grid gap-2 sm:grid-cols-3">{shown.map((file) => <Preview key={file.id} file={file} className="h-40" />)}</div>}
    {listed && <ul className="mt-2 max-h-72 overflow-y-auto rounded-md border border-line">{group.files.map((file) => <li key={file.id} className="flex items-start gap-2 border-b border-line px-3 py-1.5 last:border-0">
      <input type="checkbox" className="mt-1" aria-label={`Include ${file.name}`} disabled={file.stays || skipped} checked={!file.stays && !left.has(file.id)}
        onChange={() => setLeft((now) => { const next = new Set(now); if (!next.delete(file.id)) next.add(file.id); return next; })} />
      <span className="mt-0.5"><FileIcon mime={file.mime_type} /></span>
      <div className="min-w-0 flex-1"><button type="button" className="text-left hover:underline [overflow-wrap:anywhere]" onClick={() => openFile(file.id)}>{file.name}</button>
        <p className="text-xs text-soft [overflow-wrap:anywhere]">{file.taken ? `Taken ${day(file.taken)}` : `Added ${date(file.created)}`}{file.twin && <span className="text-mid">. Likely twin in {folderOf(file.twin)}</span>}
          {file.stays && <span className="text-mid">. Stays for now: {file.people.length ? `open to ${file.people.slice(0, 2).map((one) => one.name ?? who(one)).join(", ")}${file.people.length > 2 ? ` and ${count(file.people.length - 2)} more` : ""}` : "Google doesn't show who can open it"}</span>}</p></div></li>)}</ul>}
    {stays.length > 0 && !skipped && <Shared files={stays} />}
    {skipped ? <div className="mt-3"><Button onClick={() => change("/loose/skip", "POST", { ids: group.files.map((file) => file.id), skipped: false }, "Back with the suggestions.")}>Suggest again</Button></div>
      : <form className="mt-3 flex flex-wrap items-end gap-2" onSubmit={(event) => { event.preventDefault(); propose({ action: "file_group", file_ids: chosen.map((file) => file.id), to_new: name.trim() }); }}>
        <div className="min-w-0 flex-1 basis-64"><label htmlFor={label} className="mb-1 block text-xs text-soft">Folder name. Add a few words after the date{group.words && `. "${group.words}" is the collection most of these are in`}</label>
          <input id={label} value={name} maxLength={100} onChange={(event) => setName(event.target.value)} className="w-full rounded-md border border-line bg-card px-2.5 py-1.5" /></div>
        <Button kind="main" type="submit" disabled={!name.trim() || !chosen.length}>File {plural(chosen.length, "file")}…</Button>
        <Button onClick={() => change("/loose/skip", "POST", { ids: group.files.map((file) => file.id), skipped: true }, "Skipped. Nothing changed in Drive.")}>Skip</Button></form>}
  </li>;
}

/** Suggested folders for files that are in none. Nothing moves until a preview is confirmed. */
export function LooseGroups() {
  const [skipped, setSkipped] = useState(false), [many, setMany] = useState(AT_ONCE);
  const { data, error } = useData<Found>("/loose", { skipped });
  if (error) return <p role="alert" className="rounded-md bg-mid-bg p-3 text-mid">{error}</p>;
  if (!data || (!data.groups.length && !data.skipped && !data.alone)) return null;
  return <section className="py-2"><h2 className="text-base font-semibold">{skipped ? "Skipped groups" : "Suggested groups"}</h2>
    <p className="max-w-prose text-soft">{skipped ? "You skipped these. They stay where they are." : "Files that seem to belong together, because of when they were added or taken. Each group goes into its own private folder inside Orphaned. File names don't change."}</p>
    {data.dates_missing && <p className="mt-2 rounded-md bg-mid-bg p-3 text-mid">Photo dates haven't been read for all of these yet. Press Full sync in the left menu once, so groups can use the day photos were taken.</p>}
    {data.groups.length > 0 ? <Card className="mt-3 overflow-hidden"><ul>{data.groups.slice(0, many).map((group) => <GroupCard key={`${group.id} ${group.day}`} group={group} skipped={skipped} />)}</ul>
      {data.groups.length > many && <div className="border-t border-line p-3"><Button onClick={() => setMany(many + AT_ONCE)}>Show more ({count(data.groups.length - many)} left)</Button></div>}</Card>
      : <p className="mt-2 text-soft">{skipped ? "No skipped groups." : "No groups to suggest."}</p>}
    <p className="mt-2 flex flex-wrap items-center gap-2 text-soft">{data.alone > 0 && !skipped && `${plural(data.alone, "file")} didn't fit a group. ${data.alone === 1 ? "It's" : "They're"} in the list below.`}
      {(skipped || data.skipped > 0) && <Button kind="quiet" onClick={() => { setSkipped(!skipped); setMany(AT_ONCE); }}>{skipped ? "Back to suggestions" : `Show skipped (${plural(data.skipped, "file")})`}</Button>}</p></section>;
}
