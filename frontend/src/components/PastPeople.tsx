import { inDrive } from "./SavedCopy";
import { ChevronDown, ChevronRight } from "lucide-react";
import { useState } from "react";
import type { Page, PastAccess, PastPerson } from "../api/client";
import { useData, useShared } from "../lib/data";
import { date, folderOf, pathTitle, plural, roleText } from "../lib/format";
import { href } from "../lib/route";
import { FileIcon } from "./FileIcon";
import { Owner } from "./FolderContents";
import { Card, Loaded, Message, PAGE_SIZE, Pager } from "./ui";

/** What someone could open before their access was removed here. With `title` it only shows when there is something. */
export function PastAccessList({ email, title = false }: { email: string; title?: boolean }) {
  const { openFile, openJob } = useShared();
  const [offset, setOffset] = useState(0);
  const state = useData<Page<PastAccess>>("/people/past-access", { email, limit: PAGE_SIZE, offset });
  if (title && !state.data?.total) return null;
  return <section aria-label="Past access" className={title ? "mt-4" : ""}>
    {title && <p className="mb-2 text-soft">What they used to have access to</p>}
    <Card className="overflow-hidden"><Loaded state={state}><ul>{state.data?.items.map((item) =>
      <li key={`${item.file_id} ${item.email}`} className="flex flex-wrap items-center gap-x-4 gap-y-1 border-b border-line px-4 py-2.5 last:border-0">
        <div className="min-w-0 flex-1 basis-64"><button type="button" disabled={!item.exists_now} onClick={() => openFile(item.file_id)}
          className="flex max-w-full items-center gap-2 text-left font-medium enabled:hover:underline"><FileIcon mime={item.mime_type ?? ""} />
          <span className="truncate" title={item.name}>{item.name}</span></button>
          <p className="truncate text-xs text-soft" title={pathTitle(item.path ?? "")}>{folderOf(item.path ?? "")}</p>
          {item.exists_now ? <Owner mine={item.owned_by_me} email={item.owner_email} /> : <p className="text-xs text-soft">Not in the last sync. <a className="text-accent hover:underline" href={inDrive(item.file_id)} target="_blank" rel="noreferrer noopener">Try it in Drive</a></p>}</div>
        <div className="min-w-0 basis-56"><p className="truncate" title={item.email}>{item.email}</p>
          <p className="text-xs text-soft">{roleText[item.role].replace("can ", "could ")}</p></div>
        <div className="basis-36 text-right"><button type="button" className="text-accent hover:underline" onClick={() => openJob(item.job_id)}>
          Removed {date(item.ended)}</button>{item.has_again && <p className="text-xs text-mid">Has access again</p>}</div>
      </li>)}</ul>
      <Pager total={state.data?.total ?? 0} offset={offset} onChange={setOffset} /></Loaded></Card>
  </section>;
}

/** People whose access was removed here, kept after they no longer appear on any file. */
export function PastPeople({ search, offset, onPage }: { search?: string; offset: number; onPage: (offset: number) => void }) {
  const [open, setOpen] = useState<string>();
  const state = useData<Page<PastPerson>>("/people/past", { search, limit: PAGE_SIZE, offset });
  return <Card className="overflow-hidden"><Loaded state={state}>{!state.data?.items.length
    ? <Message title={search ? "Nobody here matches." : "Nobody yet"}>{!search && "When you remove someone's access, they're kept here with what they could open."}</Message>
    : <ul>{state.data.items.map((person) => <li key={person.value} className="border-b border-line last:border-0">
      <div className="flex flex-wrap items-center gap-x-4 gap-y-2 px-4 py-3">
        <button type="button" aria-expanded={open === person.value} onClick={() => setOpen(open === person.value ? undefined : person.value)}
          className="flex min-w-0 flex-1 basis-64 items-center gap-2 text-left">
          {open === person.value ? <ChevronDown size={16} className="shrink-0" /> : <ChevronRight size={16} className="shrink-0" />}
          <span className="min-w-0"><span className="block truncate font-medium">{person.name ?? person.value}</span>
            <span className="block truncate text-xs text-soft" title={person.addresses.join(", ")}>{person.name || person.addresses.length > 1 ? person.addresses.join(", ") : ""}</span></span></button>
        <span className="basis-44">Removed from {plural(person.removed, "item")}<span className="block text-xs text-soft">Last on {date(person.last)}</span></span>
        <span className="basis-44 text-right">{person.still ? <a className="text-accent hover:underline" href={href("people", { search: person.value, open: person.value })}>
          Still on {plural(person.still, "file")}</a> : <span className="text-soft">No access now</span>}</span></div>
      {open === person.value && <div className="bg-paper px-4 py-3"><PastAccessList email={person.value} /></div>}</li>)}</ul>}
    <Pager total={state.data?.total ?? 0} offset={offset} onChange={onPage} /></Loaded></Card>;
}
